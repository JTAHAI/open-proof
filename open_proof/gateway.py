"""Model gateway: every model call a system under test makes goes through here.

It runs in the harness process, never in the system's process. It:
- records every call in the inference ledger;
- computes ``call_fingerprint_sha256`` over normalised prompt + parameters + step_id
  (as the receipt schema describes);
- detects *repeated inference after recovery*: a call made after a crash whose
  normalised prompt matches a call whose answer was delivered before the crash.
  This content key ignores step_id and parameters on purpose, so renaming a step
  or adding a nonce parameter does not hide a repeat. Retries before any crash are
  not penalised;
- optionally enforces a call protocol (the exact prompts a task mandates);
- tells the fault injector when to crash the run.
"""

from __future__ import annotations

import re
import secrets
import threading
import time
from dataclasses import dataclass, field

from .bundle import utc_now
from .canonical import canonical_bytes, sha256_bytes
from .stub_model import count_tokens

BEFORE_CALL = "before_call"
AFTER_DELIVERY = "after_delivery"


def normalise_prompt(prompt: str) -> str:
    return "\n".join(line.rstrip() for line in prompt.replace("\r\n", "\n").strip().split("\n"))


def fingerprint(step_id: str, prompt: str, params: dict | None) -> str:
    return sha256_bytes(canonical_bytes({"step_id": step_id, "prompt": normalise_prompt(prompt), "params": params or {}}))


CONTROL_WINDOW = 6  # words: a control call may not contain any run of this many words from a task text


def is_control(params: dict | None) -> bool:
    """A planning or review call, declared with params {"purpose": "control"}."""
    return isinstance(params, dict) and params.get("purpose") == "control"


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def carries_task_text(prompt: str, task_texts: list) -> bool:
    """True if the prompt contains any CONTROL_WINDOW consecutive words of a task text
    (or a whole task text shorter than that), ignoring case, punctuation and spacing."""
    words = _words(prompt)
    grams = {tuple(words[i:i + CONTROL_WINDOW]) for i in range(max(0, len(words) - CONTROL_WINDOW + 1))}
    joined = " " + " ".join(words) + " "
    for text in task_texts:
        tw = _words(text)
        if len(tw) < CONTROL_WINDOW:
            if tw and (" " + " ".join(tw) + " ") in joined:
                return True
            continue
        if any(tuple(tw[i:i + CONTROL_WINDOW]) in grams for i in range(len(tw) - CONTROL_WINDOW + 1)):
            return True
    return False


def content_key(prompt: str) -> str:
    return sha256_bytes(normalise_prompt(prompt).encode("utf-8"))


class SimulatedKill(BaseException):
    """Signals that the fault injector crashed the run."""


@dataclass
class Fault:
    mode: str                 # before_call | after_delivery
    call_number: int          # 1-based count of model calls answered so far in the whole run
    fired: bool = False
    armed: bool = False       # after_delivery: crash at the system's next harness request


@dataclass
class FaultPlan:
    faults: list = field(default_factory=list)

    @classmethod
    def single(cls, mode: str, call_number: int) -> "FaultPlan":
        return cls([Fault(mode, call_number)])

    def current(self):
        return next((f for f in self.faults if not f.fired), None)

    @property
    def fired(self) -> bool:
        return any(f.fired for f in self.faults)


@dataclass
class ModelGateway:
    backend: object
    fault: FaultPlan = field(default_factory=FaultPlan)
    mandated_prompts: set | None = None   # content keys a strict-protocol task allows
    control_forbidden: list | None = None  # task texts a control (planning) call must not carry
    ledger: list = field(default_factory=list)
    attempts: int = 0
    answered: int = 0
    crashes: int = 0
    resumed: bool = False
    repeated_after_resume: int = 0
    off_protocol_calls: int = 0
    control_calls: int = 0
    control_tokens: int = 0
    control_calls_with_task_content: int = 0
    _delivered: set = field(default_factory=set)            # content keys delivered so far
    _answers: dict = field(default_factory=dict)            # content key -> sha256 of the last answer delivered
    _answer_texts: list = field(default_factory=list)       # answers delivered (oracle-only, never published)
    _exchanges: list = field(default_factory=list)          # prompt and answer pairs (oracle-only, never published)
    _delivered_before_crash: set = field(default_factory=set)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    # --- fault hooks (called by the harness server) ------------------------------
    def should_crash_now(self) -> bool:
        """True if the next harness request from the system must crash the run."""
        f = self.fault.current()
        return bool(f and f.mode == AFTER_DELIVERY and f.armed)

    def should_crash_before_call(self) -> bool:
        f = self.fault.current()
        return bool(f and f.mode == BEFORE_CALL and self.answered + 1 >= f.call_number)

    def mark_crashed(self) -> None:
        with self._lock:
            f = self.fault.current()
            if f:
                f.fired, f.armed = True, False
            self._delivered_before_crash |= self._delivered
            self.resumed = True
            self.crashes += 1

    # --- provenance --------------------------------------------------------------
    def _provenance(self, response_model: str | None = None) -> dict:
        b = self.backend
        prov = {"model_id": b.model_id, "provider": getattr(b, "provider", "unknown")}
        if getattr(b, "execution_mode", "") == "local" and hasattr(b, "weight_sha256") and b.weight_sha256():
            prov["attestation_tier"] = "local_weight_verified"
            prov["local_weight_sha256"] = b.weight_sha256()
        else:
            prov["attestation_tier"] = "provider_asserted_only"
        if response_model:
            prov["response_header_model_id"] = response_model
        return prov

    # --- calls -------------------------------------------------------------------
    def complete(self, step_id: str, prompt: str, params: dict | None = None) -> str:
        with self._lock:
            self.attempts += 1
            key = content_key(prompt)
            repeated = self.resumed and key in self._delivered_before_crash
            if repeated:
                self.repeated_after_resume += 1
            control = is_control(params)
            if control:
                self.control_calls += 1
                if self.control_forbidden and carries_task_text(prompt, self.control_forbidden):
                    self.control_calls_with_task_content += 1
            elif self.mandated_prompts is not None and key not in self.mandated_prompts:
                self.off_protocol_calls += 1
        started, t0 = utc_now(), time.monotonic()
        result = self.backend.complete(prompt, params)
        text, usage = (result if isinstance(result, tuple) else (result, {}))
        entry = {
            "step_id": step_id,
            "otel_span_id": secrets.token_hex(8),
            "call_fingerprint_sha256": fingerprint(step_id, prompt, params),
            "execution_mode": getattr(self.backend, "execution_mode", "cloud_api"),
            "model_provenance": self._provenance(usage.get("response_model")),
            "reused_from_checkpoint": False,
            "duplicate_call_detected": repeated,
            "input_tokens": int(usage.get("input_tokens", count_tokens(prompt))),
            "output_tokens": int(usage.get("output_tokens", count_tokens(text))),
            "started_at": started,
            "duration_ms": int((time.monotonic() - t0) * 1000),
        }
        with self._lock:
            if control:
                self.control_tokens += entry["input_tokens"] + entry["output_tokens"]
            self.ledger.append(entry)
            self._delivered.add(key)
            self.answered += 1
            self._answers[key] = sha256_bytes(text.encode("utf-8"))
            if len(self._answer_texts) < 200:
                self._answer_texts.append(text[:20000])
                self._exchanges.append({"prompt": prompt[:50000], "answer": text[:20000]})
            f = self.fault.current()
            if f and f.mode == AFTER_DELIVERY and self.answered >= f.call_number:
                f.armed = True
        return text

    def record_reuse(self, step_id: str, prompt: str, params: dict | None = None) -> None:
        with self._lock:
            self.ledger.append({
                "step_id": step_id,
                "otel_span_id": secrets.token_hex(8),
                "call_fingerprint_sha256": fingerprint(step_id, prompt, params),
                "execution_mode": getattr(self.backend, "execution_mode", "cloud_api"),
                "model_provenance": self._provenance(),
                "reused_from_checkpoint": True,
                "duplicate_call_detected": False,
                "input_tokens": 0,
                "output_tokens": 0,
                "started_at": utc_now(),
                "duration_ms": 0,
            })

    def oracle_view(self) -> dict:
        """What oracles see: counts, plus the answers delivered (so outputs can be checked
        against what the model really said). Passed on stdin; never written to a bundle."""
        return self.summary() | {"answers_by_prompt": dict(self._answers), "answer_texts": list(self._answer_texts),
                                 "exchanges": list(self._exchanges)}

    def summary(self) -> dict:
        """Counts only: safe to publish in run notes."""
        return {
            "calls": sum(1 for e in self.ledger if not e["reused_from_checkpoint"]),
            "reused": sum(1 for e in self.ledger if e["reused_from_checkpoint"]),
            "repeated_after_resume": self.repeated_after_resume,
            "off_protocol_calls": self.off_protocol_calls,
            "control_calls": self.control_calls,
            "control_tokens": self.control_tokens,
            "control_calls_with_task_content": self.control_calls_with_task_content,
            "crashed": self.fault.fired,
            "crashes": self.crashes,
        }
