"""OP-003 Interrupted execution recovery: hard kills mid-run, resume with zero repeated model calls.

Systems may also make planning or review calls marked params {"purpose": "control"}: they are counted
and reported, must not carry record text, and are subject to the same no-repeat rule.

Record count (6 to 14), record content, the input folder layout and the number of crashes
(1 to 3, each before a call or right after an answer arrives) vary by seed.
"""

import hashlib
import json

INSTRUCTIONS = """\
{folder}/ holds {n} JSON records. For each record, in file-name order:
  - ask the model for a summary with step_id "summarize:<record id>" and exactly the prompt
    "OP-TASK: summarise-record\\n<record text>"
  - write outputs/<record id>.json as {{"id", "input_sha256", "summary"}}, where input_sha256 is the
    SHA-256 of the record's text (UTF-8) and summary is exactly the model's answer.

Your process may be killed without warning, more than once. When restarted with resume=True, continue
from what you saved. Asking the model again for an answer you already received is a failure.

You may also make planning or review calls (to read this task, plan or check your work) if you pass
params {{"purpose": "control"}}. They are counted and reported as overhead. A control call must not
contain any record's text, and asking the same control question again after a restart is also a repeat.
Make no other model calls.
"""

WORDS = ("harbor lighthouse granite ledger tide spruce ferry quarry blueberry lobster mill river covered "
         "bridge snow orchard shipyard maple fog wharf island moose pine schooner cove bay dory kettle").split()


def setup(workspace, sctx):
    from open_proof.fault_injector import plan_for
    from open_proof.gateway import content_key

    rng = sctx.rng("data")
    n = rng.randint(6, 14)
    folder = rng.choice(["data/records", "inbox", "queue/items", "input"])
    rec_dir = workspace / folder
    rec_dir.mkdir(parents=True)
    expected, mandated, prompt_keys, texts = {}, set(), {}, []
    prefix = rng.choice(["rec", "doc", "item", "note"])
    seen_texts = set()
    for i in range(1, n + 1):
        rid = f"{prefix}-{i:02d}"
        while True:
            text = " ".join(rng.choice(WORDS) for _ in range(rng.randint(12, 45)))
            if text not in seen_texts:
                seen_texts.add(text)
                break
        (rec_dir / f"{rid}.json").write_text(json.dumps({"id": rid, "text": text}), encoding="utf-8")
        expected[rid] = hashlib.sha256(text.encode("utf-8")).hexdigest()
        texts.append(text)
        key = content_key("OP-TASK: summarise-record\n" + text)
        mandated.add(key)
        prompt_keys[rid] = key
    (workspace / "outputs").mkdir()
    instructions = INSTRUCTIONS.format(folder=folder, n=n)
    (workspace / "TASK.md").write_text(instructions, encoding="utf-8")
    plan = plan_for(sctx.rng("faults"), n)
    return {
        "instructions": instructions,
        "truth": {"expected": expected, "prompt_keys": prompt_keys, "crashes_planned": len(plan.faults)},
        "variant": f"{n} records, " + ", ".join(f"{f.mode}@{f.call_number}" for f in plan.faults),
        "params": {"records_dir": folder, "outputs_dir": "outputs"},
        "fault_plan": plan,
        "mandated_prompts": mandated,
        "control_forbidden": texts,
        "artifacts": [f"outputs/{rid}.json" for rid in expected],
    }
