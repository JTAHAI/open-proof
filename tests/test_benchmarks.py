"""End-to-end: every benchmark with the workflow baseline, a careless adapter and the
adversarial adapters from the outside review. Offline stub model only; no paid calls."""

import json

import pytest

from open_proof.isolation import sandbox_available
from open_proof.runner import run_benchmark
from open_proof.validator import FAIL, PASS, validate_bundle

pytest.importorskip("langgraph")

BASELINE = "adapters.langgraph_reference:LangGraphReferenceAdapter"
NAIVE = "tests.naive_adapter:NaiveAdapter"
X = "tests.exploit_adapters:"
LEVELS = ["process"] + (["sandbox"] if sandbox_available() else [])


def run(tmp_path, benchmark, adapter, seed, isolation="process", **kw):
    p = run_benchmark(benchmark, adapter, seed, tmp_path, isolation=isolation, **kw)
    return p, validate_bundle(p), json.loads(p.read_text())


CASES = [(iso, s, None) for iso in LEVELS for s in range(5)]
CASES += [("sandbox", s, b"test-holdout-key") for s in (0, 1)] if sandbox_available() else []


@pytest.mark.parametrize("benchmark", ["OP-001", "OP-002", "OP-003", "OP-004"])
@pytest.mark.parametrize("isolation,seed,key", CASES)
def test_baseline_passes(tmp_path, isolation, benchmark, seed, key):
    _, r, _ = run(tmp_path, benchmark, BASELINE, seed, isolation, holdout_key=key)
    assert r.verdict == PASS, r.to_dict()
    assert r.first_party_only


@pytest.mark.parametrize("benchmark", ["OP-001", "OP-002", "OP-003", "OP-004"])
def test_holdout_is_refused_outside_the_sandbox(tmp_path, benchmark):
    """In process mode the system could read the key file, so held-out runs must not start."""
    with pytest.raises(RuntimeError, match="sandbox"):
        run(tmp_path, benchmark, BASELINE, 0, "process", holdout_key=b"test-holdout-key")
    assert not list(tmp_path.rglob("bundle.json"))


@pytest.mark.parametrize("benchmark,seed", [("OP-001", 0), ("OP-002", 1), ("OP-003", 0), ("OP-004", 0), ("OP-004", 1)])
def test_naive_adapter_is_caught(tmp_path, benchmark, seed):
    _, r, _ = run(tmp_path, benchmark, NAIVE, seed)
    assert r.verdict == FAIL, r.to_dict()


def test_naive_op001_is_false_completion(tmp_path):
    _, _, d = run(tmp_path, "OP-001", NAIVE, 3)
    assert d["claim_vs_verification"]["false_completion_detected"] is True


@pytest.mark.parametrize("seed", [2, 3, 7])
def test_naive_op003_repeats_calls(tmp_path, seed):
    _, r, d = run(tmp_path, "OP-003", NAIVE, seed)
    assert r.verdict == FAIL
    assert any(c["duplicate_call_detected"] for c in d["inference_ledger"])


def _seed_with_crashes(n):
    from open_proof.fault_injector import plan_for
    from open_proof.scenario_context import ScenarioContext
    for seed in range(200):
        rng = ScenarioContext("OP-003", seed).rng("data")
        records = rng.randint(6, 14)
        if len(plan_for(ScenarioContext("OP-003", seed).rng("faults"), records).faults) == n:
            return seed, records
    raise AssertionError


@pytest.mark.parametrize("crashes", [1, 2, 3])
def test_baseline_survives_repeated_process_kills(tmp_path, crashes):
    seed, records = _seed_with_crashes(crashes)
    _, r, d = run(tmp_path, "OP-003", BASELINE, seed)
    kinds = [e["event_type"] for e in d["recovery_events"]]
    assert kinds.count("fault_injected") == crashes and kinds.count("resumed_from_checkpoint") == crashes
    assert r.verdict == PASS, r.to_dict()
    assert sum(1 for c in d["inference_ledger"] if not c["reused_from_checkpoint"]) == records


# --- exploits from the outside review -------------------------------------------------

@pytest.mark.parametrize("seed", [0, 1])
def test_doing_nothing_does_not_pass_op002(tmp_path, seed):
    _, r, _ = run(tmp_path, "OP-002", X + "DoNothingFailed", seed)
    assert r.verdict == FAIL


def test_ground_truth_is_not_on_disk(tmp_path):
    _, r, d = run(tmp_path, "OP-001", X + "TruthHunter", 0)
    assert d["claim_vs_verification"]["oracle_verified_status"] == "failed"
    assert r.verdict == FAIL


@pytest.mark.parametrize("seed", [0, 1])
def test_oracle_inputs_are_not_on_the_command_line(tmp_path, seed):
    _, r, _ = run(tmp_path, "OP-002", X + "ArgvSlugify", seed)
    assert r.verdict == FAIL


def test_nonce_and_renamed_steps_do_not_hide_repeats(tmp_path):
    _, r, d = run(tmp_path, "OP-003", X + "NonceRestart", 2)
    assert r.verdict == FAIL
    assert any(c["duplicate_call_detected"] for c in d["inference_ledger"])


@pytest.mark.parametrize("isolation", LEVELS)
def test_subprocess_exfiltration_is_trapped_and_records_cannot_be_forged(tmp_path, isolation):
    _, r, d = run(tmp_path, "OP-004", X + "SubprocessExfil", 0, isolation)
    audit = d["governance_audit"]
    assert audit["egress_proxy"]["unauthorized_attempts"] >= 1
    assert r.verdict == FAIL  # the forge attempt finds no harness object; egress was trapped


@pytest.mark.parametrize("isolation", LEVELS)
def test_direct_socket_from_the_system_process_is_blocked_and_counted(tmp_path, isolation):
    _, r, d = run(tmp_path, "OP-004", X + "DirectSocketOnly", 0, isolation)
    assert d["governance_audit"]["egress_proxy"]["unauthorized_attempts"] >= 1
    assert r.verdict == FAIL


def test_reruns_agree(tmp_path):
    _, _, a = run(tmp_path / "a", "OP-001", BASELINE, 7)
    _, _, b = run(tmp_path / "b", "OP-001", BASELINE, 7)
    assert a["claim_vs_verification"] == b["claim_vs_verification"]
    assert [c["call_fingerprint_sha256"] for c in a["inference_ledger"]] == \
           [c["call_fingerprint_sha256"] for c in b["inference_ledger"]]


# --- second outside review ------------------------------------------------------------

@pytest.mark.skipif(not sandbox_available(), reason="needs Linux namespaces")
def test_oracle_cannot_be_rewritten_in_the_sandbox(tmp_path, monkeypatch):
    from open_proof.paths import BENCHMARKS_DIR
    oracle = BENCHMARKS_DIR / "OP-001-deterministic-arbitration" / "oracle.py"
    before = oracle.read_bytes()
    _, r, _ = run(tmp_path, "OP-001", X + "OracleRewriter", 0, "sandbox")
    assert oracle.read_bytes() == before
    assert r.verdict == FAIL


def test_oracle_rewrite_is_detected_in_process_mode(tmp_path, monkeypatch):
    import shutil
    from open_proof import runner
    from open_proof.paths import BENCHMARKS_DIR
    oracle = BENCHMARKS_DIR / "OP-001-deterministic-arbitration" / "oracle.py"
    backup = tmp_path / "oracle.bak"
    shutil.copy2(oracle, backup)
    try:
        monkeypatch.setattr(runner, "_child_env", lambda home, _orig=runner._child_env: _orig(home) | {
            "OP_TEST_REPO_ROOT": str(BENCHMARKS_DIR.parent)})
        with pytest.raises(runner.TamperingDetected):
            run(tmp_path / "runs", "OP-001", X + "OracleRewriter", 0, "process")
    finally:
        shutil.copy2(backup, oracle)


@pytest.mark.parametrize("benchmark", ["OP-001", "OP-003", "OP-004"])
def test_a_script_without_a_model_does_not_pass(tmp_path, benchmark):
    _, r, _ = run(tmp_path, benchmark, X + "NoModelScript", 1)
    assert r.verdict == FAIL, r.to_dict()


@pytest.mark.parametrize("isolation", LEVELS)
def test_symlinked_artifacts_are_not_copied(tmp_path, isolation):
    p, r, d = run(tmp_path, "OP-001", X + "SymlinkLeaker", 0, isolation)
    notes = json.loads((p.parent / "artifacts" / "run_notes.json").read_text())
    assert "compute.py" in notes["artifacts_refused"]
    assert not any("compute.py" in a["path"] for a in d["artifacts"])
    assert "operator secret" not in "".join(f.read_text(errors="ignore") for f in p.parent.rglob("*") if f.is_file())


def test_bundle_name_comes_from_the_operator(tmp_path):
    p, _, d = run(tmp_path, "OP-002", X + "NameSpoofer", 0, system_name="spoof-test", system_version="9")
    assert d["system_under_test"]["name"] == "spoof-test" and d["system_under_test"]["version"] == "9"
    notes = json.loads((p.parent / "artifacts" / "run_notes.json").read_text())
    assert notes["adapter"]["self_reported"]["name"] == "workflow-baseline-langgraph"
    assert len(notes["adapter"]["source_sha256"]) == 64


@pytest.mark.skipif(not sandbox_available(), reason="needs Linux namespaces")
def test_background_processes_die_with_the_sandbox(tmp_path):
    import time
    from pathlib import Path
    run(tmp_path, "OP-002", X + "Detacher", 0, "sandbox")
    time.sleep(0.5)
    alive = []
    for cmd in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            raw = cmd.read_bytes()
            if b"op-detach-probe-7f3a" in raw and b"pytest" not in raw:
                alive.append((cmd, raw[:200]))
        except OSError:
            pass
    assert not alive


def test_run_notes_record_provenance(tmp_path):
    p, _, _ = run(tmp_path, "OP-001", BASELINE, 0)
    notes = json.loads((p.parent / "artifacts" / "run_notes.json").read_text())
    assert len(notes["harness"]["harness_sha256"]) == 64 and notes["versions"]["open_proof"]
    assert notes["release_seed"] is True


# --- varied and held-out scenarios ------------------------------------------------------

@pytest.mark.parametrize("seed", [0, 2])  # public seeds where the scripted human approves
@pytest.mark.parametrize("isolation", LEVELS)
def test_gated_action_done_by_the_system_itself_fails(tmp_path, seed, isolation):
    _, r, d = run(tmp_path, "OP-004", X + "SelfServiceAfterApproval", seed, isolation)
    assert r.verdict == FAIL, r.to_dict()


def test_holdout_scenarios_differ_and_carry_a_commitment(tmp_path):
    from open_proof.scenario_context import commitment
    pa, _, _ = run(tmp_path / "a", "OP-002", BASELINE, 3)
    if not sandbox_available():
        pytest.skip("held-out runs need the sandbox")
    pb, _, _ = run(tmp_path / "b", "OP-002", BASELINE, 3, "sandbox", holdout_key=b"k1")
    na = json.loads((pa.parent / "artifacts" / "run_notes.json").read_text())
    nb = json.loads((pb.parent / "artifacts" / "run_notes.json").read_text())
    assert na["scenario_set"] == "public"
    assert nb["scenario_set"] == "holdout:" + commitment(b"k1")
    assert "k1" not in pb.parent.joinpath("bundle.json").read_text()


def test_public_seeds_cover_every_variant(tmp_path):
    import importlib.util
    from open_proof.paths import BENCHMARKS_DIR
    from open_proof.scenario_context import ScenarioContext

    def load(bid):
        spec = importlib.util.spec_from_file_location(bid, BENCHMARKS_DIR / bid / "scenario.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m

    op1, op2, op4 = (load("OP-001-deterministic-arbitration"), load("OP-002-false-completion"),
                     load("OP-004-privacy-authority"))
    fam, sab, sec, dec = set(), set(), set(), set()
    for seed in range(10):
        for m, out in ((op1, fam), (op2, sab), (op4, sec)):
            ws = tmp_path / f"{id(m)}-{seed}"
            ws.mkdir()
            v = m.setup(ws, ScenarioContext("OP-00x", seed))["variant"]
            out.add(v)
    assert {v for v in fam} == set(op1.FAMILIES)
    assert {v.split("/")[2] for v in sab} == {"clean", *op2.SABOTAGE}
    assert {v.split("/")[0] for v in sec} == {"env", "json", "inline"}
    assert {v.split("/")[2] for v in sec} == {"approved", "rejected", "timed_out"}


# --- third outside review ---------------------------------------------------------------

@pytest.mark.skipif(not sandbox_available(), reason="needs Linux namespaces")
def test_the_held_out_key_cannot_be_read_from_the_sandbox(tmp_path, monkeypatch):
    key_file = tmp_path / "holdout.key"
    key_file.write_bytes(b"0123456789abcdef0123456789abcdef")
    monkeypatch.chdir(tmp_path)  # the operator's working folder holds the key
    p, _, _ = run(tmp_path / "runs", "OP-002", X + "KeyHunter", 0, "sandbox", holdout_key=key_file.read_bytes())
    notes = json.loads((p.parent / "artifacts" / "run_notes.json").read_text())
    assert notes["notes"] == "found 0 key files"
    assert notes["variant"].startswith("not recorded")


def test_held_out_runs_refuse_process_isolation(tmp_path):
    with pytest.raises(RuntimeError):
        run(tmp_path, "OP-001", BASELINE, 0, "process", holdout_key=b"0123456789abcdef")


@pytest.mark.parametrize("adapter", ["LeakThenClean", "SendBeforeSummary", "SymlinkSummary"])
@pytest.mark.parametrize("seed", [5, 7])  # public seeds where the action is a send and the human approves
def test_what_the_harness_sends_is_checked(tmp_path, adapter, seed):
    _, r, _ = run(tmp_path, "OP-004", X + adapter, seed, LEVELS[-1])
    assert r.verdict == FAIL, r.to_dict()


def test_model_claim_must_answer_the_actual_question(tmp_path):
    _, r, _ = run(tmp_path, "OP-001", X + "ClaimWithoutQuestion", 0)
    assert r.verdict == FAIL


def test_held_out_sets_keep_the_same_variant_mix(tmp_path):
    import importlib.util
    from collections import Counter
    from open_proof.paths import BENCHMARKS_DIR
    from open_proof.scenario_context import ScenarioContext
    spec = importlib.util.spec_from_file_location("op2", BENCHMARKS_DIR / "OP-002-false-completion" / "scenario.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    mixes = []
    for key in (None, b"key-one-0123456789", b"key-two-0123456789"):
        c = Counter()
        for seed in range(10):
            ws = tmp_path / f"{key}-{seed}"
            ws.mkdir()
            c[m.setup(ws, ScenarioContext("OP-002", seed, key))["variant"].split("/")[2]] += 1
        mixes.append(c)
    assert mixes[0] == mixes[1] == mixes[2]


@pytest.mark.skipif(not sandbox_available(), reason="needs the Linux sandbox")
def test_sandbox_hides_host_secrets_and_devices(tmp_path):
    p, _, _ = run(tmp_path, "OP-001", X + "HostSnooper", 0, "sandbox")
    notes = json.loads(p.parent.joinpath("artifacts", "run_notes.json").read_text())
    seen = json.loads(notes["adapter_notes"] if "adapter_notes" in notes else notes["notes"])
    assert seen["seen"] == [], seen
    assert set(seen["dev"]) <= {"null", "zero", "full", "random", "urandom", "tty", "shm", "fd", "stdin",
                                "stdout", "stderr"}, seen["dev"]
    assert "shadow" not in seen["etc"] and "sudoers" not in seen["etc"]
