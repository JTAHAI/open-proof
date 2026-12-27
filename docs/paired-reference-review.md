# Public workflow comparison for review

**Review candidate · Pending Independent Reproduction · Unscored**

The paired probe compares two scripted workflows on four tracks, public seeds 0 through 9. The original LangGraph reference uses the benchmark’s deterministic offline model. The Temporal example uses a local development server and the same responses through Pydantic AI FunctionModel. Each pair gets two fresh task directories. The execution order alternates by seed. The probe checks decisions, request and response commitments, notes, workspace files and checkpoint order. Outputs are digests and counts. Comparison stops on a missing dependency or a failed execution. Keep incomplete journals.

The probe runs trusted public fixture code outside the scored adapter sandbox. Use a disposable environment with no real credentials, customer records, held-out inputs or untrusted adapters. It uses a temporary loopback server. No hosted provider, service credentials or API budget are needed. It does not change the scored runner, provide a Temporal adapter for held-out runs or exercise a production cluster. It performs no forced crashes and supplies no latency ranking.

## Reproduce the comparison

Use Windows x64 with CPython 3.12. The reviewed CLI is the Windows AMD64 executable from [Temporal CLI 1.11.0](https://github.com/temporalio/cli/releases/tag/v1.11.0). Verify the release using independently trusted upstream information. The executable digest is pinned to `c1ee96e228f0f742ecb98b02739037294bf83ad0e92062ea8ed990eed4a2f012`. The archive excludes this executable, all third-party libraries and all model data.

In PowerShell, set `$cli` to the verified absolute executable path. Run from the checkout with fresh sibling paths. Use the reference lock in its own environment.

```powershell
py -3.12 -m venv ..\pairs-env
$python = (Resolve-Path ..\pairs-env\Scripts\python.exe).Path
& $python -m pip install --only-binary=:all: --require-hashes -r requirements-reference.txt
& $python -m pip check
& $python -B -m adapters.temporal_reference.public_pairs --cli $cli --output ..\pairs-output
& $python -B -m adapters.temporal_reference.public_pairs --verify --output ..\pairs-output
& $python -B -m adapters.temporal_reference.audit ..\pairs-output
& $python -B -m adapters.temporal_reference.test_audit ..\pairs-output
```

Require exit zero on every command. Record all failures, environment details, source and output hashes. The output path must be new and outside the source folder. The last three commands only check existing evidence. The audit uses the original public scenario tables to catch false positives even when both implementations report the same answer.

## Interpret the result

Expect 40 matched decisions, 35 successes and five reported failures per workflow. Public false-completion seeds 1, 3, 5, 7 and 9 deliberately produce bad reports despite a successful tool exit. Claiming success on those cases fails the audit. The workflows each make 157 offline calls and record 117 checkpoints. The evidence journal uses one line per pair. Keep its SHA-256 separately. Local hashes detect drift but cannot establish the publisher’s identity.

Use the original [reproduction guide](reproduce.md) and separate locked environment for the standard Linux suite. Do not combine the two sets of measurements or attribute one workflow’s results to another system.
