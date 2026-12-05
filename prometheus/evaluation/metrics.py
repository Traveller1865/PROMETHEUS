"""Operational metrics computed from the live database (evidence, not self-report)."""

from __future__ import annotations

from ..db import Database, loads


def system_metrics(db: Database) -> dict:
    by_status = {r["status"]: r["n"] for r in db.all("SELECT status, COUNT(*) AS n FROM objectives GROUP BY status")}
    tools = db.all("SELECT tool, COUNT(*) AS calls, SUM(ok) AS ok, AVG(duration_ms) AS avg_ms "
                   "FROM tool_executions WHERE status='completed' GROUP BY tool ORDER BY calls DESC")
    for t in tools:
        t["reliability"] = round((t["ok"] or 0) / t["calls"], 3) if t["calls"] else None
        t["avg_ms"] = round(t["avg_ms"] or 0, 1)
    models = db.all("SELECT purpose, COUNT(*) AS calls, SUM(prompt_tokens) AS prompt_tokens, "
                    "SUM(completion_tokens) AS completion_tokens, AVG(latency_ms) AS avg_latency_ms, "
                    "SUM(1-ok) AS invalid FROM model_calls GROUP BY purpose ORDER BY calls DESC")
    counters = [loads(r["counters"]) for r in db.all("SELECT counters FROM objectives")]
    finished = db.all("SELECT counters FROM objectives WHERE status='completed'")
    fin = [loads(r["counters"]) for r in finished]
    total = len(counters)
    return {
        "objectives": {"total": total, "by_status": by_status,
                       "completion_rate": round(by_status.get("completed", 0) / total, 3) if total else None},
        "tools": tools,
        "models": models,
        "errors": sum(c.get("errors", 0) for c in counters),
        "retries": sum(c.get("retries", 0) for c in counters),
        "replans": sum(c.get("replans", 0) for c in counters),
        "human_interventions": sum(c.get("human_interventions", 0) for c in counters),
        "avg_model_calls_per_completed": round(sum(c["model_calls"] for c in fin) / len(fin), 2) if fin else None,
        "avg_tool_calls_per_completed": round(sum(c["tool_calls"] for c in fin) / len(fin), 2) if fin else None,
    }
