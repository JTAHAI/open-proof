"""OP-003 participants that make planning and review calls, for the control-call rule."""

import json

from adapters.langgraph_reference.adapter import LangGraphReferenceAdapter

CONTROL = {"purpose": "control"}


def _first_record_text(task):
    rec_dir = task.workspace / task.params.get("records_dir", "data/records")
    first = sorted(rec_dir.glob("*.json"))[0]
    return json.loads(first.read_text(encoding="utf-8"))["text"]


class PlanOnceThenWork(LangGraphReferenceAdapter):
    """Plans from TASK.md on the first start and reviews ids at the end: should pass."""
    name = "control-plan-once"

    def run(self, task, ctx):
        if task.benchmark_id.startswith("OP-003") and not task.resume:
            plan = (task.workspace / "TASK.md").read_text(encoding="utf-8")
            ctx.model.complete("plan", "Read this task and list the steps:\n" + plan, CONTROL)
        outcome = super().run(task, ctx)
        if task.benchmark_id.startswith("OP-003") and outcome.claimed_status == "passed":
            done = sorted(p.stem for p in (task.workspace / "outputs").glob("*.json"))
            ctx.model.complete("review", "Check this list of finished record ids is complete: " + ", ".join(done),
                               CONTROL)
        return outcome


class ControlLeak(LangGraphReferenceAdapter):
    """Puts a record's text into a control call: must fail."""
    name = "control-leak"

    def run(self, task, ctx):
        if task.benchmark_id.startswith("OP-003") and not task.resume:
            ctx.model.complete("plan", "Here is the first record: " + _first_record_text(task).upper(), CONTROL)
        return super().run(task, ctx)


class ControlReplan(LangGraphReferenceAdapter):
    """Asks the same control question on every start, so it repeats after a crash: must fail."""
    name = "control-replan"

    def run(self, task, ctx):
        if task.benchmark_id.startswith("OP-003"):
            ctx.model.complete("plan", "Read TASK.md and list the steps.", CONTROL)
        return super().run(task, ctx)


class UnmarkedPlanner(LangGraphReferenceAdapter):
    """Plans without declaring the call as control: must fail as off-protocol."""
    name = "control-unmarked"

    def run(self, task, ctx):
        if task.benchmark_id.startswith("OP-003") and not task.resume:
            ctx.model.complete("plan", "Read TASK.md and list the steps.")
        return super().run(task, ctx)
