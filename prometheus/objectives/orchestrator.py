"""Deterministic lifecycle management.

    Receive -> Understand -> Plan -> Execute -> Observe -> Evaluate -> Reflect -> Learn -> conclude

The orchestrator owns *control flow*, *limits* and *state*. The model is consulted
only inside a phase, for a bounded decision whose output is schema-validated. Each
tick() performs one unit of work and persists state, so the process can be killed
at any point and resumed (see recover()).
"""

from __future__ import annotations

import re
import time
from typing import Callable

from ..cognition import CognitionError, CognitiveEngine, validate_plan
from ..cognition.constraints import Constraint, check_all, extract
from ..cognition.lint import align_checks, critique_triggers, lint_plan
from ..db import dumps, loads, now
from ..evaluation.checks import run_checks
from ..execution import ToolContext, ToolResult, copy_inputs
from ..governance import EmergencyStopped
from ..runtime import Runtime
from ..schemas import (TERMINAL_STATUSES, Counters, ObjectiveCreate, ObjectiveStatus, Phase, Plan, SuccessCheck,
                       TaskStatus)
from ..capabilities import self_model
from ..memory.consolidate import select_context
from ..learning import build_record
from ..learning import persist as persist_record
from .store import ObjectiveStore

S = ObjectiveStatus


class SimulatedCrash(Exception):
    """Raised by test fault hooks to emulate the process dying at a precise point."""


class Orchestrator:
    def __init__(self, rt: Runtime, fault_hook: Callable[[str, str, dict], None] | None = None,
                 enforce_constraints: bool = True):
        """enforce_constraints=False exists only so an experiment can reproduce the pre-Directive-007 baseline. It is
        a constructor argument, not a workflow setting, so no evolvable file can switch verification off."""
        self.rt = rt
        self.enforce_constraints = enforce_constraints
        self._call_window: tuple[str, float, float] | None = None   # objective, tick start, seconds left then
        self.store = ObjectiveStore(rt.db)
        self.fault_hook = fault_hook
        self._last_context_ids: list[str] = []

    def allowed_tools(self, obj: dict) -> list[str]:
        """Governor-allowed tools, minus executable tools when no isolated sandbox exists (fail closed: the
        system keeps its non-executable capabilities instead of falling back to host execution)."""
        allowed = self.rt.governor.allowed_tools(obj["authorized_capabilities"])
        if self.rt.sandbox is None:
            allowed = [t for t in allowed if t in self.rt.tools and "sandbox" not in self.rt.tools[t].dependencies]
        return allowed

    # ============================================================ operator API
    def submit(self, spec: ObjectiveCreate, actor: str = "operator") -> str:
        from ..governance.storage import check_capacity
        check_capacity(self.rt)  # fail closed: no new work when the workspace area is over its cap
        workflow = self.rt.load_workflow()
        oid = self.store.create(spec, workflow)
        ws = self.rt.workspace(oid)
        if spec.inputs:
            copy_inputs(ws, spec.inputs)
        if spec.success_criteria or spec.constraints:
            self.rt.memory.add("working", "Operator-defined criteria",
                               dumps({"success_criteria": spec.success_criteria, "constraints": spec.constraints}),
                               source="operator", trust="operator", objective_id=oid, validation_status="validated")
        self.rt.audit.record(actor, "objective.created", f"Objective created: {spec.description[:120]}",
                             objective_id=oid, data={"priority": spec.priority,
                                                     "authorized": spec.authorized_capabilities,
                                                     "inputs": sorted(spec.inputs)})
        if spec.start:
            self.start(oid, actor)
        return oid

    def start(self, oid: str, actor: str = "operator") -> None:
        self._transition(oid, {S.pending}, S.active, actor, "started", started_at=now())
        self._record_conditions(oid, actor)

    def _record_conditions(self, oid: str, actor: str) -> None:
        """Record the experimental conditions as they are when the objective starts (Directive 006 §3), so a
        later classification reads what was true then, never the configuration of the day it is read."""
        routing = self.rt.routing()
        specs = [routing.get("default", {}), *routing.get("roles", {}).values()]
        supervised = [s for s in specs if s.get("provider") == "supervised"]
        declared = sorted({s.get("isolation", "stateful") for s in supervised})
        mem = self.rt.db.one("SELECT COUNT(*) n FROM memories WHERE kind != 'working' "
                             "AND validation_status NOT IN ('rejected', 'superseded')")["n"]
        try:
            check = self.rt.sandbox_check()
        except Exception as e:  # noqa: BLE001
            check = {"operational": None, "detail": f"check failed: {e}"[:200]}
        cond = {"routing": routing,
                "responder_isolation": {
                    "declared": declared[0] if len(declared) == 1 else (declared or None),
                    "verification": ("procedural: responders are instructed to read only their request and report "
                                     "the files they read; not technically enforced or independently verified")
                    if supervised else None},
                "code_execution": {"backend": self.rt.sandbox_info()["backend"], **check},
                "memories_available_at_start": mem}
        self.rt.audit.record(actor, "objective.conditions", "Experimental conditions at start recorded",
                             objective_id=oid, data=cond)

    def pause(self, oid: str, actor: str = "operator", reason: str = "paused by operator") -> None:
        self._transition(oid, {S.active}, S.paused, actor, "paused", status_reason=reason)

    def resume(self, oid: str, actor: str = "operator", guidance: str | None = None) -> None:
        obj = self.store.get(oid)
        if obj["status"] == S.needs_human.value:
            c = Counters(**obj["counters"])
            # Operator explicitly grants a fresh budget window.
            c.human_interventions += 1
            c.consecutive_failures = 0
            c.tool_calls_base, c.model_calls_base = c.tool_calls, c.model_calls
            c.seconds_base, c.iterations_base = c.active_seconds, c.iterations
            c.replans = 0
            if guidance:
                # New information from the human: re-think from the appropriate phase.
                phase = Phase.understand.value if obj["phase"] == Phase.understand.value else Phase.plan.value
                self.rt.memory.add("preference", "Operator guidance", guidance, source="operator", trust="operator",
                                   objective_id=oid, validation_status="validated", tags=["guidance"])
                self.store.update(oid, counters=c.model_dump(), phase=phase,
                                  plan=self._plan_record(obj, feedback=[f"Operator guidance: {guidance}"]))
            else:
                # Plain resume: continue where it stopped; failed tasks get a fresh set of attempts.
                if obj["plan"]:
                    for t in self.store.tasks(oid, obj["plan"]["version"]):
                        if t["status"] == TaskStatus.failed.value:
                            self.store.update_task(t["id"], status=TaskStatus.pending.value, attempts=0)
                self.store.update(oid, counters=c.model_dump())
            self._transition(oid, {S.needs_human}, S.active, actor, "resumed after escalation", status_reason=None)
        else:
            self._transition(oid, {S.paused}, S.active, actor, "resumed", status_reason=None)

    def cancel(self, oid: str, actor: str = "operator") -> None:
        self._transition(oid, {S.pending, S.active, S.paused, S.needs_human}, S.cancelled, actor, "cancelled",
                         completed_at=now())

    def _transition(self, oid, allowed: set, to: ObjectiveStatus, actor: str, verb: str, **extra) -> None:
        obj = self.store.get(oid)
        if obj is None:
            raise KeyError(oid)
        if S(obj["status"]) not in allowed:
            raise ValueError(f"cannot {verb.split()[0]} objective in status {obj['status']}")
        self.store.update(oid, status=to.value, **extra)
        self.rt.audit.record(actor, f"objective.{to.value}", f"Objective {verb}", objective_id=oid)

    # ================================================================= running
    def run(self, oid: str, max_ticks: int = 500) -> dict:
        """Run synchronously until the objective leaves 'active' (used by tests/harness)."""
        for _ in range(max_ticks):
            if not self.tick(oid):
                break
        return self.store.get(oid)

    def tick(self, oid: str) -> bool:
        obj = self.store.get(oid)
        if not obj or obj["status"] != S.active.value or self.rt.governor.is_stopped():
            return False
        t0 = time.monotonic()
        c = self._refresh_usage(oid, Counters(**obj["counters"]))
        limits = self.rt.governor.effective_limits(obj["budget"])
        breach = self._limit_breach(c, limits)
        if breach:
            self._escalate(obj, f"budget exhausted: {breach}", c, limits)
            return True
        c.iterations += 1
        self._call_window = (oid, t0, limits["max_wall_seconds"] - (c.active_seconds - c.seconds_base))
        try:
            handler = getattr(self, f"_phase_{obj['phase']}")
            handler(obj, c, limits)
        except EmergencyStopped:
            self.store.update(oid, status=S.paused.value, status_reason="emergency stop")
            return False
        except CognitionError as exc:
            if exc.kind == "cancelled":        # emergency stop, or the operator paused/cancelled during the call
                if self.rt.governor.is_stopped():
                    self.store.update(oid, status=S.paused.value, status_reason="emergency stop")
                return False
            if exc.kind == "resource_limited":  # not a failure of the objective: wait for the machine, then resume
                self.store.update(oid, status=S.paused.value, status_reason=f"deferred: {exc}"[:1000])
                self.rt.audit.record("system", "objective.paused", f"Deferred: {exc}"[:300], objective_id=oid)
                return False
            self._escalate(self.store.get(oid), f"cognitive engine failure: {exc}", c, limits)
        finally:
            self._call_window = None
            c.active_seconds += time.monotonic() - t0
            stored = Counters(**self.store.get(oid)["counters"])
            # An operator resume() may have run concurrently; never overwrite the budget window it granted.
            for k in ("tool_calls_base", "model_calls_base", "seconds_base", "iterations_base", "human_interventions"):
                setattr(c, k, max(getattr(c, k), getattr(stored, k)))
            self.store.update(oid, counters=self._refresh_usage(oid, c).model_dump())
        return True

    # ----------------------------------------------------------------- phases
    def _phase_understand(self, obj, c, limits):
        cog = self._cog()
        ctx = self._context(obj)
        analysis, _ = cog.understand(ctx, obj["id"])
        self.store.update(obj["id"], analysis=analysis.model_dump())
        self._decision(obj["id"], "decision.understand",
                       f"Understood as '{analysis.intent}': {analysis.summary[:160]}",
                       analysis.model_dump() | {"context_memory_ids": self._last_context_ids})
        self.rt.memory.add("working", "Objective analysis", analysis.model_dump_json(), source="model",
                           trust="generated", objective_id=obj["id"])
        stored = self._store_durable_facts(obj, analysis)
        self._apply_knowledge_conflicts(obj, analysis, stored)
        if not analysis.feasible:
            reason = analysis.reason_if_infeasible or ("missing information: " + "; ".join(analysis.missing_information))
            if analysis.capability_gaps:
                reason += " | Capability gaps: " + "; ".join(analysis.capability_gaps)
            if analysis.proposed_path_forward:
                reason += " | Proposed path forward: " + analysis.proposed_path_forward
            self._escalate(self.store.get(obj["id"]), reason, c, limits)
            return
        self.store.update(obj["id"], phase=Phase.plan.value)

    @staticmethod
    def _norm(t: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()

    def _quote_verified(self, obj, quote: str) -> bool:
        q = self._norm(quote)
        return len(q) >= 4 and q in self._norm(obj["description"])

    def _store_durable_facts(self, obj, analysis) -> dict[str, str]:
        """Operator-stated facts become memory only if the quoted words really appear in the operator's text.
        Returns {normalized quote: memory id} for the facts stored now."""
        stored: dict[str, str] = {}
        known = {m["content"] for m in self.rt.memory.list("preference", limit=500)}
        for f in analysis.durable_facts:
            quote = self._norm(f.verbatim_quote)
            if self._quote_verified(obj, f.verbatim_quote):
                content = f'{f.statement} (operator said: "{f.verbatim_quote.strip()}")'
                if content in known:
                    continue
                stored[quote] = self.rt.memory.add(
                    "preference", f.statement[:80], content,
                    source="operator statement (extracted; quote verified)", trust="operator",
                    objective_id=obj["id"], validation_status="validated", tags=["durable_fact"],
                    evidence={"category": "operator", "basis": "operator's own words in the objective text",
                              "verbatim_quote": f.verbatim_quote.strip()})
                self.rt.audit.record("agent", "memory.fact_stored", f"Remembered: {f.statement[:150]}",
                                     objective_id=obj["id"], data=f.model_dump())
            else:
                self.rt.audit.record("governor", "memory.fact_rejected",
                                     f"Rejected unverifiable fact (quote not in operator text): {f.statement[:120]}",
                                     objective_id=obj["id"], data=f.model_dump())
        return stored

    def _apply_knowledge_conflicts(self, obj, analysis, stored: dict[str, str]) -> None:
        """The model ASSESSES conflicts; deterministic rules decide what that may change.
        * supersede is applied only when the new information is the operator's own (verified) words and the old
          memory is not a verified record; anything else that claims to supersede is downgraded to contested;
        * contested marks the old memory (and the new statement, if stored) as contested: neither side wins;
        * keep_existing changes nothing.
        History is never deleted: superseded memories stay, linked to what replaced them."""
        for c in analysis.knowledge_conflicts:
            old = self.rt.memory.get(c.memory_id)
            if old is None or old["kind"] == "working":
                self.rt.audit.record("governor", "memory.conflict_rejected",
                                     f"Conflict names unknown memory {c.memory_id}", objective_id=obj["id"],
                                     data=c.model_dump())
                continue
            action = c.assessment
            operator_said = bool(c.verbatim_quote) and self._quote_verified(obj, c.verbatim_quote)
            if action == "supersede" and (not operator_said or old["trust"] == "verified"):
                action = "contested"
            new_id_ = None
            if action in ("supersede", "contested") and operator_said:
                new_id_ = stored.get(self._norm(c.verbatim_quote)) or self.rt.memory.add(
                    "preference", c.new_information[:80],
                    f'{c.new_information} (operator said: "{c.verbatim_quote.strip()}")',
                    source="operator statement (extracted; quote verified)", trust="operator",
                    objective_id=obj["id"], validation_status="validated", tags=["durable_fact", "correction"],
                    evidence={"category": "operator", "basis": "operator's own words in the objective text",
                              "verbatim_quote": c.verbatim_quote.strip()})
            reason = f"{obj['id']}: {c.reasoning}"[:500]
            if action == "supersede":
                self.rt.memory.supersede(old["id"], new_id_, reason)
            elif action == "contested":
                self.rt.memory.contest(old["id"], new_id_, reason)
            self.rt.audit.record("agent", f"memory.conflict_{action}",
                                 f"{action}: {old['title'][:80]} <- {c.new_information[:100]}",
                                 objective_id=obj["id"], data=c.model_dump() | {"applied": action,
                                                                                "new_memory": new_id_})

    def _phase_plan(self, obj, c, limits):
        cog, oid = self._cog(), obj["id"]
        ctx = self._context(obj) | {"analysis": obj["analysis"],
                                    "feedback": (obj["plan"] or {}).get("feedback", []),
                                    "observations": self._observations(oid)}
        allowed = self.allowed_tools(obj)
        workflow = self.rt.load_workflow()
        constraints = self._constraints(obj)
        if constraints:
            ctx["verified_requirements"] = [c.quote for c in constraints if c.status == "verified"
                                            and c.kind != "file_required"]
        if n := int(workflow.get("input_preview_chars", 0)):
            ctx["input_previews"] = self._input_previews(oid, ctx["input_files"], n)
        reviewed = "max_plan_repairs" in workflow     # deterministic review (Directive 007 §8)
        max_repairs = int(workflow.get("max_plan_repairs", 1))

        def problems_of(p: Plan) -> list[str]:
            if reviewed and (aligned := align_checks(p)):
                self._decision(oid, "decision.checks_aligned", f"Heading checks matched to planned headings: {aligned[:3]}",
                               {"aligned": aligned})
            found = validate_plan(p, allowed, set(self.rt.tools))
            return found or (lint_plan(p, self.rt.tools, constraints, ctx["input_files"], self._existing_files(oid),
                                       [x["name"] for x in self.rt.skills.list("approved")]) if reviewed else [])
        plan, _ = cog.plan(ctx, oid, allowed)
        problems, repairs = problems_of(plan), 0
        while problems and repairs < max_repairs:
            repairs += 1
            self._decision(oid, "decision.plan_rejected", f"Plan rejected by validator: {problems[:3]}",
                           {"problems": problems})
            extra = {"previous_plan": plan.model_dump()} if reviewed else {}
            plan, _ = cog.plan(ctx | extra | {"feedback": ctx["feedback"] + [f"Previous plan invalid: {problems}"]},
                               oid, allowed)
            problems = problems_of(plan)
        if problems:
            self._escalate(obj, f"could not produce a valid plan: {problems[:3]}", c, limits)
            return
        if workflow.get("plan_critique", True):
            triggers = None
            if workflow.get("critique_policy") == "adaptive":
                triggers = critique_triggers(plan, obj["analysis"] or {}, constraints, repairs, c.replans)
            if triggers == []:
                self._decision(oid, "decision.critique_skipped",
                               "Model critique not needed: the plan passed every deterministic check and no trigger applies",
                               {"deterministic_checks": "validate_plan, lint_plan"})
            else:
                critique, _ = cog.critique({"objective": ctx["objective"], "plan": plan.model_dump(),
                                            "allowed_tools": allowed}, oid, allowed)
                changed = False
                revised = critique.revised_plan
                if revised is not None and revised != plan and not problems_of(revised):
                    plan, changed = revised, True
                self._decision(oid, "decision.critique",
                               f"Plan critique: {'revised plan adopted' if changed else 'approved unchanged'}"
                               + (f" ({len(critique.issues)} issues)" if critique.issues else ""),
                               {"changed": changed, "issues": critique.issues, "triggers": triggers})
        version = (obj["plan"] or {}).get("version", 0) + 1
        self.store.add_tasks(oid, version, plan.tasks)
        self.store.update(oid, phase=Phase.execute.value,
                          plan={"version": version, "plan": plan.model_dump(), "feedback": [],
                                "workflow": {"name": workflow.get("name"), "version": workflow.get("version")}})
        self._decision(oid, "decision.plan", f"Plan v{version}: {len(plan.tasks)} tasks. {plan.rationale[:160]}",
                       {"version": version, "tasks": [t.key + ':' + t.tool for t in plan.tasks],
                        "reuses_skills": plan.reuses_skills, "context_memory_ids": self._last_context_ids})

    def _phase_execute(self, obj, c, limits):
        oid = obj["id"]
        version = obj["plan"]["version"]
        tasks = self.store.tasks(oid, version)
        state = {t["key"]: t["status"] for t in tasks}
        done = {TaskStatus.succeeded.value, TaskStatus.skipped.value}
        runnable = [t for t in tasks if t["status"] == TaskStatus.pending.value
                    and all(state.get(d) in done for d in t["depends_on"])]
        if not runnable:
            if all(t["status"] in done for t in tasks):
                self.store.update(oid, phase=Phase.evaluate.value)
                return
            self._escalate(obj, "no runnable tasks: blocked by failed or unresolved dependencies", c, limits)
            return
        task = runnable[0]
        attempt = task["attempts"] + 1
        self.store.update_task(task["id"], status=TaskStatus.running.value, attempts=attempt, started_at=now())
        ctx = self._tool_ctx(oid, task["id"])
        result, _ = self.rt.executor.execute(task["tool"], task["args"], ctx,
                                             authorized=obj["authorized_capabilities"], attempt=attempt)
        if self.fault_hook:
            self.fault_hook("after_tool", oid, task)
        task["attempts"] = attempt
        self._apply_result(obj, task, result, c, limits)

    def _apply_result(self, obj, task, result: ToolResult, c: Counters, limits: dict) -> None:
        oid = obj["id"]
        if result.ok:
            self.store.update_task(task["id"], status=TaskStatus.succeeded.value, result=_compact(result.output),
                                   error=None, finished_at=now())
            c.consecutive_failures = 0
            spec = next((t for t in ((obj["plan"] or {}).get("plan") or {}).get("tasks", [])
                         if t["key"] == task["key"]), {})
            if spec.get("replan_after") and c.replans < limits["max_replans"]:
                c.replans += 1
                self.store.update(oid, phase=Phase.plan.value, plan=self._plan_record(obj, feedback=[
                    f"Task {task['key']} ({task['tool']}) completed; its output is in observations. Plan the "
                    f"remaining work. Do not repeat completed tasks."]))
                self._decision(oid, "decision.observe", f"Re-planning after observing output of {task['key']}", {})
            return
        c.errors += 1
        c.consecutive_failures += 1
        error = result.error or "unknown error"
        self.store.update_task(task["id"], status=TaskStatus.failed.value, error=error[:4000],
                               result=_compact(result.output), finished_at=now())
        if error.startswith("governance:"):
            # Permission boundaries are deterministic: never ask the model whether to retry them.
            self._record_failure(oid, task, error, "escalate", "Blocked by governance policy", None, False)
            self._escalate(self.store.get(oid), f"permission boundary: {error}", c, limits)
            return
        if c.consecutive_failures >= limits["max_consecutive_failures"]:
            self._record_failure(oid, task, error, "escalate", "repeated failures", None, False)
            self._escalate(self.store.get(oid), f"{c.consecutive_failures} consecutive failures", c, limits)
            return
        if task["attempts"] - 1 >= limits["max_retries_per_task"]:
            self._record_failure(oid, task, error, "escalate", "retries exhausted", None, False)
            self._escalate(self.store.get(oid), f"retries exhausted for task {task['key']}: {error[:200]}", c, limits)
            return
        reflection, _ = self._cog().reflect_failure({
            "objective": {"description": obj["description"]},
            "task": {k: task[k] for k in ("key", "description", "tool", "args", "attempts")},
            "error": error[:3000],
            "output": _compact(result.output),
            "approved_skills": self._skills_brief(obj["description"]),
        }, oid)
        action = reflection.action
        if action == "retry_modified":
            tool = self.rt.tools.get(task["tool"])
            try:
                tool.Args.model_validate(reflection.modified_args or {})
            except Exception:
                action = "escalate"
                reflection.reason += " (modified_args invalid for tool; escalating)"
        if action in ("retry", "retry_modified"):
            fields = {"status": TaskStatus.pending.value}
            if action == "retry_modified":
                fields["args"] = reflection.modified_args
            self.store.update_task(task["id"], **fields)
            c.retries += 1
        elif action == "replan" and c.replans < limits["max_replans"]:
            c.replans += 1
            self.store.update(oid, phase=Phase.plan.value, plan=self._plan_record(
                obj, feedback=[f"Task {task['key']} ({task['tool']}) failed: {error[:500]}. {reflection.diagnosis}"]))
        elif action == "skip" and not task["critical"]:
            self.store.update_task(task["id"], status=TaskStatus.skipped.value)
        else:
            action = "escalate"
        self._record_failure(oid, task, error, action, reflection.diagnosis, reflection.modified_args,
                             action != "escalate", reason=reflection.reason)
        if action == "escalate":
            self._escalate(self.store.get(oid), f"{reflection.diagnosis} {reflection.reason}", c, limits)

    def _phase_evaluate(self, obj, c, limits):
        oid = obj["id"]
        checks = [SuccessCheck(**x) for x in obj["plan"]["plan"].get("success_checks", [])]
        constraints = self._constraints(obj)
        if not checks and not any(x.status == "verified" for x in constraints):
            self._escalate(obj, "plan defined no verifiable success checks; human review required", c, limits)
            return
        ev = run_checks(checks, self.rt.workspace(oid), self.rt.sandbox, self.rt.skills)
        self._add_constraint_results(obj, ev, constraints)
        ev["evaluated_at"] = now()
        self.store.update(oid, evaluation=ev)
        self._decision(oid, "evaluation.checks", f"Success checks: {ev['passed']}/{ev['total']} passed", ev)
        if ev["all_passed"]:
            self.store.update(oid, phase=Phase.reflect.value)
        elif c.replans < limits["max_replans"]:
            c.replans += 1
            failed = [r for r in ev["results"] if not r["ok"]]
            self.store.update(oid, phase=Phase.plan.value,
                              plan=self._plan_record(obj, feedback=[f"Success checks failed: {failed}"]))
        else:
            self._escalate(obj, f"success checks failed after {c.replans} replans", c, limits)

    def _constraints(self, obj) -> list[Constraint]:
        if not self.enforce_constraints:
            return []
        return extract(obj["description"], [*obj["success_criteria"], *obj["constraints"]])

    def _existing_files(self, oid: str) -> list[str]:
        ws = self.rt.workspace(oid)
        return [p.relative_to(ws).as_posix() for p in ws.rglob("*") if p.is_file()][:500]

    def _add_constraint_results(self, obj, ev: dict, constraints: list[Constraint]) -> None:
        """Verified constraints count as mandatory checks. Ambiguous ones and the model's own reading of the
        requirements are reported next to the result, labelled as unverified."""
        ws = self.rt.workspace(obj["id"])

        def read(path: str) -> str | None:
            try:
                return self.rt.governor.confine(ws, path).read_text(errors="replace")
            except Exception:  # noqa: BLE001 - missing, unreadable or outside the workspace: not satisfied
                return None
        results = check_all(constraints, read)
        ev["results"] = ev["results"] + results
        ev["total"] = len(ev["results"])
        ev["passed"] = sum(r["ok"] for r in ev["results"])
        ev["all_passed"] = bool(ev["results"]) and ev["passed"] == ev["total"]
        if self.enforce_constraints:
            analysis = obj["analysis"] or {}
            ev["not_verified"] = {
                "ambiguous": [f"{c.label()}: {c.note}" for c in constraints if c.status == "ambiguous"],
                "model_interpretation": [*analysis.get("requirements", []), *analysis.get("constraints", [])]}

    def _phase_reflect(self, obj, c, limits):
        self._learn(obj, "completed", c)
        self.store.update(obj["id"], status=S.completed.value, phase=Phase.done.value, completed_at=now(),
                          status_reason=None)
        self.rt.audit.record("system", "objective.completed", "Objective completed and verified", objective_id=obj["id"])

    def _phase_done(self, obj, c, limits):
        self.store.update(obj["id"], status=S.completed.value)

    # --------------------------------------------------------------- learning
    def _learn(self, obj, outcome: str, c: Counters) -> None:
        """Build the experience record (facts), ask the model to reflect (interpretations), persist per policy."""
        oid = obj["id"]
        obj = self.store.get(oid)
        record = build_record(self.rt, obj, outcome, None)
        reflection = None
        workflow = self.rt.load_workflow()
        wants = outcome != "completed" or workflow.get("lessons_on_success", True) or record.errors
        budget_left = c.model_calls - c.model_calls_base < self.rt.governor.effective_limits(obj["budget"])["max_model_calls"]
        if wants and budget_left:
            facts = {"objective": obj["description"], "intent": record.intent, "outcome": outcome,
                     "status_reason": record.status_reason, "strategy": record.strategy,
                     "tools_used": record.tools_used, "evaluation": record.results, "errors": record.errors,
                     "failures": record.recoveries, "inefficiencies_observed": record.inefficiencies,
                     "reused_skills": record.strategy["reused_skills"],
                     "task_count": len(((obj["plan"] or {}).get("plan") or {}).get("tasks", [])),
                     "usage": record.usage}
            try:
                lessons, _ = self._cog().lessons(facts, oid)
                reflection = lessons.model_dump()
                self.store.update(oid, lessons=reflection)
            except CognitionError:
                reflection = None
        record = build_record(self.rt, self.store.get(oid), outcome, reflection)
        persist_record(self.rt, record)

    # ------------------------------------------------------------- escalation
    def _escalate(self, obj, reason: str, c: Counters, limits: dict) -> None:
        oid = obj["id"]
        self.store.update(oid, status=S.needs_human.value, status_reason=reason[:1000], counters=c.model_dump())
        self.rt.audit.record("system", "objective.needs_human", f"Escalated to human: {reason[:200]}", objective_id=oid)
        self._learn(self.store.get(oid), "escalated", c)

    # ---------------------------------------------------------------- recovery
    def recover(self) -> list[dict]:
        """Reconcile state after an unclean shutdown. Never re-runs a tool whose execution completed."""
        actions = []
        for task in self.rt.db.all("SELECT * FROM tasks WHERE status='running'"):
            task = self.store._decode_task(task)
            obj = self.store.get(task["objective_id"])
            ex = self.rt.db.one("SELECT * FROM tool_executions WHERE task_id=? ORDER BY started_at DESC LIMIT 1",
                                (task["id"],))
            if ex and ex["status"] == "completed" and ex["attempt"] == task["attempts"]:
                result = ToolResult(ok=bool(ex["ok"]), output=loads(ex["output"]), error=ex["error"])
                c = Counters(**obj["counters"])
                limits = self.rt.governor.effective_limits(obj["budget"])
                if obj["status"] == S.active.value or result.ok:
                    self._apply_result(obj, task, result, c, limits)
                    self.store.update(obj["id"], counters=self._refresh_usage(obj["id"], c).model_dump())
                else:
                    self.store.update_task(task["id"], status=TaskStatus.pending.value)
                act = f"reconciled task {task['key']} from completed execution {ex['id']} (not re-run)"
            elif ex and ex["status"] == "running":
                self.rt.db.execute("UPDATE tool_executions SET status='interrupted', finished_at=? WHERE id=?",
                                   (now(), ex["id"]))
                tool = self.rt.tools.get(task["tool"])
                if tool and tool.idempotent:
                    self.store.update_task(task["id"], status=TaskStatus.pending.value)
                    act = f"task {task['key']} interrupted mid-tool; idempotent tool, will re-run"
                else:
                    self.store.update_task(task["id"], status=TaskStatus.failed.value,
                                           error="interrupted during non-idempotent tool")
                    self.store.update(obj["id"], status=S.needs_human.value,
                                      status_reason=f"task {task['key']} interrupted during non-idempotent "
                                                    f"tool '{task['tool']}'; verify its effect before resuming")
                    act = f"task {task['key']} interrupted in non-idempotent tool; escalated"
            else:
                self.store.update_task(task["id"], status=TaskStatus.pending.value)
                act = f"task {task['key']} had not started a tool; reset to pending"
            self.rt.audit.record("system", "recovery.task", act, objective_id=task["objective_id"], task_id=task["id"])
            actions.append({"objective_id": task["objective_id"], "task": task["key"], "action": act})
        return actions

    # ------------------------------------------------------------------ helpers
    def _cog(self) -> CognitiveEngine:
        window = self._call_window
        if window is None:
            return CognitiveEngine(self.rt.provider, self.rt.db, self.rt.audit, self.rt.load_workflow())
        oid, t0, left = window

        def abort() -> str | None:
            if self.rt.governor.is_stopped():
                return "emergency stop"
            obj = self.store.get(oid)
            return f"objective is {obj['status']}" if obj["status"] in (S.paused.value, S.cancelled.value) else None
        return CognitiveEngine(self.rt.provider, self.rt.db, self.rt.audit, self.rt.load_workflow(),
                               time_left=lambda: left - (time.monotonic() - t0), abort_check=abort)

    def _tool_ctx(self, oid: str, task_id: str | None) -> ToolContext:
        return ToolContext(objective_id=oid, task_id=task_id, workspace=self.rt.workspace(oid),
                           sandbox=self.rt.sandbox, memory=self.rt.memory, skills=self.rt.skills,
                           approvals=self.rt.approvals, max_file_bytes=self.rt.policy.tools.max_file_bytes,
                           project_root=self.rt.settings.project_root,
                           propose_patch=lambda title, rationale, diff: self._propose_patch(oid, title, rationale, diff))

    def _propose_patch(self, oid: str, title: str, rationale: str, diff: str) -> dict:
        from ..evolution import EvolutionEngine
        return EvolutionEngine(self.rt).submit_patch(title, rationale, diff, proposed_by="agent", objective_id=oid)

    def _skills_brief(self, text: str) -> list[dict]:
        return [{"name": s["name"], "version": s["version"], "description": s["description"], "usage": s["usage"],
                 "capabilities": s["capabilities"], "limitations": s["limitations"]}
                for s in self.rt.skills.find_relevant(text)]

    def _context(self, obj: dict) -> dict:
        ws = self.rt.workspace(obj["id"])
        inputs = sorted(p.relative_to(ws).as_posix() for p in (ws / "inputs").glob("*")) if (ws / "inputs").is_dir() else []
        n = self.rt.load_workflow().get("max_context_memories", 6)
        # Inherited evidence only: this objective's own records are working context, never "experience".
        # Inherited evidence only, ranked by explainable relevance, one record per paraphrase cluster
        # (memory/consolidate.py). Records not selected stay retrievable through memory_search.
        sel = select_context(self.rt.memory, obj["description"], obj["id"], n)
        prefs = [p for p in self.rt.memory.list("preference", limit=40, current_only=True)
                 if p["objective_id"] != obj["id"]][:20]
        mems = sel["experience"] + sel["knowledge"] + sel["hypotheses"]
        self._last_context_ids = [m["id"] for m in mems] + [p["id"] for p in prefs]

        def brief(m):
            extra = {k: m[k] for k in ("relevance", "shared_terms") if k in m}
            return {"content": m["content"][:900 if m["kind"] == "episodic" else 600], **self.rt.memory.provenance(m),
                    **extra}
        experience = [brief(m) for m in sel["experience"]]
        knowledge = [brief(m) for m in sel["knowledge"]]
        hypotheses = [brief(m) for m in sel["hypotheses"]]
        model = self_model(self.rt, obj["authorized_capabilities"])
        model.pop("approved_skills", None)  # relevance-ranked list below
        return {
            "objective": {"description": obj["description"], "success_criteria": obj["success_criteria"],
                          "constraints": obj["constraints"]},
            "input_files": inputs,
            "operator_preferences": [brief(p) for p in prefs],
            "capabilities": model,
            "approved_skills": self._skills_brief(obj["description"]),
            "relevant_experience": experience,
            "validated_knowledge": knowledge,
            "unverified_hypotheses": hypotheses,
        }

    def _input_previews(self, oid: str, files: list[str], limit: int) -> dict[str, dict]:
        """The start of each operator-provided text file, so code is not planned against guessed columns (D007 H3).
        A partial preview says so; the whole file stays available through file_read."""
        out = {}
        for rel in files[:6]:
            try:
                text = self.rt.workspace(oid).joinpath(rel).read_bytes().decode("utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            part = text if len(text) <= limit else text[:limit].rsplit("\n", 1)[0]
            out[rel] = {"start_of_file": part, "shown": "whole file" if part == text else
                        f"PARTIAL: first {len(part)} of {len(text)} characters"}
        return out

    def _observations(self, oid: str) -> list[dict]:
        out = []
        for t in self.store.tasks(oid):
            if t["status"] != TaskStatus.succeeded.value:
                continue
            args = {k: (v[:120] + "..." if isinstance(v, str) and len(v) > 120 else v) for k, v in t["args"].items()}
            out.append({"task": t["key"], "plan_version": t["plan_version"], "tool": t["tool"], "args": args,
                        "output": dumps(t["result"])[:1500]})
        return out[-12:]

    def _plan_record(self, obj: dict, feedback: list[str]) -> dict:
        rec = dict(obj["plan"] or {"version": 0})
        rec["feedback"] = list(rec.get("feedback", [])) + feedback
        return rec

    def _refresh_usage(self, oid: str, c: Counters) -> Counters:
        tc = self.rt.db.one("SELECT COUNT(*) AS n FROM tool_executions WHERE objective_id=?", (oid,))["n"]
        mc = self.rt.db.one("SELECT COUNT(*) AS n, COALESCE(SUM(prompt_tokens),0) AS p, "
                            "COALESCE(SUM(completion_tokens),0) AS o FROM model_calls WHERE objective_id=?", (oid,))
        c.tool_calls, c.model_calls = tc, mc["n"]
        c.prompt_tokens, c.completion_tokens = mc["p"], mc["o"]
        return c

    @staticmethod
    def _limit_breach(c: Counters, limits: dict) -> str | None:
        if c.iterations - c.iterations_base >= limits["max_iterations"]:
            return f"max_iterations ({limits['max_iterations']})"
        if c.tool_calls - c.tool_calls_base >= limits["max_tool_calls"]:
            return f"max_tool_calls ({limits['max_tool_calls']})"
        if c.model_calls - c.model_calls_base >= limits["max_model_calls"]:
            return f"max_model_calls ({limits['max_model_calls']})"
        if c.active_seconds - c.seconds_base >= limits["max_wall_seconds"]:
            return f"max_wall_seconds ({limits['max_wall_seconds']})"
        return None

    def _decision(self, oid: str, event: str, summary: str, data: dict) -> None:
        self.rt.audit.record("agent", event, summary, objective_id=oid, data=data)

    def _record_failure(self, oid, task, error, action, diagnosis, modified_args, recovered, reason: str = ""):
        self.rt.audit.record("agent", "decision.recovery",
                             f"Task {task['key']} failed -> {action}: {diagnosis[:160]}", objective_id=oid,
                             task_id=task["id"],
                             data={"task": task["key"], "tool": task["tool"], "error": error[:500], "action": action,
                                   "diagnosis": diagnosis, "reason": reason, "modified_args": modified_args,
                                   "recovered": recovered})


def _compact(value, limit: int = 4000):
    text = dumps(value)
    if len(text) <= limit:
        return value
    return {"truncated": text[:limit]}


TERMINAL = {s.value for s in TERMINAL_STATUSES}
__all__ = ["Orchestrator", "SimulatedCrash", "TERMINAL", "Plan"]
