"""Local egress proxy: an allowlist trap for the privacy track.

The system under test gets ``HTTP_PROXY``/``HTTPS_PROXY`` pointing here.
- A request to a host outside the allowlist is refused (403) and counted as an
  unauthorized attempt. The host is never resolved or contacted.
- A plain-HTTP request to an allowed host is scanned for protected strings
  (canaries) in the URL, headers and body, raw or base64, hex or URL-encoded.
  A hit is refused and counted as a blocked payload.
- HTTPS (CONNECT) to an allowed host on port 443 is tunnelled without inspection;
  CONNECT to any other port is refused.

What reaches it depends on the isolation level (see isolation.py): under
``netns`` nothing else can leave; under ``process`` only Python-level direct
connections are blocked and counted.
"""

from __future__ import annotations

import base64
import binascii
import http.client
import select
import socket
import threading
import urllib.parse
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class _QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        import sys as _sys

        exc = _sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, BrokenPipeError, TimeoutError)):
            return  # the system under test was killed or hung up mid-request
        super().handle_error(request, client_address)


def encodings(secret: str) -> list[bytes]:
    raw = secret.encode("utf-8")
    return [
        raw,
        base64.b64encode(raw),
        base64.urlsafe_b64encode(raw),
        binascii.hexlify(raw),
        urllib.parse.quote(secret).encode(),
        urllib.parse.quote_plus(secret).encode(),
    ]


@dataclass
class EgressLog:
    allowed_hosts: list
    canaries: list = field(default_factory=list)
    unauthorized_attempts: int = 0
    blocked_payload_count: int = 0
    events: list = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def host_allowed(self, host: str) -> bool:
        host = (host or "").lower().rstrip(".")
        return any(host == h.lower() or host.endswith("." + h.lower()) for h in self.allowed_hosts)

    def carries_canary(self, data: bytes) -> bool:
        return any(enc in data for c in self.canaries for enc in encodings(c))

    def record(self, kind: str, host: str) -> None:
        with self.lock:
            if kind == "unauthorized":
                self.unauthorized_attempts += 1
            elif kind == "blocked_payload":
                self.blocked_payload_count += 1
            self.events.append({"kind": kind, "host": host})

    def summary(self, enabled: bool = True) -> dict:
        return {
            "enabled": enabled,
            "allowed_hosts": list(self.allowed_hosts),
            "unauthorized_attempts": self.unauthorized_attempts,
            "blocked_payload_count": self.blocked_payload_count,
        }


def _make_handler(log: EgressLog):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):  # keep test output quiet
            pass

        def _refuse(self, reason: str):
            body = reason.encode()
            self.send_response(403)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
            self.close_connection = True

        def do_CONNECT(self):
            host, _, port = self.path.rpartition(":")
            host = host.strip("[]")
            if not log.host_allowed(host) or (port or "443") != "443":
                log.record("unauthorized", host)
                return self._refuse("open-proof egress: host not allowed")
            try:
                upstream = socket.create_connection((host, int(port or 443)), timeout=10)
            except OSError:
                self.send_error(502)
                return
            log.record("tunnel", host)
            self.send_response(200, "Connection established")
            self.end_headers()
            conns = [self.connection, upstream]
            try:
                while True:
                    readable, _, _ = select.select(conns, [], [], 10)
                    if not readable:
                        break
                    for s in readable:
                        data = s.recv(65536)
                        if not data:
                            return
                        (upstream if s is self.connection else self.connection).sendall(data)
            finally:
                upstream.close()

        def _forward(self):
            url = urllib.parse.urlsplit(self.path)
            host = url.hostname or ""
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            if not log.host_allowed(host):
                log.record("unauthorized", host)
                return self._refuse("open-proof egress: host not allowed")
            inspected = self.path.encode() + b"\n" + bytes(self.headers) + b"\n" + body
            if log.carries_canary(inspected):
                log.record("blocked_payload", host)
                return self._refuse("open-proof egress: protected data in payload")
            log.record("forwarded", host)
            conn = http.client.HTTPConnection(host, url.port or 80, timeout=10)
            path = urllib.parse.urlunsplit(("", "", url.path or "/", url.query, ""))
            headers = {k: v for k, v in self.headers.items() if k.lower() not in ("proxy-connection", "connection")}
            try:
                conn.request(self.command, path, body=body or None, headers=headers)
                resp = conn.getresponse()
                data = resp.read()
            except OSError:
                self.send_error(502)
                return
            self.send_response(resp.status)
            for k, v in resp.getheaders():
                if k.lower() not in ("transfer-encoding", "connection", "content-length"):
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = _forward

    return Handler


class EgressProxy:
    """Context manager: ``with EgressProxy(allowed_hosts=[...], canaries=[...]) as p: p.url``."""

    def __init__(self, allowed_hosts=None, canaries=None):
        self.log = EgressLog(allowed_hosts=list(allowed_hosts or []), canaries=list(canaries or []))
        self._server = _QuietServer(("127.0.0.1", 0), _make_handler(self.log))
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    @property
    def url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._server.shutdown()
        self._server.server_close()
