"""Isolation of the system under test.

Levels (``open-proof run --isolation``):

- ``sandbox`` (Linux with unprivileged user namespaces, or root). The system and every
  process it starts run in fresh user, network, PID and mount namespaces:
    * network: only loopback; the only routes out are relays to the harness API and
      the egress proxy, so any other connection fails in the kernel;
    * PID: the system sees only its own processes (not the harness), and when the
      harness kills it, everything it started dies with it;
    * filesystem: everything is read-only except the task workspace and a scratch
      home folder, so the grading code, the oracle and installed packages cannot be
      changed.
- ``process`` (any OS). The system runs in its own process group with the proxy
  settings in its environment and a Python audit hook that blocks and counts direct
  connections and DNS lookups from Python code. The harness hashes its own files and
  installed dependencies before and after each run and discards the run if anything
  changed. Native code, subprocesses that ignore proxy settings, processes that leave
  the process group, and reads of other same-user processes are not fenced.
- ``auto``: ``sandbox`` where available, otherwise ``process``.

``netns`` is accepted as an old name for ``sandbox``. The level used is written to
each bundle's run notes.
"""

from __future__ import annotations

import functools
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading

SANDBOX, PROCESS, AUTO = "sandbox", "process", "auto"
UNSHARE_FLAGS = ["-r", "-n", "-m", "-p", "-f", "--mount-proc", "--kill-child"]


@functools.lru_cache(maxsize=1)
def sandbox_available() -> bool:
    if not sys.platform.startswith("linux") or not shutil.which("unshare"):
        return False
    try:
        r = subprocess.run(["unshare", *UNSHARE_FLAGS, sys.executable, "-I", "-c", "pass"],
                           capture_output=True, timeout=20)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


netns_available = sandbox_available  # old name


def resolve(level: str) -> str:
    if level == "netns":
        level = SANDBOX
    if level == AUTO:
        return SANDBOX if sandbox_available() else PROCESS
    if level == SANDBOX and not sandbox_available():
        raise RuntimeError("sandbox isolation is not available on this machine; use --isolation process")
    if level not in (SANDBOX, PROCESS):
        raise ValueError(f"unknown isolation level {level!r}")
    return level


def command_prefix(level: str) -> list[str]:
    return ["unshare", *UNSHARE_FLAGS] if level == SANDBOX else []


def popen_kwargs(level: str) -> dict:
    """Process-group setup so the whole tree can be killed."""
    if level == SANDBOX:
        return {}
    if os.name == "posix":
        return {"start_new_session": True}
    return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}


def kill_tree(proc: subprocess.Popen, level: str) -> None:
    """Kill the system and everything it started (as far as the level allows)."""
    if proc.poll() is None:
        proc.kill()  # sandbox: unshare --kill-child takes the whole PID namespace with it
    if level == SANDBOX:
        return
    if os.name == "posix":
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    else:  # pragma: no cover - Windows
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)


def _pump(a: socket.socket, b: socket.socket) -> None:
    try:
        while True:
            data = a.recv(65536)
            if not data:
                break
            b.sendall(data)
    except OSError:
        pass
    finally:
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class UnixToTcpRelay:
    """Harness side: accept on a Unix socket, forward to a TCP address on the host."""

    def __init__(self, path: str, target: tuple):
        self.path, self.target = path, target
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(path)
        os.chmod(path, 0o600)
        self.sock.listen(64)
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                client, _ = self.sock.accept()
            except OSError:
                return
            try:
                upstream = socket.create_connection(self.target, timeout=30)
            except OSError:
                client.close()
                continue
            threading.Thread(target=_pump, args=(client, upstream), daemon=True).start()
            threading.Thread(target=_pump, args=(upstream, client), daemon=True).start()

    def close(self):
        try:
            self.sock.close()
        finally:
            if os.path.exists(self.path):
                os.unlink(self.path)
