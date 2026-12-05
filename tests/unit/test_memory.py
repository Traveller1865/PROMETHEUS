import pytest


def test_memory_records_provenance_and_search(rt):
    mid = rt.memory.add("semantic", "CSV malformed rows", "Use --skip-invalid when CSV rows are malformed",
                        source="model:mock", trust="generated", confidence=0.5, objective_id="obj_1",
                        tags=["csv"])
    m = rt.memory.get(mid)
    assert m["trust"] == "generated" and m["validation_status"] == "unvalidated" and m["source"] == "model:mock"
    assert m["created_at"] and m["objective_id"] == "obj_1"
    hits = rt.memory.search("malformed csv rows")
    assert hits and hits[0]["id"] == mid
    rt.memory.set_validation(mid, "rejected")
    assert rt.memory.search("malformed csv rows") == []


def test_memory_rejects_unknown_kinds_and_trust(rt):
    with pytest.raises(ValueError):
        rt.memory.add("dreams", "t", "c", source="s", trust="verified")
    with pytest.raises(ValueError):
        rt.memory.add("semantic", "t", "c", source="s", trust="totally-true")


def test_search_handles_punctuation(rt):
    rt.memory.add("episodic", "x", "alpha beta", source="s", trust="verified")
    assert rt.memory.search('"; DROP TABLE memories; --') == []
    assert rt.memory.search("alpha?!")


def test_skill_lifecycle(rt):
    s = rt.skills.propose(name="csv_stats", description="Compute summary statistics from a CSV file",
                          code="print(1)", test_code="", usage="csv_stats f.csv",
                          capabilities=["csv summary statistics"], limitations=[], evidence={}, objective_id=None)
    assert s["status"] == "proposed" and s["version"] == 1
    assert rt.skills.find_relevant("summary statistics for this CSV") == []  # not approved yet
    rt.skills.decide(s["id"], True)
    assert [x["name"] for x in rt.skills.find_relevant("summary statistics for this CSV")] == ["csv_stats"]
    s2 = rt.skills.propose(name="csv_stats", description="v2", code="print(2)", test_code="", usage="",
                           capabilities=[], limitations=[], evidence={}, objective_id=None)
    rt.skills.decide(s2["id"], True)
    assert rt.skills.get(s["id"])["status"] == "superseded"
    assert rt.skills.get_approved("csv_stats")["version"] == 2
    with pytest.raises(ValueError):
        rt.skills.propose(name="Bad Name!", description="", code="", test_code="", usage="", capabilities=[],
                          limitations=[], evidence={}, objective_id=None)
