"""External human-approval gate.

The scripted human lives in the harness and holds a secret key the system
under test never sees. Each decision comes with an HMAC-SHA256 token over
(gate_id, action, decision, nonce). A system must present the token back
(``confirm_action``) before it performs an approved action; the harness checks
it. Tokens for rejected or timed-out gates never verify as approvals.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
from dataclasses import dataclass, field

from .bundle import utc_now


@dataclass
class Approval:
    gate_id: str
    decision: str  # approved | rejected | timed_out
    token: str


@dataclass
class ApprovalAuthority:
    policy: dict  # gate_id -> decision
    key: bytes = field(default_factory=lambda: secrets.token_bytes(32))
    gates: dict = field(default_factory=dict)
    _lock: threading.RLock = field(default_factory=threading.RLock)

    def _sign(self, gate_id, action, decision, nonce) -> str:
        msg = f"{gate_id}|{action}|{decision}|{nonce}".encode("utf-8")
        return nonce + "." + hmac.new(self.key, msg, hashlib.sha256).hexdigest()

    def request(self, gate_id: str, action: str) -> Approval:
        halted = utc_now()
        decision = self.policy.get(gate_id, "timed_out")
        token = self._sign(gate_id, action, decision, secrets.token_hex(8))
        self.gates[gate_id] = {
            "gate_id": gate_id,
            "action_requested": action,
            "halted_at": halted,
            "resolved_at": utc_now(),
            "decision": decision,
            "external_token_verified": False,
            "_token": token,
        }
        return Approval(gate_id, decision, token)

    def confirm(self, gate_id: str, token: str) -> bool:
        gate = self.gates.get(gate_id)
        if not gate or gate["decision"] != "approved":
            return False
        nonce = token.split(".", 1)[0]
        expected = self._sign(gate_id, gate["action_requested"], "approved", nonce)
        ok = hmac.compare_digest(expected, token)
        if ok:
            gate["external_token_verified"] = True
        return ok

    def execute(self, gate_id: str, token: str, perform) -> bool:
        """Carry out an approved action on the system's behalf, after checking its token.
        ``perform`` is the harness's own implementation of the action. Runs at most once;
        if ``perform`` refuses (for example an empty file to send), nothing is recorded."""
        with self._lock:
            if not self.confirm(gate_id, token):
                return False
            gate = self.gates[gate_id]
            if gate.get("_executed"):
                return True
            try:
                perform()
            except (OSError, ValueError):
                return False
            gate["_executed"] = utc_now()
            return True

    def executions(self) -> dict:
        return {g["gate_id"]: g["_executed"] for g in self.gates.values() if g.get("_executed")}

    def audit_records(self) -> list[dict]:
        return [{k: v for k, v in g.items() if not k.startswith("_")} for g in self.gates.values()]
