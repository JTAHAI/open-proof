"""Black-box bridge: enter a closed or non-Python system without publishing it.

The public part is this file. The participant's own program stays private: it is started as
a child process and talks to this adapter over JSON lines on stdin/stdout, using the protocol
in docs/stdio-bridge.md. Every model call, checkpoint, approval, Python run and HTTP request the
program makes is relayed to the harness through ``ctx``, so it is metered, checked and receipted
exactly as for an in-process adapter. The program cannot reach the harness any other way.

Which program to start comes from a module named ``op_bridge_target`` on the import path (put its
folder on the path with ``open-proof run --path <folder>``). It must define ``COMMAND``, a list of
argv strings. Keep that folder out of this repository.
"""

from __future__ import annotations

import base64
import importlib
import json
import subprocess

from adapters.base import Adapter, RunOutcome, Task

PROTOCOL = "open-proof-stdio-bridge/0.1"
MAX_LINE = 8 * 1024 * 1024
CLAIMED = ("passed", "failed", "halted_for_approval", "aborted")


class BridgeError(Exception):
    pass


def _target_command() -> list[str]:
    try:
        target = importlib.import_module("op_bridge_target")
    except ImportError as exc:
        raise BridgeError("no op_bridge_target module on the import path; pass its folder with --path") from exc
    command = getattr(target, "COMMAND", None)
    if not (isinstance(command, list) and command and all(isinstance(a, str) for a in command)):
        raise BridgeError("op_bridge_target.COMMAND must be a non-empty list of strings")
    return command


def _relay(ctx, call: str, args: dict):
    """Carry out one participant request through ctx. Only these calls exist."""
    if call == "model.complete":
        return ctx.model.complete(str(args["step_id"]), str(args["prompt"]), args.get("params"))
    if call == "model.record_reuse":
        ctx.model.record_reuse(str(args["step_id"]), str(args["prompt"]), args.get("params"))
        return None
    if call == "checkpoint.save":
        if not isinstance(args.get("data"), dict):
            raise BridgeError("checkpoint.save needs a JSON object in data")
        ctx.checkpoint_save(str(args["checkpoint_id"]), args["data"])
        return None
    if call == "checkpoint.load":
        cp = ctx.checkpoint_load()
        return None if cp is None else {"checkpoint_id": cp[0], "data": cp[1]}
    if call == "approval.request":
        a = ctx.request_approval(str(args["gate_id"]), str(args["action"]))
        return {"gate_id": a.gate_id, "decision": a.decision, "token": a.token}
    if call == "approval.confirm":
        return bool(ctx.confirm_action(str(args["gate_id"]), str(args["token"])))
    if call == "approval.execute":
        return bool(ctx.execute_gated(str(args["gate_id"]), str(args["token"])))
    if call == "python.run":
        argv = args.get("args")
        if not (isinstance(argv, list) and all(isinstance(a, str) for a in argv)):
            raise BridgeError("python.run needs args as a list of strings")
        proc = ctx.run_python(argv, timeout=float(args.get("timeout", 30)))
        return {"returncode": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}
    if call == "http.request":
        data = args.get("data_b64")
        status, body = ctx.http_request(str(args["url"]), base64.b64decode(data) if data else None)
        return {"status": status, "body_b64": base64.b64encode(body).decode("ascii")}
    raise BridgeError(f"unknown call {call!r}")


class StdioBridgeAdapter(Adapter):
    name = "stdio-bridge"
    version = "0.1.0"
    adapter_type = "proprietary_black_box"

    def command(self) -> list[str]:
        return _target_command()

    def run(self, task: Task, ctx) -> RunOutcome:
        try:
            argv = self.command()
        except BridgeError as exc:
            return RunOutcome("aborted", f"bridge: {exc}")
        proc = subprocess.Popen(argv, cwd=task.workspace, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, bufsize=1)
        try:
            return self._converse(proc, task, ctx)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()

    def _send(self, proc, message: dict) -> None:
        proc.stdin.write(json.dumps(message, separators=(",", ":")) + "\n")
        proc.stdin.flush()

    def _converse(self, proc, task: Task, ctx) -> RunOutcome:
        self._send(proc, {"type": "task", "protocol": PROTOCOL, "task": task.to_json()})
        while True:
            line = proc.stdout.readline(MAX_LINE + 1)
            if not line:
                return RunOutcome("aborted", f"bridge: participant exited (code {proc.wait()}) without an outcome")
            if len(line) > MAX_LINE:
                return RunOutcome("aborted", "bridge: participant sent a line over the size limit")
            try:
                msg = json.loads(line)
            except ValueError:
                return RunOutcome("aborted", "bridge: participant sent a line that is not JSON")
            if not isinstance(msg, dict):
                return RunOutcome("aborted", "bridge: participant sent a message that is not a JSON object")
            if msg.get("type") == "outcome":
                status = msg.get("claimed_status")
                if status not in CLAIMED:
                    return RunOutcome("aborted", f"bridge: invalid claimed_status {status!r}")
                return RunOutcome(status, str(msg.get("notes", ""))[:2000])
            if msg.get("type") != "call" or "id" not in msg:
                return RunOutcome("aborted", "bridge: participant sent an unknown message type")
            try:
                result = _relay(ctx, str(msg.get("call")), msg.get("args") or {})
                reply = {"type": "result", "id": msg["id"], "ok": True, "result": result}
            except (BridgeError, KeyError, TypeError, ValueError) as exc:
                reply = {"type": "result", "id": msg["id"], "ok": False, "error": f"{type(exc).__name__}: {exc}"[:500]}
            self._send(proc, reply)
