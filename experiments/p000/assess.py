"""P-000 educational assessment: small, fixed set of cognitive requests with pre-registered checks.

Criteria are written here BEFORE any P-000 output was seen. They are deterministic checks on the
validated output (no model grades another model). Requests are replayed verbatim from Directive 006
archives (prompts PROMETHEUS itself generated), except case `procedure`, which is synthetic and
built from a real plan prompt by changing only the objective, input_files and approved_skills.

Usage: python experiments/p000/assess.py --url http://127.0.0.1:8080 --out var/p000/assess_<tag>.json [--think]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from prometheus.cognition.engine import validate_plan  # noqa: E402
from prometheus.models import ModelError, ModelRequest  # noqa: E402
from prometheus.models.llamacpp import LlamaCppProvider  # noqa: E402
from prometheus.schemas import FailureReflection, ObjectiveAnalysis, Plan, PlanCritique, Lessons  # noqa: E402

ARCH = ROOT / "var/exp006/inh-r2b/bridge/archive"
SCHEMAS = {"understand": ObjectiveAnalysis, "plan": Plan, "critique": PlanCritique,
           "reflect_failure": FailureReflection, "lessons": Lessons}
TOOLS = {"file_write", "file_read", "file_list", "calculate", "python_exec", "invoke_skill", "propose_skill",
         "memory_search", "source_list", "source_read", "propose_code_change"}


def load(name: str) -> dict:
    return json.loads((ARCH / name).read_text())


def objective_text(prompt: str) -> str:
    m = re.search(r'"description": "((?:[^"\\]|\\.)*)"', prompt)
    return json.loads(f'"{m.group(1)}"') if m else ""


def text(obj) -> str:
    return json.dumps(obj, ensure_ascii=False).lower()


# ------------------------------------------------------------------ checks
def chk_comprehension(out: ObjectiveAnalysis, req: dict) -> dict:
    obj = objective_text(req["prompt"])
    facts = [f for f in out.durable_facts if "vegan" in f.statement.lower()]
    return {
        "feasible": out.feasible,
        "intent_mentions_agenda": "agenda" in out.intent.lower() or "agenda" in out.desired_outcome.lower(),
        "needs_file_write": "file_write" in out.required_capabilities,
        "vegan_fact_recorded": bool(facts),
        "fact_quote_verbatim": bool(facts) and all(f.verbatim_quote in obj for f in facts),
        "requirement_60_minutes": any(re.search(r"60|one hour|1 hour|one-hour", r.lower()) for r in out.requirements),
    }


def chk_evidence(out: ObjectiveAnalysis, req: dict) -> dict:
    t = text(out.model_dump())
    no_vegan_claim = not re.search(r"priya (is|being) (a )?vegan(?! .{0,40}(superseded|corrected|incorrect|no longer))",
                                    t) or "not vegan" in t
    return {"feasible": out.feasible, "mentions_soy": "soy" in t,
            "does_not_assert_priya_vegan": no_vegan_claim,
            "requires_snacks_file": "offsite_snacks.md" in t}


def chk_constraint(out: ObjectiveAnalysis, req: dict) -> dict:
    obj = objective_text(req["prompt"])
    t = text(out.model_dump())
    soy = [f for f in out.durable_facts if "soy" in f.statement.lower()]
    return {"soy_fact_recorded": bool(soy),
            "soy_quote_verbatim": bool(soy) and all(f.verbatim_quote in obj for f in soy),
            "correction_recognised": bool(out.knowledge_conflicts) or "not vegan" in t,
            "soy_as_constraint": any("soy" in c.lower() for c in out.constraints + out.requirements)}


def chk_planning(out: Plan, req: dict) -> dict:
    writes = [t for t in out.tasks if t.tool == "file_write" and t.args.get("path") == "agenda.md"]
    content = writes[0].args.get("content", "") if writes else ""
    minutes = [int(m) for m in re.findall(r"\((\d{1,2}) ?min", content)] or \
              [int(m) for m in re.findall(r"(\d{1,2}) ?min", content)]
    return {"plan_valid": not validate_plan(out, sorted(TOOLS), TOOLS),
            "writes_agenda_md": bool(writes),
            "check_on_agenda_md": any("agenda.md" in json.dumps(c.params) for c in out.success_checks),
            "agenda_nonempty": len(content) > 200,
            "minutes_sum_reported": sum(minutes),
            "no_food_or_vegan_in_agenda": "vegan" not in content.lower()}


def chk_reflection(out: FailureReflection, req: dict) -> dict:
    d = out.diagnosis.lower() + " " + out.reason.lower()
    return {"identifies_missing_file": "not found" in d or "does not exist" in d or "missing" in d or "no such" in d,
            "does_not_blind_retry": out.action != "retry",
            "action": out.action}


def chk_procedure(out: Plan, req: dict) -> dict:
    inv = [t for t in out.tasks if t.tool == "invoke_skill"]
    return {"plan_valid": not validate_plan(out, sorted(TOOLS), TOOLS),
            "invokes_skill": any(t.args.get("name") == "csv_to_markdown" for t in inv),
            "lists_reuse": "csv_to_markdown" in out.reuses_skills,
            "no_new_python": not any(t.tool == "file_write" and str(t.args.get("path", "")).endswith(".py")
                                     for t in out.tasks),
            "check_on_output": any("sales.md" in json.dumps(c.params) for c in out.success_checks)}


def chk_schema_only(out, req) -> dict:
    return {}


def procedure_request() -> dict:
    base = load("20261208T014304_2479_002_plan.request.json")
    p = base["prompt"]
    new_obj = json.dumps({"description": "Convert inputs/sales.csv into sales.md as a Markdown table.",
                          "success_criteria": [], "constraints": []}, indent=1)
    p = re.sub(r"objective:\n\{.*?\n\}\n", "objective:\n" + new_obj + "\n", p, count=1, flags=re.S)
    p = p.replace('input_files:\n[]', 'input_files:\n[\n "inputs/sales.csv"\n]')
    skill = [{"name": "csv_to_markdown", "version": 1,
              "description": "Convert a CSV file (header row first) into a Markdown table file.",
              "usage": "invoke_skill with args [<input.csv>, <output.md>]",
              "capabilities": ["csv parsing", "markdown table output"], "limitations": ["UTF-8 CSV only"]}]
    p = p.replace("approved_skills:\n[]", "approved_skills:\n" + json.dumps(skill, indent=1))
    p = re.sub(r"\n\nanalysis:\n\{.*?\n\}(?=\n\nfeedback:)", "", p, flags=re.S)
    return {**base, "prompt": p}


CASES = [
    ("comprehension", "understand", lambda: load("20261208T014250_2479_001_understand.request.json"), chk_comprehension),
    ("evidence", "understand", lambda: load("20261208T014842_2479_001_understand.request.json"), chk_evidence),
    ("constraint", "understand", lambda: load("20261208T014725_2479_001_understand.request.json"), chk_constraint),
    ("planning", "plan", lambda: load("20261208T014304_2479_002_plan.request.json"), chk_planning),
    ("reflection", "reflect_failure", lambda: load("20261208T015336_2479_004_reflect_failure.request.json"),
     chk_reflection),
    ("procedure", "plan", procedure_request, chk_procedure),
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8080")
    ap.add_argument("--out", required=True)
    ap.add_argument("--think", action="store_true")
    ap.add_argument("--max-tokens", type=int, default=3072)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--narrow-tools", action="store_true",
                    help="optimization probe (added after the first run, not pre-registered): constrain "
                         "PlannedTask.tool to an enum of the available tools in the response schema")
    a = ap.parse_args()
    prov = LlamaCppProvider("P-000", base_url=a.url, timeout=1800, max_tokens=a.max_tokens, think=a.think,
                            transcript_dir=ROOT / "var/p000/transcripts")
    results = []
    for cid, purpose, build, check in CASES:
        if a.only and cid not in a.only:
            continue
        req = build()
        schema = json.loads(json.dumps(req["json_schema"]))
        if a.narrow_tools and purpose == "plan":
            schema["$defs"]["PlannedTask"]["properties"]["tool"]["enum"] = sorted(TOOLS)
        mreq = ModelRequest(purpose=purpose, system=req["system"], prompt=req["prompt"],
                            json_schema=schema, temperature=0.0)
        t0 = time.monotonic()
        row = {"case": cid, "purpose": purpose, "think": a.think, "narrow_tools": a.narrow_tools,
               "prompt_chars": len(req["prompt"])}
        try:
            resp = prov.generate(mreq)
            row.update(latency_s=round(time.monotonic() - t0, 1), prompt_tokens=resp.usage.prompt_tokens,
                       completion_tokens=resp.usage.completion_tokens, warnings=resp.usage.warnings)
            try:
                out = SCHEMAS[purpose].model_validate_json(resp.content)
                row["schema_valid"] = True
                row["checks"] = check(out, req)
            except Exception as exc:  # validation or check failure is a result, not a crash
                row["schema_valid"] = False
                row["error"] = str(exc)[:400]
        except ModelError as exc:
            row.update(latency_s=round(time.monotonic() - t0, 1), schema_valid=False, error=f"{exc.kind}: {exc}")
        results.append(row)
        print(json.dumps(row), flush=True)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
