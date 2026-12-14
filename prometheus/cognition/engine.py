"""Cognitive engine: the ONLY place model output enters the system.

Responsibilities: understand, plan, critique, reflect on failure, extract lessons,
draft improvement proposals. Every call:
  * is counted against the objective's model-call budget (checked by the caller),
  * renders structured context into the prompt, wrapping external content as untrusted,
  * validates the response against a Pydantic schema (one corrective retry),
  * records usage in model_calls and an audit entry.
Deterministic code then validates the *content* (e.g. plan tools are authorized).
"""

from __future__ import annotations

import json
from typing import Any, Callable, TypeVar

from pydantic import BaseModel, ValidationError

from ..db import Database, new_id, now
from ..governance import AuditLog
from ..models import ModelError, ModelProvider, ModelRequest
from .compact import constrain_tools, limit_items, render, require_fields
from ..schemas import FailureReflection, ImprovementProposal, Lessons, ObjectiveAnalysis, Plan, PlanCritique

T = TypeVar("T", bound=BaseModel)

UNTRUSTED_KEYS = {"error", "output", "stderr", "stdout", "file_content", "relevant_memories", "observations",
                  "relevant_experience", "validated_knowledge", "unverified_hypotheses", "errors", "failures", "input_previews"}


class CognitionError(Exception):
    def __init__(self, message: str, kind: str = "invalid_output"):
        super().__init__(message)
        self.kind = kind   # invalid_output, or the ModelError kind


def render_context(ctx: dict[str, Any]) -> str:
    parts = []
    for key, value in ctx.items():
        text = json.dumps(value, indent=1, default=str)
        if key in UNTRUSTED_KEYS:
            parts.append(f"{key}:\n<untrusted_data>\n{text}\n</untrusted_data>")
        else:
            parts.append(f"{key}:\n{text}")
    return "\n\n".join(parts)


class CognitiveEngine:
    def __init__(self, provider: ModelProvider, db: Database, audit: AuditLog, workflow: dict,
                 time_left: Callable[[], float] | None = None, abort_check: Callable[[], str | None] | None = None):
        self.provider, self.db, self.audit, self.workflow = provider, db, audit, workflow
        self.time_left, self.abort_check = time_left, abort_check

    def _call(self, purpose: str, schema: type[T], context: dict, objective_id: str | None,
              tools: list[str] | None = None) -> tuple[T, int]:
        """Returns (validated_output, calls_made)."""
        prompts = self.workflow["prompts"]
        opts = self.workflow.get("request") or {}
        system, json_schema = prompts["system"], schema.model_json_schema()
        if opts.get("compact"):
            system, prompt = render(system, prompts[purpose], context, UNTRUSTED_KEYS)
        else:
            prompt = prompts[purpose] + "\n\n" + render_context(context)
        if opts.get("required"):
            json_schema = require_fields(json_schema, opts["required"])
        if opts.get("max_items"):
            json_schema = limit_items(json_schema, opts["max_items"])
        if opts.get("tool_enum") and tools:
            json_schema = constrain_tools(json_schema, tools)
        req = ModelRequest(purpose=purpose, system=system, prompt=prompt, context=context, json_schema=json_schema,
                           max_tokens=(opts.get("max_tokens") or {}).get(purpose), abort_check=self.abort_check,
                           stop=opts.get("stop") or [])
        calls, last_err = 0, None
        for _ in range(2):
            calls += 1
            if self.time_left:
                req = req.model_copy(update={"deadline_s": self.time_left()})
            try:
                resp = self.provider.generate(req)
            except ModelError as exc:
                self._record(objective_id, purpose, None, ok=False, note=f"{exc.kind}: {exc}")
                raise CognitionError(f"model provider error ({exc.kind}): {exc}", kind=exc.kind) from exc
            try:
                out = schema.model_validate_json(resp.content)
                self._record(objective_id, purpose, resp.usage, ok=True)
                return out, calls
            except ValidationError as exc:
                last_err = exc
                self._record(objective_id, purpose, resp.usage, ok=False, note="schema validation failed")
                req = req.model_copy(update={"prompt": prompt + f"\n\nYour previous response was invalid: "
                                                                f"{str(exc)[:600]}\nReturn valid JSON only."})
        raise CognitionError(f"model output failed schema validation for {purpose}: {last_err}")

    def _record(self, objective_id, purpose, usage, ok: bool, note: str | None = None):
        self.db.execute(
            "INSERT INTO model_calls(id,objective_id,purpose,provider,model,prompt_tokens,completion_tokens,"
            "latency_ms,ok,note,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (new_id("mc"), objective_id, purpose, usage.provider if usage else self.provider.name,
             usage.model if usage else self.provider.model,
             usage.prompt_tokens if usage else 0, usage.completion_tokens if usage else 0,
             usage.latency_ms if usage else 0, 1 if ok else 0,
             "; ".join(filter(None, [note, *(usage.warnings if usage else [])])) or None, now()))

    # ------------------------------------------------------------ operations
    def understand(self, context: dict, objective_id: str) -> tuple[ObjectiveAnalysis, int]:
        return self._call("understand", ObjectiveAnalysis, context, objective_id)

    def plan(self, context: dict, objective_id: str, tools: list[str] | None = None) -> tuple[Plan, int]:
        return self._call("plan", Plan, context, objective_id, tools)

    def critique(self, context: dict, objective_id: str, tools: list[str] | None = None) -> tuple[PlanCritique, int]:
        return self._call("critique", PlanCritique, context, objective_id, tools)

    def reflect_failure(self, context: dict, objective_id: str) -> tuple[FailureReflection, int]:
        return self._call("reflect_failure", FailureReflection, context, objective_id)

    def lessons(self, context: dict, objective_id: str) -> tuple[Lessons, int]:
        return self._call("lessons", Lessons, context, objective_id)

    def propose_improvement(self, context: dict) -> tuple[ImprovementProposal, int]:
        return self._call("propose_improvement", ImprovementProposal, context, None)


def validate_plan(plan: Plan, allowed_tools: list[str], known_tools: set[str]) -> list[str]:
    """Deterministic plan validation. Returns a list of problems (empty == valid)."""
    problems = []
    if not plan.tasks:
        problems.append("plan has no tasks")
    keys = [t.key for t in plan.tasks]
    if len(keys) != len(set(keys)):
        problems.append("duplicate task keys")
    seen: set[str] = set()
    for t in plan.tasks:
        if t.tool not in known_tools:
            problems.append(f"task {t.key}: unknown tool '{t.tool}'")
        elif t.tool not in allowed_tools:
            problems.append(f"task {t.key}: tool '{t.tool}' not authorized for this objective")
        for d in t.depends_on:
            if d not in seen:
                problems.append(f"task {t.key}: depends on '{d}' which is not an earlier task")
        seen.add(t.key)
    if len(plan.tasks) > 40:
        problems.append("plan too large (>40 tasks)")
    return problems
