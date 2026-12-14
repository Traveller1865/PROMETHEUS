"""E001 phase runner. P-000 supplies all reasoning; nothing here hints at a solution.

  PYTHONPATH=. python experiments/e001/run.py --phase A --home var/e001/main
  ... --phase B --home var/e001/main          reflection and acquisition, in the same home
  ... --phase D --home var/e001/control-D     matched control: a fresh home
  ... --phase D --home var/e001/main          transfer (only after operator approval)"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).parent)]
import grade  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--phase", choices=["A", "A2", "B", "D"], required=True)
ap.add_argument("--home", required=True)
ap.add_argument("--attempt", default="1")
ap.add_argument("--revision", help="file with the Phase C findings (names and behaviour only) for the one allowed revision")
ap.add_argument("--assistance", type=int, choices=[1, 2, 3], default=1, help="Phase B only; see assistance.json")
a = ap.parse_args()
phases = json.loads((Path(__file__).parent / "spec.json").read_text())["phases"]
home = Path(a.home).resolve()
if a.phase == "A2":                       # see addendum.json
    first = json.loads((ROOT / f"var/e001/results/A-{home.name}-1.json").read_text())["files"]["stock_report.md"]
    phases["A2"] = phases["A"] | {"objective": json.loads((Path(__file__).parent / "addendum.json").read_text())["A2"]["objective"],
                                  "inputs": phases["A"]["inputs"] | {"stock_report.md": first}}
p = phases[a.phase]
os.environ["PROMETHEUS_WORKFLOW"] = "local"
os.environ["PROMETHEUS_MODEL_ROUTING"] = json.dumps({"default": {
    "provider": "llamacpp", "model": "P-000", "timeout": 900, "check_context": True, "max_tokens": 3072,
    "api_key_file": "~/prometheus-runtime/run/api.key", "resource_limits": {}, "transcript_dir": str(home / "transcripts")}})
from prometheus.config import Settings  # noqa: E402
from prometheus.objectives import Orchestrator  # noqa: E402
from prometheus.runtime import build_runtime  # noqa: E402
from prometheus.schemas import ObjectiveCreate  # noqa: E402

rt = build_runtime(Settings(home=home))
assert rt.integrity_ok, rt.integrity_problems
orch = Orchestrator(rt)
before = {s["id"] for s in rt.skills.list()}
text = p["objective"]
levels = json.loads((Path(__file__).parent / "assistance.json").read_text())
if a.phase == "B" and a.assistance > 1:
    text = levels["levels"][str(a.assistance)]["text"]
if a.revision:
    text = Path(a.revision).read_text().strip()
t0 = time.monotonic()
oid = orch.submit(ObjectiveCreate(description=text, title=f"E001-{a.phase}", inputs=p.get("inputs", {})), actor="experiment-e001")
obj = orch.run(oid)
ws = rt.workspace(oid)
calls = rt.db.all("SELECT purpose, provider, prompt_tokens, completion_tokens, latency_ms, ok FROM model_calls "
                  "WHERE objective_id=? ORDER BY created_at", (oid,))
execs = rt.db.all("SELECT tool, ok, error FROM tool_executions WHERE objective_id=? ORDER BY started_at", (oid,))
level = {"A": 0, "A2": 1, "B": a.assistance}.get(a.phase)
out = {"phase": a.phase, "attempt": a.attempt, "assistance_level": level, "assistance_label": levels["labels"].get(str(level)),
       "evaluator_feedback_given": bool(a.revision), "objective_text": text, "home": home.name, "objective_id": oid, "status": obj["status"],
       "status_reason": obj["status_reason"], "wall_s": round(time.monotonic() - t0, 1),
       "approved_skills_at_start": [s["name"] for s in rt.skills.list("approved")],
       "grade": grade.report((ws / p["file"]).read_text() if (ws / p["file"]).is_file() else None, p["expected"], p["agree"])
       if p.get("file") else None,
       "new_skills": [{k: s[k] for k in ("id", "name", "version", "description", "usage", "capabilities", "limitations", "status")}
                      for s in rt.skills.list() if s["id"] not in before],
       "skill_candidates_in_lessons": (obj["lessons"] or {}).get("skill_candidates"),
       "providers": sorted({c["provider"] for c in calls}), "calls": [c["purpose"] for c in calls],
       "prompt_tokens": sum(c["prompt_tokens"] for c in calls), "output_tokens": sum(c["completion_tokens"] for c in calls),
       "tools": [(e["tool"], bool(e["ok"]), (e["error"] or "")[:200]) for e in execs],
       "evaluation": obj["evaluation"], "counters": obj["counters"], "audit_chain_ok": rt.audit.verify()[0],
       "files": {f.relative_to(ws).as_posix(): f.read_text(errors="replace")[:8000] for f in sorted(ws.rglob("*"))
                 if f.is_file() and f.suffix in (".md", ".py", ".json") and "inputs" not in f.parts}}
res = ROOT / "var/e001/results"
res.mkdir(parents=True, exist_ok=True)
dest = res / f"{a.phase}-{home.name}-{a.attempt}.json"
assert not dest.exists(), "results are never overwritten"
dest.write_text(json.dumps(out, indent=1, default=str))
print(json.dumps({k: v for k, v in out.items() if k not in ("files", "evaluation", "counters")}, indent=1, default=str))
