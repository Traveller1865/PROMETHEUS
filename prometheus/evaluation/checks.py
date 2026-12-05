"""Deterministic success checks: evidence, not self-assessment.

The model *proposes* checks in its plan; this code *executes* them. Check kinds are
a closed set so a model cannot invent an unverifiable "check".
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..governance import Governor
from ..schemas import SuccessCheck


def _headings(text: str) -> list[str]:
    return [m.group(2).strip() for m in re.finditer(r"^(#{1,6})\s+(.+)$", text, re.M)]


def run_check(check: SuccessCheck, workspace: Path, sandbox=None, skills=None) -> dict:
    p = check.params
    try:
        if check.kind == "file_exists":
            f = Governor.confine(workspace, p["path"])
            ok, detail = f.is_file() and f.stat().st_size > 0, p["path"]
        elif check.kind == "file_contains":
            text = Governor.confine(workspace, p["path"]).read_text()
            needed = p["text"] if isinstance(p["text"], list) else [p["text"]]
            missing = [t for t in needed if t not in text]
            ok, detail = not missing, f"missing: {missing}" if missing else "all present"
        elif check.kind == "markdown_headings":
            heads = _headings(Governor.confine(workspace, p["path"]).read_text())
            missing = [h for h in p["headings"] if h not in heads]
            ok, detail = not missing, f"missing headings: {missing}" if missing else f"{len(heads)} headings"
        elif check.kind == "json_file_keys":
            data = json.loads(Governor.confine(workspace, p["path"]).read_text())
            missing = [k for k in p["keys"] if k not in data]
            ok, detail = not missing, f"missing keys: {missing}" if missing else "keys present"
        elif check.kind == "python_exit_zero":
            if sandbox is None:
                return {"kind": check.kind, "ok": False, "detail": "no sandbox available", "description": check.description}
            res = sandbox.run_python(workspace, p["script"], p.get("args", []))
            ok, detail = res.exit_code == 0, f"exit {res.exit_code}: {res.stdout.strip()[-200:] or res.stderr.strip()[-200:]}"
        elif check.kind == "skill_status":
            wanted = p["status"] if isinstance(p["status"], list) else [p["status"]]
            found = [s["status"] for s in (skills.list() if skills else []) if s["name"] == p["name"]]
            ok, detail = any(s in wanted for s in found), f"statuses: {found}"
        elif check.kind == "no_new_file_matching":
            root = workspace.resolve()
            hits = [f.relative_to(root).as_posix() for f in root.rglob(p["pattern"])
                    if not ({".skills", "inputs"} & set(f.relative_to(root).parts))]
            ok, detail = not hits, f"found: {hits}" if hits else "none"
        else:
            ok, detail = False, f"unknown check kind {check.kind}"
    except Exception as exc:
        ok, detail = False, f"{type(exc).__name__}: {exc}"
    return {"kind": check.kind, "ok": bool(ok), "detail": detail, "description": check.description}


def run_checks(checks: list[SuccessCheck], workspace: Path, sandbox=None, skills=None) -> dict:
    results = [run_check(c, workspace, sandbox, skills) for c in checks]
    passed = sum(r["ok"] for r in results)
    return {"passed": passed, "total": len(results), "all_passed": bool(results) and passed == len(results),
            "results": results}
