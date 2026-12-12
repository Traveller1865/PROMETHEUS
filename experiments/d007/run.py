"""Directive 007 objective runner: P-000 only, local, no bridge, no Claude.

  PYTHONPATH=. python experiments/d007/run.py --exercises H1,H2 --arm optimized --out var/d007/results
Arms:
  baseline   default.json workflow, constraints not enforced (the system as it was for the first P-000 objective)
  optimized  local.json workflow, deterministic constraints enforced
Every exercise gets a fresh home unless --home names one to continue in. Grades come from grader.py only.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).parent)]
import grader  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--exercises", required=True)
    ap.add_argument("--arm", choices=["baseline", "optimized"], required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--home")
    ap.add_argument("--tag", default="")
    ap.add_argument("--no-skill", action="store_true", help="withhold invoke_skill (comparison condition)")
    a = ap.parse_args()
    data = json.loads((Path(__file__).parent / "exercises.json").read_text())
    spec = {**data["exercises"], **data["skill"]}
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    from prometheus.config import Settings
    from prometheus.objectives import Orchestrator
    from prometheus.runtime import build_runtime
    from prometheus.schemas import ObjectiveCreate
    for ex in a.exercises.split(","):
        e = spec[ex]
        home = Path(a.home).resolve() if a.home else ROOT / f"var/d007/homes/{ex}-{a.arm}{a.tag}"
        if not a.home and home.exists():
            raise SystemExit(f"{home} exists; results are never overwritten")
        routing = {"default": {"provider": "llamacpp", "model": "P-000", "timeout": 900, "check_context": True,
                               "max_tokens": 3072, "api_key_file": "~/prometheus-runtime/run/api.key",
                               "resource_limits": {}, "transcript_dir": str(home / "transcripts")}}
        os.environ["PROMETHEUS_MODEL_ROUTING"] = json.dumps(routing)
        os.environ["PROMETHEUS_WORKFLOW"] = "default" if a.arm == "baseline" else "local"
        rt = build_runtime(Settings(home=home))
        assert rt.integrity_ok, rt.integrity_problems
        orch = Orchestrator(rt, enforce_constraints=a.arm == "optimized")
        tools = None
        if a.no_skill:
            tools = [t for t in rt.governor.allowed_tools(None) if t != "invoke_skill"]
        t0 = time.monotonic()
        oid = orch.submit(ObjectiveCreate(description=e["objective"], title=ex, inputs=e.get("inputs", {}),
                                          authorized_capabilities=tools), actor="experiment-d007")
        obj = orch.run(oid)
        f = rt.workspace(oid) / e["file"] if e.get("file") else None
        text = f.read_text() if f and f.is_file() else None
        grades = [grader.grade(g, text) for g in e.get("mandatory", [])]
        calls = rt.db.all("SELECT purpose, provider, prompt_tokens, completion_tokens, latency_ms, ok, note FROM model_calls "
                          "WHERE objective_id=? ORDER BY created_at", (oid,))
        timings = [json.loads(p.read_text()).get("response", {}).get("timings", {})
                   for p in sorted((home / "transcripts").glob("*.json"))]
        ok, problems = rt.audit.verify_chain() if hasattr(rt.audit, "verify_chain") else (None, None)
        res = {"exercise": ex, "arm": a.arm, "tag": a.tag, "status": obj["status"], "status_reason": obj["status_reason"],
               "grades": grades, "all_mandatory_ok": bool(grades) and all(g["ok"] for g in grades),
               "providers": sorted({c["provider"] for c in calls}), "bridge_used": (home / "bridge").exists(),
               "model_calls": calls, "cached_tokens": sum(t.get("cache_n", 0) for t in timings),
               "prompt_tokens": sum(c["prompt_tokens"] for c in calls),
               "output_tokens": sum(c["completion_tokens"] for c in calls),
               "counters": obj["counters"], "evaluation": obj["evaluation"], "objective_id": oid, "home": str(home),
               "audit_chain_ok": ok, "skills_invoked": rt.db.one(
                   "SELECT COUNT(*) n FROM tool_executions WHERE objective_id=? AND tool='invoke_skill'", (oid,))["n"],
               "wall_s": round(time.monotonic() - t0, 1), "deliverable": text}
        (out / f"{ex}-{a.arm}{a.tag}.json").write_text(json.dumps(res, indent=1, default=str))
        print(f"{ex} {a.arm}{a.tag}: {obj['status']} mandatory={[g['ok'] for g in grades]} calls="
              f"{[c['purpose'] for c in calls]} prompt={res['prompt_tokens']} cached={res['cached_tokens']} "
              f"out={res['output_tokens']} wall={res['wall_s']}s reason={(obj['status_reason'] or '')[:200]}", flush=True)
        rt.db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
