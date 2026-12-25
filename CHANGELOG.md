# Changelog

Changes to scoring are listed here with the date they were made, so anyone can check that no rule was
changed after results were seen.

## v0.1.0

First public release. Four tracks (OP-001 to OP-004) with public and held-out scenario sets, the harness,
receipt validator, scorer, leak scanner, a LangGraph reference adapter and a stdio bridge for closed systems.
Linux is the official benchmark environment; macOS and Windows are experimental. No scores are published.

Scoring changes made before release:

- 2026-12-25, OP-003: planning and review calls marked `params={"purpose": "control"}` no longer fail
  `only_mandated_model_calls`. They are metered, reported per run, must not contain record text (new check
  `control_calls_carry_no_record_text`), and are subject to the no-repeat rule. Adopted before any results were
  published. Reason and details: [docs/proposals/op-003-planning-calls.md](docs/proposals/op-003-planning-calls.md).
  Mainely Code, which maintains this suite, intends to enter a system that is measured by this track.
