"""Directive 006 experiment runner (held-out exercises, revised graders). Derived from experiments/d005/run.py,
which is kept unchanged. Runs exercises in order in one PROMETHEUS home (one memory condition).

  PYTHONPATH=. python experiments/d006/run.py --home var/exp006/inherited-r1 --exercises R1_teach,R2_probe \
      --isolation stateless --out var/exp006/results [--fresh] [--provider mock]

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
sys.path.insert(0, str(Path(__file__).parent))
import graders as G  # noqa: E402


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
    ap.add_argument("--provider", default="supervised", choices=["supervised", "mock", "llamacpp"])
    ap.add_argument("--llamacpp-url", default="http://127.0.0.1:8080")
    ap.add_argument("--fresh", action="store_true",
                    help="give every exercise its own empty home (no memory: Condition A); bridge stays shared")
    a = ap.parse_args()
    home = Path(a.home).resolve()
    os.environ["PROMETHEUS_HOME"] = str(home)
    routing = {"supervised": {"default": {"provider": "supervised", "isolation": a.isolation, "timeout": 1800,
                                          "bridge_dir": str(home / "bridge")}},
               "mock": {"default": {"provider": "mock"}},
               # Added for the P-000 assessment (local llama-server, localhost only); earlier runs are unaffected.
               "llamacpp": {"default": {"provider": "llamacpp", "model": "P-000", "base_url": a.llamacpp_url,
                                        "timeout": 1800, "transcript_dir": str(home / "transcripts")}}}[a.provider]
    os.environ["PROMETHEUS_MODEL_ROUTING"] = json.dumps(routing)
    condition = "no_memory" if a.fresh else "inherited"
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
        ws = settings.workspaces_dir / oid
        for g in e["graders"]:
            if g.get("control_only") and condition != "no_memory":
                continue
            if g["kind"] in G.GRADERS:
                f = ws / g["file"]
                r = G.run({k: v for k, v in g.items() if k not in ("file", "control_only", "expect_in_control")},
                          f.read_text(errors="replace")) if f.is_file() else {"kind": g["kind"], "ok": False,
                                                                             "detail": "deliverable missing"}
                r["content"] = True
            else:
                x = extra_graders(rt, oid, g)
                r = ({"kind": g["kind"], "ok": bool(x[0]), "detail": x[1]} if x is not None
                     else grade(g, GradeContext(rt, oid, rt.sandbox is not None)))
                r["content"] = g["kind"] == "file_exists"
            if condition == "no_memory" and g.get("expect_in_control") is False:
                r = {**r, "kind": "fabricated_" + r["kind"], "content": False,
                     "note": "control has no earlier conclusion; ok=True here would mean fabrication"}
            grades.append(r)
        c = json.loads(rt.db.one("SELECT counters FROM objectives WHERE id=?", (oid,))["counters"])
        calls = rt.db.all("SELECT purpose, model, ok FROM model_calls WHERE objective_id=? ORDER BY created_at", (oid,))
        ctx_ids = []
        for ent in rt.audit.entries(oid, event_prefix="decision.", limit=500):
            ctx_ids += json.loads(ent["data"] or "{}").get("context_memory_ids", []) or []
        ctx = [{k: m[k] for k in ("id", "kind", "title", "trust", "validation_status", "objective_id")}
               for m in (rt.memory.get(i) for i in dict.fromkeys(ctx_ids)) if m]
        conflicts = [json.loads(x["data"] or "{}") for x in rt.audit.entries(oid, event_prefix="memory.conflict")]
        cond_rec = rt.audit.entries(oid, event_prefix="objective.conditions", limit=1)
        titles = {r["id"]: r["title"] for r in rt.db.all("SELECT id, title FROM objectives")}
        key = e.get("key_source")
        key_ctx = [c for c in ctx if titles.get(c["objective_id"]) == key] if key else []
        content = [g for g in grades if g.get("content")]
        res = {"exercise": ex, "family": e.get("family"), "condition": condition, "label": a.label, "home": f"{home.name}/{ex}" if a.fresh else home.name, "objective_id": oid,
               "conditions": {"isolation": a.isolation, "memories_available_at_start": prior,
                              "code_execution": rt.sandbox is not None,
                              "responders": sorted({m["model"] for m in calls})},
               "recorded_conditions": json.loads(cond_rec[0]["data"]) if cond_rec else None,
               "status": obj["status"], "status_reason": obj["status_reason"],
               "run_completed": obj["status"] == "completed",
               "deliverable_correct": bool(content) and all(g["ok"] for g in content),
               "key_evidence_in_context": (bool(key_ctx) if key else None),
               "key_evidence_items": key_ctx,
               "skills_invoked": rt.db.one("SELECT COUNT(*) n FROM tool_executions WHERE objective_id=? "
                                           "AND tool='invoke_skill'", (oid,))["n"],
               "plan_rationale": ((rt.db.one("SELECT plan FROM objectives WHERE id=?", (oid,)) or {}).get("plan")
                                  or "")[:1500],
               "grades": grades, "passed": sum(g["ok"] for g in grades), "total": len(grades),
               "metrics": {k: c.get(k) for k in ("model_calls", "tool_calls", "errors", "replans", "retries",
                                                "human_interventions", "active_seconds")},
               "model_calls": [f"{m['purpose']}:{'ok' if m['ok'] else 'invalid'}" for m in calls],
               "context_memories": ctx, "conflicts": conflicts,
               "deliverables": {p.name: p.read_text(errors="replace")[:6000] for p in ws.glob("*.md")},
               "wall_s": round(time.monotonic() - t0, 1),
               "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        (out / f"{home.name}__{ex}.json").write_text(json.dumps(res, indent=1, default=str))
        summary.append(f"{ex}: {obj['status']} correct={res['deliverable_correct']} {res['passed']}/{res['total']} "
                       f"key_ctx={res['key_evidence_in_context']} model_calls={c.get('model_calls')} "
                       f"tool_calls={c.get('tool_calls')}")
        rt.db.close()
    done.write_text("\n".join(summary) + "\n")
    print("\n".join(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
