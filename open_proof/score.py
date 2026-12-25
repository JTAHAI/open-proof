"""Aggregate validated bundles into a per-track scorecard.

Every number comes from bundles on disk. INVALID bundles are listed and never
counted as runs. There is deliberately no single composite score.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path

from .validator import FAIL, INVALID, PASS, validate_bundle

RELEASE_SEEDS = tuple(range(10))  # must match runner.RELEASE_SEEDS


def wilson_interval(passes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = passes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def find_bundles(root: Path) -> list[Path]:
    return sorted(Path(root).rglob("bundle.json"))


def _notes(path: Path) -> dict:
    try:
        return json.loads((path.parent / "artifacts" / "run_notes.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _run_key(path: Path, bundle: dict) -> tuple:
    """(benchmark, system, version, scenario set, seed): the same run copied twice counts once."""
    notes = _notes(path)
    seed = notes.get("seed")
    sut = bundle["system_under_test"]
    return (bundle["benchmark_id"], sut["name"], sut["version"], notes.get("scenario_set", "public"),
            seed if seed is not None else bundle["bundle_id"])


def scorecard(root: Path, verifier_keys: list[str] | None = None, **validate_kwargs) -> dict:
    """Per-track counts. A bundle counts as independently reproduced only if it claims so
    *and* is signed by one of ``verifier_keys`` (keys of verifiers you trust)."""
    verifier_keys = {k.strip().lower() for k in (verifier_keys or [])}
    tracks = defaultdict(lambda: {"runs": 0, "pass": 0, "fail": 0, "signed_by_trusted_key": 0,
                                  "first_party_only": 0, "independently_reproduced": 0, "seeds": set(),
                                  "control_calls": 0, "control_tokens": 0})
    invalid, duplicates, seen_ids, seen_runs = [], [], set(), set()
    trusted = list(verifier_keys) + list(validate_kwargs.pop("trusted_keys", None) or [])
    for path in find_bundles(root):
        r = validate_bundle(path, trusted_keys=trusted, **validate_kwargs)
        if r.verdict == INVALID:
            invalid.append({"path": str(path), "errors": r.errors})
            continue
        bundle = json.loads(path.read_text(encoding="utf-8"))
        key = _run_key(path, bundle)
        if bundle["bundle_id"] in seen_ids or key in seen_runs:
            duplicates.append(str(path))
            continue
        seen_ids.add(bundle["bundle_id"])
        seen_runs.add(key)
        sset = key[3]
        t = tracks[r.track if sset == "public" else f"{r.track} [{sset[:20]}]"]
        t["runs"] += 1
        t["pass" if r.verdict == PASS else "fail"] += 1
        t["signed_by_trusted_key"] += 1 if r.signed_by else 0
        calls = _notes(path).get("calls") or {}
        t["control_calls"] += int(calls.get("control_calls", 0) or 0)
        t["control_tokens"] += int(calls.get("control_tokens", 0) or 0)
        if isinstance(key[4], int):
            t["seeds"].add(key[4])
        independent = (not r.first_party_only) and r.signed_by in verifier_keys
        t["independently_reproduced" if independent else "first_party_only"] += 1
    out = {}
    for name, t in sorted(tracks.items()):
        lo, hi = wilson_interval(t["pass"], t["runs"])
        seeds = t.pop("seeds")
        control_calls, control_tokens = t.pop("control_calls"), t.pop("control_tokens")
        if t["independently_reproduced"] == t["runs"]:
            label = "independently-reproduced"
        elif t["signed_by_trusted_key"] == t["runs"]:
            label = "signed-first-party"
        else:
            label = "unverified"  # some bundles are unsigned or signed by a key you did not trust
        out[name] = t | {
            "pass_rate": t["pass"] / t["runs"], "ci95": [round(lo, 4), round(hi, 4)], "label": label,
            "scenario_set": "public" if "[" not in name else "holdout",
            "complete_release_seed_set": set(RELEASE_SEEDS) <= seeds,
            "missing_release_seeds": sorted(set(RELEASE_SEEDS) - seeds),
            "control_calls_per_run": round(control_calls / t["runs"], 2),
            "control_tokens_per_run": round(control_tokens / t["runs"], 1),
        }
    return {"tracks": out, "invalid_bundles": invalid, "duplicate_bundles_ignored": duplicates}
