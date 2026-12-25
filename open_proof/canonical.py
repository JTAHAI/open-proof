"""Canonical JSON and hashing.

Canonical payload (used for ``integrity.canonical_payload_sha256``):
the whole bundle, with ``integrity.canonical_payload_sha256`` and
``integrity.signature`` removed, serialised as UTF-8 JSON with sorted keys,
no insignificant whitespace (separators ``,`` and ``:``) and non-ASCII kept as-is.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

EXCLUDED_INTEGRITY_KEYS = ("canonical_payload_sha256", "signature")


def canonical_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def payload_for_hash(bundle: dict) -> dict:
    payload = copy.deepcopy(bundle)
    integrity = payload.get("integrity")
    if isinstance(integrity, dict):
        for key in EXCLUDED_INTEGRITY_KEYS:
            integrity.pop(key, None)
    return payload


def canonical_payload_sha256(bundle: dict) -> str:
    return sha256_bytes(canonical_bytes(payload_for_hash(bundle)))
