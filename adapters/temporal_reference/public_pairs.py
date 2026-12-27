"""Reproduce a public-seed comparison of the two trusted scripted workflows."""
import argparse
import asyncio
import hashlib
import json
import os
import re
import sys
import tempfile
from collections import Counter
from importlib.metadata import version
from pathlib import Path

CLI_HASH = "c1ee96e228f0f742ecb98b02739037294bf83ad0e92062ea8ed990eed4a2f012"
CASES = tuple((f"OP-{n:03d}", seed) for n in range(1, 5) for seed in range(10))
ROOT = Path(__file__).resolve().parents[2]
ARMS = ("langgraph", "temporal_pydantic_ai")


def check(test, reason):
    if not test:
        raise ValueError(reason)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False, separators=(",", ":")).encode()).hexdigest()


def dependencies():
    lock = ROOT / "requirements-reference.txt"
    packages = dict(re.findall(r"^([A-Za-z0-9._-]+)==(\S+)", lock.read_text(), re.M))
    check(sha(lock) == "b271893402bbea6e663964f745d2b290a6326ab6b6385aa5acf50fef579b7b43",
          "unexpected dependency inventory")
    check(len(packages) == 61 and all(version(p) == v for p, v in packages.items()), "install locked dependencies")
    return packages


def descriptor(packet):
    check(set(packet) == {"status", "notes", "calls", "files", "checkpoints"}, "unrecognized event")
    check(packet["status"] in ("passed", "failed", "halted_for_approval", "aborted"), "unexpected outcome")
    check(packet["calls"] and packet["files"], "no recorded work")
    ids = [row[0] for row in packet["calls"]]
    check(len(ids) == len(set(ids)), "duplicate request")
    return {
        "status": packet["status"], "model_calls": len(ids),
        "checkpoints": len(packet["checkpoints"]), "files": len(packet["files"]),
        "notes_sha256": digest(packet["notes"]), "requests_sha256": digest(packet["calls"]),
        "files_sha256": digest(packet["files"]), "checkpoints_sha256": digest(packet["checkpoints"]),
    }


def verify(rows):
    check(len(rows) == len(CASES), "incomplete seed inventory")
    for (track, seed), row in zip(CASES, rows, strict=True):
        check(set(row) == {"track", "seed", *ARMS} and row["track"] == track and
              type(row["seed"]) is int and row["seed"] == seed, "unexpected task or order")
        a, b = (row[name] for name in ARMS)
        check(a == b and set(a) == {"status","model_calls","checkpoints","files",
              "notes_sha256","requests_sha256","files_sha256","checkpoints_sha256"}, "workflow discrepancy")
        check(all(type(a[k]) is int and a[k] > 0 for k in ("files","model_calls")), "missing outputs")
        check(type(a["checkpoints"]) is int and a["checkpoints"] >= 0 and
              (a["checkpoints"] > 0) == (track == "OP-003"), "checkpoint discrepancy")
        check(a["status"] in ("passed","failed","halted_for_approval","aborted"), "invalid decision")
        check(all(isinstance(a[k],str) and re.fullmatch("[a-f0-9]{64}",a[k]) for k in a if k.endswith("_sha256")),
              "invalid hash")
    return {"profile": "fixture", "scored": False, "fault_injection": False,
            "pairs": len(rows), "agreements": len(rows), "provider_calls": 0,
            "calls_per_arm": sum(r[ARMS[0]]["model_calls"] for r in rows),
            "claimed_statuses_per_arm": dict(Counter(r[ARMS[0]]["status"] for r in rows)),
            "checkpoint_count_per_arm": sum(r[ARMS[0]]["checkpoints"] for r in rows),
            "rows_sha256": digest(rows)}


async def collect(cli, journal):
    from temporalio.testing import WorkflowEnvironment
    from .adapter import exercise
    from open_proof.runner import RELEASE_SEEDS

    check(RELEASE_SEEDS == tuple(range(10)), "release seed drift")
    check(cli.is_file() and not cli.is_symlink() and sha(cli) == CLI_HASH, "wrong CLI")
    rows = []
    async with await WorkflowEnvironment.start_local(
            ip="127.0.0.1", dev_server_existing_path=str(cli.resolve(strict=True)), ui=False) as env:
        for track, seed in CASES:
            row = dict(track=track, seed=seed)
            for label in (ARMS if seed % 2 == 0 else ARMS[::-1]):
                with tempfile.TemporaryDirectory(prefix="public-seed-") as folder:
                    observation = await exercise(env.client, Path(folder), track, seed, label == ARMS[1])
                    row[label] = descriptor(observation)
            journal.write(json.dumps(row, sort_keys=True) + "\n")
            journal.flush()
            os.fsync(journal.fileno())
            rows.append(row)
            print(track, seed, row[ARMS[0]]["status"], "equal", row[ARMS[0]] == row[ARMS[1]], flush=True)
    check(sha(cli) == CLI_HASH, "CLI changed during run")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--cli", type=Path)
    group.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    pins = dependencies()
    folder = args.output.resolve()
    check(not folder.is_relative_to(ROOT), "choose storage outside the source checkout")
    path = folder / "observations.jsonl"
    report = folder / "outcomes.json"
    if args.cli:
        folder.mkdir()
        with path.open("x", encoding="utf8", newline="\n") as journal:
            observed = asyncio.run(collect(args.cli, journal))
    rows = list(map(json.loads, path.read_bytes().splitlines()))
    result = verify(rows)
    result.update(temporal_cli_sha256=CLI_HASH, journal_sha256=sha(path),
                  packages={k:pins[k] for k in ("temporalio","pydantic-ai-slim","langgraph")})
    if args.cli:
        check(rows == observed, "journal changed")
        with report.open("x", encoding="utf8", newline="\n") as out:
            json.dump(result, out, sort_keys=True, indent=2)
            out.write("\n")
    check(result == json.loads(report.read_bytes()), "report differs from observations")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
