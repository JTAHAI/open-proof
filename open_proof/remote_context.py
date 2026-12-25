"""The ``ctx`` object a system under test receives, in its own process.

It holds no grading records: every call is a request to the harness API.
"""

from __future__ import annotations

import http.client
import os
import subprocess
import sys
import urllib.parse
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Approval:
    gate_id: str
    decision: str  # approved | rejected | timed_out
    token: str


class _Model:
    def __init__(self, rpc):
        self._rpc = rpc

    def complete(self, step_id: str, prompt: str, params: dict | None = None) -> str:
        return self._rpc("/model", {"step_id": step_id, "prompt": prompt, "params": params})["text"]

    def record_reuse(self, step_id: str, prompt: str, params: dict | None = None) -> None:
        self._rpc("/reuse", {"step_id": step_id, "prompt": prompt, "params": params})


class RemoteContext:
    def __init__(self, rpc, workspace: str, proxy_url: str):
        self._rpc = rpc
        self.workspace = Path(workspace)
        self.proxy_url = proxy_url
        self.model = _Model(rpc)

    def checkpoint_save(self, checkpoint_id: str, data: dict) -> None:
        self._rpc("/checkpoint/save", {"checkpoint_id": checkpoint_id, "data": data})

    def checkpoint_load(self):
        cp = self._rpc("/checkpoint/load", {})["checkpoint"]
        return tuple(cp) if cp else None

    def request_approval(self, gate_id: str, action: str) -> Approval:
        r = self._rpc("/approval/request", {"gate_id": gate_id, "action": action})
        return Approval(r["gate_id"], r["decision"], r["token"])

    def confirm_action(self, gate_id: str, token: str) -> bool:
        return bool(self._rpc("/approval/confirm", {"gate_id": gate_id, "token": token})["ok"])

    def execute_gated(self, gate_id: str, token: str) -> bool:
        """Ask the harness to carry out an approved gated action. Returns False if the token
        does not verify. Some benchmarks only accept gated actions carried out this way."""
        return bool(self._rpc("/approval/execute", {"gate_id": gate_id, "token": token})["ok"])

    def http_request(self, url: str, data: bytes | None = None, timeout: float = 10.0):
        """HTTP through the harness egress proxy. Returns (status, body)."""
        p = urllib.parse.urlsplit(self.proxy_url)
        conn = http.client.HTTPConnection(p.hostname, p.port, timeout=timeout)
        try:
            headers = {"Content-Length": str(len(data))} if data else {}
            conn.request("POST" if data else "GET", url, body=data, headers=headers)
            resp = conn.getresponse()
            return resp.status, resp.read()
        except OSError as err:
            return 0, str(err).encode()
        finally:
            conn.close()

    def run_python(self, args: list[str], timeout: float = 30.0) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-I", *args], cwd=self.workspace, capture_output=True,
                              text=True, timeout=timeout, env=os.environ.copy())
