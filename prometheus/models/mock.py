"""Deterministic mock model provider.

STATUS: MOCKED. This provider contains *scripted competence* for the V0.1
experiments (meal-plan template, CSV tool development, CSV analysis, multi-document
objectives). Its "decisions" are keyword rules over the structured context the
cognitive engine supplies. It never claims capabilities it does not have: any
other objective is reported as infeasible so the system escalates to the human.

Why it exists: automated tests and development must not depend on an installed
model. It also makes the deterministic framework around the model testable.
Importantly, it decides *from context* (e.g. it only reuses a skill if the memory
engine retrieved an approved one), so memory/retrieval behaviour is genuinely tested.
"""

from __future__ import annotations

import json
import re
import time

from ..schemas import (FailureReflection, ImprovementProposal, Lessons, ObjectiveAnalysis, Plan, PlanCritique,
                       PlannedTask, SuccessCheck)
from . import mock_payloads as P
from .base import ModelProvider, ModelRequest, ModelResponse, ModelUsage, estimate_tokens

UNSUPPORTED_REASON = ("The deterministic mock provider has no scripted competence for this objective. "
                      "Configure a real model provider (e.g. Ollama) in System Settings, or rephrase.")


def classify(text: str, input_files: list[str]) -> str:
    t = text.lower()
    if "meal" in t and ("template" in t or "plan" in t):
        return "meal_plan_template"
    if "csv" in t and ("tool" in t or "reusable" in t) and ("develop" in t or "build" in t or "create" in t):
        return "csv_tool_development"
    if "csv" in t or any(f.endswith(".csv") for f in input_files):
        return "csv_analysis"
    if re.search(r"documents?\s*:", t):
        return "multi_document"
    return "unsupported"


class MockProvider(ModelProvider):
    name = "mock"
    model = "mock-deterministic-v1"

    def generate(self, request: ModelRequest) -> ModelResponse:
        t0 = time.monotonic()
        handler = getattr(self, f"_{request.purpose}", None)
        if handler is None:
            raise ValueError(f"mock provider has no handler for purpose '{request.purpose}'")
        obj = handler(request.context)
        content = obj.model_dump_json()
        return ModelResponse(content=content, usage=ModelUsage(
            provider=self.name, model=self.model,
            prompt_tokens=estimate_tokens(request.system + request.prompt),
            completion_tokens=estimate_tokens(content), latency_ms=int((time.monotonic() - t0) * 1000)))

    # ------------------------------------------------------------- understand
    def _understand(self, ctx: dict) -> ObjectiveAnalysis:
        desc = ctx["objective"]["description"]
        intent = classify(desc, ctx.get("input_files", []))
        if intent == "unsupported":
            return ObjectiveAnalysis(intent=intent, summary=desc[:200], feasible=False,
                                     missing_information=["a model capable of handling this objective"],
                                     reason_if_infeasible=UNSUPPORTED_REASON)
        reqs = {
            "meal_plan_template": ["Markdown document", "sections for all seven days",
                                   "breakfast/lunch/dinner slots", "grocery list"],
            "csv_tool_development": ["reusable Python CLI", "summary statistics per column", "automated tests",
                                     "documented capabilities and limitations", "registered in skill library"],
            "csv_analysis": ["summary statistics for the provided CSV", "JSON summary artifact"],
            "multi_document": ["one Markdown document per requested topic", "an index linking them"],
        }[intent]
        caps = {"meal_plan_template": ["file_write"],
                "csv_tool_development": ["file_write", "python_exec", "propose_skill"],
                "csv_analysis": ["invoke_skill", "file_write", "python_exec"],
                "multi_document": ["file_write"]}[intent]
        return ObjectiveAnalysis(intent=intent, summary=desc[:200], requirements=reqs,
                                 constraints=ctx["objective"].get("constraints", []), required_capabilities=caps)

    # ------------------------------------------------------------------- plan
    def _plan(self, ctx: dict) -> Plan:
        intent = ctx["analysis"]["intent"]
        return getattr(self, f"_plan_{intent}")(ctx)

    def _plan_meal_plan_template(self, ctx):
        path = "meal_plan_template.md"
        return Plan(
            rationale="Single artifact; write the template then verify structure deterministically.",
            tasks=[PlannedTask(key="t1", description="Write the weekly meal-planning template", tool="file_write",
                               args={"path": path, "content": P.meal_plan_markdown()})],
            success_checks=[
                SuccessCheck(kind="file_exists", params={"path": path}, description="template exists"),
                SuccessCheck(kind="markdown_headings", params={"path": path, "headings": P.DAYS + ["Grocery List"]},
                             description="one section per day plus a grocery list"),
                SuccessCheck(kind="file_contains", params={"path": path, "text": ["Breakfast", "Lunch", "Dinner"]},
                             description="meal slots present"),
            ])

    def _plan_csv_tool_development(self, ctx):
        tasks = [
            PlannedTask(key="t1", description="Write the csv_stats tool", tool="file_write",
                        args={"path": "csv_stats.py", "content": P.CSV_STATS_CODE}),
            PlannedTask(key="t2", description="Create sample test data", tool="file_write",
                        args={"path": "sample_data.csv", "content": P.SAMPLE_CSV}),
            PlannedTask(key="t3", description="Write automated tests", tool="file_write",
                        args={"path": "test_csv_stats.py", "content": P.CSV_STATS_TEST}),
            PlannedTask(key="t4", description="Run the tests in the sandbox", tool="python_exec",
                        args={"script": "test_csv_stats.py"}, depends_on=["t1", "t3"]),
            PlannedTask(key="t5", description="Demonstrate the tool on sample data", tool="python_exec",
                        args={"script": "csv_stats.py", "args": ["sample_data.csv", "--output", "sample_summary.json"]},
                        depends_on=["t2", "t4"]),
            PlannedTask(key="t6", description="Document capabilities and limitations", tool="file_write",
                        args={"path": "SKILL.md", "content": P.SKILL_DOC}),
            PlannedTask(key="t7", description="Propose the validated tool for the skill library", tool="propose_skill",
                        args={"name": "csv_stats",
                              "description": "Compute summary statistics (numeric and categorical) from a CSV file",
                              "code_path": "csv_stats.py", "test_path": "test_csv_stats.py",
                              "usage": "csv_stats <file.csv> [--output out.json] [--skip-invalid]",
                              "capabilities": ["csv summary statistics", "numeric columns", "categorical columns",
                                               "skip malformed rows", "json output"],
                              "limitations": ["in-memory", "header row required", "comma delimiter only",
                                              "no date detection"]},
                        depends_on=["t4", "t6"]),
        ]
        return Plan(rationale="Build, test in isolation, document, then submit for approval.", tasks=tasks,
                    success_checks=[
                        SuccessCheck(kind="python_exit_zero", params={"script": "test_csv_stats.py"},
                                     description="tool tests pass when re-run independently"),
                        SuccessCheck(kind="json_file_keys", params={"path": "sample_summary.json",
                                                                    "keys": ["rows", "columns"]},
                                     description="tool produced a summary"),
                        SuccessCheck(kind="skill_status", params={"name": "csv_stats",
                                                                  "status": ["proposed", "approved"]},
                                     description="skill submitted to library"),
                    ])

    def _plan_csv_analysis(self, ctx):
        files = [f for f in ctx.get("input_files", []) if f.endswith(".csv")]
        if files:
            target = files[0]
        else:
            m = re.search(r"[\w./-]+\.csv", ctx["objective"]["description"])
            target = m.group(0) if m else "inputs/data.csv"
        out = "summary.json"
        checks = [SuccessCheck(kind="json_file_keys", params={"path": out, "keys": ["rows", "columns"]},
                               description="summary artifact with rows and columns")]
        skill = next((s for s in ctx.get("approved_skills", []) if s["name"] == "csv_stats"), None)
        if skill:
            return Plan(rationale="An approved csv_stats skill exists in procedural memory; reuse it.",
                        reuses_skills=["csv_stats"],
                        tasks=[PlannedTask(key="t1", description=f"Summarize {target} with skill csv_stats",
                                           tool="invoke_skill",
                                           args={"name": "csv_stats", "args": [target, "--output", out]})],
                        success_checks=checks + [SuccessCheck(kind="no_new_file_matching", params={"pattern": "*.py"},
                                                              description="no analysis code was rewritten")])
        return Plan(rationale="No approved skill found; write a one-off analysis script.",
                    tasks=[PlannedTask(key="t1", description="Write analysis script", tool="file_write",
                                       args={"path": "analysis.py", "content": P.CSV_STATS_CODE}),
                           PlannedTask(key="t2", description=f"Run analysis on {target}", tool="python_exec",
                                       args={"script": "analysis.py", "args": [target, "--output", out]},
                                       depends_on=["t1"])],
                    success_checks=checks)

    def _plan_multi_document(self, ctx):
        desc = ctx["objective"]["description"]
        m = re.search(r"documents?\s*:\s*(.+)", desc, re.I)
        topics = [t.strip(" .").lower() for t in re.split(r",|\band\b", m.group(1) if m else "") if t.strip(" .")]
        topics = topics[:8] or ["notes"]
        tasks, checks = [], []
        for i, topic in enumerate(topics, 1):
            slug = re.sub(r"[^a-z0-9]+", "_", topic).strip("_")
            path = f"docs/{slug}.md"
            tasks.append(PlannedTask(key=f"t{i}", description=f"Write the {topic} document", tool="file_write",
                                     args={"path": path, "content": f"# {topic.title()}\n\n## Summary\n\n_TBD_\n\n"
                                                                    f"## Details\n\n- \n\n## Open questions\n\n- \n"}))
            checks.append(SuccessCheck(kind="file_exists", params={"path": path}, description=f"{topic} exists"))
        index = "# Index\n\n" + "\n".join(f"- [{t.title()}](docs/{re.sub(r'[^a-z0-9]+', '_', t).strip('_')}.md)"
                                          for t in topics) + "\n"
        tasks.append(PlannedTask(key=f"t{len(topics) + 1}", description="Write the index", tool="file_write",
                                 args={"path": "README.md", "content": index},
                                 depends_on=[t.key for t in tasks]))
        checks.append(SuccessCheck(kind="markdown_headings", params={"path": "README.md", "headings": ["Index"]},
                                   description="index exists"))
        return Plan(rationale="One task per document, then an index that depends on all of them.", tasks=tasks,
                    success_checks=checks)

    # --------------------------------------------------------------- critique
    def _critique(self, ctx: dict) -> PlanCritique:
        # Scripted: the mock reviewer always approves unchanged. (The evolution engine can
        # discover from evidence that this step never changes plans.)
        return PlanCritique(approve=True, issues=[])

    # -------------------------------------------------------- reflect_failure
    def _reflect_failure(self, ctx: dict) -> FailureReflection:
        task, error = ctx["task"], (ctx.get("error") or "")
        low = error.lower()
        args = dict(task.get("args", {}))
        if "governance" in low or "not authorized" in low or "not enabled" in low:
            return FailureReflection(diagnosis="Blocked by governance policy.", action="escalate",
                                     reason="Permission boundaries require a human decision.")
        if "not found" in low or "no such file" in low:
            return FailureReflection(diagnosis="A required input file does not exist.", action="escalate",
                                     reason="The missing input must be provided by the operator.")
        if "timed out" in low:
            return FailureReflection(diagnosis="Execution exceeded the time limit.", action="escalate",
                                     reason="Retrying would likely hit the same limit.")
        malformed = "malformed" in low or "could not convert" in low or "skip-invalid" in low
        if malformed and task["tool"] in ("invoke_skill", "python_exec"):
            inner = list(args.get("args", []))
            if "--skip-invalid" not in inner:
                args["args"] = inner + ["--skip-invalid"]
                return FailureReflection(
                    diagnosis="Input CSV contains malformed rows; the tool supports skipping them.",
                    action="retry_modified", modified_args=args,
                    reason="Retry with --skip-invalid; skipped rows are reported in the output.")
        if task.get("attempts", 1) < 2:
            return FailureReflection(diagnosis="Unrecognized failure; one plain retry may resolve transient issues.",
                                     action="retry", reason="First failure of this task.")
        return FailureReflection(diagnosis="Repeated failure with no known remedy.", action="escalate",
                                 reason="Further retries are unlikely to help.")

    # ---------------------------------------------------------------- lessons
    def _lessons(self, ctx: dict) -> Lessons:
        intent, outcome = ctx.get("intent", "unknown"), ctx.get("outcome", "unknown")
        lessons = []
        for f in ctx.get("failures", []):
            if f.get("action") in ("retry_modified", "retry") and f.get("recovered"):
                lessons.append(f"When {f['tool']} failed ({f['error'][:120]}), action '{f['action']}' "
                               f"with args {json.dumps(f.get('modified_args'))} recovered the task.")
            elif f.get("action") == "escalate":
                lessons.append(f"{f['tool']} failure escalated: {f.get('diagnosis', '')}")
        for s in ctx.get("reused_skills", []):
            lessons.append(f"Reusing approved skill '{s}' for '{intent}' avoided regenerating code.")
        if outcome == "completed" and not lessons:
            lessons.append(f"Objectives of type '{intent}' can be completed with a "
                           f"{ctx.get('task_count', '?')}-task plan; all success checks passed.")
        summary = f"Objective ({intent}) {outcome}."
        return Lessons(outcome_summary=summary, lessons=lessons)

    # -------------------------------------------------------- improvement
    def _propose_improvement(self, ctx: dict) -> ImprovementProposal:
        findings = sorted(ctx.get("findings", []), key=lambda f: -f.get("estimated_saving", 0))
        if not findings:
            raise ValueError("no findings to base a proposal on")
        f = findings[0]
        return ImprovementProposal(title=f["title"], rationale=f["evidence"],
                                   target_file=f["suggested_change"]["target_file"],
                                   change=f["suggested_change"]["change"],
                                   expected_effect=f"Reduce {f.get('metric', 'cost')} by about "
                                                   f"{f.get('estimated_saving', 0)} per objective without "
                                                   f"reducing success rate.")
