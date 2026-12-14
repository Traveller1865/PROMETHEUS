"""Directive 007: deterministic constraints, plan review, compact requests. No model is used."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from prometheus.cognition import compact
from prometheus.cognition.constraints import check, extract, measure_duration
from prometheus.cognition.lint import align_checks, critique_triggers, lint_plan
from prometheus.execution import builtin_tools
from prometheus.models import ModelError, ModelProvider, ModelResponse, ModelUsage
from prometheus.objectives import Orchestrator
from prometheus.schemas import ObjectiveAnalysis, ObjectiveCreate, Plan

ROOT = Path(__file__).resolve().parents[2]
OBJ = "Write agenda.md: a one-hour agenda for our planning meeting."


def agenda(*minutes):
    return "# Agenda\n\n" + "\n".join(f"## Part {i} ({m} min)\n" for i, m in enumerate(minutes))


def plan(content, **kw):
    return Plan.model_validate({"rationale": "r", "tasks": [{"key": "t1", "description": "d", "tool": "file_write",
                                                             "args": {"path": "agenda.md", "content": content}}],
                                "success_checks": [{"kind": "file_exists", "params": {"path": "agenda.md"}}], **kw})


def test_calibration_set_is_fully_agreed():
    r = subprocess.run([sys.executable, str(ROOT / "experiments/d007/calibrate.py")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_segment_with_a_summary_word_in_its_title_is_counted():
    assert measure_duration("## Intro (5 min)\n## Budget Discussion (10 mins)\n")[0] == 15


def test_unmeasurable_is_not_satisfied():
    c = next(c for c in extract(OBJ) if c.kind == "total_duration")
    assert not check(c, "# One-hour agenda\n- talk\n")["ok"] and not check(c, None)["ok"]


def test_ambiguous_constraints_are_never_authoritative():
    cs = extract("Write plan.md: an agenda for a half-hour call and a 2-hour workshop.")
    assert {c.status for c in cs if c.kind == "total_duration"} == {"ambiguous"}


def test_lint_reports_unmet_requirement_and_bad_arguments():
    tools, cs = builtin_tools(), extract(OBJ)
    assert lint_plan(plan(agenda(20, 40)), tools, cs, [], [], []) == []
    assert "70 minutes" in lint_plan(plan(agenda(30, 40)), tools, cs, [], [], [])[0]
    bad = plan(agenda(20, 40))
    bad.tasks[0].args = {"path": "agenda.md"}
    assert "invalid arguments" in lint_plan(bad, tools, cs, [], [], [])[0]


def test_numbered_headings_do_not_fail_the_models_own_check():
    """Regression (D007 H1): correct deliverable, but the check said 'Safety Briefing' and the heading '2. Safety Briefing'."""
    p = plan("# A\n## 1. Intro (20 min)\n## 2. Safety Briefing (40 min)\n")
    p.success_checks[0].kind, p.success_checks[0].params = "markdown_headings", {"path": "agenda.md",
                                                                                 "headings": ["Safety Briefing"]}
    assert align_checks(p) and p.success_checks[0].params["headings"] == ["2. Safety Briefing (40 min)"]
    assert lint_plan(p, builtin_tools(), extract(OBJ), [], [], []) == []


def test_contradictory_own_check_is_reported_before_execution():
    p = plan(agenda(20, 40))
    p.success_checks[0].kind, p.success_checks[0].params = "file_contains", {"path": "agenda.md", "text": ["Lunch"]}
    assert "contradicts" in lint_plan(p, builtin_tools(), extract(OBJ), [], [], [])[0]


def test_critique_triggers():
    p = plan(agenda(20, 40))
    assert critique_triggers(p, {}, extract(OBJ), 0, 0) == []
    assert critique_triggers(p, {"knowledge_conflicts": [{}]}, [], 0, 0)
    assert critique_triggers(p, {}, [], 1, 0) and critique_triggers(p, {}, [], 0, 1)


def test_compact_rendering_keeps_evidence_and_shares_a_prefix():
    mem = {"id": "mem_1", "trust": "operator", "validation_status": "contested", "contested_with": "mem_2",
           "content": "Rui is allergic to nuts – severe", "relevance": 0.4, "source": "operator"}
    cap = {"available_tools": [{"tool": "file_write", "description": "Write.", "limitations": [],
                                "args": {"path": "string, required", "mode": "string, optional (default 'w')"}},
                               {"tool": "propose_skill", "description": "Submit.", "limitations": [], "args": {}}],
           "unavailable_capabilities": [{"capability": "browser", "status": "unavailable"}],
           "requires_human_approval": ["skill registration"], "environment": ["no network"]}
    ctx = {"objective": {"description": "do x"}, "operator_preferences": [mem], "capabilities": cap,
           "relevant_experience": []}
    s1, p1 = compact.render("SYS", "understand it", ctx, {"relevant_experience"})
    s2, p2 = compact.render("SYS", "plan it", ctx | {"analysis": {"intent": "x"}}, {"relevant_experience"})
    for needle in ("mem_1", "contested_with", "mem_2", "Rui is allergic to nuts – severe", '"trust":"operator"'):
        assert needle in p1
    assert "relevance" not in p1 and "file_write(path: string, mode: string = 'w')" in s1
    assert "propose_skill" in s1 and "Submit." not in s1         # still named, so nothing is hidden silently
    assert s1 == s2 and p1.split("TASK:")[0] == p2.split("TASK:")[0]


def test_tool_enum_limits_the_schema():
    s = compact.constrain_tools(Plan.model_json_schema(), ["file_write"])
    assert s["$defs"]["PlannedTask"]["properties"]["tool"]["enum"] == ["file_write"]
    assert "enum" not in Plan.model_json_schema()["$defs"]["PlannedTask"]["properties"]["tool"]


def test_consequential_fields_are_mandatory_in_the_request_schema():
    """Regression: P-000 skipped the optional durable_facts field and lost an operator statement."""
    req = json.loads((ROOT / "prometheus/workflows/local.json").read_text())["request"]["required"]
    s = compact.require_fields(ObjectiveAnalysis.model_json_schema(), req)
    assert {"durable_facts", "knowledge_conflicts", "intent", "summary"} <= set(s["required"])
    assert "verbatim_quote" in s["$defs"]["KnowledgeConflict"]["required"]


def test_plan_length_is_bounded_in_the_request_schema():
    """Regression (D007 H1/H2): 40 repeated tasks, and endless closing braces, each burned a whole token allowance."""
    req = json.loads((ROOT / "prometheus/workflows/local.json").read_text())["request"]
    s = compact.limit_items(Plan.model_json_schema(), req["max_items"])
    assert s["properties"]["tasks"]["maxItems"] == 8 and req["stop"]


class Scripted(ModelProvider):
    """Returns prepared plans in order; every other purpose gets a minimal valid answer."""
    name = model = "scripted"

    def __init__(self, *plans, error=None):
        self.plans, self.calls, self.error = list(plans), [], error

    def generate(self, request):
        self.calls.append(request.purpose)
        if self.error:
            raise self.error
        out = {"understand": lambda: ObjectiveAnalysis(intent="agenda", summary="s", requirements=["one hour"]).model_dump_json(),
               "plan": lambda: (self.plans.pop(0) if len(self.plans) > 1 else self.plans[0]).model_dump_json(),
               "critique": lambda: '{"approve": true}',
               "lessons": lambda: '{"outcome_summary": "x"}'}[request.purpose]()
        return ModelResponse(content=out, usage=ModelUsage(provider="scripted", model="scripted", prompt_tokens=1,
                                                           completion_tokens=1, latency_ms=1))


def run(rt, provider, workflow="local", **kw):
    rt.provider = provider
    rt.settings.workflow_path = ROOT / f"prometheus/workflows/{workflow}.json"
    orch = Orchestrator(rt, **kw)
    return orch, orch.run(orch.submit(ObjectiveCreate(description=OBJ)))


def test_wrong_duration_is_repaired_before_execution(rt):
    p = Scripted(plan(agenda(30, 40)), plan(agenda(20, 40)))
    _, obj = run(rt, p)
    assert obj["status"] == "completed"
    assert p.calls == ["understand", "plan", "plan", "critique", "lessons"]      # a failed check triggers the critique
    kinds = [r["kind"] for r in obj["evaluation"]["results"]]
    assert "constraint:total_duration" in kinds
    assert obj["evaluation"]["not_verified"]["model_interpretation"] == ["one hour"]


def test_input_previews_are_bounded_and_say_when_partial(rt):
    """Regression (D007 H3): a script was planned against a guessed column name."""
    orch = Orchestrator(rt)
    oid = orch.submit(ObjectiveCreate(description=OBJ, inputs={"a.csv": "item,price\nx,$1\n", "b.csv": "row\n" * 50}))
    p = orch._input_previews(oid, ["inputs/a.csv", "inputs/b.csv"], 40)
    assert p["inputs/a.csv"] == {"start_of_file": "item,price\nx,$1\n", "shown": "whole file"}
    assert p["inputs/b.csv"]["shown"].startswith("PARTIAL: first") and len(p["inputs/b.csv"]["start_of_file"]) <= 40


def test_sound_simple_plan_skips_the_model_critique(rt):
    p = Scripted(plan(agenda(20, 40)))
    _, obj = run(rt, p)
    assert obj["status"] == "completed" and "critique" not in p.calls
    assert rt.audit.entries(obj["id"], event_prefix="decision.critique_skipped")


@pytest.mark.parametrize("workflow", ["default", "local"])
def test_objective_never_completes_with_an_unmet_verified_constraint(rt, workflow):
    _, obj = run(rt, Scripted(plan(agenda(30, 40))), workflow)
    assert obj["status"] == "needs_human"


def test_baseline_reproduces_the_original_false_completion(rt):
    _, obj = run(rt, Scripted(plan(agenda(30, 40))), "default", enforce_constraints=False)
    assert obj["status"] == "completed"


def test_resource_deferral_pauses_and_can_be_resumed(rt):
    orch, obj = run(rt, Scripted(plan(agenda(20, 40)), error=ModelError("low memory", kind="resource_limited")))
    assert obj["status"] == "paused" and "deferred" in obj["status_reason"]
    rt.provider = Scripted(plan(agenda(20, 40)))
    orch.resume(obj["id"])
    assert orch.run(obj["id"])["status"] == "completed"


def test_other_provider_failures_escalate_without_fallback(rt):
    p = Scripted(plan(agenda(20, 40)), error=ModelError("down", kind="unavailable"))
    _, obj = run(rt, p)
    assert obj["status"] == "needs_human" and "unavailable" in obj["status_reason"]
    rows = rt.db.all("SELECT DISTINCT provider FROM model_calls")
    assert [r["provider"] for r in rows] == ["scripted"]


def test_local_workflow_prompts_cover_every_purpose():
    base = json.loads((ROOT / "prometheus/workflows/default.json").read_text())
    local = json.loads((ROOT / "prometheus/workflows/local.json").read_text())
    assert set(local["prompts"]) == set(base["prompts"])
