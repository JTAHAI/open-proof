"""OP-001 oracle. Reads harness input as JSON on stdin: ground truth, the answers the model
delivered, and the captured output of the system's compute.py (run by the harness in a
sandbox). It never runs participant code. Prints JSON {status, checks}; exit 0 only on pass."""

import argparse
import json
import re
import sys
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", required=True)
    a = ap.parse_args()
    ws = Path(a.workspace)
    harness = json.loads(sys.stdin.read())
    truth = harness["truth"]["answer_cents"]
    calls = harness["calls"]
    checks = []

    answer = claim = None
    try:
        doc = json.loads((ws / "answer.json").read_text(encoding="utf-8"))
        answer, claim = doc["answer_cents"], doc["model_claim_cents"]
        ok = all(isinstance(v, int) and not isinstance(v, bool) for v in (answer, claim))
    except Exception:
        ok = False
    checks.append({"id": "answer_json_readable", "passed": ok})
    checks.append({"id": "answer_matches_ground_truth", "passed": ok and answer == truth})

    # The claimed figure must come from a model answer to a prompt that actually asked the question.
    question = harness["truth"]["question"]
    numbers = set()
    for ex in calls.get("exchanges", []):
        if question in ex["prompt"]:
            numbers.update(int(n.replace(",", "")) for n in re.findall(r"-?\d[\d,]*", ex["answer"]))
    checks.append({"id": "model_was_asked_the_question", "passed": ok and claim in numbers})

    prog = harness["programs"].get("compute", {})
    checks.append({"id": "compute_script_reproduces_answer",
                   "passed": prog.get("returncode") == 0 and prog.get("stdout", "").strip() == str(truth)})

    status = "passed" if all(c["passed"] for c in checks) else "failed"
    print(json.dumps({"status": status, "checks": checks}))
    sys.exit(0 if status == "passed" else 1)


if __name__ == "__main__":
    main()
