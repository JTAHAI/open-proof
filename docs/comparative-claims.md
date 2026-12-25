# Making a comparative claim

A results table can show that one system passed checks another failed. A claim that a system is
*better* than others needs more, because every comparison can be argued with. This page lists the
arguments and the rule that answers each one. A comparative claim made with Open Proof is expected
to meet all of them, whoever makes it, including Mainely Code.

## Before any run: pre-register

Publish, with a date and a commit hash, before running anything:

1. **Systems and versions.** Every system compared, its exact version, and its adapter's commit.
2. **Configuration.** Each system in its best documented configuration for the task, written down.
   Each competitor's maintainers are invited (publicly, by issue or email) to review and correct
   their adapter and configuration before the run. Silence after a stated period is recorded.
3. **Models.** The same model or models for every system, by exact ID, with the same parameters,
   unless the claim is explicitly about different models. A system's advantage must not be the
   model's.
4. **Tracks and scenarios.** Which tracks, how many held-out seeds per system, and the commitment
   to the held-out key. The key is revealed after publication.
5. **Primary metric and analysis.** One primary metric per track, the statistical test, the
   significance level and how ties and aborted runs are counted. Secondary metrics are labelled
   secondary.
6. **Hardware and budget.** Machines, operating system, isolation level, wall-clock and token or
   cost limits, identical for every system.
7. **Stopping rule.** The number of runs is fixed in advance. No adding runs after seeing results.

## The arguments, and the answers

| Argument | Rule that answers it |
|---|---|
| "You tuned to the test." | Claims use held-out scenarios only; the key is committed before and revealed after. |
| "You picked the tasks you win." | Tracks and primary metrics are pre-registered; every track run is reported, wins and losses. |
| "You misconfigured the competitors." | Best documented configuration, maintainers invited to correct adapters before the run, their responses published. |
| "It's the model, not the system." | Same model IDs and parameters for all systems, recorded in every receipt's inference ledger. |
| "You ran it until you got lucky." | Fixed run count, every bundle published, including failures and aborts. |
| "The difference is noise." | Paired runs on the same seeds, confidence intervals and the pre-registered test; no claim without significance. |
| "You graded yourself." | Deterministic oracles in this repository; no model grades a model; every bundle re-validates with `open-proof validate`. |
| "You changed the rules." | Scoring code is versioned; the claim names the commit; changes are in the history. |
| "Only you can run it." | Runs on hardware a researcher already owns; reproduction steps in `docs/reproduce.md`. |
| "You have a conflict of interest." | First-party results stay labelled `first_party_only` until someone with no stake reproduces them; the reproducer and their bundles are named. |
| "It's one benchmark." | The claim names the tracks it covers and says what it does not: a win here is a win on these tracks, against these systems, at these versions, and nothing wider. |

## Wording

Say exactly what was shown. Example wording, with made-up numbers: "On Open Proof v0.1 held-out OP-003, system A recovered from injected
crashes without repeated model calls in 98 of 100 runs; system B in 61 of 100 (paired, p < 0.01).
First-party; reproduction invited." Never "best", "#1" or "industry-leading" without the tracks,
versions and the reproduction status next to it.
