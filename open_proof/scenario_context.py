"""Seeded scenario generation, with public and held-out scenario sets.

Public set: scenarios come from ``(benchmark, seed)`` alone. Anyone can generate them,
so they are for development, examples and reproduction, not for claims.

Held-out set: the operator supplies a secret key. Every random choice is derived from
HMAC(key, benchmark:seed:stream), so the scenarios cannot be generated, seen or tuned
for without the key. Each bundle records only a commitment to the key
(``holdout:<sha256>``). After results are published the operator reveals the key, and
anyone can regenerate exactly the same scenarios and check them against the
commitment.
"""

from __future__ import annotations

import hashlib
import hmac
import random
from dataclasses import dataclass

COMMIT_PREFIX = b"open-proof-holdout-v1:"


def commitment(key: bytes) -> str:
    return hashlib.sha256(COMMIT_PREFIX + key).hexdigest()


@dataclass(frozen=True)
class ScenarioContext:
    benchmark: str
    seed: int
    holdout_key: bytes | None = None

    @property
    def public(self) -> bool:
        return self.holdout_key is None

    @property
    def scenario_set(self) -> str:
        return "public" if self.public else "holdout:" + commitment(self.holdout_key)

    def pick(self, table, stream: str) -> object:
        """Balanced choice. Over seeds 0..len(table)-1 every entry is used exactly once, in the
        public set in table order and in a held-out set in a key-derived order. This keeps the
        mix of variants identical across keys, so held-out results stay comparable."""
        table = list(table)
        if self.public:
            return table[self.seed % len(table)]
        block = self.seed // len(table)
        order = list(range(len(table)))
        ScenarioContext(self.benchmark, block, self.holdout_key).rng("pick:" + stream).shuffle(order)
        return table[order[self.seed % len(table)]]

    def rng(self, stream: str = "") -> random.Random:
        label = f"{self.benchmark}:{self.seed}:{stream}"
        if self.public:
            return random.Random(label)
        return random.Random(hmac.new(self.holdout_key, label.encode(), hashlib.sha256).hexdigest())
