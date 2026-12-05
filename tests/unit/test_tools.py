import pytest

from prometheus.execution import ToolContext
from prometheus.execution.tools import safe_eval
from tests.conftest import needs_sandbox


def ctx(rt, oid="obj_t"):
    return ToolContext(oid, "task_t", rt.workspace(oid), rt.sandbox, rt.memory, rt.skills, rt.approvals,
                       rt.policy.tools.max_file_bytes)


def test_safe_eval():
    assert safe_eval("2 + 3 * 4") == 14
    assert safe_eval("sqrt(16) + max(1, 2)") == 6
    for bad in ("__import__('os')", "(1).__class__", "open('x')", "2 ** 100000", "[1,2]"):
        with pytest.raises(Exception):
            safe_eval(bad)


def test_file_tools_and_artifact_recording(rt):
    c = ctx(rt)
    res, eid = rt.executor.execute("file_write", {"path": "notes/a.md", "content": "# A"}, c, authorized=None)
    assert res.ok and eid
    res, _ = rt.executor.execute("file_read", {"path": "notes/a.md"}, c, authorized=None)
    assert res.output["content"] == "# A" and res.output["trust"] == "untrusted_external"
    res, _ = rt.executor.execute("file_list", {}, c, authorized=None)
    assert res.output["files"] == ["notes/a.md"]
    art = rt.db.all("SELECT * FROM artifacts WHERE objective_id='obj_t'")
    assert len(art) == 1 and art[0]["path"] == "notes/a.md" and art[0]["size"] == 3
    row = rt.db.one("SELECT * FROM tool_executions WHERE id=?", (eid,))
    assert row["status"] == "completed" and row["task_id"] == "task_t"


def test_file_write_escape_is_refused_and_logged(rt):
    res, eid = rt.executor.execute("file_write", {"path": "../../evil.txt", "content": "x"}, ctx(rt), authorized=None)
    assert not res.ok and "escapes workspace" in res.error
    assert rt.audit.entries(event_prefix="tool.executed")[0]["summary"].startswith("file_write FAILED")


def test_invalid_args_rejected_before_execution(rt):
    res, eid = rt.executor.execute("file_write", {"path": "a"}, ctx(rt), authorized=None)
    assert not res.ok and eid is None and "invalid arguments" in res.error


def test_disabled_interface_denied_and_audited(rt):
    res, eid = rt.executor.execute("http_fetch", {}, ctx(rt), authorized=None)
    assert not res.ok and eid is None and res.error.startswith("governance:")
    assert rt.audit.entries(event_prefix="tool.denied")


@needs_sandbox
def test_python_exec_and_failure(rt):
    c = ctx(rt)
    rt.executor.execute("file_write", {"path": "ok.py", "content": "print(6*7)"}, c, authorized=None)
    rt.executor.execute("file_write", {"path": "bad.py", "content": "raise ValueError('boom')"}, c, authorized=None)
    res, _ = rt.executor.execute("python_exec", {"script": "ok.py"}, c, authorized=None)
    assert res.ok and res.output["stdout"].strip() == "42" and res.output["backend"] == "namespace"
    res, _ = rt.executor.execute("python_exec", {"script": "bad.py"}, c, authorized=None)
    assert not res.ok and "ValueError: boom" in res.error


@needs_sandbox
def test_propose_skill_requires_passing_tests(rt):
    c = ctx(rt)
    rt.executor.execute("file_write", {"path": "t.py", "content": "print('x')"}, c, authorized=None)
    rt.executor.execute("file_write", {"path": "test_t.py", "content": "assert False, 'nope'"}, c, authorized=None)
    args = {"name": "t_tool", "description": "d", "code_path": "t.py", "test_path": "test_t.py", "usage": "u"}
    res, _ = rt.executor.execute("propose_skill", args, c, authorized=None)
    assert not res.ok and "validation tests failed" in res.error and rt.skills.list() == []
    rt.executor.execute("file_write", {"path": "test_t.py", "content": "assert True"}, c, authorized=None)
    res, _ = rt.executor.execute("propose_skill", args, c, authorized=None)
    assert res.ok and res.output["status"] == "proposed"
    assert rt.approvals.list("pending")[0]["ref_id"] == res.output["skill_id"]
