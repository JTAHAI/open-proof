# Reproducing results

## Run it yourself

1. Clone the repository at the release you want to reproduce and install it in a virtual environment, ideally
   from the lockfile: `python -m pip install --require-hashes -r requirements-lock.txt` then
   `python -m pip install --no-deps --no-build-isolation -e .`. Releases are tagged; until v0.1.0 is tagged, use the commit hash
   from the result you are reproducing.
2. `OPEN_PROOF_REQUIRE_SANDBOX=1 pytest` on Linux (the official environment), as an ordinary user, not root. With that variable set, the
   run stops if the Linux sandbox is unavailable, so sandbox and held-out tests cannot drop out silently.
   On macOS or Windows, plain `pytest` runs the process-mode tests only.
3. `open-proof run --adapter <package.module:Class> --path <folder with your code> --backend <backend> --system-name <name> --system-version <version> --out runs`
   (the default seeds are the release seeds 0 to 9; a result must cover all of them)
4. Optionally sign bundles. Create a key once:
   `python -c "from pathlib import Path; from open_proof.signing import generate_keypair; print(generate_keypair(Path('signer.key')))"`
   Publish the printed public key somewhere others can check it, keep `signer.key` private, and add `--sign signer.key`.
5. `open-proof validate runs --trusted-keys <file with the publisher's key>`
6. `open-proof score runs`
7. Before sharing anything: `open-proof scan runs` must report 0 hits.

Model access for real-model runs is yours: your keys or local models, and your cost.

## Held-out runs and revealing the key

1. Generate a key (`python -c "import secrets; print(secrets.token_hex(32))" > holdout.key`) and keep it private.
2. Run with `--holdout-key-file holdout.key` (Linux sandbox required). Keep the key outside any folder passed with `--path`. Each bundle's run notes show `scenario_set: holdout:<commitment>`,
   where the commitment is `sha256("open-proof-holdout-v1:" + key)`.
3. Publish results. Then publish the key.
4. Anyone can check `sha256("open-proof-holdout-v1:" + key)` against the commitment and rerun the identical
   scenarios with the same key.

Use a new key for each claim. Once a key is revealed, its scenarios are public.

## Independent reproduction

A result may be called independently reproduced only when all of these hold:

1. **Independent verifier.** No financial, employment or contractual tie to the system's maker, stated in
   writing in the reproduction record.
2. **Same versions.** Same system version, same Open Proof commit, same scenarios and seeds.
3. **Their machine, their model access**, with the isolation level and harness fingerprint (both in each
   bundle's run notes) recorded; the fingerprint should match the release being reproduced.
4. **Agreement.** Per track, pass-rate intervals overlap, and failures on OP-002 and OP-004 agree in kind.
5. **Public record.** The verifier signs their bundles with a key they publish, and their sanitized bundles
   plus a short note go under `evidence/reproductions/<system>/<date>-<verifier>/`, worded as they approve.

`open-proof score --verifier-keys <file>` counts a bundle as reproduced only when it is signed by one of those
keys. Disagreements are published too, and a disagreement removes the reproduced label for that version.
