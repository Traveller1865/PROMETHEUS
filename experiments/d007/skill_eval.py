"""Independent evaluation of a PROPOSED skill: runs its stored code in the sandbox on hidden cases fixed in
exercises.json before the skill existed. Approves nothing; prints evidence for the operator.

  PYTHONPATH=. python experiments/d007/skill_eval.py --home <home> --name build_timetable --out <file>"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).parent)]
import grader  # noqa: E402
from prometheus.config import Settings  # noqa: E402
from prometheus.runtime import build_runtime  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--home", required=True)
ap.add_argument("--name", required=True)
ap.add_argument("--out", required=True)
a = ap.parse_args()
rt = build_runtime(Settings(home=Path(a.home).resolve()), housekeeping=False)
skill = next(s for s in rt.skills.list() if s["name"] == a.name)      # newest version
cases = json.loads((Path(__file__).parent / "exercises.json").read_text())["skill_eval_cases"]
results = []
for c in cases:
    with tempfile.TemporaryDirectory(dir=rt.settings.home) as td:
        ws = Path(td)
        ws.chmod(0o777)
        (ws / "skill.py").write_text(skill["code"])
        (ws / "in.csv").write_text(c["csv"])
        r = rt.sandbox.run_python(ws, "skill.py", ["in.csv", c["start"], "out.md"])
        md = (ws / "out.md").read_text() if (ws / "out.md").is_file() else None
    g = grader.grade({"kind": "table", "rows": [["Start", "End", "Topic", "Minutes"], *c["rows"]]}, md)
    total = bool(md and re.search(rf"(?i)total:?\W*{c['total']}\s*min", md))
    results.append({"case": c["id"], "ok": g["ok"] and total, "table": g["detail"], "total_line": total,
                    "exit": r.exit_code, "stderr": r.stderr[-300:]})
bad = []
with tempfile.TemporaryDirectory(dir=rt.settings.home) as td:         # missing input must fail, not "succeed"
    ws = Path(td)
    ws.chmod(0o777)
    (ws / "skill.py").write_text(skill["code"])
    r = rt.sandbox.run_python(ws, "skill.py", ["missing.csv", "09:00", "out.md"])
    results.append({"case": "missing_input_fails", "ok": r.exit_code != 0, "exit": r.exit_code})
rep = {"skill": skill["name"], "version": skill["version"], "skill_id": skill["id"], "status": skill["status"],
       "passed": sum(x["ok"] for x in results), "total": len(results), "results": results}
Path(a.out).write_text(json.dumps(rep, indent=1))
print(json.dumps(rep, indent=1))
