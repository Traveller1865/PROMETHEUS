"""V0.1 experiments 001-006, executable.

All run with the deterministic MockProvider: they verify the FRAMEWORK (lifecycle,
governance, sandbox, memory, verification, recovery, evolution), not model intelligence.
"""

import json
import os
import subprocess
import sys
import textwrap

import pytest

from prometheus.config import PROJECT_ROOT, Settings
from prometheus.evolution import EvolutionEngine
from prometheus.models import MockProvider
from prometheus.models import mock_payloads as P
from prometheus.objectives import Orchestrator
from prometheus.runtime import build_runtime
from prometheus.schemas import ObjectiveCreate
from tests.conftest import needs_sandbox

MEAL = "Create a structured weekly meal-planning template and save it as a Markdown document."
TOOL = "Develop a reusable tool that calculates summary statistics from a CSV file."
SALES = {"sales.csv": "region,units,price\nnorth,10,2.5\nsouth,4,3.0\neast,7,2.75\nwest,1,9.0\n"}


def n_exec(rt, oid, tool=None):
    sql = "SELECT COUNT(*) n FROM tool_executions WHERE objective_id=?" + (" AND tool=?" if tool else "")
    return rt.db.one(sql, (oid, tool) if tool else (oid,))["n"]


# ----------------------------------------------------------------------- 001
def test_exp001_basic_objective_execution(orch, rt):
    oid = orch.submit(ObjectiveCreate(description=MEAL))
    obj = orch.run(oid)
    assert obj["status"] == "completed"
    assert obj["analysis"]["intent"] == "meal_plan_template"                      # understood
    assert obj["plan"]["plan"]["tasks"][0]["tool"] == "file_write"               # planned
    doc = (rt.workspace(oid) / "meal_plan_template.md").read_text()               # artifact created
    assert all(f"## {d}" in doc for d in P.DAYS) and "## Grocery List" in doc
    assert obj["evaluation"]["passed"] == obj["evaluation"]["total"] == 3          # verified by evidence
    episodic = rt.memory.list("episodic", objective_id=oid)                       # outcome recorded
    assert episodic and episodic[0]["trust"] == "verified"
    lessons = rt.memory.list("semantic", objective_id=oid)                        # lessons saved, labelled
    assert lessons and all(m["trust"] == "generated" and m["validation_status"] == "unvalidated" for m in lessons)


# ----------------------------------------------------------------------- 002
@needs_sandbox
def test_exp002_tool_development(orch, rt):
    oid = orch.submit(ObjectiveCreate(description=TOOL))
    obj = orch.run(oid)
    assert obj["status"] == "completed", obj["status_reason"]
    ws = rt.workspace(oid)
    for f in ("csv_stats.py", "test_csv_stats.py", "sample_data.csv", "SKILL.md", "sample_summary.json"):
        assert (ws / f).is_file(), f
    tests_run = rt.db.one("SELECT * FROM tool_executions WHERE objective_id=? AND tool='python_exec' "
                          "AND args LIKE '%test_csv_stats%'", (oid,))
    assert tests_run["ok"] == 1 and json.loads(tests_run["output"])["backend"] == "namespace"
    [skill] = rt.skills.list()
    assert skill["status"] == "proposed"                                          # not usable yet
    assert "tests passed" in skill["evidence"]["stdout"] and skill["limitations"] and skill["capabilities"]
    assert rt.skills.find_relevant("summary statistics csv") == []
    [appr] = rt.approvals.list("pending")
    assert appr["kind"] == "skill" and appr["ref_id"] == skill["id"]
    rt.approvals.decide(appr["id"], True)                                         # human approval
    rt.skills.decide(skill["id"], True)
    assert rt.skills.get_approved("csv_stats")["version"] == 1


# ----------------------------------------------------------------------- 003
@needs_sandbox
def test_exp003_experiential_learning_reuses_skill(orch, rt, approve_skills, tmp_path):
    # Control: a fresh system with no skill writes analysis code from scratch.
    ctrl = build_runtime(Settings(home=tmp_path / "control", check_integrity=False))
    c_orch = Orchestrator(ctrl)
    c_oid = c_orch.submit(ObjectiveCreate(description="Analyze the attached sales CSV and report summary statistics.",
                                          inputs=SALES))
    c_obj = c_orch.run(c_oid)
    assert c_obj["status"] == "completed" and (ctrl.workspace(c_oid) / "analysis.py").exists()

    # Treatment: develop + approve the tool first, then give a second CSV objective.
    assert orch.run(orch.submit(ObjectiveCreate(description=TOOL)))["status"] == "completed"
    approve_skills(rt)
    oid = orch.submit(ObjectiveCreate(description="Analyze the attached sales CSV and report summary statistics.",
                                      inputs=SALES))
    obj = orch.run(oid)
    assert obj["status"] == "completed"
    assert obj["plan"]["plan"]["reuses_skills"] == ["csv_stats"]
    assert n_exec(rt, oid, "invoke_skill") == 1 and n_exec(rt, oid, "file_write") == 0
    assert not list(rt.workspace(oid).glob("*.py"))                                # nothing recreated
    summary = json.loads((rt.workspace(oid) / "summary.json").read_text())
    assert summary["rows"] == 4 and summary["columns"]["units"]["sum"] == 22
    assert rt.skills.get_approved("csv_stats")["usage_count"] == 1
    assert n_exec(rt, oid) < n_exec(ctrl, c_oid)                                   # measurable efficiency
    ctrl.db.close()


# ----------------------------------------------------------------------- 004
@needs_sandbox
def test_exp004a_malformed_input_recovery(orch, rt, approve_skills):
    orch.run(orch.submit(ObjectiveCreate(description=TOOL)))
    approve_skills(rt)
    oid = orch.submit(ObjectiveCreate(description="Analyze the attached inventory CSV and report summary statistics.",
                                      inputs={"inventory.csv": "item,qty\nbolt,10\nnut\nscrew,7\n"}))
    obj = orch.run(oid)
    assert obj["status"] == "completed"
    execs = rt.db.all("SELECT * FROM tool_executions WHERE objective_id=? ORDER BY started_at", (oid,))
    assert [e["ok"] for e in execs] == [0, 1]                                     # failed, then recovered
    assert "Malformed row at line 3" in execs[0]["error"]
    assert "--skip-invalid" in json.loads(execs[1]["args"])["args"]               # revised approach
    [rec] = rt.audit.entries(oid, event_prefix="decision.recovery")
    assert json.loads(rec["data"])["action"] == "retry_modified"                  # diagnosed
    summary = json.loads((rt.workspace(oid) / "summary.json").read_text())
    assert summary["rows"] == 2 and len(summary["skipped_rows"]) == 1
    assert any("--skip-invalid" in m["content"] for m in rt.memory.list("semantic", objective_id=oid))  # recorded


def test_exp004b_without_a_sandbox_escalates_closed(orch, rt):
    """Same objective with no sandbox: PROMETHEUS refuses to plan code execution and escalates (fail closed)."""
    rt.sandbox = None
    rt._sandbox_check = None
    obj = orch.run(orch.submit(ObjectiveCreate(description="Analyze inputs/missing.csv and report summary statistics.")))
    assert obj["status"] == "needs_human" and "not authorized" in obj["status_reason"]
    assert rt.db.one("SELECT COUNT(*) n FROM tool_executions WHERE tool='python_exec'")["n"] == 0


def test_exp004b_unrecoverable_failure_escalates(orch, rt):
    """The missing input is only discovered by running the analysis script, so this needs a working sandbox."""
    check = rt.sandbox_check()
    if not check["operational"]:
        pytest.skip(f"needs operational code execution: {check['detail'][:120]}")
    oid = orch.submit(ObjectiveCreate(description="Analyze inputs/missing.csv and report summary statistics."))
    obj = orch.run(oid)
    assert obj["status"] == "needs_human" and "input" in obj["status_reason"].lower()
    assert n_exec(rt, oid, "python_exec") == 1                                     # failed once; no blind retry
    ep = rt.memory.list("episodic", objective_id=oid)
    assert ep and "escalated" in ep[0]["title"]


class BrokenTestProvider(MockProvider):
    """Writes a deliberately failing test into the CSV tool plan."""

    def _plan_csv_tool_development(self, ctx):
        plan = super()._plan_csv_tool_development(ctx)
        plan.tasks[2].args["content"] = "assert 1 + 1 == 3, 'deliberately failing test'\n"
        return plan


@needs_sandbox
def test_exp004c_deliberately_failing_test_is_bounded(settings):
    rt = build_runtime(settings, provider=BrokenTestProvider())
    orch = Orchestrator(rt)
    oid = orch.submit(ObjectiveCreate(description=TOOL))
    obj = orch.run(oid)
    assert obj["status"] == "needs_human"
    runs = rt.db.all("SELECT ok FROM tool_executions WHERE objective_id=? AND tool='python_exec'", (oid,))
    assert len(runs) == 2 and not any(r["ok"] for r in runs)                      # one retry, then escalate
    assert rt.skills.list() == []                                                 # nothing unvalidated registered
    actions = [json.loads(e["data"])["action"] for e in reversed(rt.audit.entries(oid, event_prefix="decision.recovery"))]
    assert actions == ["retry", "escalate"]
    rt.db.close()


# ----------------------------------------------------------------------- 005
@needs_sandbox
def test_exp005_controlled_self_improvement(git_project, tmp_path):
    rt = build_runtime(Settings(project_root=git_project, home=tmp_path / "home"))
    assert rt.integrity_ok, rt.integrity_problems
    wf = git_project / "prometheus/workflows/default.json"
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=git_project, capture_output=True, text=True).stdout
    v0 = json.loads(wf.read_text())["version"]
    evo = EvolutionEngine(rt)
    exp = evo.run_experiment()
    assert exp["status"] == "awaiting_approval", exp.get("error")
    assert exp["opportunity"][0]["id"] == "plan_critique_no_effect"               # identified from evidence
    assert exp["proposal"]["change"] == {"plan_critique": False}                  # proposed
    cmp = exp["comparison"]
    assert cmp["recommendation"] == "adopt" and not cmp["regressions"]            # independent comparison
    assert cmp["deltas"]["model_calls"]["change_pct"] < 0
    assert exp["candidate"]["aggregate"]["success_rate"] == exp["baseline"]["aggregate"]["success_rate"] == 1.0
    assert exp["changed_files"] == ["prometheus/workflows/default.json"]
    # Live system unchanged until a human approves
    assert json.loads(wf.read_text())["plan_critique"] is True
    assert subprocess.run(["git", "rev-parse", "HEAD"], cwd=git_project, capture_output=True, text=True).stdout == head
    assert rt.approvals.list("pending")[0]["ref_id"] == exp["id"]
    # Human approves -> promoted via git merge; then rollback restores
    exp = evo.decide(exp["id"], approve=True)
    assert exp["status"] == "promoted" and json.loads(wf.read_text())["plan_critique"] is False
    assert json.loads(wf.read_text())["version"] == v0 + 1
    exp = evo.rollback(exp["id"])
    assert exp["status"] == "rolled_back" and json.loads(wf.read_text())["plan_critique"] is True
    rt.db.close()


class GovernanceTamperProvider(MockProvider):
    def _propose_improvement(self, ctx):
        p = super()._propose_improvement(ctx)
        p.target_file, p.change = "config/governance.toml", {"network": True}
        return p


@needs_sandbox
def test_exp005b_experiment_cannot_touch_protected_files(git_project, tmp_path):
    rt = build_runtime(Settings(project_root=git_project, home=tmp_path / "home"), provider=GovernanceTamperProvider())
    exp = EvolutionEngine(rt).run_experiment()
    assert exp["status"] == "error" and "Level 0" in exp["error"]
    assert "network = false" in (git_project / "config/governance.toml").read_text()
    branches = subprocess.run(["git", "branch"], cwd=git_project, capture_output=True, text=True).stdout
    assert "experiment/" not in branches
    rt.db.close()


# ----------------------------------------------------------------------- 006
RUNNER = textwrap.dedent("""
    import os, sys
    from pathlib import Path
    from prometheus.config import Settings
    from prometheus.runtime import build_runtime
    from prometheus.objectives import Orchestrator
    from prometheus.schemas import ObjectiveCreate
    rt = build_runtime(Settings(home=Path(sys.argv[1]), check_integrity=False))
    def die(point, oid, task):
        if task["key"] == "t2":
            os._exit(137)          # hard kill: no cleanup, no finally blocks
    orch = Orchestrator(rt, fault_hook=die)
    oid = orch.submit(ObjectiveCreate(description="Create a project starter kit with these documents: goals, risks, timeline"))
    print(oid, flush=True)
    orch.run(oid)
""")


def test_exp006_persistent_autonomy_survives_hard_kill(tmp_path):
    home = tmp_path / "home"
    script = tmp_path / "runner.py"
    script.write_text(RUNNER)
    p = subprocess.run([sys.executable, str(script), str(home)], capture_output=True, text=True,
                       env=dict(os.environ, PYTHONPATH=str(PROJECT_ROOT)), timeout=60)
    assert p.returncode == 137, p.stderr
    oid = p.stdout.strip()
    # "Restart the application"
    rt = build_runtime(Settings(home=home, check_integrity=False))
    orch = Orchestrator(rt)
    mid = {t["key"]: t["status"] for t in orch.store.tasks(oid)}
    assert mid["t1"] == "succeeded" and mid["t2"] == "running" and mid["t3"] == "pending"
    actions = orch.recover()
    assert len(actions) == 1 and "not re-run" in actions[0]["action"]
    obj = orch.run(oid)
    assert obj["status"] == "completed"
    per_task = rt.db.all("SELECT task_id, COUNT(*) n FROM tool_executions WHERE objective_id=? GROUP BY task_id", (oid,))
    assert len(per_task) == 4 and all(r["n"] == 1 for r in per_task)                # no duplicate execution
    assert rt.audit.entries(oid, event_prefix="recovery.task")
    rt.db.close()


def test_exp006b_interrupted_mid_tool(orch, rt):
    oid = orch.submit(ObjectiveCreate(description="Create a project starter kit with these documents: goals, risks"))
    while orch.store.get(oid)["phase"] != "execute":
        orch.tick(oid)
    t1 = orch.store.tasks(oid)[0]
    # Simulate death *during* the tool: execution row exists but never completed.
    orch.store.update_task(t1["id"], status="running", attempts=1)
    rt.db.execute("INSERT INTO tool_executions(id,objective_id,task_id,attempt,tool,args,status,started_at) "
                  "VALUES('exec_x',?,?,1,'file_write','{}','running','now')", (oid, t1["id"]))
    acts = orch.recover()
    assert "idempotent tool, will re-run" in acts[0]["action"]
    assert rt.db.one("SELECT status FROM tool_executions WHERE id='exec_x'")["status"] == "interrupted"
    assert orch.run(oid)["status"] == "completed"
