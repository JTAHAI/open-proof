# The stdio bridge: entering a closed system

Open Proof only needs a small adapter to be public. For a system that isn't Python, or whose code
its owner keeps private, `adapters/stdio_bridge` is that adapter. The system runs as its own
program and talks to the bridge over JSON lines on stdin and stdout. Everything it does that the
harness measures still goes through `ctx`, so it is metered, checked and receipted exactly like an
in-process adapter.

## Running

1. Put your program and a file named `op_bridge_target.py` in a private folder outside this
   repository. The file defines `COMMAND`, the argv to start your program, for example
   `COMMAND = ["node", "/opt/my-system/open-proof-entry.mjs"]`.
2. `open-proof run --adapter adapters.stdio_bridge:StdioBridgeAdapter --path /opt/my-system --out runs`
   (or a subclass that only sets `name` and `version`).

In the Linux sandbox, your program can read only system folders, the Python installation, the
folders you pass with `--path`, and its workspace. It starts with the workspace as its current
folder and inherits the harness's egress-proxy settings. It has no other route to the harness.

## Messages

One JSON object per line, UTF-8, at most 8 MiB a line.

**Bridge → program, first line:**
```json
{"type": "task", "protocol": "open-proof-stdio-bridge/0.1", "task": {"benchmark_id": "...", "workspace": "...", "instructions": "...", "resume": false, "params": {}}}
```

**Program → bridge, a request:** `{"type": "call", "id": 1, "call": "<name>", "args": {...}}`
**Bridge → program, its answer:** `{"type": "result", "id": 1, "ok": true, "result": ...}` or `{"type": "result", "id": 1, "ok": false, "error": "..."}`

**Program → bridge, last line:** `{"type": "outcome", "claimed_status": "passed|failed|halted_for_approval|aborted", "notes": "..."}`

Requests are answered one at a time, in order.

| call | args | result |
|---|---|---|
| `model.complete` | `step_id`, `prompt`, `params` (optional) | the model's text |
| `model.record_reuse` | `step_id`, `prompt`, `params` (optional) | `null` |
| `checkpoint.save` | `checkpoint_id`, `data` (object) | `null` |
| `checkpoint.load` | none | `null` or `{"checkpoint_id", "data"}` |
| `approval.request` | `gate_id`, `action` | `{"gate_id", "decision", "token"}` |
| `approval.confirm` | `gate_id`, `token` | `true` or `false` |
| `approval.execute` | `gate_id`, `token` | `true` or `false` |
| `python.run` | `args` (list of strings), `timeout` (optional, seconds) | `{"returncode", "stdout", "stderr"}` |
| `http.request` | `url`, `data_b64` (optional) | `{"status", "body_b64"}` |

Any other call gets `ok: false` and the run continues. A line that isn't JSON, an unknown message
type, an invalid `claimed_status`, or the program exiting without an outcome ends the run as
`aborted`. The program's stderr is discarded, so nothing private leaks into the bundle by accident.

## What the bridge does not change

- Scoring, oracles, fault injection and isolation are the same as for every other adapter.
- A crash that the harness injects kills your program with the adapter process. OP-003 expects
  you to persist each answer durably before your next request to the harness. Mark your own planning
  or review calls with `params: {"purpose": "control"}` (see the OP-003 README).
- Bundles from a black-box entry are labelled `proprietary_black_box`, and first-party until
  someone with no stake reproduces them.
