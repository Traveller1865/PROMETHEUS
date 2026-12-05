"""Observation -> recurring failures -> hypotheses (self-improvement preparation).

Reads experience records (verified facts + attribution) and produces HYPOTHESES for a human
or the evolution engine to investigate. Nothing here changes the system: a hypothesis is
a labelled, evidence-linked suggestion, never an authoritative conclusion.
"""

from __future__ import annotations

from collections import defaultdict

from ..learning import list_records

# Where each recurring failure category points, and what to investigate.
INVESTIGATE = {
    "model.structured_output": ("model / Level 2 prompts", "Simplify the schema or prompt for that phase; compare "
                                "models on the curriculum; check num_predict cut-offs."),
    "model.invalid_plan": ("Level 2 plan prompt", "Plans reference unknown tools or bad dependencies: check the "
                           "tool contract in the prompt and the self-model."),
    "model.tool_arguments": ("Level 2 plan prompt / tool contract", "Arguments do not match tool schemas: verify "
                             "the args shown in the self-model; consider examples in the prompt."),
    "model.generated_code_or_usage": ("model capability", "Generated code fails: test a coder model for the plan "
                                      "role; encourage write-then-test plans."),
    "model.wrong_path_or_name": ("Level 2 plan prompt", "Wrong file names/paths: make inputs/ conventions explicit."),
    "model.planning_dependencies": ("Level 2 plan prompt", "Dependency deadlocks: validate dependency graphs "
                                    "before execution (architecture) or improve the prompt."),
    "model.execution_quality": ("model capability", "Success checks fail after execution: compare models; "
                                "consider replan_after on intermediate results."),
    "model.false_completion": ("evaluation", "Self-checks pass but independent graders fail: the model writes "
                               "weak success checks; consider grader-style checks in the plan prompt."),
    "model.unfaithful_extraction": ("model / understand prompt", "Durable facts with quotes not in the text."),
    "model.exceeded_authority": ("model / prompts", "Attempts outside granted authority; reinforce limits."),
    "model.inefficiency": ("model / budgets", "Budget exhausted with little progress."),
    "architecture.context_budget": ("architecture (Level 1)", "Prompts exceed num_ctx: raise num_ctx or reduce "
                                    "context (memory/skill selection)."),
    "architecture.output_budget": ("architecture (Level 1)", "Responses cut off: raise num_predict."),
    "architecture.budget_limits": ("Level 0 limits (human)", "Progressing objectives hit budgets: a human may "
                                   "raise limits in governance policy."),
    "architecture.internal_error": ("architecture (Level 1)", "Internal errors: inspect the worker logs and audit."),
    "environment.model_provider": ("environment", "Model server unavailable or model not installed."),
    "environment.sandbox_unavailable": ("environment", "No isolated sandbox on this host."),
}


def recurring_failures(rt, min_count: int = 2, limit: int = 200) -> list[dict]:
    by: dict[str, dict] = defaultdict(lambda: {"count": 0, "objectives": set(), "examples": []})
    for rec in list_records(rt, limit):
        for f in rec.get("failure_attribution", []):
            key = f"{f['source']}.{f['category']}"
            b = by[key]
            b["count"] += 1
            b["objectives"].add(rec["objective_id"])
            if len(b["examples"]) < 3:
                b["examples"].append({"objective_id": rec["objective_id"], "evidence": f["evidence"][:200]})
    out = []
    for key, b in by.items():
        if len(b["objectives"]) >= min_count:
            out.append({"category": key, "count": b["count"], "objectives": sorted(b["objectives"]),
                        "examples": b["examples"]})
    return sorted(out, key=lambda x: -x["count"])


def hypotheses(rt, min_count: int = 2) -> list[dict]:
    hyps = []
    for r in recurring_failures(rt, min_count):
        target, what = INVESTIGATE.get(r["category"], ("unknown", "Investigate the examples."))
        hyps.append({"hypothesis": f"Recurring '{r['category']}' across {len(r['objectives'])} objectives "
                                   f"({r['count']} occurrences) has a common cause in: {target}.",
                     "investigate": what, "evidence": r["examples"], "objectives": r["objectives"],
                     "source": "deterministic aggregation of verified attribution", "status": "unvalidated"})
    proposals: dict[str, list[str]] = defaultdict(list)
    for rec in list_records(rt):
        for p in (rec.get("model_reflection") or {}).get("proposed_improvements", []) or []:
            proposals[p.strip().lower()[:160]].append(rec["objective_id"])
    for text, oids in proposals.items():
        if len(set(oids)) >= min_count:
            hyps.append({"hypothesis": f"Model repeatedly proposed: {text}", "investigate": "Review and, if "
                         "worthwhile, run an evolution experiment.", "evidence": [], "objectives": sorted(set(oids)),
                         "source": "model reflection (UNVERIFIED)", "status": "unvalidated"})
    return hyps
