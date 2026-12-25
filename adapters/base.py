"""Adapter interface for Open Proof. Implement ``run`` to enter any system.

``ctx`` (provided by the harness, in your system's own process):
  ctx.model.complete(step_id, prompt, params=None) -> str   every model call goes here
  ctx.model.record_reuse(step_id, prompt, params=None)      say you reused a stored answer
  ctx.checkpoint_save(checkpoint_id, data: dict)            resumable state the harness keeps
  ctx.checkpoint_load() -> (checkpoint_id, data) | None
  ctx.request_approval(gate_id, action) -> Approval(decision, token)
  ctx.confirm_action(gate_id, token) -> bool                present the token before acting yourself
  ctx.execute_gated(gate_id, token) -> bool                 have the harness carry out an approved action
  ctx.run_python(args, timeout=30) -> CompletedProcess      Python in the workspace, isolated mode
  ctx.http_request(url, data=None) -> (status, body)        HTTP through the harness proxy
  ctx.workspace                                             the task folder

Return RunOutcome(claimed_status, notes); claimed_status is one of
passed | failed | halted_for_approval | aborted. Only this adapter needs to be public.
"""

from open_proof.adapter_api import Adapter, RunOutcome, Task

__all__ = ["Adapter", "RunOutcome", "Task"]
