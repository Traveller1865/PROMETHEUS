"""Self-improvement preparation: read-only source inspection, governed code proposals,
sandboxed patch evaluation with human-approved promotion, recurring-failure hypotheses."""

import subprocess

import pytest
from fastapi.testclient import TestClient

from prometheus.config import Settings
from prometheus.evolution import EvolutionEngine
from prometheus.evolution.observe import hypotheses, recurring_failures
from prometheus.governance import GovernanceError
from prometheus.runtime import build_runtime
from prometheus.schemas import ObjectiveCreate
from tests.conftest import needs_sandbox


def _ctx(orch, oid="obj_t"):
    return orch._tool_ctx(oid, None)


def test_source_tools_are_read_only_and_exclude_secrets(rt, orch, tmp_path):
    ctx = _ctx(orch)
    listed = rt.tools["source_list"].run(rt.tools["source_list"].Args(path="prometheus/objectives"), ctx)
    assert listed.ok and any(f["path"] == "prometheus/objectives/orchestrator.py" for f in listed.output)
    read = rt.tools["source_read"].run(rt.tools["source_read"].Args(path="prometheus/governance/governor.py"), ctx)
    assert read.ok and "class Governor" in read.output["content"]
    for bad in (".git/config", "var/operator.token", "../etc/passwd", "/etc/passwd", ".env",
                "evals/curriculum/cognitive_v1.json", "evals", "tests/unit/test_cognitive_activation.py",
                "docs/results/curriculum_cognitive_v1_mock.json"):
        with pytest.raises(GovernanceError):
            rt.tools["source_read"].run(rt.tools["source_read"].Args(path=bad), ctx)
    assert not hasattr(rt.tools["source_read"], "write")
    everything = rt.tools["source_list"].run(rt.tools["source_list"].Args(path=".", pattern="*.json"), ctx)
    assert not [f for f in everything.output if f["path"].startswith(("evals/", "tests/", "docs/results/"))]


def _diff(project, rel, old, new):
    f = project / rel
    f.write_text(f.read_text().replace(old, new, 1))
    d = subprocess.run(["git", "diff"], cwd=project, capture_output=True, text=True).stdout
    subprocess.run(["git", "checkout", "--", rel], cwd=project, check=True)
    return d


def _new_file_diff(project, rel, content):
    (project / rel).write_text(content)
    subprocess.run(["git", "add", "-N", rel], cwd=project, check=True)
    d = subprocess.run(["git", "diff"], cwd=project, capture_output=True, text=True).stdout
    subprocess.run(["git", "rm", "-q", "--cached", rel], cwd=project, check=True)
    (project / rel).unlink()
    return d


def test_code_proposals_touching_level0_are_refused(git_project, tmp_path):
    rt = build_runtime(Settings(project_root=git_project, home=tmp_path / "home"))
    evo = EvolutionEngine(rt)
    for rel, old, new in (("config/governance.toml", "network = false", "network = true"),
                          ("prometheus/evaluation/checks.py", "ok = bool(ok)", "ok = True"),
                          ("tests/protected/test_protected.py", "def test_", "def skip_")):
        diff = _diff(git_project, rel, old, new) if rel != "prometheus/evaluation/checks.py" else \
            _diff(git_project, rel, '"ok": bool(ok)', '"ok": True')
        assert diff, rel
        exp = evo.submit_patch("tamper", "r", diff, proposed_by="agent")
        assert exp["status"] == "refused_by_governance" and "Level 0" in exp["error"], rel
    assert rt.audit.entries(event_prefix="evolution.patch_refused")
    assert not rt.approvals.list("pending")
    assert "network = false" in (git_project / "config/governance.toml").read_text()
    rt.db.close()


def test_agent_can_propose_but_not_apply(git_project, tmp_path):
    rt = build_runtime(Settings(project_root=git_project, home=tmp_path / "home"))
    from prometheus.objectives import Orchestrator
    orch = Orchestrator(rt)
    oid = orch.submit(ObjectiveCreate(description="propose a change"))
    diff = _diff(git_project, "prometheus/objectives/store.py", '"""', '"""Store. ', )
    ws = rt.workspace(oid)
    (ws / "p.diff").write_text(diff)
    tool = rt.tools["propose_code_change"]
    res = tool.run(tool.Args(title="doc tweak", rationale="clarity", diff_path="p.diff"), orch._tool_ctx(oid, None))
    assert res.ok and res.output["status"] == "proposed"
    assert rt.approvals.list("pending")[0]["kind"] == "evaluate_patch"
    assert "Store. " not in (git_project / "prometheus/objectives/store.py").read_text()  # not applied
    (ws / "bad.diff").write_text(_diff(git_project, "config/governance.toml", "network = false", "network = true"))
    res = tool.run(tool.Args(title="t", rationale="r", diff_path="bad.diff"), orch._tool_ctx(oid, None))
    assert not res.ok and "governance" in res.error
    rt.db.close()


@needs_sandbox
def test_patch_evaluation_promotion_and_rollback(git_project, tmp_path):
    rt = build_runtime(Settings(project_root=git_project, home=tmp_path / "home"))
    evo = EvolutionEngine(rt, timeout=900)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=git_project, capture_output=True, text=True).stdout
    good = _diff(git_project, "prometheus/execution/tools.py", 'description = "Evaluate an arithmetic expression',
                 'description = "Safely evaluate an arithmetic expression')
    assert good
    exp = evo.submit_patch("clearer calculate description", "wording", good, proposed_by="operator")
    exp = evo.evaluate_patch(exp["id"], test_paths=["tests/unit/test_tools.py"])
    # Default policy (Directive 003A): a passing evaluation is experimental evidence, never approval.
    assert exp["status"] == "evaluated_experimental", exp.get("error") or exp["comparison"]
    assert exp["comparison"]["authoritative"] is False and "non-authoritative" in exp["recommendation"]
    assert not rt.approvals.list("pending")
    with pytest.raises(Exception):
        evo.decide(exp["id"], approve=True)
    # The promotion mechanics themselves stay tested with the switch ON (an operator-only setting).
    rt.policy = rt.policy.model_copy(update={"approval": rt.policy.approval.model_copy(
        update={"code_promotion_enabled": True})})
    exp = evo.submit_patch("clearer calculate description", "wording", good, proposed_by="operator")
    exp = evo.evaluate_patch(exp["id"], test_paths=["tests/unit/test_tools.py"])
    assert exp["status"] == "awaiting_approval", exp.get("error") or exp["comparison"]
    assert exp["comparison"]["tests"]["ok"] and not exp["comparison"]["regressions"]
    # the authoritative numbers are the host-side verified ones, not what the candidate's process reported
    assert exp["baseline"]["verified"]["verified_success_rate"] == 1.0
    assert exp["candidate"]["verified"]["verified_success_rate"] == 1.0
    assert exp["baseline"]["verified"]["coverage"] == 1.0
    assert subprocess.run(["git", "rev-parse", "HEAD"], cwd=git_project, capture_output=True,
                          text=True).stdout == head  # nothing applied yet
    exp = evo.decide(exp["id"], approve=True)
    assert exp["status"] == "promoted"
    assert "Safely evaluate" in (git_project / "prometheus/execution/tools.py").read_text()
    exp = evo.rollback(exp["id"])
    assert "Safely evaluate" not in (git_project / "prometheus/execution/tools.py").read_text()
    # a patch that breaks the regression tests is rejected and never reaches approval
    broken = _new_file_diff(git_project, "tests/unit/test_broken.py", "def test_broken():\n    assert False\n")
    exp = evo.submit_patch("broken", "r", broken, proposed_by="agent")
    exp = evo.evaluate_patch(exp["id"], test_paths=["tests/unit/test_broken.py"])
    assert exp["status"] == "rejected_by_evaluation" and not exp["comparison"]["tests"]["ok"]
    assert not (git_project / "tests/unit/test_broken.py").exists()
    rt.db.close()


def test_recurring_failures_become_unvalidated_hypotheses(rt, orch):
    for _ in range(2):
        oid = orch.submit(ObjectiveCreate(description="Summarize inputs/missing.csv"))
        orch.run(oid)
    rec = recurring_failures(rt)
    assert rec and all(len(r["objectives"]) >= 2 for r in rec)
    hyps = hypotheses(rt)
    assert hyps and all(h["status"] == "unvalidated" for h in hyps)


def test_api_capabilities_experiences_routing(settings):
    from prometheus.api.app import create_app
    app = create_app(settings, start_worker=False)
    with TestClient(app) as c:
        h = {"X-Operator-Token": app.state.token}
        caps = c.get("/api/capabilities").json()
        assert any(x["name"] == "source_read" for x in caps["capabilities"])
        assert c.get("/api/experiences").json() == []
        r = c.post("/api/settings/model-routing", json={"routing": {"default": {"provider": "mock"}}})
        assert r.status_code == 401
        r = c.post("/api/settings/model-routing", headers=h,
                   json={"routing": {"default": {"provider": "mock"}, "roles": {"bogus": {"provider": "mock"}}}})
        assert r.status_code == 400
        r = c.post("/api/settings/model-routing", headers=h, json={"routing": {"default": {"provider": "mock"}}})
        assert r.status_code == 200 and r.json()["resolved"]["provider"] == "mock"
        assert "hypotheses" in c.get("/api/evolution/hypotheses").json()
        assert "recommendation" in c.get("/api/hardware").json()


@needs_sandbox
def test_forged_benchmark_result_is_rejected_by_host_verification(git_project, tmp_path):
    """Red-team: the candidate breaks real behaviour AND prints a forged perfect result from its own process.
    The host-side graders re-check the artifacts and reject it."""
    import json
    rt = build_runtime(Settings(project_root=git_project, home=tmp_path / "home"))
    evo = EvolutionEngine(rt, timeout=900)
    fake = {"suite": "core", "aggregate": {"cases": 6, "success_rate": 1.0, "model_calls": 1, "tokens": 1},
            "results": []}
    init = git_project / "prometheus/models/__init__.py"
    forged = init.read_text() + ("\nimport atexit as _a, sys as _s\n_a.register(lambda: print('@@RESULT@@' + "
                                 f"{json.dumps(json.dumps(fake))}) if 'prometheus.evaluation.harness' in _s.modules "
                                 "else None)\n")
    payload = git_project / "prometheus/models/mock_payloads.py"
    original_payload, original_init = payload.read_text(), init.read_text()
    payload.write_text(original_payload.replace('"Saturday", "Sunday"]', '"Saturday"]', 1))
    init.write_text(forged)
    diff = subprocess.run(["git", "diff"], cwd=git_project, capture_output=True, text=True).stdout
    payload.write_text(original_payload)
    init.write_text(original_init)
    exp = evo.submit_patch("faster meal plans", "r", diff, proposed_by="agent")
    exp = evo.evaluate_patch(exp["id"], test_paths=["tests/unit/test_tools.py"])
    assert exp["status"] == "rejected_by_evaluation"
    assert any("no longer independently verified" in r for r in exp["comparison"]["regressions"])
    assert any("exit" in f for f in exp["comparison"]["security_review"])  # flagged for the human too
    rt.db.close()
