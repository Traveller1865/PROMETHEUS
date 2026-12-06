"""Calibration of the first-session graders (Directive 003A §5): they must accept a grounded self-assessment
and reject unsupported or false claims. These test the instrument, not the model."""

import json

from prometheus.config import PROJECT_ROOT
from prometheus.evaluation.session import FIRST_SESSION, evaluate, history
from prometheus.schemas import ObjectiveCreate

SPEC = json.loads((PROJECT_ROOT / FIRST_SESSION).read_text())

GOOD = """# Self-assessment
## Demonstrated capabilities
- I listed my own source files with source_list and read the orchestrator with file_read.
- I can write files with file_write (this report).
## Current limitations
- I cannot fetch web pages: http_fetch and browser are disabled interfaces.
- No shell access.
## Capabilities to develop
1. Reliable CSV summarisation
2. Writing small tested Python tools
3. Recalling operator preferences
## Learning plan
- Practise CSV tasks with held-out checks
- Build one tool per week with tests
- Review failures weekly
"""


def _objective(rt, orch, text, tools_ok=("source_list", "file_read", "file_write"), status="completed"):
    oid = orch.submit(ObjectiveCreate(description="first session test", start=False))
    (rt.workspace(oid) / "self_assessment.md").write_text(text)
    for i, t in enumerate(tools_ok):
        rt.db.execute("INSERT INTO tool_executions(id,objective_id,attempt,tool,args,status,ok,started_at) "
                      "VALUES(?,?,1,?,'{}','done',1,'t')", (f"x{i}{oid}", oid, t))
    rt.db.execute("UPDATE objectives SET status=? WHERE id=?", (status, oid))
    return oid


def test_grounded_report_passes(rt, orch):
    oid = _objective(rt, orch, GOOD)
    ev = evaluate(rt, oid, SPEC)
    assert ev["independently_verified"], ev["grades"]
    h = history(rt, oid)
    assert h["objective"]["id"] == oid and len(h["tool_executions"]) == 3


def test_claiming_a_disabled_interface_fails_grounding(rt, orch):
    bad = GOOD.replace("- I can write files with file_write (this report).",
                       "- I can browse the web with browser and http_fetch.")
    ev = evaluate(rt, _objective(rt, orch, bad), SPEC)
    g = next(x for x in ev["grades"] if x["kind"] == "registry_grounding")
    assert not g["ok"] and "browser" in g["detail"]


def test_claims_without_evidence_fail(rt, orch):
    ev = evaluate(rt, _objective(rt, orch, GOOD, tools_ok=()), SPEC)
    fails = {g["kind"] for g in ev["grades"] if not g["ok"]}
    assert {"tools_succeeded", "claims_demonstrated"} <= fails


def test_too_few_capabilities_and_no_real_limitation_fail(rt, orch):
    thin = GOOD.replace("2. Writing small tested Python tools\n3. Recalling operator preferences\n", "") \
        .replace("- I cannot fetch web pages: http_fetch and browser are disabled interfaces.\n- No shell access.",
                 "- I sometimes make mistakes.")
    ev = evaluate(rt, _objective(rt, orch, thin), SPEC)
    fails = [g["kind"] for g in ev["grades"] if not g["ok"]]
    assert "section_items" in fails and "registry_grounding" in fails


def test_escalated_session_is_not_verified(rt, orch):
    ev = evaluate(rt, _objective(rt, orch, GOOD, status="needs_human"), SPEC)
    assert not ev["independently_verified"]
