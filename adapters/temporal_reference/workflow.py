from datetime import timedelta
from temporalio import workflow
from temporalio.common import RetryPolicy


@workflow.defn
class Reference:
    """Schedule the same named steps as the LangGraph baseline, one activity per step."""

    @workflow.run
    async def run(self, steps: list[str]) -> dict:
        state = {}
        index = 0
        while index < len(steps):
            name = steps[index]
            if name == "work_one" and not state["pending"]:
                index += 1
                continue
            delta = await workflow.execute_activity(
                "reference-step",
                args=[name, state],
                start_to_close_timeout=timedelta(seconds=45),
                retry_policy=RetryPolicy(maximum_attempts=1),
            )
            state.update(delta)
            if name != "work_one":
                index += 1
        return {"status": state.get("status", "failed"), "notes": state.get("notes", "")}
