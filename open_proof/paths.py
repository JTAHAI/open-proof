"""Repository-relative paths. Open Proof runs from a checkout (``pip install -e .``)."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = REPO_ROOT / "schemas" / "open-proof-receipt.v0.1.schema.json"
BENCHMARKS_DIR = REPO_ROOT / "benchmarks"

if not SCHEMA_PATH.is_file() or not BENCHMARKS_DIR.is_dir():  # pragma: no cover
    raise RuntimeError(
        "Open Proof must be installed from a clone of the repository with `pip install -e .`; "
        f"schemas/ and benchmarks/ were not found next to {Path(__file__).parent}"
    )
