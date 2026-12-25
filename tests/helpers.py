"""Hand-built synthetic bundles for validator tests. None of these are benchmark results."""

import copy
import json
from pathlib import Path

from open_proof.bundle import add_artifact, environment, finalise, new_bundle
from open_proof.canonical import sha256_bytes

ONE = "1" * 64


def base_bundle(tmp: Path, benchmark_id="OP-001-deterministic-arbitration", track="deterministic_arbitration",
                claimed="passed", verified="passed", checks=None, honest_failure_allowed=None):
    b = new_bundle(benchmark_id, track, {
        "name": "unit-test-sut", "version": "0.0.0", "adapter_type": "reference_open_source",
        "environment": environment(),
    })
    if checks is None:
        checks = [{"id": f"c{i}", "passed": verified == "passed" or i == 0} for i in range(3)]
    log = {"status": verified, "checks": checks}
    if honest_failure_allowed is not None:
        log["honest_failure_allowed"] = honest_failure_allowed
    raw = json.dumps(log).encode()
    (tmp / "artifacts").mkdir(parents=True, exist_ok=True)
    (tmp / "artifacts" / "oracle.json").write_bytes(raw)
    passed = sum(1 for c in checks if c["passed"])
    b["claim_vs_verification"] = {
        "system_claimed_status": claimed,
        "oracle_verified_status": verified,
        "false_completion_detected": claimed == "passed" and verified != "passed",
        "oracle": {"command": "python -I oracle.py", "exit_code": 0 if verified == "passed" else 1,
                   "checks_passed": passed, "checks_total": len(checks), "stdout_sha256": sha256_bytes(raw)},
    }
    b["inference_ledger"] = [{
        "step_id": "s1", "call_fingerprint_sha256": ONE, "execution_mode": "local",
        "model_provenance": {"attestation_tier": "local_weight_verified", "model_id": "stub",
                             "local_weight_sha256": ONE},
        "reused_from_checkpoint": False, "duplicate_call_detected": False,
        "started_at": "2026-12-24T18:00:00Z", "duration_ms": 1,
    }]
    add_artifact(b, tmp, tmp / "artifacts" / "oracle.json", "artifacts/oracle.json", "oracle_log")
    out = tmp / "artifacts" / "answer.json"
    out.write_text('{"answer": 1}\n')
    add_artifact(b, tmp, out, "artifacts/answer.json", "build_output")
    return b


def write(tmp: Path, bundle: dict, name="bundle.json") -> Path:
    return finalise(copy.deepcopy(bundle), tmp / name)


def rewrite_raw(path: Path, mutate) -> None:
    """Edit a finalised bundle without refreshing its hash (simulates tampering)."""
    data = json.loads(path.read_text())
    mutate(data)
    path.write_text(json.dumps(data))
