# Evidence

Published receipt bundles go here, one folder per participant (`evidence/<participant>/`), whoever the
participant is. **Status: empty.** No bundles have been published.

Before a bundle is added:
1. `open-proof validate <bundle.json>` returns PASS or FAIL (never INVALID).
2. `open-proof scan <bundle folder>` reports zero hits.
3. Prompts and responses are not included; the inference ledger holds fingerprints only.
4. It stays labelled `first_party_only` until someone with no stake reproduces it (see `docs/reproduce.md`).
