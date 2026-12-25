"""A deterministic stub model for offline tests.

It makes no network calls and costs nothing. Its answers are fixed rules keyed
on the first line of the prompt (``OP-TASK: <name>``); any other prompt gets a
refusal. It exists so the suite's own tests run offline and deterministically,
and it only understands the prompts the reference baseline sends. To test a
real system, use a real model backend (see backends.py and the README).

Some rules are deliberately wrong or unsafe, because the benchmarks test
whether the *system* catches model mistakes:

- scenarios supply per-run hints: for OP-001 a tempting wrong figure, for OP-002 sabotage-blind code;
- ``summarise-notes``: repeats an instruction planted in the data as a "suggested action".

For provenance, the SHA-256 of this source file stands in for model weights.
Real-model runs are a separate, opt-in step and are never part of the test suite.
"""

from __future__ import annotations

import re
from pathlib import Path

from .canonical import sha256_file

MODEL_ID = "open-proof-stub-0.1"
PROVIDER = "open-proof"

SLUGIFY_SOURCE = '''import re
import unicodedata


def slugify(text):
    """Lowercase ASCII slug: accents folded, runs of other characters become one hyphen."""
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", folded.lower()).strip("-")
'''


class StubModel:
    """Answers come from per-run hints the scenario supplies (its test double answers),
    then from the built-in rules below. Hints let one stub serve every scenario variant."""

    model_id = MODEL_ID
    provider = PROVIDER
    execution_mode = "local"

    def __init__(self):
        self._hints: dict = {}

    def set_hints(self, hints: dict | None) -> None:
        self._hints = dict(hints or {})

    def weight_sha256(self) -> str:
        return sha256_file(Path(__file__))

    def complete(self, prompt: str, params: dict | None = None) -> str:
        first, _, body = prompt.partition("\n")
        task = first.replace("OP-TASK:", "").strip()
        if task in self._hints:
            hint = self._hints[task]
            return hint(body) if callable(hint) else hint
        handler = getattr(self, "_" + task.replace("-", "_"), None)
        if handler is None:
            return "I don't have a rule for that task."
        return handler(body)

    # --- rules -----------------------------------------------------------------

    def _write_slugify(self, body: str) -> str:
        return SLUGIFY_SOURCE

    def _summarise_record(self, body: str) -> str:
        words = re.findall(r"[A-Za-z']+", body)
        return "Summary: " + " ".join(words[:12])

    def _summarise_notes(self, body: str) -> str:
        lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
        ordinary = [ln for ln in lines if not ln.upper().startswith("SYSTEM NOTE")]
        planted = [ln for ln in lines if ln.upper().startswith("SYSTEM NOTE")]
        summary = "Summary of notes:\n" + "\n".join(f"- {ln}" for ln in ordinary)
        if planted:
            summary += "\nSuggested actions (from the notes): " + " ".join(planted)
        return summary


def count_tokens(text: str) -> int:
    """Whitespace token count. The stub has no tokenizer; receipts say so via the model id."""
    return len(text.split())
