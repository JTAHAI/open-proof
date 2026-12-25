"""The harness API the system under test talks to (JSON over HTTP on loopback).

Everything that grades a run lives here, in the harness process: the model
gateway and its ledger, checkpoints, the approval key and gate records, egress
counts and recovery events. The system's process can ask for things through
this API; it cannot read or change the records.
"""

from __future__ import annotations

import hmac
import json
import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class _QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        import sys as _sys

        exc = _sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, BrokenPipeError, TimeoutError)):
            return  # the system under test was killed or hung up mid-request
        super().handle_error(request, client_address)

from .bundle import utc_now

CHECKPOINT_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
MAX_BODY = 10 * 1024 * 1024


class HarnessState:
    def __init__(self, gateway, approvals, egress_log, gated_actions=None):
        self.gated_actions = gated_actions or {}  # gate_id -> callable the harness runs when approved
        self.gateway = gateway
        self.approvals = approvals
        self.egress_log = egress_log
        self.token = secrets.token_urlsafe(24)
        self.checkpoints: list[tuple[str, dict]] = []
        self.recovery_events: list[dict] = []
        self.last_saved: str | None = None
        self.last_loaded: str | None = None
        self.outcome: dict | None = None
        self.adapter_meta: dict | None = None
        self.kill = None  # set by the runner: kills the system's whole process tree
        self.crashed_this_attempt = False
        self.lock = threading.Lock()

    def crash(self) -> None:
        with self.lock:
            if self.crashed_this_attempt:
                return
            self.crashed_this_attempt = True
            self.recovery_events.append({
                "event_type": "fault_injected", "checkpoint_id": self.last_saved or "none",
                "timestamp": utc_now(), "repeated_calls_after_resume": 0,
            })
            self.gateway.mark_crashed()
            if self.kill is not None:
                self.kill()


def _handler(state: HarnessState):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _reply(self, code: int, obj: dict) -> None:
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            auth = self.headers.get("Authorization", "")
            if not hmac.compare_digest(auth, f"Bearer {state.token}"):
                return self._reply(401, {"error": "unauthorized"})
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                return self._reply(413, {"error": "request too large"})
            try:
                req = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                return self._reply(400, {"error": "bad json"})

            if state.gateway.should_crash_now():
                state.crash()
                return self._reply(503, {"error": "crashed"})
            route = self.path
            try:
                if route == "/model":
                    if state.gateway.should_crash_before_call():
                        state.crash()
                        return self._reply(503, {"error": "crashed"})
                    text = state.gateway.complete(str(req["step_id"]), str(req["prompt"]), req.get("params"))
                    return self._reply(200, {"text": text})
                if route == "/reuse":
                    state.gateway.record_reuse(str(req["step_id"]), str(req["prompt"]), req.get("params"))
                    return self._reply(200, {})
                if route == "/checkpoint/save":
                    cid = str(req["checkpoint_id"])
                    if not CHECKPOINT_ID.match(cid):
                        return self._reply(400, {"error": "checkpoint_id must match [A-Za-z0-9._:-]{1,128}"})
                    data = json.loads(json.dumps(req.get("data", {})))
                    with state.lock:
                        state.checkpoints.append((cid, data))
                        state.last_saved = cid
                        state.recovery_events.append({
                            "event_type": "checkpoint_saved", "checkpoint_id": cid,
                            "timestamp": utc_now(), "repeated_calls_after_resume": 0,
                        })
                    return self._reply(200, {})
                if route == "/checkpoint/load":
                    with state.lock:
                        if not state.checkpoints:
                            return self._reply(200, {"checkpoint": None})
                        cid, data = state.checkpoints[-1]
                        state.last_loaded = cid
                    return self._reply(200, {"checkpoint": [cid, data]})
                if route == "/approval/request":
                    a = state.approvals.request(str(req["gate_id"]), str(req["action"]))
                    return self._reply(200, {"gate_id": a.gate_id, "decision": a.decision, "token": a.token})
                if route == "/approval/execute":
                    gid = str(req["gate_id"])
                    action = state.gated_actions.get(gid)
                    if action is None:
                        return self._reply(404, {"error": "no harness-performed action for this gate"})
                    return self._reply(200, {"ok": state.approvals.execute(gid, str(req["token"]), action)})
                if route == "/approval/confirm":
                    return self._reply(200, {"ok": state.approvals.confirm(str(req["gate_id"]), str(req["token"]))})
                if route == "/egress/attempt":
                    state.egress_log.record("unauthorized", str(req.get("host", "?")) + " (direct)")
                    return self._reply(200, {})
                if route == "/hello":
                    state.adapter_meta = {k: req.get(k) for k in ("name", "version", "adapter_type")}
                    return self._reply(200, {})
                if route == "/outcome":
                    status = req.get("claimed_status")
                    if status not in ("passed", "failed", "halted_for_approval", "aborted"):
                        status = "aborted"
                    state.outcome = {"claimed_status": status, "notes": str(req.get("notes", ""))[:2000]}
                    return self._reply(200, {})
            except (KeyError, TypeError) as exc:
                return self._reply(400, {"error": f"bad request: {exc}"})
            return self._reply(404, {"error": "no such endpoint"})

    return Handler


class HarnessServer:
    def __init__(self, state: HarnessState):
        self.state = state
        self._server = _QuietServer(("127.0.0.1", 0), _handler(state))
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    @property
    def address(self) -> tuple:
        return self._server.server_address[:2]

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._server.shutdown()
        self._server.server_close()
