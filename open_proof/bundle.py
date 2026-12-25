"""Build and finalise receipt bundles."""

from __future__ import annotations

import json
import platform
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import SCHEMA_VERSION
from .canonical import canonical_payload_sha256, sha256_file


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def environment(node_count: int = 1, hardware_summary: str | None = None) -> dict:
    env = {"os": platform.system() or "unknown", "arch": platform.machine() or "unknown", "node_count": node_count}
    if hardware_summary:
        env["hardware_summary"] = hardware_summary
    return env


def new_bundle(benchmark_id: str, track: str, sut: dict) -> dict:
    """A bundle skeleton. ``independent_reproduction`` is always first_party_only here:
    the harness can never mark its own output as independently reproduced."""
    sut = dict(sut)
    sut["independent_reproduction"] = {"status": "first_party_only"}
    return {
        "schema_version": SCHEMA_VERSION,
        "bundle_id": str(uuid.uuid4()),
        "benchmark_id": benchmark_id,
        "benchmark_track": track,
        "generated_at": utc_now(),
        "system_under_test": sut,
        "claim_vs_verification": {},
        "inference_ledger": [],
        "artifacts": [],
        "integrity": {"canonical_payload_sha256": "0" * 64, "sanitized_for_public_release": True},
    }


def add_artifact(bundle: dict, bundle_dir: Path, source: Path, rel_path: str, role: str) -> None:
    dest = bundle_dir / rel_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    if source.resolve() != dest.resolve():
        shutil.copyfile(source, dest)
    bundle["artifacts"].append(
        {"path": rel_path, "role": role, "sha256": sha256_file(dest), "size_bytes": dest.stat().st_size}
    )


def finalise(bundle: dict, bundle_path: Path, signing_key: Path | None = None) -> Path:
    integ = bundle["integrity"]
    integ.pop("signature", None)
    integ["signature_alg"] = "ed25519" if signing_key else "none"
    integ["canonical_payload_sha256"] = canonical_payload_sha256(bundle)
    if signing_key:
        from .signing import public_key_hex, sign_hash

        integ["signature"] = sign_hash(signing_key, integ["canonical_payload_sha256"])
        # Written for convenience only. Validators must not trust it: pass keys with --trusted-keys.
        bundle_path.with_suffix(bundle_path.suffix + ".pub").write_text(public_key_hex(signing_key) + "\n", encoding="utf-8")
    bundle_path.parent.mkdir(parents=True, exist_ok=True)
    bundle_path.write_text(json.dumps(bundle, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return bundle_path
