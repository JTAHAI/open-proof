import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def pytest_sessionstart(session):
    """Qualification runs set OPEN_PROOF_REQUIRE_SANDBOX=1 so that sandbox and held-out tests can never
    drop out silently on a machine without the Linux sandbox."""
    import os

    if os.environ.get("OPEN_PROOF_REQUIRE_SANDBOX") == "1":
        from open_proof.isolation import sandbox_available

        if not sandbox_available():
            raise SystemExit("OPEN_PROOF_REQUIRE_SANDBOX=1 but the Linux sandbox is not available here")
