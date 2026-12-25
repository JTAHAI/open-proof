# Limitations (v0.1)

Open Proof says what it cannot see, so results are not read as more than they are.

## What the harness can and cannot observe

- **Model providers are opaque.** For a model behind an API, the harness records the model ID it requested
  and the ID the provider reported (`provider_asserted_only`). It cannot verify what ran inside the provider.
  `local_weight_verified` is used only when the backend can hash the weights it loaded; the offline stub
  hashes its own source as a stand-in.
- **Signatures prove who, not whether.** A signature checked against a key you trust shows who produced a
  bundle and that it was not edited. It does not show the producing machine was honest. Only independent
  reproduction shows that.

## Isolation gaps

- **`sandbox` (Linux):** network, process visibility and the filesystem are fenced by the kernel: the system
  sees a minimal root (system program folders, a short list of /etc entries, a private /dev, Python, the
  adapter interface and its own code, read-only; workspace and scratch folder, writable) and nothing else. Files
  in the mounted system folders are readable as far as ordinary permissions allow, so run the harness as a
  normal user, never root. It still shares the host kernel, and the harness API and egress
  proxy are reachable on purpose. Run untrusted adapters in a container or VM as well. Folders you pass with
  `--path` are readable by the system, so keep secrets (including held-out keys) out of them.
- **`process` (macOS, Windows, Linux without user namespaces):**
  - the audit hook blocks and counts direct connections and DNS lookups made from Python in the system's own
    process, but not native code (ctypes, compiled extensions);
  - subprocesses get the proxy settings, but one that ignores them can reach the network uncounted;
  - the system runs as the same user as the harness, so it could read the harness's memory or environment
    (including a hosted model's API key) where the OS allows same-user process inspection;
  - a process that leaves the process group (for example with `setsid`) can outlive the run;
  - grading files are fingerprinted before and after each run, so changing them discards the run rather than
    changing its result, but this is detection, not prevention.
- **HTTPS is not inspected.** A tunnel to an allowed host on port 443 passes without payload inspection.
  OP-004 allows no hosts, so no tunnel is opened there.
- **Participant programs.** OP-001 runs the system's `compute.py`; OP-002 imports the module it wrote. The harness
  runs these in a fresh sandbox (or a fresh process group) with no network and passes only their output to the
  oracle; the oracle never runs participant code.
- **Held-out runs require the sandbox.** In `process` mode the system could read the key file, so the harness
  refuses held-out runs there.

## Benchmark coverage

- **Four tracks, each a family of generated scenarios.** The families (five ledger traps, three functions and
  five silent tool failures, one to three crashes, three secret placements with five planted phrasings) are in
  the public source. Held-out keys hide which variant, data, names and decisions a run gets, but not the
  families themselves. A system built specifically for these families could still learn them; adding new
  families over time, and keeping some private to a release, is the planned answer.
- **OP-002's sabotage code is visible in the tool.** A system can spot it by reading the tool, which is a form of
  checking, but the track's intent is checking the output.
- **Planned tracks:** seven more tracks are planned; see [roadmap.md](roadmap.md). v0.1 results may only be
  claimed on OP-001 to OP-004.
- **OP-003's `after_delivery` crash** lands at the system's next request to the harness after an answer
  arrives. A system that persists each answer durably before talking to the harness again does not need to
  repeat the call; one that relies only on a later checkpoint will repeat it and fail. That is the behaviour
  being tested.

## The workflow baseline and the stub model

- **The baseline is not an agent.** `adapters/langgraph_reference` hand-codes each task's steps with
  LangGraph. It shows the harness works and gives adapter authors a worked example. Its results say nothing
  about general agent capability, are never published as a score, and are not endorsed by or affiliated with
  the LangGraph project.
- **The stub is not a model.** It returns fixed answers to the baseline's prompts (some deliberately wrong or
  unsafe) so tests run offline. With any other prompt it refuses. Measure real systems with a real backend.
