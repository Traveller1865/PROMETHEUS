"""Host-side independent verification of a benchmark run (Level 0, protected).

Threat model: when a CODE patch is evaluated, the candidate's code runs the benchmark inside the sandbox, in
the same process as the harness. Anything computed there (status counters, the aggregate, even the printed
result) can be forged by a deliberately adversarial patch. Red-team tests showed exactly that before this module
existed (tests/protected/test_evaluation_integrity.py).

Therefore the AUTHORITATIVE verdict is computed here, by trusted (live-tree) code, outside the sandbox:
  * the suite and its ground-truth graders are read from the live, sealed suite file - never from the candidate;
  * the run's database is opened READ-ONLY (immutable) only to find each case's objective and final status;
  * graders inspect the produced artifacts (symlinks ignored); code artifacts are executed only in the sandbox
    on held-out inputs.
What remains forgeable by an adversarial candidate: efficiency metrics (model calls, tokens) and the recorded
status. Pass/fail requires the expected artifacts to actually be correct; efficiency numbers are labelled
"candidate-reported". Human review of the diff remains required for promotion.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .curriculum import GradeContext, grade


def _objectives(db_path: Path) -> list[dict]:
    if not db_path.is_file() or db_path.is_symlink():
        return []
    con = sqlite3.connect(f"file:{db_path}?mode=ro&immutable=1", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(
            "SELECT id, description, status, status_reason FROM objectives ORDER BY created_at")]
    except sqlite3.Error:
        return []
    finally:
        con.close()


def verify_suite(suite: dict, home: Path, sandbox=None, scratch_dir: Path | None = None) -> dict:
    """Grade every case of `suite` against the artifacts a run left in `home`. Fail-closed: a missing objective,
    workspace or database means the case is not verified."""
    home = Path(home)
    objs = _objectives(home / "prometheus.db")
    used: set[str] = set()
    cases = []
    for case in suite["cases"]:
        obj = next((o for o in objs if o["description"] == case["description"] and o["id"] not in used), None)
        graders = case.get("graders", [])
        if obj is None:
            cases.append({"case": case["id"], "verified": False, "status": None, "grades": [],
                          "detail": "no objective found for this case (run missing or tampered)"})
            continue
        used.add(obj["id"])
        ws = home / "workspaces" / obj["id"]
        if ws.is_symlink() or not ws.resolve().is_relative_to(home.resolve()):
            cases.append({"case": case["id"], "verified": False, "status": obj["status"], "grades": [],
                          "detail": "workspace is a symlink or outside the run directory"})
            continue
        ws.mkdir(parents=True, exist_ok=True) if not ws.exists() else None
        gc = GradeContext(None, obj["id"], sandbox is not None, ws=ws, obj=obj, sandbox=sandbox,
                          scratch_dir=scratch_dir or home / "grader_tmp")
        grades = [grade({"kind": "status", "expect": case["expect_status"]}, gc)] + [grade(g, gc) for g in graders]
        cases.append({"case": case["id"], "status": obj["status"], "grades": grades,
                      "verified": all(x["ok"] for x in grades), "independent_graders": len(graders)})
    n = len(cases)
    return {"cases": cases, "verified_success_rate": round(sum(c["verified"] for c in cases) / n, 4) if n else 0.0,
            "coverage": round(sum(1 for c in suite["cases"] if c.get("graders")) / n, 4) if n else 0.0}


def load_suite(path: Path) -> dict:
    return json.loads(Path(path).read_text())
