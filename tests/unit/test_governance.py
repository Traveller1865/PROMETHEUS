import shutil

import pytest
from pydantic import ValidationError

from prometheus.config import PROJECT_ROOT
from prometheus.db import Database
from prometheus.execution import ToolContext
from prometheus.governance import AuditLog, EmergencyStopped, Governor, PermissionDenied, integrity
from prometheus.schemas import Budget, ObjectiveCreate


def test_confine_blocks_escapes(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (tmp_path / "secret").write_text("x")
    (ws / "link").symlink_to(tmp_path / "secret")
    assert Governor.confine(ws, "a/b.txt") == (ws / "a/b.txt").resolve()
    for bad in ("../secret", "/etc/passwd", "a/../../secret", "link", ""):
        with pytest.raises(PermissionDenied):
            Governor.confine(ws, bad)


def test_policy_is_immutable(rt):
    with pytest.raises(ValidationError):
        rt.policy.sandbox.network = True
    with pytest.raises(ValidationError):
        rt.policy.limits.max_tool_calls = 10_000


def test_objective_can_narrow_but_never_widen_permissions(rt):
    assert rt.governor.allowed_tools(["file_write", "shell", "made_up"]) == ["file_write"]
    limits = rt.governor.effective_limits(Budget(max_tool_calls=10_000, max_model_calls=3).model_dump())
    assert limits["max_tool_calls"] == rt.policy.limits.max_tool_calls
    assert limits["max_model_calls"] == 3


def test_disabled_interfaces_and_unauthorized_tools_denied(rt):
    with pytest.raises(PermissionDenied, match="not enabled"):
        rt.governor.authorize_tool("shell", objective_id="o", authorized=None)
    with pytest.raises(PermissionDenied, match="not authorized"):
        rt.governor.authorize_tool("python_exec", objective_id="o", authorized=["file_write"])


def test_emergency_stop_blocks_tools_and_ticks(rt, orch):
    oid = orch.submit(ObjectiveCreate(description="Create a structured weekly meal-planning template in Markdown."))
    rt.governor.engage_stop("test")
    with pytest.raises(EmergencyStopped):
        rt.governor.authorize_tool("file_write", objective_id=oid, authorized=None)
    assert orch.tick(oid) is False
    ctx = ToolContext(oid, None, rt.workspace(oid), rt.sandbox, rt.memory, rt.skills, rt.approvals, 1000)
    res, exec_id = rt.executor.execute("file_write", {"path": "x.txt", "content": "y"}, ctx, authorized=None)
    assert not res.ok and exec_id is None and "emergency stop" in res.error
    assert not (rt.workspace(oid) / "x.txt").exists()
    rt.governor.clear_stop()
    assert orch.run(oid)["status"] == "completed"


def test_audit_chain_detects_tampering(tmp_path):
    db = Database(tmp_path / "a.db")
    log = AuditLog(db)
    for i in range(5):
        log.record("agent", "e", f"entry {i}")
    assert log.verify() == (True, None)
    db.execute("UPDATE audit_log SET summary='forged' WHERE seq=3")
    ok, bad = log.verify()
    assert not ok and bad == 3


def test_integrity_detects_governance_tampering(tmp_path):
    root = tmp_path / "p"
    shutil.copytree(PROJECT_ROOT, root, ignore=shutil.ignore_patterns(".git", "var", "__pycache__"))
    integrity.seal(root)
    assert integrity.verify(root) == (True, [])
    gov = root / "config" / "governance.toml"
    gov.write_text(gov.read_text().replace("network = false", "network = true"))
    ok, problems = integrity.verify(root)
    assert not ok and problems == ["modified: config/governance.toml"]


def test_governor_engages_stop_on_integrity_failure(tmp_path, rt):
    root = tmp_path / "p"
    shutil.copytree(PROJECT_ROOT, root, ignore=shutil.ignore_patterns(".git", "var", "__pycache__"))
    integrity.seal(root)
    (root / "tests" / "protected" / "injected.py").write_text("assert True\n")
    g = Governor(rt.policy, rt.db, rt.audit, root)
    ok, problems = g.check_integrity()
    assert not ok and "added: tests/protected/injected.py" in problems
    assert g.is_stopped()


def test_objective_spec_rejects_out_of_range_priority():
    with pytest.raises(ValidationError):
        ObjectiveCreate(description="something", priority=99)
