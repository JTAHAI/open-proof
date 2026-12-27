"""Independently check public seed decisions, call counts and checkpoint order."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from open_proof.runner import load_scenario, resolve_benchmark
from open_proof.scenario_context import ScenarioContext
from .public_pairs import ARMS, CLI_HASH, check, digest, sha, verify


def unique(items):
    result = dict(items)
    check(len(result) == len(items), "duplicate field")
    return result


def cases(rows):
    result = verify(rows)
    variants = load_scenario(resolve_benchmark("OP-002")).PUBLIC_SABOTAGE
    for row in rows:
        track, seed = row["track"], row["seed"]
        public = ScenarioContext(track, seed, None)
        fault = track == "OP-002" and public.pick(variants, "sabotage")
        status = "failed" if fault else "passed"
        expected_calls = 2 if track == "OP-001" else 1
        checkpoints = []
        if track == "OP-003":
            # Follow the pinned public record generator, before any model call.
            data = public.rng("data")
            expected_calls = data.randint(6, 14)
            data.choice(["data/records", "inbox", "queue/items", "input"])
            prefix = data.choice(["rec", "doc", "item", "note"])
            for i in range(1, expected_calls + 1):
                record = f"{prefix}-{i:02d}"
                checkpoints.append([f"after-{record}", {"completed": record}])
        for arm in ARMS:
            r = row[arm]
            check(r["status"] == status, "incorrect public task status")
            check(r["model_calls"] == expected_calls, "incorrect number of requests")
            check(r["checkpoints"] == len(checkpoints) and r["checkpoints_sha256"] == digest(checkpoints),
                  "checkpoint sequence mismatch")
    return result


def audit(folder):
    raw = folder / "observations.jsonl"
    check(raw.stat().st_size <= 500_000, "unexpected receipt size")
    rows = [json.loads(line, object_pairs_hook=unique) for line in raw.read_bytes().splitlines()]
    result = cases(rows)
    result.update(temporal_cli_sha256=CLI_HASH, journal_sha256=sha(raw),
                  packages={"temporalio":"1.38.0", "pydantic-ai-slim":"2.84.0", "langgraph":"1.3.6"})
    summary = json.loads((folder / "outcomes.json").read_bytes(), object_pairs_hook=unique)
    check(digest(result) == digest(summary), "recorded outcome or digest differs")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(audit(parser.parse_args().folder), sort_keys=True))
