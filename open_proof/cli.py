"""open-proof command line: run, validate, score, scan."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _read_keys(paths) -> list[str]:
    keys = []
    for p in paths or []:
        for line in Path(p).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                keys.append(line)
    return keys


def _bundle_paths(items) -> list[Path]:
    out = []
    for item in items:
        p = Path(item)
        out.extend(sorted(p.rglob("bundle.json")) if p.is_dir() else [p])
    return out


def cmd_run(args) -> int:
    from .backends import make_backend
    from .runner import run_benchmark
    from .validator import validate_bundle

    if ":" not in args.adapter:
        raise SystemExit("--adapter must look like package.module:ClassName")
    for extra in args.path or []:  # custom backends are imported in the harness process
        if extra not in sys.path:
            sys.path.insert(0, extra)
    backend = make_backend(args.backend)
    holdout = Path(args.holdout_key_file).read_bytes().strip() if args.holdout_key_file else None
    if holdout is not None and len(holdout) < 16:
        raise SystemExit("the held-out key should be at least 16 bytes of random data")
    benchmarks = ["OP-001", "OP-002", "OP-003", "OP-004"] if args.benchmark == "all" else [args.benchmark]
    out = Path(args.out)
    rc = 0
    for b in benchmarks:
        for seed in range(args.seed_start, args.seed_start + args.seeds):
            path = run_benchmark(b, args.adapter, seed, out, backend=backend,
                                 signing_key=Path(args.sign) if args.sign else None, isolation=args.isolation,
                                 extra_sys_path=args.path or (), system_name=args.system_name,
                                 system_version=args.system_version, holdout_key=holdout,
                                 keep_workspace=args.keep_workspace)
            r = validate_bundle(path)
            print(f"{b} seed={seed} {r.verdict} {path}")
            rc |= 0 if r.verdict == "PASS" else 1
    print("Results are first-party only until an independent party reproduces them.")
    return rc


def cmd_validate(args) -> int:
    from .validator import validate_bundle

    keys = _read_keys(args.trusted_keys)
    paths = _bundle_paths(args.bundles)
    if not paths:
        print("no bundles found")
        return 1
    reports = [validate_bundle(p, trusted_keys=keys, require_signature=args.require_signature) for p in paths]
    if args.json:
        print(json.dumps([r.to_dict() for r in reports], indent=2))
    else:
        for r in reports:
            if r.verdict == "INVALID":
                trust = ""
            else:
                signer = "signed by a trusted key" if r.signed_by else "unsigned or untrusted signature"
                party = "first-party" if r.first_party_only else "claims independent reproduction"
                trust = f"  [{signer}; {party}]"
            print(f"{r.verdict:7} {r.path}{trust}")
            for e in r.errors:
                print(f"   error: {e}")
            for f in r.failures:
                print(f"   fail:  {f}")
            for w in r.warnings:
                print(f"   note:  {w}")
    return 0 if all(r.verdict == "PASS" for r in reports) else 1


def cmd_score(args) -> int:
    from .score import scorecard

    card = scorecard(Path(args.directory), verifier_keys=_read_keys(args.verifier_keys),
                     trusted_keys=_read_keys(args.trusted_keys))
    print(json.dumps(card, indent=2))
    if any(t["label"] == "unverified" for t in card["tracks"].values()):
        print("Note: some bundles are unsigned or not signed by a key you trust; treat those numbers as unverified.",
              file=sys.stderr)
    return 0 if not card["invalid_bundles"] else 1


def cmd_scan(args) -> int:
    from .sanitize import scan

    hits = scan(Path(args.path))
    for h in hits:
        print(f"{h.path}:{h.line}: matches {h.pattern} [{h.source}]")
    print(f"{len(hits)} hit(s)")
    return 0 if not hits else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="open-proof", description="Open Proof benchmark harness")
    sub = ap.add_subparsers(dest="command", required=True)

    r = sub.add_parser("run", help="run benchmarks against an adapter and write receipt bundles")
    r.add_argument("--benchmark", default="all", help="OP-001..OP-004 or all")
    r.add_argument("--adapter", required=True, help="package.module:ClassName")
    r.add_argument("--seeds", type=int, default=10, help="number of seeds (a v0.1 result covers seeds 0-9)")
    r.add_argument("--seed-start", type=int, default=0)
    r.add_argument("--out", default="runs")
    r.add_argument("--sign", help="ed25519 private key (PEM) to sign bundles")
    r.add_argument("--backend", default="stub",
                   help="stub (default, offline) | openai-compatible:MODEL@BASE_URL | package.module:Class")
    r.add_argument("--isolation", default="auto", choices=["auto", "sandbox", "netns", "process"],
                   help="sandbox: Linux namespaces, no network but the harness, read-only filesystem; "
                        "process: own process group + audit hook (see README)")
    r.add_argument("--holdout-key-file",
                   help="file holding a secret key: runs the held-out scenario set (bundles record only a commitment)")
    r.add_argument("--system-name", help="name of the system under test, recorded in each bundle")
    r.add_argument("--system-version", help="version of the system under test, recorded in each bundle")
    r.add_argument("--path", action="append", help="extra folder to import the adapter from (repeatable)")
    r.add_argument("--keep-workspace", action="store_true")
    r.set_defaults(func=cmd_run)

    v = sub.add_parser("validate", help="validate receipt bundles")
    v.add_argument("bundles", nargs="+", help="bundle.json files or folders to search")
    v.add_argument("--trusted-keys", action="append",
                   help="file of hex ed25519 public keys you obtained out of band (repeatable)")
    v.add_argument("--require-signature", action="store_true")
    v.add_argument("--json", action="store_true")
    v.set_defaults(func=cmd_validate)

    s = sub.add_parser("score", help="per-track scorecard over a folder of bundles")
    s.add_argument("directory")
    s.add_argument("--trusted-keys", action="append", help="file of trusted signer keys")
    s.add_argument("--verifier-keys", action="append",
                   help="file of keys of independent verifiers; only bundles they signed count as reproduced")
    s.set_defaults(func=cmd_score)

    c = sub.add_parser("scan", help="scan files for secrets, personal data and private names")
    c.add_argument("path", nargs="?", default=".")
    c.set_defaults(func=cmd_scan)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
