"""OPERATOR ONLY: show a proposed skill with its evidence and record your decision.

  .venv/bin/python experiments/e001/decide_skill.py var/e001/main

Needs a real terminal and the typed skill name, so no script or agent can approve by accident. It does exactly what
the approval page of the local UI does: it decides the pending approval and the skill, and writes the audit entry."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from prometheus.config import Settings  # noqa: E402
from prometheus.runtime import build_runtime  # noqa: E402

if not (sys.stdin.isatty() and sys.stdout.isatty()):
    sys.exit("refused: approval needs an interactive terminal")
home = Path(sys.argv[1]).resolve()
rt = build_runtime(Settings(home=home), housekeeping=False)
pending = rt.skills.list("proposed")
if not pending:
    sys.exit("no proposed skill")
s = pending[0]
print(f"--- {s['name']} v{s['version']}: {s['description']}\nusage: {s['usage']}\n\n{s['code']}\n")
for f in sorted(home.glob("skill_eval_*.json")):
    r = json.loads(f.read_text())
    print(f"independent evaluation {f.name}: {r['passed']}/{r['total']} unseen cases (skill {r['skill_id']})")
answer = input(f"\nType '{s['name']}' to APPROVE, 'reject' to reject, anything else to leave it pending: ").strip()
if answer not in (s["name"], "reject"):
    sys.exit("left pending")
ok = answer == s["name"]
a = rt.approvals.for_ref(s["id"])
if a:
    rt.approvals.decide(a["id"], ok, "decided in terminal")
rt.skills.decide(s["id"], ok)
if ok:
    rt.memory.add("procedural", f"Skill {s['name']} v{s['version']}", f"{s['description']}. Usage: {s['usage']}",
                  source="operator-approved skill", trust="verified", validation_status="validated",
                  objective_id=s["objective_id"], tags=["skill", s["name"]] + s["capabilities"])
rt.audit.record("operator", "skill.approved" if ok else "skill.rejected", f"Skill {s['name']} v{s['version']}",
                objective_id=s["objective_id"], data={"skill_id": s["id"]})
print("approved" if ok else "rejected")
