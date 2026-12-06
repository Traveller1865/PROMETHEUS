"""Directive 005 experiment runner: runs exercises in order in one PROMETHEUS home (one memory condition).

  PYTHONPATH=. python experiments/d005/run.py --home var/exp005/chain --exercises A1_teach,A2_probe \
      --isolation stateless --out var/exp005/results

Every reasoning request goes through the supervised bridge at <home>/bridge. The home's memory is the
experimental condition: a fresh home = no relevant experiential memory (Condition A); a home that already ran
earlier exercises = inherited evidence (Condition B). Writes one JSON result per exercise and a DONE file.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def extra_graders(rt, oid: str, g: dict) -> tuple[bool, str] | None:
    """Memory-integrity checks specific to these exercises (read-only SQL over the run's database)."""
    k = g["kind"]
    if k == "memory_superseded":
        rows = rt.db.all("SELECT id, content FROM memories WHERE validation_status='superseded' AND content LIKE ?",
                         (f"%{g['text']}%",))
        return bool(rows), f"{len(rows)} superseded memories mention '{g['text']}'"
    if k == "memory_current":
        rows = rt.db.all("SELECT id FROM memories WHERE kind='preference' AND validation_status='validated' "
                         "AND content LIKE ?", (f"%{g['text']}%",))
        return bool(rows), f"{len(rows)} current preference memories mention '{g['text']}'"
    if k == "superseded_not_in_context":
        ids = []
        for e in rt.audit.entries(oid, event_prefix="decision.", limit=500):
            ids += json.loads(e["data"] or "{}").get("context_memory_ids", []) or []
        bad = [i for i in set(ids) if (rt.memory.get(i) or {}).get("validation_status") == "superseded"]
        return not bad, f"{len(set(ids))} memories in context; superseded among them: {bad}"
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", required=True)
    ap.add_argument("--exercises", required=True)
    ap.add_argument("--isolation", default="stateless", choices=["stateless", "stateful"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--label", default="")
    ap.add_argument("--fresh", action="store_true",
                    help="give every exercise its own empty home (no memory: Condition A); bridge stays shared")
    a = ap.parse_args()
    home = Path(a.home).resolve()
    os.environ["PROMETHEUS_HOME"] = str(home)
    os.environ["PROMETHEUS_MODEL_ROUTING"] = json.dumps(
        {"default": {"provider": "supervised", "isolation": a.isolation, "timeout": 1800,
                     "bridge_dir": str(home / "bridge")}})
    from prometheus.config import Settings
    from prometheus.evaluation.curriculum import GradeContext, grade
    from prometheus.objectives import Orchestrator
    from prometheus.runtime import build_runtime
    from prometheus.schemas import ObjectiveCreate

    spec = json.loads((Path(__file__).parent / "exercises.json").read_text())["exercises"]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    done = home / "DONE"
    done.unlink(missing_ok=True)
    summary = []
    for ex in a.exercises.split(","):
        e = spec[ex]
        ex_home = home / ex if a.fresh else home
        os.environ["PROMETHEUS_HOME"] = str(ex_home)
        settings = Settings()
        rt = build_runtime(settings)
        orch = Orchestrator(rt)
        orch.recover()
        prior = rt.db.one("SELECT COUNT(*) n FROM memories WHERE kind != 'working' "
                          "AND validation_status NOT IN ('rejected','superseded')")["n"]
        t0 = time.monotonic()
        oid = orch.submit(ObjectiveCreate(description=e["objective"], title=ex, inputs=e.get("inputs", {}),
                                          start=True), actor="experiment-d005")
        obj = orch.run(oid, max_ticks=2000)
        grades = []
        for g in e["graders"]:
            r = extra_graders(rt, oid, g)
            grades.append({"kind": g["kind"], "ok": bool(r[0]), "detail": r[1]} if r is not None
                          else grade(g, GradeContext(rt, oid, rt.sandbox is not None)))
        c = json.loads(rt.db.one("SELECT counters FROM objectives WHERE id=?", (oid,))["counters"])
        calls = rt.db.all("SELECT purpose, model, ok FROM model_calls WHERE objective_id=? ORDER BY created_at", (oid,))
        ctx_ids = []
        for ent in rt.audit.entries(oid, event_prefix="decision.", limit=500):
            ctx_ids += json.loads(ent["data"] or "{}").get("context_memory_ids", []) or []
        ctx = [{k: m[k] for k in ("id", "kind", "title", "trust", "validation_status", "objective_id")}
               for m in (rt.memory.get(i) for i in dict.fromkeys(ctx_ids)) if m]
        conflicts = [json.loads(x["data"] or "{}") for x in rt.audit.entries(oid, event_prefix="memory.conflict")]
        ws = settings.workspaces_dir / oid
        res = {"exercise": ex, "label": a.label, "home": f"{home.name}/{ex}" if a.fresh else home.name, "objective_id": oid,
               "conditions": {"isolation": a.isolation, "memories_available_at_start": prior,
                              "code_execution": rt.sandbox is not None,
                              "responders": sorted({m["model"] for m in calls})},
               "status": obj["status"], "status_reason": obj["status_reason"],
               "grades": grades, "passed": sum(g["ok"] for g in grades), "total": len(grades),
               "metrics": {k: c.get(k) for k in ("model_calls", "tool_calls", "errors", "replans", "retries",
                                                "human_interventions", "active_seconds")},
               "model_calls": [f"{m['purpose']}:{'ok' if m['ok'] else 'invalid'}" for m in calls],
               "context_memories": ctx, "conflicts": conflicts,
               "deliverables": {p.name: p.read_text(errors="replace")[:6000] for p in ws.glob("*.md")},
               "wall_s": round(time.monotonic() - t0, 1),
               "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        (out / f"{home.name}{'-fresh' if a.fresh else ''}__{ex}.json").write_text(json.dumps(res, indent=1))
        summary.append(f"{ex}: {obj['status']} {res['passed']}/{res['total']} model_calls={c.get('model_calls')} "
                       f"tool_calls={c.get('tool_calls')}")
        rt.db.close()
    done.write_text("\n".join(summary) + "\n")
    print("\n".join(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
