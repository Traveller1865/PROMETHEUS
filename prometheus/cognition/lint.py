"""Deterministic plan review (Directive 007 §8): everything about a plan that can be decided without a model."""

from __future__ import annotations

import re
from typing import Any

from pydantic import ValidationError

from ..schemas import Plan
from .constraints import Constraint, check

CHECK_PARAMS = {"file_exists": ("path",), "file_contains": ("path", "text"), "markdown_headings": ("path", "headings"),
                "json_file_keys": ("path", "keys"), "python_exit_zero": ("script",), "skill_status": ("name", "status"),
                "no_new_file_matching": ("pattern",)}


def _clean(path: Any) -> str:
    return str(path or "").removeprefix("./")


def lint_plan(plan: Plan, tools: dict, constraints: list[Constraint], inputs: list[str], existing: list[str],
              skills: list[str]) -> list[str]:
    """Problems found (empty = sound as far as deterministic checks can tell). Assumes validate_plan passed."""
    problems: list[str] = []
    written: dict[str, str | None] = {}         # path -> planned text (None = produced by a script or skill)
    opaque = partial = False
    available = set(inputs) | set(existing)
    for t in plan.tasks:
        try:
            args = tools[t.tool].Args.model_validate(t.args)
        except ValidationError as e:
            errs = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:3])
            need = ", ".join(tools[t.tool].Args.model_fields)
            problems.append(f"task {t.key}: invalid arguments for {t.tool}({need}): {errs}")
            continue
        if t.tool == "file_write":
            written[_clean(args.path)] = args.content
        elif t.tool == "file_read" and _clean(args.path) not in available | set(written) and not opaque:
            problems.append(f"task {t.key}: reads {args.path}, which is neither an input nor written earlier")
        elif t.tool == "python_exec":
            if _clean(args.script) not in available | set(written):
                problems.append(f"task {t.key}: script {args.script} is never written")
            opaque = True
        elif t.tool == "invoke_skill":
            if args.name not in skills:
                problems.append(f"task {t.key}: no approved skill named {args.name!r}")
            opaque = True
        partial = partial or t.replan_after
    for c in plan.success_checks:
        missing = [k for k in CHECK_PARAMS[c.kind] if not c.params.get(k)]
        if missing:
            problems.append(f"success check {c.kind}: missing params {missing}")
    if partial:            # the plan says it will be completed after an observation; its deliverables come later
        return problems
    for c in constraints:
        if c.status != "verified":
            continue
        if c.path in written:
            r = check(c, written[c.path])
            if not r["ok"]:
                problems.append(f"requirement \"{c.quote}\" is not met by the planned {c.path}: {r['detail']}")
        elif c.kind == "file_required" and c.path not in available and not opaque:
            problems.append(f"no task produces {c.path}")
    return problems


def critique_triggers(plan: Plan, analysis: dict, constraints: list[Constraint], repairs: int, replans: int) -> list[str]:
    """Reasons to spend a model call on reviewing a plan that already passed every deterministic check."""
    out = []
    if repairs:
        out.append(f"deterministic checks failed {repairs} time(s)")
    if replans:
        out.append("an earlier plan for this objective failed")
    if analysis.get("missing_information"):
        out.append("information is missing")
    if analysis.get("capability_gaps"):
        out.append("capability gaps were reported")
    if analysis.get("knowledge_conflicts"):
        out.append("retrieved knowledge conflicts with the objective")
    if any(c.status == "ambiguous" for c in constraints):
        out.append("a requirement is ambiguous")
    if len(plan.tasks) > 5:
        out.append(f"{len(plan.tasks)} tasks")
    used = {t.tool for t in plan.tasks}
    if used & {"propose_skill", "propose_code_change"}:
        out.append("consequential proposal")
    if "python_exec" in used:
        out.append("executes new code")
    text = " ".join(str(x) for x in (analysis.get("requirements") or []))
    if re.search(r"\b(unclear|ambiguous|unsure|uncertain)\b", text, re.I):
        out.append("the analysis reports uncertainty")
    return out
