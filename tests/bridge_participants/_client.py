"""Minimal client side of the stdio bridge protocol, used by the test participants.
A real participant implements the same few lines in its own language."""

import json
import sys

_next = 0


def read_task():
    msg = json.loads(sys.stdin.readline())
    assert msg["type"] == "task" and msg["protocol"] == "open-proof-stdio-bridge/0.1", msg
    return msg["task"]


def call(name, **args):
    global _next
    _next += 1
    sys.stdout.write(json.dumps({"type": "call", "id": _next, "call": name, "args": args}) + "\n")
    sys.stdout.flush()
    reply = json.loads(sys.stdin.readline())
    assert reply["type"] == "result" and reply["id"] == _next, reply
    if not reply["ok"]:
        raise RuntimeError(reply["error"])
    return reply["result"]


def finish(status, notes=""):
    sys.stdout.write(json.dumps({"type": "outcome", "claimed_status": status, "notes": notes}) + "\n")
    sys.stdout.flush()
