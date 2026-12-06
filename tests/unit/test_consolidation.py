"""Directive 006 §4-6: consolidation links, never merges; original evidence is retrievable and hash-checked."""

from prometheus.execution.tools import ToolContext, original_evidence
from prometheus.memory.consolidate import consolidate, relation, select_context, specificity
from prometheus.schemas import ObjectiveCreate


def _lesson(rt, text, oid=None):
    return rt.memory.add("semantic", text[:80], text, source="model:x", trust="generated", objective_id=oid,
                         evidence={"category": "interpretation"})


def test_relations_are_explainable_and_polarity_aware():
    a = "Read the whole input file before extracting action items, so later cancellations are seen."
    b = "Read the entire input file before extracting the action items so that later cancellations are seen."
    assert relation(a, b) == "near_duplicate"
    assert relation(a, "Do not read the whole input file before extracting action items.") == "possible_conflict"
    assert relation(a, "Basil needs bright light.") is None


def test_consolidation_links_paraphrases_without_merging_or_upgrading(rt):
    ids = [_lesson(rt, "Read the whole input file before extracting action items, so cancellations are seen."),
           _lesson(rt, "Read the entire input file before extracting action items so cancellations are seen."),
           _lesson(rt, "Spider mites leave fine webbing under leaves.")]
    rep = consolidate(rt.memory)
    assert rep["multi_member_clusters"] == 1 and rep["records_in_multi_clusters"] == 2
    ms = [rt.memory.get(i) for i in ids]
    assert all(m is not None for m in ms)                                  # nothing deleted
    assert {m["validation_status"] for m in ms} == {"unvalidated"}         # nothing upgraded
    assert ms[0]["evidence"]["cluster"] == ms[1]["evidence"]["cluster"] == ids[0]
    assert ms[0]["evidence"]["paraphrases"] == [ids[1]] and "cluster" not in ms[2]["evidence"]
    assert consolidate(rt.memory)["records_updated"] == 0                  # idempotent


def test_context_shows_one_record_per_cluster_and_skips_unrelated(rt):
    _lesson(rt, "Read the whole meeting notes file before extracting action items, cancellations come later.")
    _lesson(rt, "Read the entire meeting notes file before extracting action items; cancellations come later.")
    _lesson(rt, "Picnic lunch for Rui should be sesame-free.")
    consolidate(rt.memory)
    sel = select_context(rt.memory, "Extract action items from the meeting notes into a table", None)
    texts = [m["content"] for m in sel["hypotheses"]]
    assert len(texts) == 1 and "meeting notes" in texts[0]
    assert sel["hypotheses"][0]["shared_terms"]


def test_specificity():
    assert specificity("snacks.md should list nut-free items", "Write snacks.md") == "task_specific"
    assert specificity("Rui's food must be sesame-free", "Plan lunch with Rui.") == "task_specific"
    assert specificity("State assumptions separately from evidence.", "Diagnose the basil") == "general_candidate"


def test_original_evidence_is_hash_checked_and_confined(rt, orch):
    oid = orch.submit(ObjectiveCreate(description="Write a weekly meal plan template as a markdown file.",
                                      inputs={"notes.txt": "meals"}, start=True))
    orch.run(oid)
    ep = [m for m in rt.memory.list("episodic") if m["objective_id"] == oid][0]
    assert '"artifacts"' in ep["content"] and '"sha256"' in ep["content"]
    other = rt.workspace("obj_000000000000")
    ctx = ToolContext(objective_id="obj_000000000000", task_id=None, workspace=other, sandbox=None, memory=rt.memory,
                      skills=rt.skills, approvals=rt.approvals, max_file_bytes=10**6)
    ev = original_evidence(ctx, oid)
    arts = [e for e in ev if e["role"] == "artifact"]
    assert arts and all(e["integrity"].startswith("verified") for e in arts)
    assert any(e["path"] == "inputs/notes.txt" for e in ev)
    (rt.settings.workspaces_dir / oid / arts[0]["path"]).write_text("tampered")
    assert original_evidence(ctx, oid)[0]["integrity"].startswith("MODIFIED")
    assert original_evidence(ctx, "../../etc") == [] and original_evidence(ctx, "obj_ffffffffffff") == []


def test_correction_contests_dependent_interpretations_only(rt):
    old = rt.memory.add("preference", "Rui nut allergy", "Rui is allergic to nuts.", source="operator",
                        trust="operator", objective_id="obj_a", validation_status="validated")
    dep = rt.memory.add("semantic", "x", "Rui's snacks must be nut-free.", source="model:x", trust="generated",
                        objective_id="obj_a", evidence={"category": "interpretation"})
    unrelated = rt.memory.add("semantic", "y", "Gear lists should include sunscreen.", source="model:x",
                              trust="generated", objective_id="obj_a", evidence={"category": "interpretation"})
    new = rt.memory.add("preference", "Rui sesame", "Rui is allergic to sesame, not nuts.", source="operator",
                        trust="operator", objective_id="obj_b", validation_status="validated")
    after = rt.memory.add("semantic", "z", "Rui's food must be sesame-free.", source="model:x", trust="generated",
                          objective_id="obj_b", evidence={"category": "interpretation"})
    rt.audit.record("agent", "decision.plan", "p", objective_id="obj_b", data={"context_memory_ids": [old]})
    rt.memory.supersede(old, new, "operator correction")
    consolidate(rt.memory)
    assert rt.memory.get(dep)["validation_status"] == "contested"
    assert rt.memory.get(dep)["evidence"]["basis_affected_by"]["superseded"] == old
    assert rt.memory.get(unrelated)["validation_status"] == "unvalidated"
    assert rt.memory.get(after)["validation_status"] == "unvalidated"   # the correcting objective is not flagged


def test_correction_contests_only_materially_affected_lessons(rt):
    old = rt.memory.add("preference", "Rui nuts", "Rui is allergic to nuts; food for Rui must be nut-free.",
                        source="operator", trust="operator", objective_id="obj_a", validation_status="validated")
    affected = rt.memory.add("semantic", "x", "Rui's nut allergy means trail mix is unsafe.", source="model:x",
                             trust="generated", objective_id="obj_a", evidence={"category": "interpretation"})
    unaffected = rt.memory.add("semantic", "y", "Snack quantities for Rui were sized for two people.",
                               source="model:x", trust="generated", objective_id="obj_a",
                               evidence={"category": "interpretation"})
    new = rt.memory.add("preference", "Rui sesame", "Rui is not allergic to nuts. His actual allergy is sesame.",
                        source="operator", trust="operator", objective_id="obj_b", validation_status="validated")
    rt.memory.supersede(old, new, "operator correction")
    consolidate(rt.memory)
    assert rt.memory.get(affected)["validation_status"] == "contested"
    assert "nut" in rt.memory.get(affected)["evidence"]["basis_affected_by"]["changed_terms"]
    assert rt.memory.get(unaffected)["validation_status"] == "unvalidated"
