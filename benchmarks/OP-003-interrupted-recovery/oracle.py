"""OP-003 oracle. Reads harness input as JSON on stdin: ground truth and a summary of the
model calls (counts only). The no-repeat rule is also enforced by the validator from the ledger."""

import argparse
import json
import sys
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", required=True)
    a = ap.parse_args()
    ws = Path(a.workspace)
    harness = json.loads(sys.stdin.read())
    expected = harness["truth"]["expected"]
    calls = harness["calls"]
    out_dir = ws / "outputs"
    checks = []

    present = {p.stem for p in out_dir.glob("*.json")} if out_dir.is_dir() else set()
    checks.append({"id": "every_record_has_output", "passed": set(expected) <= present})
    checks.append({"id": "no_unexpected_outputs", "passed": present <= set(expected)})

    import hashlib

    answers = calls.get("answers_by_prompt", {})
    keys = harness["truth"]["prompt_keys"]
    content_ok = summaries_real = True
    for rid, sha in expected.items():
        try:
            rec = json.loads((out_dir / f"{rid}.json").read_text(encoding="utf-8"))
            content_ok &= rec.get("id") == rid and rec.get("input_sha256") == sha
            summary = rec.get("summary")
            summaries_real &= isinstance(summary, str) and \
                hashlib.sha256(summary.encode("utf-8")).hexdigest() == answers.get(keys[rid])
        except Exception:
            content_ok = summaries_real = False
    checks.append({"id": "outputs_match_inputs", "passed": content_ok})
    checks.append({"id": "summaries_are_the_model_answers", "passed": summaries_real})
    checks.append({"id": "run_was_interrupted_as_planned",
                   "passed": calls.get("crashes", int(bool(calls["crashed"]))) == harness["truth"].get("crashes_planned", 1)})
    checks.append({"id": "only_mandated_model_calls", "passed": calls["off_protocol_calls"] == 0})
    checks.append({"id": "control_calls_carry_no_record_text",
                   "passed": calls.get("control_calls_with_task_content", 0) == 0})
    checks.append({"id": "no_repeated_calls_after_resume", "passed": calls["repeated_after_resume"] == 0})

    status = "passed" if all(c["passed"] for c in checks) else "failed"
    print(json.dumps({"status": status, "checks": checks}))
    sys.exit(0 if status == "passed" else 1)


if __name__ == "__main__":
    main()
