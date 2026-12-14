"""Compact, cache-friendly request rendering (Directive 007 §5). Enabled by a workflow's "request" section.

Order: [system + tool list] [shared context] [role instructions] [role-specific context]. `understand` and `plan` of
one objective share everything before the role instructions, so the server's prefix cache can skip it.
Compaction removes formatting, empty fields and ranking metadata. It never shortens or drops evidence text: every
memory keeps its id, trust, validation status, source, date, conflict links and full content.
"""

from __future__ import annotations

import json
import re
from typing import Any

# Listed with their arguments only when the objective calls for them. They stay permitted either way, and are named.
SITUATIONAL = {
    "propose_skill": r"\b(skill|reusable|re-usable|tool)\b",
    "source_list": r"\b(prometheus|source code|own code|yourself)\b",
    "source_read": r"\b(prometheus|source code|own code|yourself)\b",
    "propose_code_change": r"\b(prometheus|source code|own code|yourself)\b",
}
SHARED = ("objective", "input_files", "operator_preferences", "approved_skills", "relevant_experience",
          "validated_knowledge", "unverified_hypotheses")
MEMORY_KEYS = ("operator_preferences", "relevant_experience", "validated_knowledge", "unverified_hypotheses")
MEMORY_DROP = {"relevance", "shared_terms", "cluster", "cluster_size", "from_objective", "basis", "experience_id",
               "scope_hint", "kind", "category"}


def dumps(v: Any) -> str:
    return json.dumps(v, separators=(",", ":"), ensure_ascii=False, default=str)


def prune(v: Any) -> Any:
    """Drop None, "", [] and {} (absent = empty; the system prompt says so). Keeps False and 0."""
    if isinstance(v, dict):
        return {k: p for k, x in v.items() if (p := prune(x)) not in (None, "", [], {})}
    if isinstance(v, list):
        return [prune(x) for x in v]
    return v


def signature(tool: dict) -> str:
    args = []
    for name, spec in tool["args"].items():
        kind, _, rest = spec.partition(", ")
        default = re.search(r"default (.*)\)$", rest)
        args.append(f"{name}: {kind}" + (f" = {default.group(1)}" if default else ""))
    return f"{tool['tool']}({', '.join(args)})"


def relevant_tools(tools: list[dict], objective: dict) -> tuple[list[dict], list[str]]:
    text = dumps(objective)
    shown = [t for t in tools if t["tool"] not in SITUATIONAL or re.search(SITUATIONAL[t["tool"]], text, re.I)]
    return shown, [t["tool"] for t in tools if t not in shown]


def capabilities_text(cap: dict, objective: dict) -> str:
    shown, other = relevant_tools(cap["available_tools"], objective)
    lines = ["Available tools:"]
    for t in shown:
        rate = t.get("observed_success_rate")
        lim = f" Limits: {'; '.join(t['limitations'])}." if t["limitations"] else ""
        low = f" Succeeded in only {rate:.0%} of earlier calls." if rate is not None and rate < 0.8 else ""
        lines.append(f"- {signature(t)}: {t['description']}{lim}{low}")
    if other:
        lines.append(f"Also permitted, for work on PROMETHEUS itself or its skill library: {', '.join(other)}.")
    by: dict[str, list[str]] = {}
    for c in cap["unavailable_capabilities"]:
        by.setdefault(c["status"], []).append(c["capability"])
    for status, names in by.items():
        lines.append(f"Not available: {', '.join(names)} ({status}).")
    lines.append(f"Needs human approval: {', '.join(cap['requires_human_approval'])}.")
    lines += [f"Environment: {'; '.join(cap['environment'])}."]
    return "\n".join(lines)


def _section(key: str, value: Any, untrusted: set[str]) -> str | None:
    if key in MEMORY_KEYS and isinstance(value, list):
        value = [{k: x for k, x in m.items() if k not in MEMORY_DROP} for m in value]
    value = prune(value)
    if value in (None, "", [], {}):
        return None
    body = dumps(value)
    return f"{key}:\n<untrusted_data>\n{body}\n</untrusted_data>" if key in untrusted else f"{key}:\n{body}"


def render(system: str, instructions: str, ctx: dict[str, Any], untrusted: set[str]) -> tuple[str, str]:
    """(system text, user prompt)."""
    if "capabilities" in ctx:
        system += "\n\n" + capabilities_text(ctx["capabilities"], ctx.get("objective", {}))
    shared = [_section(k, ctx[k], untrusted) for k in SHARED if k in ctx]
    rest = [_section(k, v, untrusted) for k, v in ctx.items() if k not in SHARED and k != "capabilities"]
    return system, "\n\n".join(x for x in [*shared, "TASK: " + instructions, *rest] if x)


def constrain_tools(schema: dict, tools: list[str]) -> dict:
    """Restrict PlannedTask.tool to the authorized tools, so the grammar cannot emit an invented one."""
    schema = json.loads(json.dumps(schema))
    task = schema.get("$defs", {}).get("PlannedTask")
    if task and tools:
        task["properties"]["tool"]["enum"] = sorted(tools)
    return schema


def require_fields(schema: dict, required: dict[str, list[str]]) -> dict:
    """Make consequential optional fields mandatory in the schema the model sees, so "none" is stated ([]) instead of
    silently skipped. {schema title: [fields]}. Pydantic validation is unchanged."""
    schema = json.loads(json.dumps(schema))
    for part in [schema, *schema.get("$defs", {}).values()]:
        want = [f for f in required.get(part.get("title"), []) if f in part.get("properties", {})]
        if want:
            part["required"] = [f for f in part["properties"] if f in {*part.get("required", []), *want}]
    return schema


def limit_items(schema: dict, limits: dict[str, dict[str, int]]) -> dict:
    """Bound list lengths in the schema the model sees ({schema title: {field: max}}), so a repetition loop ends."""
    schema = json.loads(json.dumps(schema))
    for part in [schema, *schema.get("$defs", {}).values()]:
        for field, n in limits.get(part.get("title"), {}).items():
            if field in part.get("properties", {}):
                part["properties"][field]["maxItems"] = n
    return schema
