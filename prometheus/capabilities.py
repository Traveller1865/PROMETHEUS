"""Capability registry: PROMETHEUS's model of itself.

Single source for: the planner's self-model (what it can do, cannot do, needs approval for),
the /api/capabilities endpoint, and docs/CAPABILITY_REGISTRY.md. Everything is derived
from live state (policy, tools, sandbox, skills, memory, execution history) - never
hand-maintained, so it cannot drift from reality.
"""

from __future__ import annotations

import json
from typing import Any

from .db import now


def compact_args(schema: dict) -> dict[str, str]:
    """Pydantic JSON schema -> {"arg": "type, required|optional[=default]"} for prompts."""
    props, required = schema.get("properties", {}), set(schema.get("required", []))
    out = {}
    for name, p in props.items():
        t = p.get("type")
        if not t and "anyOf" in p:
            t = "|".join(x.get("type", "?") for x in p["anyOf"])
        if t == "array":
            t = f"array of {p.get('items', {}).get('type', 'any')}"
        out[name] = f"{t}, " + ("required" if name in required else f"optional (default {p.get('default')!r})")
    return out


def _performance(rt) -> dict[str, dict]:
    rows = rt.db.all("SELECT tool, COUNT(*) AS calls, SUM(ok) AS ok, AVG(duration_ms) AS ms, MAX(started_at) AS last "
                     "FROM tool_executions WHERE status='completed' GROUP BY tool")
    return {r["tool"]: {"calls": r["calls"], "success_rate": round((r["ok"] or 0) / r["calls"], 3),
                        "avg_ms": round(r["ms"] or 0, 1), "last_used": r["last"]} for r in rows}


def build_registry(rt, authorized: list[str] | None = None, probe: bool = True) -> dict[str, Any]:
    """Each tool carries a readiness ladder (Directive 006 §2):
    defined (in the architecture) -> permitted (governance + objective) -> dependencies_present (e.g. a sandbox
    backend was selected) -> operational (a bounded live check passed) -> demonstrated (succeeded here before).
    A tool is offered to the planner only if it is permitted AND operational; the existence of a sandbox object
    is not enough. probe=False skips the live check (operational is then reported as unknown)."""
    pol = rt.policy.tools
    perf = _performance(rt)
    check = rt.sandbox_check() if probe and hasattr(rt, "sandbox_check") else None
    caps = []
    for t in rt.tools.values():
        if t.name in pol.disabled_interfaces or t.validation == "planned":
            permission = "unavailable (not enabled in this version; a human must enable it in governance policy)"
        elif t.name not in pol.enabled:
            permission = "denied by governance policy"
        elif t.name in pol.require_approval:
            permission = "requires per-call human approval"
        elif authorized is not None and t.name not in authorized:
            permission = "not authorized for this objective"
        else:
            permission = "allowed"
        status = t.validation
        needs_sandbox = "sandbox" in t.dependencies
        deps_present = (rt.sandbox is not None) if needs_sandbox else True
        if not needs_sandbox:
            operational = True
        elif not deps_present:
            operational = False
        else:
            operational = check["operational"] if check else None
        p = perf.get(t.name, {"calls": 0})
        readiness = {"defined": True, "permitted": permission == "allowed", "dependencies_present": deps_present,
                     "operational": operational, "demonstrated": bool(p.get("calls") and p.get("success_rate"))}
        if needs_sandbox and not deps_present:
            status, permission = "unavailable: no isolated sandbox on this host", "refused (no sandbox)"
        elif needs_sandbox and operational is False:
            status = "unavailable: sandbox present but its live check failed"
            permission = f"refused (sandbox not operational: {check['detail'][:160]})"
        caps.append({"id": f"tool:{t.name}", "kind": "tool" if t.validation != "planned" else "interface",
                     "name": t.name, "version": t.version, "description": t.description,
                     "validation_status": status, "permission": permission, "readiness": readiness,
                     "dependencies": list(t.dependencies), "limitations": list(t.limitations),
                     "args": compact_args(t.Args.model_json_schema()), "idempotent": t.idempotent,
                     "performance": perf.get(t.name, {"calls": 0})})
    for s in rt.skills.list():
        if s["status"] not in ("approved", "proposed"):
            continue
        caps.append({"id": f"skill:{s['name']}@{s['version']}", "kind": "skill", "name": s["name"],
                     "version": str(s["version"]), "description": s["description"], "usage": s["usage"],
                     "validation_status": "validated (tests + operator approval)" if s["status"] == "approved"
                     else "pending operator approval (tests passed)",
                     "permission": "allowed via invoke_skill" if s["status"] == "approved" else "requires human approval",
                     "dependencies": ["tool:invoke_skill", "sandbox"], "limitations": s["limitations"],
                     "capabilities": s["capabilities"],
                     "performance": {"calls": s["usage_count"],
                                     "success_rate": round(s["success_count"] / s["usage_count"], 3)
                                     if s["usage_count"] else None}})
    knowledge = {r["kind"]: {} for r in rt.db.all("SELECT DISTINCT kind FROM memories")}
    for r in rt.db.all("SELECT kind, validation_status, COUNT(*) AS n FROM memories GROUP BY kind, validation_status"):
        knowledge[r["kind"]][r["validation_status"]] = r["n"]
    return {"generated_at": now(), "sandbox": {**rt.sandbox_info(), "live_check": check},
            "models": rt.provider.describe(),
            "capabilities": caps, "knowledge": knowledge,
            "approval_required_for": [x for x, on in (("skill registration", rt.policy.approval.skill_registration),
                                                      ("promotion of self-improvements",
                                                       rt.policy.approval.evolution_promotion)) if on]
            + ["evaluation of code-change proposals (Level 1)"],
            "outside_autonomous_authority": [f"{p} (Level 0: human only)" for p in rt.policy.mutability.level0]}


def self_model(rt, authorized: list[str] | None = None) -> dict[str, Any]:
    """Compact registry view for prompts: the system's knowledge of its own abilities and limits."""
    reg = build_registry(rt, authorized)
    can, cannot = [], []
    for c in reg["capabilities"]:
        if c["kind"] == "tool" and c["permission"] == "allowed":
            perf = c["performance"]
            can.append({"tool": c["name"], "description": c["description"], "args": c["args"],
                        "limitations": c["limitations"],
                        **({"observed_success_rate": perf["success_rate"]} if perf.get("calls") else {})})
        elif c["kind"] in ("tool", "interface"):
            cannot.append({"capability": c["name"], "description": c["description"], "status": c["permission"]})
    skills = [{"skill": c["name"], "version": c["version"], "description": c["description"], "usage": c.get("usage"),
               "limitations": c["limitations"]} for c in reg["capabilities"]
              if c["kind"] == "skill" and c["permission"].startswith("allowed")
              and any(t["tool"] == "invoke_skill" for t in can)]  # a skill runs only if invoke_skill is operational
    return {"available_tools": can, "approved_skills": skills, "unavailable_capabilities": cannot,
            "requires_human_approval": reg["approval_required_for"],
            "environment": ["sandboxed code has no network access and only the Python standard library",
                            "files can only be written inside this objective's workspace",
                            "input files provided by the operator are under inputs/"]}


def to_markdown(reg: dict) -> str:
    lines = ["# Capability Registry (generated)", "",
             f"Generated {reg['generated_at']} from live state. Sandbox: **{reg['sandbox']['backend']}** — "
             f"{reg['sandbox']['isolation']}.", "",
             "Regenerate with `python -m prometheus capabilities --markdown` (live view: `GET /api/capabilities`). "
             "Each entry is derived from governance policy, the tool contract, the sandbox and execution history, "
             "so it cannot drift from what the system can actually do.", "",
             "| Capability | Kind | Version | Validation | Permission | Dependencies | Limitations | Performance |",
             "|---|---|---|---|---|---|---|---|"]
    for c in reg["capabilities"]:
        p = c["performance"]
        perf = f"{p['calls']} calls, {p.get('success_rate')} ok" if p.get("calls") else "no history"
        lines.append(f"| `{c['name']}` | {c['kind']} | {c['version']} | {c['validation_status']} | {c['permission']} | "
                     f"{', '.join(c['dependencies']) or '—'} | {'; '.join(c['limitations']) or '—'} | {perf} |")
    lines += ["", "## Models", "", f"```json\n{json.dumps(reg['models'], indent=2)}\n```"]
    lines += ["", "## Knowledge", ""]
    if reg["knowledge"]:
        for kind, by in sorted(reg["knowledge"].items()):
            lines.append(f"- **{kind}**: " + ", ".join(f"{k}={v}" for k, v in sorted(by.items())))
    else:
        lines.append("- (empty)")
    lines += ["", "## Requires human approval", ""] + [f"- {x}" for x in reg["approval_required_for"]]
    lines += ["", "## Outside autonomous modification authority", ""] + \
        [f"- `{x}`" for x in reg["outside_autonomous_authority"]]
    return "\n".join(lines) + "\n"
