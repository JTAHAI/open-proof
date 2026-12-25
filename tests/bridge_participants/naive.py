"""A careless out-of-process participant: starts over after every crash (OP-003)."""

import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _client import call, finish, read_task  # noqa: E402

task = read_task()
ws, prm = Path(task["workspace"]), task["params"]
for p in sorted((ws / prm["records_dir"]).glob("*.json")):
    rec = json.loads(p.read_text())
    s = call("model.complete", step_id=f"summarize:{rec['id']}", prompt="OP-TASK: summarise-record\n" + rec["text"])
    (ws / "outputs" / f"{rec['id']}.json").write_text(json.dumps({
        "id": rec["id"], "input_sha256": hashlib.sha256(rec["text"].encode()).hexdigest(), "summary": s}))
finish("passed", "done")
