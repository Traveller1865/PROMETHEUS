"""Integrity sealing of Level 0 (protected) files.

The operator seals the current protected files into config/protected_manifest.json.
At startup, and periodically at runtime, the system re-hashes them; any mismatch
engages the emergency stop. This detects tampering by sandboxed code or by an
experiment, and makes "the agent cannot modify its governance" checkable.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

MANIFEST_REL = "config/protected_manifest.json"
# Files/dirs sealed. The manifest itself is excluded (it cannot contain its own hash).
PROTECTED_ROOTS = ("config/governance.toml", "prometheus/governance", "prometheus/evaluation", "tests/protected", "evals")


def _iter_files(root: Path):
    for rel in PROTECTED_ROOTS:
        p = root / rel
        if p.is_file():
            yield p
        elif p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc":
                    yield f


def compute(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for f in _iter_files(root):
        out[f.relative_to(root).as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


def seal(root: Path) -> Path:
    manifest = root / MANIFEST_REL
    manifest.write_text(json.dumps({"files": compute(root)}, indent=2, sort_keys=True) + "\n")
    return manifest


def verify(root: Path) -> tuple[bool, list[str]]:
    """Return (ok, problems). A missing manifest is a problem."""
    manifest = root / MANIFEST_REL
    if not manifest.exists():
        return False, [f"{MANIFEST_REL} missing - run `python -m prometheus integrity --seal`"]
    sealed = json.loads(manifest.read_text())["files"]
    current = compute(root)
    problems = []
    for path, digest in sealed.items():
        if path not in current:
            problems.append(f"removed: {path}")
        elif current[path] != digest:
            problems.append(f"modified: {path}")
    for path in current:
        if path not in sealed:
            problems.append(f"added: {path}")
    return not problems, problems
