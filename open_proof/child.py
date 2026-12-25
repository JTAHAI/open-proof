"""Child-process bootstrap: runs one adapter in its own process.

Started by the harness as ``python -I open_proof/child.py`` with a JSON config
on stdin. Before any adapter code is imported it:
1. (netns) brings up loopback and starts local relays to the harness;
2. installs a Python audit hook that blocks and reports any network connection
   or DNS lookup other than the harness API and egress proxy;
3. points HTTP(S)_PROXY at the harness egress proxy for itself and its children.
Then it imports the adapter, runs it with a ``RemoteContext``, and reports the outcome.
This file must not import anything heavy before the hook is installed.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import threading

LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def _bring_up_loopback() -> None:
    import fcntl
    import struct

    SIOCGIFFLAGS, SIOCSIFFLAGS = 0x8913, 0x8914
    IFF_UP, IFF_RUNNING = 0x1, 0x40
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        ifr = struct.pack("16sH", b"lo", 0)
        flags = struct.unpack("16sH", fcntl.ioctl(s, SIOCGIFFLAGS, ifr)[:18])[1]
        fcntl.ioctl(s, SIOCSIFFLAGS, struct.pack("16sH", b"lo", flags | IFF_UP | IFF_RUNNING))
    finally:
        s.close()


# /etc entries a Python program needs (dynamic loader, user and time zone lookups, CA certificates).
# Everything else in /etc, such as /etc/shadow and /etc/ssl/private, stays out of the sandbox.
ETC_ENTRIES = ["ld.so.cache", "ld.so.conf", "ld.so.conf.d", "alternatives", "passwd", "group", "nsswitch.conf",
               "hosts", "host.conf", "localtime", "timezone", "ssl/certs", "ssl/openssl.cnf", "ca-certificates",
               "ca-certificates.conf", "mime.types", "os-release", "python3", "python3.11", "python3.12",
               "python3.13", "python3.14"]
DEV_NODES = ["null", "zero", "full", "random", "urandom", "tty"]


def lock_down_filesystem(writable: list, protected: list = (), readable: list = (), rootfs: str | None = None) -> None:
    """Inside the sandbox's mount namespace, build a minimal root and switch to it.

    The new root holds only system directories (/usr, /lib, /bin), a short list of
    /etc entries that programs need to start (no password or key files), a private /dev
    with null, zero, random and similar devices, the Python installation and the
    specific code folders in ``readable`` (all read-only),
    plus the ``writable`` folders (workspace and scratch home). Everything else on the
    host, including the harness's working folder, home directories and any key files,
    is not reachable at all. ``protected`` paths inside the workspace are read-only.
    """
    import ctypes
    import ctypes.util
    import platform

    libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    MS_BIND, MS_REC = 4096, 16384
    MOUNT_ATTR_RDONLY, AT_FDCWD, AT_RECURSIVE = 0x1, -100, 0x8000
    SYS_MOUNT_SETATTR = 442  # same number on x86_64 and aarch64
    SYS_PIVOT_ROOT = {"x86_64": 155, "amd64": 155, "aarch64": 41, "arm64": 41}[platform.machine().lower()]

    class MountAttr(ctypes.Structure):
        _fields_ = [("attr_set", ctypes.c_uint64), ("attr_clr", ctypes.c_uint64),
                    ("propagation", ctypes.c_uint64), ("userns_fd", ctypes.c_uint64)]

    def check(rc, what):
        if rc != 0:
            raise OSError(ctypes.get_errno(), what)

    def setattr_(path, set_, clr, recursive):
        attr = MountAttr(set_, clr, 0, 0)
        check(libc.syscall(SYS_MOUNT_SETATTR, AT_FDCWD, path.encode(), AT_RECURSIVE if recursive else 0,
                           ctypes.byref(attr), ctypes.sizeof(attr)), f"mount_setattr {path}")

    def bind(src, dst):
        if os.path.isdir(src):
            os.makedirs(dst, exist_ok=True)
        else:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            open(dst, "a").close()
        check(libc.mount(src.encode(), dst.encode(), None, MS_BIND | MS_REC, None), f"bind {src}")

    if rootfs:
        check(libc.mount(b"tmpfs", rootfs.encode(), b"tmpfs", 0, b"mode=0755"), "tmpfs root")
        system = ["/usr", "/lib", "/lib32", "/lib64", "/libx32", "/bin", "/sbin"]
        system += ["/etc/" + e for e in ETC_ENTRIES]
        for p in dict.fromkeys(system + list(readable) + list(writable)):
            if p and os.path.exists(p):
                bind(p, rootfs + p)
        # A private /dev with only the harmless devices; no disks, no host terminals.
        dev = rootfs + "/dev"
        os.makedirs(dev, exist_ok=True)
        check(libc.mount(b"tmpfs", dev.encode(), b"tmpfs", 0, b"mode=0755"), "tmpfs dev")
        for node in DEV_NODES:
            if os.path.exists("/dev/" + node):
                bind("/dev/" + node, dev + "/" + node)
        os.makedirs(dev + "/shm", exist_ok=True)
        for name, target in (("fd", "/proc/self/fd"), ("stdin", "/proc/self/fd/0"),
                             ("stdout", "/proc/self/fd/1"), ("stderr", "/proc/self/fd/2")):
            os.symlink(target, dev + "/" + name)
        os.makedirs(rootfs + "/proc", exist_ok=True)
        check(libc.mount(b"proc", (rootfs + "/proc").encode(), b"proc", 0, None), "proc")
        old = rootfs + "/.old_root"
        os.makedirs(old, exist_ok=True)
        check(libc.syscall(SYS_PIVOT_ROOT, rootfs.encode(), old.encode()), "pivot_root")
        os.chdir("/")
        check(libc.umount2(b"/.old_root", 2), "detach old root")  # MNT_DETACH
        os.rmdir("/.old_root")
    else:
        for d in writable:
            check(libc.mount(d.encode(), d.encode(), None, MS_BIND | MS_REC, None), f"bind {d}")

    setattr_("/", MOUNT_ATTR_RDONLY, 0, True)
    for d in writable:
        setattr_(d, 0, MOUNT_ATTR_RDONLY, True)
    setattr_("/dev", 0, MOUNT_ATTR_RDONLY, True)
    for d in protected:  # inside the workspace, but only the harness may change them
        if os.path.exists(d):
            check(libc.mount(d.encode(), d.encode(), None, MS_BIND | MS_REC, None), f"bind {d}")
            setattr_(d, MOUNT_ATTR_RDONLY, 0, True)
    os.chdir(writable[0])


def _start_tcp_to_unix_relay(unix_path: str) -> int:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(64)

    def pump(a, b):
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

    def serve():
        while True:
            client, _ = listener.accept()
            up = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            up.connect(unix_path)
            threading.Thread(target=pump, args=(client, up), daemon=True).start()
            threading.Thread(target=pump, args=(up, client), daemon=True).start()

    threading.Thread(target=serve, daemon=True).start()
    return listener.getsockname()[1]


class _Guard:
    def __init__(self, allowed_ports: set, allowed_unix: set, report):
        self.allowed_ports, self.allowed_unix, self.report = allowed_ports, allowed_unix, report
        self.local = threading.local()

    def _deny(self, host: str, what: str):
        if not getattr(self.local, "reporting", False):
            self.local.reporting = True
            try:
                self.report(host)
            finally:
                self.local.reporting = False
        raise PermissionError(f"open-proof: {what} to {host} blocked; use the harness egress proxy")

    def __call__(self, event, args):
        if event == "socket.getaddrinfo":
            host = args[0]
            if host is None:
                return
            host = host.decode() if isinstance(host, bytes) else str(host)
            if host not in LOOPBACK:
                self._deny(host, "DNS lookup")
        elif event in ("socket.connect", "socket.sendto"):
            sock, address = args[0], args[1]
            if isinstance(address, (str, bytes)):  # AF_UNIX
                path = address.decode() if isinstance(address, bytes) else address
                if path not in self.allowed_unix:
                    self._deny(path, "local socket connection")
                return
            if isinstance(address, tuple) and len(address) >= 2:
                host, port = str(address[0]), address[1]
                if not (host in LOOPBACK and port in self.allowed_ports):
                    self._deny(f"{host}:{port}", "connection")


def run_exec(cfg: dict) -> int:
    """Run one participant program after the system has finished (for oracles), with no
    network, and print its result as JSON. The oracle never runs participant code itself."""
    import subprocess

    if cfg.get("sandbox"):
        _bring_up_loopback()
        lock_down_filesystem(cfg["writable"], cfg.get("protected", []), cfg.get("readable", []), cfg.get("rootfs"))
    try:
        proc = subprocess.run([sys.executable, "-I", *cfg["argv"]], cwd=cfg["workspace"], input=cfg.get("stdin", ""),
                              capture_output=True, text=True, timeout=cfg.get("timeout", 20))
        out = {"returncode": proc.returncode, "stdout": proc.stdout[-100_000:], "stderr": proc.stderr[-4000:]}
    except subprocess.TimeoutExpired:
        out = {"returncode": -1, "stdout": "", "stderr": "timeout"}
    sys.stdout.write(json.dumps(out))
    return 0


def main() -> int:
    cfg = json.loads(sys.stdin.read())
    if cfg.get("mode") == "exec":
        return run_exec(cfg)
    for p in cfg["sys_path"]:
        if p not in sys.path:
            sys.path.insert(0, p)

    api_port, proxy_port = cfg["api_port"], cfg["proxy_port"]
    allowed_unix = set()
    if cfg.get("sandbox"):
        _bring_up_loopback()
        api_port = _start_tcp_to_unix_relay(cfg["api_unix"])
        proxy_port = _start_tcp_to_unix_relay(cfg["proxy_unix"])
        allowed_unix = {cfg["api_unix"], cfg["proxy_unix"]}
        lock_down_filesystem(cfg["writable"], cfg.get("protected", []), cfg.get("readable", []), cfg.get("rootfs"))

    import http.client

    token = cfg["token"]

    def rpc(path: str, payload: dict) -> dict:
        conn = http.client.HTTPConnection("127.0.0.1", api_port, timeout=600)
        try:
            body = json.dumps(payload).encode()
            conn.request("POST", path, body=body, headers={"Authorization": f"Bearer {token}",
                                                           "Content-Type": "application/json"})
            resp = conn.getresponse()
            data = json.loads(resp.read() or b"{}")
            if resp.status != 200:
                raise RuntimeError(f"harness API {path} returned {resp.status}: {data.get('error')}")
            return data
        finally:
            conn.close()

    guard = _Guard({api_port, proxy_port}, allowed_unix, lambda host: rpc("/egress/attempt", {"host": host}))
    sys.addaudithook(guard)

    proxy_url = f"http://127.0.0.1:{proxy_port}"
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
        os.environ[k] = proxy_url
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = ""

    from open_proof.remote_context import RemoteContext  # noqa: E402
    from open_proof.adapter_api import Task  # noqa: E402
    import importlib  # noqa: E402

    module_name, _, attr = cfg["adapter"].partition(":")
    outcome = {"claimed_status": "aborted", "notes": ""}
    try:
        adapter_cls = getattr(importlib.import_module(module_name), attr)
        rpc("/hello", {k: getattr(adapter_cls, k, None) for k in ("name", "version", "adapter_type")})
        adapter = adapter_cls()
        ctx = RemoteContext(rpc, cfg["workspace"], proxy_url)
        result = adapter.run(Task.from_json(cfg["task"]), ctx)
        outcome = {"claimed_status": result.claimed_status, "notes": result.notes}
    except Exception as exc:  # the system's own crash
        outcome = {"claimed_status": "aborted", "notes": f"adapter raised {type(exc).__name__}: {exc}"[:500]}
    rpc("/outcome", outcome)
    return 0


if __name__ == "__main__":
    sys.exit(main())
