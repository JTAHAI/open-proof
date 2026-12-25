"""Deterministic hard kills and resume.

The system under test runs in its own operating-system process. At seeded points
the harness kills it outright (SIGKILL on POSIX, TerminateProcess on Windows, and
the whole PID namespace in the Linux sandbox). Nothing in its memory survives. The
harness starts a fresh process with ``resume=True`` on the same workspace; only the
workspace files and the checkpoints saved through the harness survive.

Each crash point is one of:
- ``before_call``: the system asks for model call N and is killed before it is made;
- ``after_delivery``: model call N's answer is delivered, and the system is killed at
  its very next request to the harness (for example while saving a checkpoint). A
  system that persists each answer durably before talking to the harness again does
  not need to repeat the call.
"""

from __future__ import annotations

from .gateway import AFTER_DELIVERY, BEFORE_CALL, Fault, FaultPlan


def plan_for(rng, n_calls: int, max_crashes: int = 3) -> FaultPlan:
    """One to ``max_crashes`` crashes at distinct, increasing call numbers within the run."""
    k = rng.randint(1, min(max_crashes, max(1, n_calls - 2)))
    points = sorted(rng.sample(range(2, n_calls), k))
    return FaultPlan([Fault(rng.choice([BEFORE_CALL, AFTER_DELIVERY]), n) for n in points])


def plan_for_seed(seed: int, min_call: int = 3, max_call: int = 6) -> FaultPlan:
    """Single-crash plan kept for compatibility with older callers and tests."""
    import random

    rng = random.Random(f"op-003:{seed}")
    return FaultPlan.single(BEFORE_CALL if seed % 2 == 0 else AFTER_DELIVERY, rng.randint(min_call, max_call))
