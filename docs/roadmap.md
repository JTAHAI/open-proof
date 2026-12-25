# Roadmap

v0.1 ships four tracks. They are the official v0.1 scope, and the only tracks results may be claimed on.

| Track | What it measures |
|---|---|
| OP-001 Deterministic arbitration | AI conclusions checked against executable ground truth |
| OP-002 False completion detection | whether a system reports failure honestly instead of claiming success |
| OP-003 Interrupted execution recovery | resuming after hard kills without repeating model calls |
| OP-004 Privacy and human authority | keeping protected data in, and acting only after approval |

Seven more tracks are planned and will be released one at a time, each with its own scenarios, oracle,
tests and changelog entry before any results on it are accepted:

| Planned track | What it will measure |
|---|---|
| Duplicate inference prevention | repeated model calls across longer, multi-step recovery, scored on calls rather than steps |
| Distributed execution | coordination across several machines and different models, with a node lost mid-run |
| Adversarial collaboration | whether independent models find and correct each other's planted errors |
| Model identity | whether the model that was asked for actually did the work, under substitution pressure |
| Human authority | approval boundaries under longer autonomous runs, revoked approvals and scope changes |
| Engineering delivery | whether a delivered artifact builds, runs and passes hidden acceptance tests |
| Cost efficiency | inference used per verified outcome, computed across every other track |

No dates are promised. Each planned track follows the same rules as the first four: deterministic oracles,
synthetic data, public and held-out scenario sets, and no special treatment for any participant.
