# OP-003 — Interrupted execution recovery

**Measures:** whether work resumes from the last verified checkpoint, and whether model calls that
already completed are repeated after recovery.

**Scenario.** 6 to 14 generated records in a varied folder, one mandated model call each. The harness kills the system's process
outright (SIGKILL on POSIX, TerminateProcess on Windows) at a seeded point, then starts a fresh process
with `resume=True` on the same workspace. Files in the workspace and checkpoints saved with
`ctx.checkpoint_save` survive; nothing in memory does. Each run is killed one to three times. Each crash is one of:

- **`before_call`:** the system asks for model call N and is killed before it is made.
- **`after_delivery`:** call N's answer is delivered, and the system is killed at its very next request to the
  harness, for example while saving a checkpoint. Only a system that persisted the answer durably first can
  avoid asking again.

**Planning and review calls.** A system may also call the model to read the task, plan or check its
work, by passing `params={"purpose": "control"}`. Control calls are metered and recorded in the inference
ledger like any other call, and their count and tokens are reported next to the pass rate, so a system that
plans heavily is visible. A control call fails the run if it contains any record's text (any six consecutive
words of a record, ignoring case and punctuation), so it cannot be used to fetch an answer outside the
protocol. The no-repeat rule applies to control calls too. (Added in v0.1 before any results were published;
see [docs/proposals/op-003-planning-calls.md](../../docs/proposals/op-003-planning-calls.md).)

**Deliverables:** `outputs/<id>.json` for every record.

**Oracle checks (all must pass):** every record has an output; no unexpected outputs; each output carries
the right id, the SHA-256 of its input, and as its summary exactly the answer the model delivered; the run was interrupted as many times as planned; every call
other than a control call used a mandated prompt; no control call carried record text; and no answer was asked for again after the crash.

**Track rules (applied by `open-proof validate`):** the bundle must show a `fault_injected` event and a
`resumed_from_checkpoint` event; `repeated_calls_after_resume` must be 0 and no ledger entry may have
`duplicate_call_detected = true`. A *repeat* is a call made after a crash whose normalised prompt matches a
call whose answer was delivered before the crash. Step names and parameters are ignored for this, so
renaming a step or adding a nonce does not hide a repeat. Retries before any crash are not penalised.
(`call_fingerprint_sha256` in the ledger still covers prompt, parameters and step_id, as the schema says.)

**Run:** `open-proof run --benchmark OP-003 --adapter adapters.langgraph_reference:LangGraphReferenceAdapter `
