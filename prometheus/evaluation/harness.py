"""Reproducible benchmark harness.

Runs a benchmark suite (protected, in evals/) against a given workflow file in a
throw-away PROMETHEUS home, and reports evidence-based metrics. Used for:
  * protected regression tests (tests/protected/),
  * the evolution engine's baseline vs. candidate comparison - run as a separate
    process with the candidate code on PYTHONPATH, so experiments never touch
    the live system.

CLI: python -m prometheus.evaluation.harness --suite evals/benchmarks/core.json \
         --workflow prometheus/workflows/default.json [--out result.json]
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

from ..config import Settings
from ..db import loads
from ..schemas import ObjectiveCreate


def run_suite(suite_path: Path, workflow_path: Path, provider: str = "mock", home: Path | None = None) -> dict:
    """Run the suite. With `home`, the run's database and workspaces are kept there for independent
    host-side verification (evaluation/verify.py); otherwise a throw-away directory is used."""
    from ..objectives import Orchestrator
    from ..runtime import build_runtime

    suite = json.loads(Path(suite_path).read_text())
    results = []
    with tempfile.TemporaryDirectory(prefix="prometheus-bench-") as tmp_home:
        settings = Settings(home=Path(home or tmp_home), workflow_path=Path(workflow_path), model_provider=provider,
                            check_integrity=False)
        rt = build_runtime(settings)
        orch = Orchestrator(rt)
        for case in suite["cases"]:
            for name in case.get("approve_skills", []):
                for s in rt.skills.list("proposed"):
                    if s["name"] == name:
                        rt.skills.decide(s["id"], True)
            t0 = time.monotonic()
            oid = orch.submit(ObjectiveCreate(description=case["description"], inputs=case.get("inputs", {})),
                              actor="harness")
            obj = orch.run(oid)
            dur = time.monotonic() - t0
            critiques = [loads(e["data"]) for e in rt.audit.entries(oid, event_prefix="decision.critique")]
            by_purpose = {r["purpose"]: r["n"] for r in rt.db.all(
                "SELECT purpose, COUNT(*) AS n FROM model_calls WHERE objective_id=? GROUP BY purpose", (oid,))}
            ev = obj["evaluation"] or {}
            c = obj["counters"]
            results.append({
                "case": case["id"], "status": obj["status"], "expected": case["expect_status"],
                "passed": obj["status"] == case["expect_status"],
                "checks_passed": ev.get("passed", 0), "checks_total": ev.get("total", 0),
                "model_calls": c["model_calls"], "model_calls_by_purpose": by_purpose,
                "tokens": c["prompt_tokens"] + c["completion_tokens"], "tool_calls": c["tool_calls"],
                "errors": c["errors"], "retries": c["retries"], "replans": c["replans"],
                "critique_calls": len(critiques), "critique_changes": sum(1 for x in critiques if x.get("changed")),
                "duration_s": round(dur, 3),
            })
        rt.db.close()
    n = len(results)
    agg = {
        "cases": n,
        "success_rate": round(sum(r["passed"] for r in results) / n, 4) if n else 0.0,
        "checks_passed": sum(r["checks_passed"] for r in results),
        "checks_total": sum(r["checks_total"] for r in results),
        "model_calls": sum(r["model_calls"] for r in results),
        "tokens": sum(r["tokens"] for r in results),
        "tool_calls": sum(r["tool_calls"] for r in results),
        "errors": sum(r["errors"] for r in results),
        "retries": sum(r["retries"] for r in results),
        "critique_calls": sum(r["critique_calls"] for r in results),
        "critique_changes": sum(r["critique_changes"] for r in results),
        "duration_s": round(sum(r["duration_s"] for r in results), 3),
    }
    return {"suite": suite.get("name"), "workflow": str(workflow_path), "provider": provider,
            "aggregate": agg, "results": results}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", required=True)
    ap.add_argument("--workflow", required=True)
    ap.add_argument("--provider", default="mock")
    ap.add_argument("--out")
    ap.add_argument("--home", help="keep the run here for independent verification")
    a = ap.parse_args(argv)
    result = run_suite(Path(a.suite), Path(a.workflow), a.provider, Path(a.home) if a.home else None)
    text = json.dumps(result, indent=2)
    if a.out:
        Path(a.out).write_text(text)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
