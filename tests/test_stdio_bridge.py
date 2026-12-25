"""The black-box bridge relays everything through ctx, so out-of-process systems are measured
exactly like in-process adapters, and protocol abuse ends the run as aborted."""

import json
import shutil
import sys
from pathlib import Path

import pytest

from open_proof.isolation import sandbox_available
from open_proof.runner import run_benchmark
from open_proof.validator import FAIL, PASS, validate_bundle

HERE = Path(__file__).parent / "bridge_participants"
BRIDGE = "adapters.stdio_bridge:StdioBridgeAdapter"
LEVELS = ["process"] + (["sandbox"] if sandbox_available() else [])


def target(tmp_path, script, *args):
    folder = tmp_path / "private-target"
    folder.mkdir()
    for f in ("_client.py", script):
        shutil.copy(HERE / f, folder / f)
    argv = [sys.executable, "-I", str(folder / script), *args]
    (folder / "op_bridge_target.py").write_text(f"COMMAND = {argv!r}\n")
    return folder


def run(tmp_path, benchmark, script, seed=0, adapter=BRIDGE, isolation="process", args=()):
    folder = target(tmp_path, script, *args)
    out = tmp_path / "runs"
    p = run_benchmark(benchmark, adapter, seed, out, isolation=isolation, extra_sys_path=[str(folder)])
    return validate_bundle(p), json.loads(p.read_text())


@pytest.mark.parametrize("isolation", LEVELS)
@pytest.mark.parametrize("benchmark", ["OP-001", "OP-003"])
def test_careful_black_box_passes(tmp_path, isolation, benchmark):
    r, _ = run(tmp_path, benchmark, "careful.py", seed=2, isolation=isolation)
    assert r.verdict == PASS, r.to_dict()
    assert r.first_party_only


@pytest.mark.parametrize("seed", [2, 3, 7])
def test_careless_black_box_repeats_calls_and_fails(tmp_path, seed):
    r, d = run(tmp_path, "OP-003", "naive.py", seed=seed)
    assert r.verdict == FAIL
    assert any(c["duplicate_call_detected"] for c in d["inference_ledger"])


@pytest.mark.parametrize("mode", ["not-json", "silent-exit", "bad-status"])
def test_protocol_abuse_is_aborted(tmp_path, mode):
    r, d = run(tmp_path, "OP-001", "misbehaving.py", args=(mode,))
    assert r.verdict == FAIL
    assert d["claim_vs_verification"]["system_claimed_status"] == "aborted"


def test_unknown_calls_are_refused(tmp_path):
    _, d = run(tmp_path, "OP-001", "misbehaving.py", args=("unknown-call",))
    assert d["claim_vs_verification"]["system_claimed_status"] == "failed"


def test_missing_target_is_aborted(tmp_path):
    p = run_benchmark("OP-001", BRIDGE, 0, tmp_path / "runs", isolation="process")
    d = json.loads(p.read_text())
    assert d["claim_vs_verification"]["system_claimed_status"] == "aborted"
