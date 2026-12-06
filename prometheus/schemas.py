"""Data contracts shared by all engines.

Two families:
* Persistent records (objectives, tasks) - owned by deterministic code.
* Cognitive outputs (analysis, plan, critique, reflection, lessons, proposal) -
  produced by a model provider and ALWAYS validated against these schemas before
  deterministic code acts on them.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


# ---------------------------------------------------------------- objectives
class ObjectiveStatus(str, Enum):
    pending = "pending"          # created, not started
    active = "active"            # eligible for the worker
    paused = "paused"            # operator (or emergency stop) paused it
    needs_human = "needs_human"  # escalated: system cannot or should not continue alone
    completed = "completed"
    failed = "failed"
    cancelled = "cancelled"


TERMINAL_STATUSES = {ObjectiveStatus.completed, ObjectiveStatus.failed, ObjectiveStatus.cancelled}


class Phase(str, Enum):
    understand = "understand"
    plan = "plan"
    execute = "execute"
    evaluate = "evaluate"
    reflect = "reflect"
    done = "done"


class TaskStatus(str, Enum):
    pending = "pending"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    skipped = "skipped"
    superseded = "superseded"   # belonged to a plan that was replaced


class Budget(BaseModel):
    """Requested per-objective budget. Clamped to governance ceilings."""

    max_iterations: int | None = None
    max_tool_calls: int | None = None
    max_model_calls: int | None = None
    max_wall_seconds: int | None = None
    max_consecutive_failures: int | None = None
    max_retries_per_task: int | None = None
    max_replans: int | None = None


class ObjectiveCreate(BaseModel):
    description: str = Field(min_length=3, max_length=4000)
    title: str | None = None
    success_criteria: list[str] = []
    constraints: list[str] = []
    priority: int = Field(default=5, ge=1, le=10)
    authorized_capabilities: list[str] | None = None  # None -> all governance-enabled tools
    budget: Budget = Budget()
    dependencies: list[str] = []
    inputs: dict[str, str] = {}  # filename -> text content, copied into workspace/inputs/
    start: bool = True


class Counters(BaseModel):
    iterations: int = 0
    tool_calls: int = 0
    model_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    errors: int = 0
    retries: int = 0
    replans: int = 0
    consecutive_failures: int = 0
    human_interventions: int = 0
    active_seconds: float = 0.0
    # Budget baselines: when the operator resumes an escalated objective, budgets are
    # measured from these offsets (the operator explicitly grants a fresh budget window).
    tool_calls_base: int = 0
    model_calls_base: int = 0
    seconds_base: float = 0.0
    iterations_base: int = 0


# --------------------------------------------------------- cognitive outputs
class DurableFact(BaseModel):
    statement: str = Field(description="A lasting fact or preference about the operator, phrased for future use")
    verbatim_quote: str = Field(description="The exact words from the objective text that state it")


class KnowledgeConflict(BaseModel):
    memory_id: str = Field(description="id of the retrieved memory (operator_preferences, relevant_experience, "
                           "validated_knowledge or unverified_hypotheses) that the new information conflicts with")
    new_information: str = Field(description="What the objective now says or shows")
    verbatim_quote: str = Field(default="", description="The operator's exact words stating the new information, "
                                "if the operator stated it")
    assessment: Literal["supersede", "contested", "keep_existing"] = Field(
        description="supersede: the new information replaces the old and is at least as reliable; contested: "
                    "cannot yet tell which is right; keep_existing: the new information is weaker")
    reasoning: str = Field(description="Why, judged on source and evidence (newer is not automatically better)")


class ObjectiveAnalysis(BaseModel):
    intent: str = Field(description="Short snake_case label for the kind of objective")
    summary: str
    desired_outcome: str = ""
    requirements: list[str] = []
    constraints: list[str] = []
    missing_information: list[str] = []
    required_capabilities: list[str] = []
    capability_gaps: list[str] = Field(default=[], description="Needed capabilities that are unavailable or not permitted")
    durable_facts: list[DurableFact] = Field(default=[], description="Facts/preferences the operator states that "
                                             "should be remembered for FUTURE objectives (not task details)")
    knowledge_conflicts: list[KnowledgeConflict] = Field(default=[], description="Retrieved memories that the "
                                                         "objective contradicts or corrects, with your assessment")
    feasible: bool = True
    reason_if_infeasible: str | None = None
    proposed_path_forward: str | None = Field(default=None, description="If infeasible: what the human could do or "
                                              "provide so the objective can be achieved")


class PlannedTask(BaseModel):
    key: str = Field(description="Unique short key within the plan, e.g. 't1'")
    description: str
    tool: str
    args: dict[str, Any] = {}
    depends_on: list[str] = []
    critical: bool = True
    replan_after: bool = Field(default=False, description="Re-plan after this task succeeds, using its output "
                                                          "(e.g. after reading a file whose content decides next steps)")


class SuccessCheck(BaseModel):
    kind: Literal[
        "file_exists", "file_contains", "markdown_headings", "json_file_keys",
        "python_exit_zero", "skill_status", "no_new_file_matching",
    ]
    params: dict[str, Any] = {}
    description: str = ""


class Plan(BaseModel):
    rationale: str
    tasks: list[PlannedTask]
    success_checks: list[SuccessCheck] = []
    reuses_skills: list[str] = []


class PlanCritique(BaseModel):
    approve: bool
    issues: list[str] = []
    revised_plan: Plan | None = None


class FailureReflection(BaseModel):
    diagnosis: str
    action: Literal["retry", "retry_modified", "replan", "skip", "escalate"]
    modified_args: dict[str, Any] | None = None
    reason: str


class Lessons(BaseModel):
    """The model's reflection on a concluded objective. Everything here is UNVERIFIED (trust=generated)."""
    outcome_summary: str
    lessons: list[str] = []
    reusable_knowledge: list[str] = Field(default=[], description="Facts or methods worth remembering")
    skill_candidates: list[str] = Field(default=[], description="Code from this objective worth making a reusable skill")
    inefficiencies: list[str] = Field(default=[], description="Wasted or unnecessary actions observed")
    proposed_improvements: list[str] = Field(default=[], description="Changes to PROMETHEUS that would have helped")


class ImprovementProposal(BaseModel):
    title: str
    rationale: str
    target_file: str = Field(description="Repository-relative path of the file to change")
    change: dict[str, Any] = Field(description="JSON merge patch to apply to the target JSON file")
    expected_effect: str
