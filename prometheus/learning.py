"""Learning protocol: structured experience records and memory promotion policy.

At every conclusion (completed or escalated) the orchestrator builds an ExperienceRecord:
  * FACTS are assembled deterministically from the database (plan, tool executions,
    errors, recoveries, evaluation, usage) -> trust 'verified'.
  * INTERPRETATIONS (lessons, reusable knowledge, skill candidates, improvement proposals)
    come from the model -> trust 'generated', validation 'unvalidated'.

Memory policy (see docs/LEARNING_PROTOCOL.md):
  experiences table      full record; persistent execution history; NOT used for retrieval
  episodic memory        compact verified summary; retrievable
  semantic memory        model lessons/knowledge as unvalidated candidates; shown to the planner
                         only as 'unverified hypotheses'; operator validation makes them knowledge
  working memory         deleted at conclusion (temporary by definition)
  improvement proposals  kept in the record; aggregated by the evolution engine as hypotheses
"""

from __future__ import annotations

import hashlib
from collections import Counter
from typing import Any

from pydantic import BaseModel

from .db import dumps, loads, new_id, now
from .evaluation.attribution import attribute
from .memory.consolidate import consolidate, specificity


class ExperienceRecord(BaseModel):
    id: str
    objective_id: str
    objective: str
    intent: str
    outcome: str                     # completed | escalated
    status_reason: str | None
    strategy: dict[str, Any]         # rationale, plan versions, tasks
    tools_used: dict[str, dict]      # tool -> {calls, ok}
    results: dict[str, Any] | None   # evaluation evidence
    errors: list[dict]
    recoveries: list[dict]
    inefficiencies: list[str]        # deterministic observations
    model_reflection: dict[str, Any] | None   # UNVERIFIED: lessons, knowledge, skill candidates, inefficiencies, improvements
    failure_attribution: list[dict]
    usage: dict[str, Any]
    evidence: dict[str, Any]
    created_at: str


def build_record(rt, obj: dict, outcome: str, reflection: dict | None) -> ExperienceRecord:
    oid = obj["id"]
    execs = rt.db.all("SELECT id, task_id, tool, ok, error, args FROM tool_executions WHERE objective_id=? "
                      "ORDER BY started_at", (oid,))
    tools: dict[str, dict] = {}
    for e in execs:
        t = tools.setdefault(e["tool"], {"calls": 0, "ok": 0})
        t["calls"] += 1
        t["ok"] += e["ok"] or 0
    errors = [{"tool": e["tool"], "error": (e["error"] or "")[:300], "execution_id": e["id"]}
              for e in execs if e["ok"] == 0]
    recoveries = [loads(a["data"]) for a in reversed(rt.audit.entries(oid, event_prefix="decision.recovery"))]
    tasks = rt.db.all("SELECT plan_version, key, tool, status FROM tasks WHERE objective_id=? ORDER BY plan_version, seq",
                      (oid,))
    plan = (obj["plan"] or {}).get("plan") or {}
    ineff = []
    writes = Counter(loads(e["args"]).get("path") for e in execs if e["tool"] == "file_write")
    rewritten = [p for p, n in writes.items() if p and n > 1]
    if rewritten:
        ineff.append(f"files written more than once: {rewritten}")
    if errors:
        ineff.append(f"{len(errors)} failed tool execution(s)")
    superseded = sum(1 for t in tasks if t["status"] == "superseded")
    if superseded:
        ineff.append(f"{superseded} planned task(s) discarded by re-planning")
    invalid = rt.db.one("SELECT COUNT(*) n FROM model_calls WHERE objective_id=? AND ok=0", (oid,))["n"]
    if invalid:
        ineff.append(f"{invalid} invalid/failed model response(s)")
    c = obj["counters"]
    return ExperienceRecord(
        id=new_id("exp_rec"), objective_id=oid, objective=obj["description"],
        intent=(obj["analysis"] or {}).get("intent", "unknown"), outcome=outcome, status_reason=obj["status_reason"],
        strategy={"rationale": plan.get("rationale"), "plan_versions": (obj["plan"] or {}).get("version", 0),
                  "tasks": [f"v{t['plan_version']}:{t['key']}:{t['tool']}:{t['status']}" for t in tasks],
                  "reused_skills": plan.get("reuses_skills", [])},
        tools_used=tools, results=obj["evaluation"], errors=errors, recoveries=recoveries, inefficiencies=ineff,
        model_reflection=reflection, failure_attribution=attribute(rt, oid),
        usage={k: c.get(k) for k in ("tool_calls", "model_calls", "prompt_tokens", "completion_tokens", "errors",
                                     "retries", "replans", "human_interventions", "active_seconds")},
        evidence={"tool_execution_ids": [e["id"] for e in execs],
                  "artifacts": [a["path"] for a in rt.db.all("SELECT path FROM artifacts WHERE objective_id=?", (oid,))],
                  "audit_events": len(rt.audit.entries(oid, limit=10000))},
        created_at=now())


def persist(rt, rec: ExperienceRecord) -> None:
    rt.db.execute("INSERT INTO experiences(id, objective_id, outcome, record, created_at) VALUES(?,?,?,?,?)",
                  (rec.id, rec.objective_id, rec.outcome, rec.model_dump_json(), rec.created_at))
    facts = {"objective": rec.objective, "intent": rec.intent, "outcome": rec.outcome,
             "status_reason": rec.status_reason, "strategy": rec.strategy, "tools_used": rec.tools_used,
             "checks": (rec.results or {}).get("passed"), "errors": [e["error"][:160] for e in rec.errors],
             # References to the original evidence (Directive 006 §6). Excerpts are short; the full artifact is
             # opened with memory_search(open_evidence=true), which checks the recorded hash.
             "artifacts": _artifact_refs(rt, rec.objective_id), "inputs": _input_refs(rt, rec.objective_id),
             "plan_rationale (generated)": (rec.strategy or {}).get("rationale"),
             "recoveries": [{k: r.get(k) for k in ("tool", "action", "diagnosis", "modified_args", "recovered")}
                            for r in rec.recoveries], "experience_id": rec.id}
    rt.memory.add("episodic", f"[{rec.outcome}] {rec.objective[:90]}", dumps(facts), source="orchestrator",
                  trust="verified", objective_id=rec.objective_id, validation_status="validated",
                  tags=[rec.intent, rec.outcome] + [f"skill:{s}" for s in rec.strategy["reused_skills"]],
                  evidence={"category": "experiential", "experience_id": rec.id,
                            "basis": "assembled deterministically from execution records",
                            "tool_execution_ids": rec.evidence["tool_execution_ids"]})
    refl = rec.model_reflection or {}
    for kind_tag, items in (("lesson", refl.get("lessons", [])), ("knowledge", refl.get("reusable_knowledge", []))):
        for text in items:
            if text and len(text) > 8:
                same = rt.memory.find_same("semantic", text)
                if same:  # repetition is not corroboration: note it on the original, add nothing new
                    rt.memory.note_restatement(same["id"], rec.objective_id)
                    continue
                rt.memory.add("semantic", text[:80], text, source=f"model:{_role_model(rt, 'lessons', rec.objective_id)}",
                              trust="generated", confidence=0.5, objective_id=rec.objective_id,
                              tags=[rec.intent, kind_tag, "candidate"],
                              evidence={"category": "interpretation", "experience_id": rec.id,
                                        "basis": f"model reflection on the {rec.outcome} objective's experience "
                                                 "record; the objective's outcome does not validate it",
                                        "scope_hint": specificity(text, rec.objective)})
    consolidate(rt.memory)  # link paraphrases and possible conflicts; never merges, deletes or upgrades
    # Working memory is temporary: the experience record now holds what matters.
    rt.db.execute("DELETE FROM memories_fts WHERE id IN (SELECT id FROM memories WHERE kind='working' AND objective_id=?)",
                  (rec.objective_id,))
    rt.db.execute("DELETE FROM memories WHERE kind='working' AND objective_id=?", (rec.objective_id,))


def _artifact_refs(rt, oid: str) -> list[dict]:
    out = []
    for a in rt.db.all("SELECT path, sha256, size FROM artifacts WHERE objective_id=? ORDER BY created_at", (oid,)):
        f = rt.settings.workspaces_dir / oid / a["path"]
        excerpt = f.read_text(errors="replace")[:400] if f.is_file() and a["size"] < 2_000_000 else None
        out.append({"path": a["path"], "sha256": a["sha256"], "size": a["size"], "excerpt": excerpt})
    return out


def _input_refs(rt, oid: str) -> list[dict]:
    d = rt.settings.workspaces_dir / oid / "inputs"
    if not d.is_dir():
        return []
    return [{"path": f"inputs/{p.name}", "sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "size": p.stat().st_size}
            for p in sorted(d.iterdir()) if p.is_file()]


def _role_model(rt, role: str, objective_id: str | None = None) -> str:
    """The provider:model that actually answered `role` (from model_calls), else the configured one."""
    if objective_id:
        row = rt.db.one("SELECT provider, model FROM model_calls WHERE objective_id=? AND purpose=? AND ok=1 "
                        "ORDER BY created_at DESC LIMIT 1", (objective_id, role))
        if row and row["model"]:
            return f"{row['provider']}:{row['model']}"
    p = rt.provider
    p = p.for_role(role) if hasattr(p, "for_role") else p
    return f"{p.name}:{p.model}"


def list_records(rt, limit: int = 100) -> list[dict]:
    return [loads(r["record"]) for r in rt.db.all("SELECT record FROM experiences ORDER BY created_at DESC LIMIT ?",
                                                   (limit,))]
