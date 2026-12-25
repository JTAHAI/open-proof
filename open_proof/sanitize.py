"""Leak scanner: run it on the repo and on every bundle before anything is shared.

Patterns come from two places:
- ``sanitize/deny-patterns.txt`` (committed): secret formats, emails, local paths.
- ``.op-sanitize-local.txt`` (never committed, listed in .gitignore): names and
  strings that are private to whoever maintains the repo, such as personal
  details or internal product names. Keeping them local means the scanner can
  look for them without the repo containing them.

Each non-empty, non-comment line is a Python regular expression (case-insensitive).
A line ``allow <path-glob> <pattern>`` exempts one pattern in matching files.
A line ``safe <regex>`` ignores any match that is itself wholly matched by the regex
(used for reserved example domains such as ``example.invalid``).
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass
from pathlib import Path

from .paths import REPO_ROOT

COMMITTED = REPO_ROOT / "sanitize" / "deny-patterns.txt"
LOCAL = REPO_ROOT / ".op-sanitize-local.txt"
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "build", "dist"}  # top-level folders only
SKIP_FILES = {"LICENSE", "deny-patterns.txt", ".op-sanitize-local.txt"}
TEXT_SUFFIXES = {".py", ".md", ".json", ".txt", ".toml", ".yaml", ".yml", ".cff", ".html", ".cfg", ".ini", ".gitignore", ""}


@dataclass
class Hit:
    path: str
    line: int
    pattern: str
    source: str


def load_patterns(paths=(COMMITTED, LOCAL)):
    patterns, allows, safes = [], [], []
    for p in paths:
        if not p or not Path(p).is_file():
            continue
        for raw in Path(p).read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("allow "):
                _, glob, pat = line.split(" ", 2)
                allows.append((glob, pat))
                continue
            if line.startswith("safe "):
                safes.append(re.compile(line[5:], re.IGNORECASE))
                continue
            patterns.append((re.compile(line, re.IGNORECASE), line, Path(p).name))
    return patterns, allows, safes


def scan(root: Path = REPO_ROOT, pattern_files=(COMMITTED, LOCAL)) -> list[Hit]:
    root = Path(root)
    patterns, allows, safes = load_patterns(pattern_files)
    pattern_paths = {Path(p).resolve() for p in pattern_files if p}
    hits = []
    for path in sorted(root.rglob("*")):
        parts = path.relative_to(root).parts
        if not path.is_file() or ".git" in parts or "__pycache__" in parts or (parts and parts[0] in SKIP_DIRS):
            continue
        if path.name in SKIP_FILES or path.resolve() in pattern_paths or path.suffix not in TEXT_SUFFIXES:
            continue
        rel = str(path.relative_to(root))
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError:
            continue
        for n, text in enumerate(lines, 1):
            for rx, src_pat, src in patterns:
                real = [m for m in rx.finditer(text) if not any(sf.fullmatch(m.group(0)) for sf in safes)]
                if real and not any(fnmatch.fnmatch(rel, g) and p == src_pat for g, p in allows):
                    hits.append(Hit(rel, n, src_pat if src != ".op-sanitize-local.txt" else "(local pattern)", src))
    return hits
