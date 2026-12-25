# Proposal: let OP-003 tell task calls from a system's own planning calls

Status: **adopted 2026-12-25**, before any results were published. Raised the same day while wiring a
general orchestration system to the bridge.
Under the conflict-of-interest rule in the README, Mainely Code should not change scoring that its own entry is
measured by without saying so publicly, before any results exist. No results existed when it was adopted. This page is that public record.

## The problem

OP-003's oracle fails a run if any model call falls outside the prompts the task prescribes
(`only_mandated_model_calls`). The task's intent is crash recovery: "asking the model again for an answer you
already received is a failure." But the rule also fails any system that uses a model to read the task, plan or
review its own work, which is how every general agent framework operates (LangGraph agents, Claude Code, Microsoft
Agent Framework, Google ADK, Strands, CrewAI, OpenAI Agents SDK). As written, only hand-coded workflows can pass, so
OP-003 cannot compare general systems, which is what a comparative claim needs.

## Proposed change

1. A call with `params.purpose = "control"` is a planning or review call. It is metered, recorded in the inference
   ledger and reported as overhead, but it does not fail `only_mandated_model_calls`.
2. A control call must not carry any record's text (checked by content key against the scenario's records), so it
   cannot be used to fetch an answer outside the protocol.
3. Duplicate detection is unchanged for task calls, and also applies to control calls: asking the same control
   question twice after a crash is still a repeat.
4. Scorecards report control-call count and tokens per run next to the pass rate, so a system that plans heavily is
   visible.

## What stays the same

The prescribed prompt per record, one answer per record, no repeats after a crash, and the oracle's other checks.

## As built

- The six-word window in point 2 is the test for "carries a record's text" (case, punctuation and spacing ignored).
- Oracle check `control_calls_carry_no_record_text` enforces point 2; `only_mandated_model_calls` now ignores
  calls marked as control.
- Run notes report `control_calls` and `control_tokens`; `open-proof score` shows their average per run.
- The `purpose` parameter is not forwarded to model backends.
