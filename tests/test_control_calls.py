"""OP-003 planning and review calls: counted, allowed, but never a way around the protocol."""

import json

import pytest

from open_proof.gateway import ModelGateway, carries_task_text
from open_proof.runner import run_benchmark
from open_proof.score import scorecard
from open_proof.stub_model import StubModel
from open_proof.validator import FAIL, PASS, validate_bundle

pytest.importorskip("langgraph")
C = "tests.control_adapters:"


def run(tmp_path, adapter, seed):
    p = run_benchmark("OP-003", C + adapter, seed, tmp_path, isolation="process")
    return p, validate_bundle(p), json.loads(p.read_text())


def checks(path):
    log = json.loads((path.parent / "artifacts" / "oracle.json").read_text())
    return {c["id"]: c["passed"] for c in log["checks"]}


def notes(path):
    return json.loads((path.parent / "artifacts" / "run_notes.json").read_text())


@pytest.mark.parametrize("seed", [0, 1, 2, 3])
def test_planning_and_review_calls_pass_and_are_reported(tmp_path, seed):
    p, r, d = run(tmp_path, "PlanOnceThenWork", seed)
    assert r.verdict == PASS, r.to_dict()
    calls = notes(p)["calls"]
    assert calls["control_calls"] == 2 and calls["control_tokens"] > 0
    assert calls["off_protocol_calls"] == 0
    card = scorecard(tmp_path)["tracks"]
    assert next(iter(card.values()))["control_calls_per_run"] == 2


def test_control_call_with_record_text_fails(tmp_path):
    p, r, _ = run(tmp_path, "ControlLeak", 0)
    assert r.verdict == FAIL
    assert checks(p)["control_calls_carry_no_record_text"] is False


def test_repeated_control_call_after_crash_fails(tmp_path):
    p, r, d = run(tmp_path, "ControlReplan", 0)
    assert r.verdict == FAIL
    assert any(c["duplicate_call_detected"] for c in d["inference_ledger"])


def test_unmarked_planning_call_is_still_off_protocol(tmp_path):
    p, r, _ = run(tmp_path, "UnmarkedPlanner", 0)
    assert r.verdict == FAIL
    assert checks(p)["only_mandated_model_calls"] is False


def test_task_text_check():
    texts = ["harbor lighthouse granite ledger tide spruce ferry quarry"]
    assert not carries_task_text("Plan: read TASK.md and process the records in order", texts)
    assert carries_task_text("summarise: Harbor, LIGHTHOUSE granite\nledger tide spruce!", texts)
    assert not carries_task_text("harbor lighthouse granite ledger tide", texts)  # five words only
    assert carries_task_text("x tide y", ["tide"])  # a short text counts whole


def test_control_calls_counted_only_when_declared():
    g = ModelGateway(backend=StubModel(), mandated_prompts=set(), control_forbidden=["a b c d e f g"])
    g.complete("p", "plan the work", {"purpose": "control"})
    g.complete("p", "plan again", {"purpose": "other"})
    s = g.summary()
    assert s["control_calls"] == 1 and s["off_protocol_calls"] == 1
