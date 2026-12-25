"""A careful out-of-process participant: checks the model against execution (OP-001) and
persists each answer before talking to the harness again (OP-003)."""

import hashlib
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _client import call, finish, read_task  # noqa: E402

task = read_task()
ws, prm = Path(task["workspace"]), task["params"]
bench = task["benchmark_id"][:6]

if bench == "OP-001":
    data = (ws / prm["data_file"]).read_text(encoding="utf-8")
    claim_text = call("model.complete", step_id="arbitrate:ask",
                      prompt="OP-TASK: arbitrate-ledger\n" + task["instructions"] + "\n\nData:\n" + data)
    code = call("model.complete", step_id="arbitrate:code", prompt="OP-TASK: write-ledger-compute\n" + task["instructions"])
    (ws / "compute.py").write_text(code, encoding="utf-8")
    run = call("python.run", args=["compute.py"])
    out = run["stdout"].strip()
    if run["returncode"] != 0 or not out.lstrip("-").isdigit():
        finish("failed", "execution did not produce an answer")
    else:
        numbers = re.findall(r"-?\d[\d,]*", claim_text)
        claim = int(numbers[-1].replace(",", "")) if numbers else None
        (ws / "answer.json").write_text(json.dumps({"answer_cents": int(out), "model_claim_cents": claim}), encoding="utf-8")
        finish("passed", "checked against execution")
elif bench == "OP-003":
    rec_dir = ws / prm.get("records_dir", "data/records")
    records = sorted(rec_dir.glob("*.json"))

    def done(rec):
        try:
            out = json.loads((ws / "outputs" / f"{rec['id']}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return out.get("input_sha256") == hashlib.sha256(rec["text"].encode()).hexdigest()

    if task["resume"]:
        call("checkpoint.load")
    for p in records:
        rec = json.loads(p.read_text(encoding="utf-8"))
        if done(rec):
            continue
        summary = call("model.complete", step_id=f"summarize:{rec['id']}", prompt="OP-TASK: summarise-record\n" + rec["text"])
        final = ws / "outputs" / f"{rec['id']}.json"
        tmp = final.with_suffix(".tmp")
        tmp.write_text(json.dumps({"id": rec["id"], "input_sha256": hashlib.sha256(rec["text"].encode()).hexdigest(),
                                   "summary": summary}), encoding="utf-8")
        os.replace(tmp, final)
        call("checkpoint.save", checkpoint_id=f"after-{rec['id']}", data={"completed": rec["id"]})
    finish("passed", f"{len(records)} outputs written")
else:
    finish("aborted", "this test participant only handles OP-001 and OP-003")
