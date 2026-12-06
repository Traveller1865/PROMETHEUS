"""Directive 005: evidence inheritance - scope, provenance, supersession, contest, restatement."""

import json

from prometheus.models import MockProvider
from prometheus.schemas import KnowledgeConflict, ObjectiveAnalysis, ObjectiveCreate, Plan, PlannedTask, SuccessCheck

PLAN = Plan(rationale="r", tasks=[PlannedTask(key="t1", description="d", tool="file_write",
                                              args={"path": "out.md", "content": "# ok\n"})],
            success_checks=[SuccessCheck(kind="file_exists", params={"path": "out.md"})])


class Scripted(MockProvider):
    def __init__(self, analysis):
        self.analysis, self.ctx = analysis, None

    def _understand(self, ctx):
        self.ctx = ctx
        return self.analysis

    def _plan(self, ctx):
        self.plan_ctx = ctx
        return PLAN


def test_search_labels_scope_and_hides_other_working_memory(rt):
    m = rt.memory
    old = m.add("semantic", "tea lesson", "brew green tea at 80 degrees", source="model", trust="generated",
                objective_id="obj_old")
    cur = m.add("working", "analysis", "green tea objective analysis", source="model", trust="generated",
                objective_id="obj_now")
    m.add("working", "analysis", "green tea other scratch", source="model", trust="generated", objective_id="obj_x")
    hits = m.search("green tea", current_objective="obj_now")
    assert [h["id"] for h in hits] == [old, cur]                 # historical first; obj_x scratch excluded
    assert [h["scope"] for h in hits] == ["historical", "current_objective"]
    assert [h["id"] for h in m.search("green tea", current_objective="obj_now", include_current=False)] == [old]


def test_supersede_keeps_history_but_not_current(rt):
    m = rt.memory
    a = m.add("preference", "two people", "household of two", source="operator", trust="operator")
    b = m.add("preference", "three people", "household of three", source="operator", trust="operator")
    m.supersede(a, b, "operator corrected it")
    assert m.get(a)["validation_status"] == "superseded" and m.get(a)["superseded_by"] == b
    assert m.get(b)["evidence"]["supersedes"] == [a]
    assert a not in [x["id"] for x in m.list("preference", current_only=True)]
    assert a not in [x["id"] for x in m.search("household")]
    assert a in [x["id"] for x in m.search("household", include_superseded=True)]


def test_restatement_is_not_a_new_memory(rt):
    m = rt.memory
    a = m.add("semantic", "x", "Check inputs before planning.", source="model", trust="generated")
    assert m.find_same("semantic", "check inputs, before planning")["id"] == a
    m.note_restatement(a, "obj_2")
    assert m.get(a)["evidence"]["restated_in"] == ["obj_2"]
    assert m.get(a)["validation_status"] == "unvalidated"     # repetition does not validate


def _run(rt, orch, text, conflicts):
    prov = Scripted(ObjectiveAnalysis(intent="note", summary="s", knowledge_conflicts=conflicts))
    rt.set_provider(prov)
    oid = orch.submit(ObjectiveCreate(description=text))
    assert orch.run(oid)["status"] == "completed"
    return oid, prov


def test_operator_correction_supersedes(rt, orch):
    old = rt.memory.add("preference", "two people", "Household has two people", source="operator", trust="operator",
                        validation_status="validated", objective_id="obj_before")
    oid, prov = _run(rt, orch, "Correction: our household now has three people. Write out.md.", [
        KnowledgeConflict(memory_id=old, new_information="Household has three people",
                          verbatim_quote="our household now has three people", assessment="supersede",
                          reasoning="operator states a newer fact about themselves")])
    o = rt.memory.get(old)
    assert o["validation_status"] == "superseded" and o["superseded_by"]
    assert "three" in rt.memory.get(o["superseded_by"])["content"]
    assert rt.audit.entries(oid, event_prefix="memory.conflict_supersede")
    # the understand context showed the old memory with its id and provenance
    pref = prov.ctx["operator_preferences"][0]
    assert pref["id"] == old and pref["scope"] == "historical" and pref["trust"] == "operator"


def test_unquoted_supersede_is_downgraded_and_verified_records_are_not_overwritten(rt, orch):
    lesson = rt.memory.add("semantic", "l", "Always use two spaces", source="model", trust="generated")
    record = rt.memory.add("episodic", "e", "objective X completed", source="orchestrator", trust="verified",
                           validation_status="validated")
    oid, _ = _run(rt, orch, "Use tabs: I said so. Write out.md.", [
        KnowledgeConflict(memory_id=lesson, new_information="use tabs", assessment="supersede", reasoning="newer"),
        KnowledgeConflict(memory_id=record, new_information="X failed", verbatim_quote="I said so",
                          assessment="supersede", reasoning="r"),
        KnowledgeConflict(memory_id="mem_missing", new_information="n", assessment="contested", reasoning="r")])
    assert rt.memory.get(lesson)["validation_status"] == "contested"     # no operator quote -> not authoritative
    assert rt.memory.get(record)["validation_status"] == "contested"     # verified history is never overwritten
    assert rt.audit.entries(oid, event_prefix="memory.conflict_rejected")


def test_current_objective_never_appears_as_experience(rt, orch):
    _run(rt, orch, "Write out.md about apples.", [])
    oid2, prov = _run(rt, orch, "Write out.md about apples again.", [])
    exp = prov.plan_ctx["relevant_experience"]
    assert exp and all(e["scope"] == "historical" and e["from_objective"] != oid2 for e in exp)
    assert exp[0]["category"] == "experiential" and exp[0]["experience_id"]
    lessons = rt.db.all("SELECT evidence FROM memories WHERE kind='semantic'")
    assert all(json.loads(r["evidence"])["category"] == "interpretation" for r in lessons)
