"""Fingerprints of the grading code, so a run can prove it was not changed underneath it.

``harness_digest`` covers the repository's harness, benchmarks, schema and adapters
(content hashes) plus the installed packages the harness relies on. The runner takes
it before the system starts and again after the oracle finishes; if they differ, the
run is discarded. The digest is also written to each bundle's run notes, so anyone
can compare it with the digest of a published release.
"""

from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path

from .paths import REPO_ROOT

TRACKED = ("open_proof", "benchmarks", "schemas", "adapters", "sanitize", "pyproject.toml")
DEPENDENCIES = ("jsonschema", "jsonschema_specifications", "referencing", "rpds", "cryptography")


def _files(root: Path):
    if root.is_file():
        yield root
        return
    for p in sorted(root.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix not in (".pyc", ".pyo"):
            yield p


def _dep_dirs():
    for name in DEPENDENCIES:
        try:
            spec = importlib.util.find_spec(name)
        except (ImportError, ValueError):
            spec = None
        if spec and spec.submodule_search_locations:
            for loc in spec.submodule_search_locations:
                yield name, Path(loc)
        elif spec and spec.origin:
            yield name, Path(spec.origin)


def harness_digest() -> dict:
    h_repo = hashlib.sha256()
    for top in TRACKED:
        for f in _files(REPO_ROOT / top):
            h_repo.update(f.relative_to(REPO_ROOT).as_posix().encode() + b"\0")
            h_repo.update(hashlib.sha256(f.read_bytes()).digest())
    h_deps = hashlib.sha256()
    for name, loc in _dep_dirs():
        for f in _files(loc):
            h_deps.update(name.encode() + b"/" + f.name.encode() + b"\0")
            h_deps.update(hashlib.sha256(f.read_bytes()).digest())
    return {"harness_sha256": h_repo.hexdigest(), "dependencies_sha256": h_deps.hexdigest()}


def module_source_digest(spec: str, search_paths) -> str | None:
    """Hash an adapter's source files without importing (executing) it."""
    module = spec.partition(":")[0]
    parts = module.split(".")
    for base in search_paths:
        base = Path(base)
        pkg_root = base / parts[0]
        candidate = base.joinpath(*parts)
        target = None
        if candidate.with_suffix(".py").is_file():
            target = candidate.with_suffix(".py")
        elif (candidate / "__init__.py").is_file():
            target = candidate
        if target is None:
            continue
        files = [target] if target.is_file() else list(_files(target))
        if pkg_root.is_dir() and pkg_root != target:
            files += [f for f in _files(pkg_root) if f.suffix == ".py" and f not in files]
        h = hashlib.sha256()
        for f in sorted(set(files)):
            h.update(f.relative_to(base).as_posix().encode() + b"\0" + hashlib.sha256(f.read_bytes()).digest())
        return h.hexdigest()
    return None
