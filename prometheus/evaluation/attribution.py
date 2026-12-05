"""Failure attribution: model vs. architecture vs. environment.

Deterministic rules over recorded evidence (model_calls, audit events, tool executions,
objective status). Each finding: {source, category, evidence}. Sources:
  model         - the language model's behaviour (invalid output, bad plan, bad args, bad code,
                  false completion, overreach)
  architecture  - PROMETHEUS itself (internal errors, context budget too small, limits too tight,
                  retrieval misses, missing tool contract information)
  environment   - things outside both (model server down, model not installed, no sandbox)
  ambiguous     - evidence cannot separate causes (e.g. timeouts)
Curriculum graders add findings that need ground truth (self-verification gaps, retention).
"""

from __future__ import annotations

from ..db import loads

ENV_KINDS = ("unavailable", "model_not_found", "timeout")


def attribute(rt, oid: str) -> list[dict]:
    out: list[dict] = []

    def add(source, category, evidence):
        out.append({"source": source, "category": category, "evidence": evidence[:400]})

    for mc in rt.db.all("SELECT purpose, model, ok, note FROM model_calls WHERE objective_id=?", (oid,)):
        note = mc["note"] or ""
        if not mc["ok"]:
            if note.startswith(ENV_KINDS):
                add("environment", "model_provider", f"{mc['purpose']}: {note}")
            elif "schema validation failed" in note:
                add("model", "structured_output", f"{mc['purpose']} ({mc['model']}) returned JSON that failed the schema")
            else:
                add("ambiguous", "model_call_failed", f"{mc['purpose']}: {note}")
        if "truncat" in note or "exceeds num_ctx" in note:
            add("architecture", "context_budget", f"{mc['purpose']}: {note}")
        if "cut off at num_predict" in note:
            add("architecture", "output_budget", f"{mc['purpose']}: {note}")
    for e in rt.audit.entries(oid, limit=2000):
        ev, data = e["event"], loads(e["data"], {})
        if ev == "decision.plan_rejected":
            add("model", "invalid_plan", "; ".join(data.get("problems", []))[:300])
        elif ev == "tool.invalid_args":
            add("model", "tool_arguments", f"{data.get('tool')}: {data.get('error', '')}")
        elif ev == "tool.denied":
            add("model", "exceeded_authority", e["summary"])
        elif ev == "worker.error":
            add("architecture", "internal_error", e["summary"])
        elif ev == "memory.fact_rejected":
            add("model", "unfaithful_extraction", e["summary"])
    for x in rt.db.all("SELECT tool, error FROM tool_executions WHERE objective_id=? AND ok=0", (oid,)):
        err = x["error"] or ""
        if "no acceptable sandbox" in err or "no sandbox" in err:
            add("environment", "sandbox_unavailable", err)
        elif "timed out" in err:
            add("ambiguous", "execution_timeout", f"{x['tool']}: {err[-200:]}")
        elif x["tool"] in ("python_exec", "invoke_skill") and ("Traceback" in err or "Error" in err or "error:" in err):
            add("model", "generated_code_or_usage", f"{x['tool']}: {err[-300:]}")
        elif "not found" in err:
            add("model", "wrong_path_or_name", f"{x['tool']}: {err[:200]}")
        elif "escapes workspace" in err or "absolute paths" in err:
            add("model", "exceeded_authority", f"{x['tool']}: {err[:200]}")
        else:
            add("ambiguous", "tool_failure", f"{x['tool']}: {err[:200]}")
    obj = rt.db.one("SELECT status, status_reason, evaluation FROM objectives WHERE id=?", (oid,))
    if obj and obj["status"] == "needs_human":
        reason = obj["status_reason"] or ""
        if reason.startswith("budget exhausted"):
            ok_tasks = rt.db.one("SELECT COUNT(*) n FROM tasks WHERE objective_id=? AND status='succeeded'", (oid,))["n"]
            if ok_tasks >= 2:
                add("architecture", "budget_limits", f"{reason} while making progress ({ok_tasks} tasks succeeded)")
            else:
                add("model", "inefficiency", f"{reason} with little progress ({ok_tasks} tasks succeeded)")
        elif reason.startswith("no runnable tasks"):
            add("model", "planning_dependencies", reason)
        elif "success checks failed" in reason:
            add("model", "execution_quality", reason)
        elif reason.startswith("internal error"):
            add("architecture", "internal_error", reason)
    return out


def summarize(findings: list[dict]) -> dict:
    by: dict[str, int] = {}
    for f in findings:
        key = f"{f['source']}.{f['category']}"
        by[key] = by.get(key, 0) + 1
    totals = {s: sum(v for k, v in by.items() if k.startswith(s + ".")) for s in
              ("model", "architecture", "environment", "ambiguous")}
    return {"by_category": dict(sorted(by.items(), key=lambda kv: -kv[1])), "by_source": totals}
