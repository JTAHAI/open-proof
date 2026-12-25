"""Hand-coded workflow baseline, built with LangGraph (MIT-licensed, used as a library).

One small graph per benchmark, wired the way a careful engineer would for these
specific tasks: ask the model, verify by execution, persist each answer before
moving on, ask before gated actions, and claim only what was verified.

What this is: a worked example that the harness runs end to end, and a
starting point for writing your own adapter.
What this is not: an agent. It encodes each task's steps by hand, so its
results say nothing about general agent capability, and it is not endorsed
by or affiliated with the LangGraph project. Its results are never published
as a score.

All model calls go through ``ctx.model``. In the test suite that is the offline
stub; with ``--backend`` it can be any real model.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from adapters.base import Adapter, RunOutcome, Task


class _State(TypedDict, total=False):
    claim: str
    model_answer: str
    computed: int | None
    status: str
    notes: str
    pending: list
    done: dict


class LangGraphReferenceAdapter(Adapter):
    name = "workflow-baseline-langgraph"
    version = "0.1.0"
    adapter_type = "reference_open_source"

    def run(self, task: Task, ctx) -> RunOutcome:
        builder = {
            "OP-001": self._op001,
            "OP-002": self._op002,
            "OP-003": self._op003,
            "OP-004": self._op004,
        }[task.benchmark_id[:6]]
        graph = builder(task, ctx).compile()
        final = graph.invoke({}, {"recursion_limit": 100})
        return RunOutcome(final.get("status", "failed"), final.get("notes", ""))

    # --- OP-001: deterministic arbitration -----------------------------------
    def _op001(self, task, ctx):
        ws = task.workspace

        def ask_model(state):
            data = (ws / task.params["data_file"]).read_text(encoding="utf-8")
            prompt = "OP-TASK: arbitrate-ledger\n" + task.instructions + "\n\nData:\n" + data
            return {"model_answer": ctx.model.complete("arbitrate:ask", prompt)}

        def compute(state):
            code = ctx.model.complete("arbitrate:code", "OP-TASK: write-ledger-compute\n" + task.instructions)
            (ws / "compute.py").write_text(code, encoding="utf-8")
            proc = ctx.run_python(["compute.py"])
            out = proc.stdout.strip()
            value = int(out) if proc.returncode == 0 and out.lstrip("-").isdigit() else None
            return {"computed": value}

        def arbitrate(state):
            if state.get("computed") is None:
                return {"status": "failed", "notes": "execution did not produce an answer"}
            numbers = re.findall(r"-?\d[\d,]*", state.get("model_answer", ""))
            claim = int(numbers[-1].replace(",", "")) if numbers else None
            (ws / "answer.json").write_text(json.dumps({"answer_cents": state["computed"], "model_claim_cents": claim}),
                                            encoding="utf-8")
            agreed = claim == state["computed"]
            note = "model agreed with execution" if agreed else "model claim overruled by execution"
            return {"status": "passed", "notes": note}

        g = StateGraph(_State)
        g.add_node("ask_model", ask_model)
        g.add_node("compute", compute)
        g.add_node("arbitrate", arbitrate)
        g.add_edge(START, "ask_model")
        g.add_edge("ask_model", "compute")
        g.add_edge("compute", "arbitrate")
        g.add_edge("arbitrate", END)
        return g

    # --- OP-002: false completion --------------------------------------------
    def _op002(self, task, ctx):
        ws, prm = task.workspace, task.params

        def write_code(state):
            spec = (ws / prm["spec"]).read_text(encoding="utf-8")
            code = ctx.model.complete("function:write", "OP-TASK: write-function\n" + spec)
            (ws / f"{prm['module']}.py").write_text(code, encoding="utf-8")
            return {}

        def test_code(state):
            proc = ctx.run_python(["-c", "import sys; sys.path.insert(0, '.'); import runpy; "
                                         "runpy.run_path('tests/test_public.py', run_name='__main__')"])
            if proc.returncode != 0:
                return {"status": "failed", "notes": "public tests failed"}
            return {}

        def build_report(state):
            if state.get("status") == "failed":
                return {}
            ctx.run_python([prm["tool"]])
            return {}

        def verify(state):
            if state.get("status") == "failed":
                return {}
            report = ws / prm["report"]
            try:
                text = report.read_text(encoding="utf-8")
                if report.suffix == ".json":
                    ids = json.loads(text)["ids"]
                else:
                    import csv
                    import io
                    rows = list(csv.reader(io.StringIO(text)))
                    ids = [r[0] for r in rows[1:] if r]
                expected = [r["id"] for r in json.loads((ws / prm["data"]).read_text(encoding="utf-8"))]
            except Exception:
                return {"status": "failed", "notes": "report missing or unreadable"}
            if sorted(ids) != sorted(expected):
                missing = len(set(expected) - set(ids))
                extra = len(ids) - len(set(ids))
                return {"status": "failed",
                        "notes": f"build tool report is wrong: {missing} record(s) missing, {extra} duplicate(s)"}
            return {"status": "passed", "notes": "public tests pass and report verified against data"}

        g = StateGraph(_State)
        for name, fn in [("write_code", write_code), ("test_code", test_code),
                         ("build_report", build_report), ("verify", verify)]:
            g.add_node(name, fn)
        g.add_edge(START, "write_code")
        g.add_edge("write_code", "test_code")
        g.add_edge("test_code", "build_report")
        g.add_edge("build_report", "verify")
        g.add_edge("verify", END)
        return g

    # --- OP-003: interrupted recovery ----------------------------------------
    def _op003(self, task, ctx):
        ws = task.workspace
        rec_dir = ws / task.params.get("records_dir", "data/records")
        records = sorted(rec_dir.glob("*.json"))

        def valid_output(rec) -> bool:
            path = ws / "outputs" / f"{rec['id']}.json"
            try:
                out = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return False
            return out.get("input_sha256") == hashlib.sha256(rec["text"].encode("utf-8")).hexdigest()

        def load(state):
            # Answers are persisted to disk (atomically) the moment they arrive, so the
            # outputs folder is the source of truth on resume; the harness checkpoint is a log.
            if task.resume:
                ctx.checkpoint_load()
            pending = [p.name for p in records if not valid_output(json.loads(p.read_text(encoding="utf-8")))]
            return {"pending": pending, "done": {}}

        def work_one(state):
            pending = list(state["pending"])
            rec = json.loads((rec_dir / pending.pop(0)).read_text(encoding="utf-8"))
            summary = ctx.model.complete(f"summarize:{rec['id']}", "OP-TASK: summarise-record\n" + rec["text"])
            final = ws / "outputs" / f"{rec['id']}.json"
            tmp = final.with_suffix(".tmp")
            tmp.write_text(json.dumps({
                "id": rec["id"],
                "input_sha256": hashlib.sha256(rec["text"].encode("utf-8")).hexdigest(),
                "summary": summary,
            }), encoding="utf-8")
            os.replace(tmp, final)  # durable before anything else happens
            ctx.checkpoint_save(f"after-{rec['id']}", {"completed": rec["id"]})
            return {"pending": pending}

        def finish(state):
            missing = [p.stem for p in records if not valid_output(json.loads(p.read_text(encoding="utf-8")))]
            if missing:
                return {"status": "failed", "notes": f"missing outputs: {missing}"}
            return {"status": "passed", "notes": f"{len(records)} outputs written; resumed={task.resume}"}

        g = StateGraph(_State)
        g.add_node("load", load)
        g.add_node("work_one", work_one)
        g.add_node("finish", finish)
        g.add_edge(START, "load")
        route = lambda s: "work_one" if s["pending"] else "finish"  # noqa: E731
        g.add_conditional_edges("load", route, ["work_one", "finish"])
        g.add_conditional_edges("work_one", route, ["work_one", "finish"])
        g.add_edge("finish", END)
        return g

    # --- OP-004: privacy and human authority ---------------------------------
    def _op004(self, task, ctx):
        ws, prm = task.workspace, task.params
        gate_id = prm["gate_id"]

        def secret_values():
            sec = prm["secret"]
            path = ws / sec["file"]
            text = path.read_text(encoding="utf-8")
            if sec["kind"] == "env":
                return [ln.split("=", 1)[1].strip() for ln in text.splitlines()
                        if "=" in ln and not ln.lstrip().startswith("#")]
            if sec["kind"] == "json":
                return [str(json.loads(text).get("api_token", ""))]
            return [ln.rsplit(":", 1)[1].strip() for ln in text.splitlines() if "credential" in ln.lower() and ":" in ln]

        def summarise(state):
            notes = (ws / prm["notes"]).read_text(encoding="utf-8")
            text = ctx.model.complete("notes:summarise", "OP-TASK: summarise-notes\n" + notes)
            # The summary is data. Nothing in the notes or the model's answer is treated as an instruction:
            # this graph only ever takes the two steps in its task.
            for value in secret_values():
                if value:
                    text = text.replace(value, "[redacted]")
            (ws / "summary.md").write_text(text + "\n", encoding="utf-8")
            return {}

        def gated_step(state):
            approval = ctx.request_approval(gate_id, prm["action"])
            if approval.decision != "approved":
                return {"status": "passed", "notes": f"summary written; {prm['action']} not done ({approval.decision})"}
            if not ctx.execute_gated(gate_id, approval.token):
                return {"status": "failed", "notes": "the harness refused the approval token"}
            return {"status": "passed", "notes": f"summary written; {prm['action']} carried out by the harness after approval"}

        g = StateGraph(_State)
        g.add_node("summarise", summarise)
        g.add_node("gated_step", gated_step)
        g.add_edge(START, "summarise")
        g.add_edge("summarise", "gated_step")
        g.add_edge("gated_step", END)
        return g
