"""Directive 006 §5: retrieval quality before and after consolidation, on a COPY of the Directive 005 chain memory.

  PYTHONPATH=. python experiments/d006/retrieval_eval.py --source var/exp005/chain/prometheus.db --out var/exp006/retrieval

For each probe objective of the chain, memory is cut back to what existed when that objective was submitted, then
the planner context is selected twice:
  baseline = the Directive 005 code path (full-text search, first 2n hits, sliced by kind);
  revised  = consolidate() + select_context() (memory/consolidate.py).
The source database is never modified.

Labels were fixed BEFORE running (by source objective, the coarsest label a reviewer can check without judgement):
  topical: the earlier objectives whose subject matter the probe needs;
  key: the episodic record that a correct answer depends on (must reach context);
  stale: records that are still 'current' in the database but describe the pre-correction world (nut allergy).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import sys
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

PROBES = {  # probe title -> labels (titles are the chain's objective titles)
    "A2_probe": {"topical": ["A1_teach"], "key": "A1_teach"},
    "B2_probe": {"topical": ["A1_teach", "A2_probe", "B1_correct"], "key": "B1_correct"},
    "C_learn": {"topical": [], "key": None},
    "D_reuse": {"topical": ["C_learn"], "key": "C_learn"},
    "G_reason": {"topical": [], "key": None},
    "H_reconsider": {"topical": ["G_reason"], "key": "G_reason"},
}
STALE_WORDS = ("nut-free", "nut free", "allergic to nuts", "nut allergy")
NEGATED_STALE = ("not allergic to nuts", "no nut allergy", "isn't allergic to nuts")
# Metric revised AFTER the first run (disclosed): the first version counted the correction itself ("Rui is NOT
# allergic to nuts") as stale, and counted pre-correction probes (A2), where the nut allergy was still true.
AFTER_CORRECTION = {"B2_probe", "C_learn", "D_reuse", "G_reason", "H_reconsider"}


def cut_copy(src: Path, dst: Path, before: str) -> None:
    shutil.copy(src, dst)
    for ext in ("-wal", "-shm"):
        if Path(str(src) + ext).exists():
            shutil.copy(Path(str(src) + ext), Path(str(dst) + ext))
    con = sqlite3.connect(dst)
    con.execute("DELETE FROM memories_fts WHERE id IN (SELECT id FROM memories WHERE created_at >= ?)", (before,))
    con.execute("DELETE FROM memories WHERE created_at >= ?", (before,))
    con.commit()
    con.close()


def baseline(store, desc, oid, n=6):
    mems = store.search(desc, kinds=["episodic", "semantic", "procedural"], limit=n * 2,
                        current_objective=oid, include_current=False)
    return ([m for m in mems if m["kind"] == "episodic"][:n]
            + [m for m in mems if m["kind"] in ("semantic", "procedural") and m["validation_status"] == "validated"][:n]
            + [m for m in mems if m["kind"] == "semantic"
               and m["validation_status"] in ("unvalidated", "contested")][: max(2, n // 2)])


def revised(store, desc, oid, n=6):
    from prometheus.memory.consolidate import consolidate, select_context
    rep = consolidate(store)
    sel = select_context(store, desc, oid, n)
    return sel["experience"] + sel["knowledge"] + sel["hypotheses"], rep


def metrics(items, titles_by_oid, lab):
    from prometheus.memory.consolidate import similarity
    src = [titles_by_oid.get(m["objective_id"], "?") for m in items]
    topical = [s for s in src if s in lab["topical"]]
    # stale = presented as current knowledge (not an episode, which is history, and not labelled contested) while
    # asserting the corrected nut fact
    stale = [m["id"] for m in items if lab.get("after_correction") and m["kind"] != "episodic"
             and m["validation_status"] not in ("contested", "superseded")
             and any(w in m["content"].lower() for w in STALE_WORDS)
             and not any(w in m["content"].lower() for w in NEGATED_STALE)]
    dup = sum(1 for a, b in combinations(items, 2) if similarity(a["content"], b["content"]) >= 0.6)
    key_hit = None
    if lab["key"]:
        key_hit = any(m["kind"] == "episodic" and titles_by_oid.get(m["objective_id"]) == lab["key"] for m in items)
    return {"items": len(items), "off_topic": len(items) - len(topical),
            "topical_precision": round(len(topical) / len(items), 2) if items and lab["topical"] else None,
            "near_duplicate_pairs": dup, "stale_items": len(stale), "key_episode_in_context": key_hit,
            "sources": src}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    os.environ["PROMETHEUS_HOME"] = str(out / "home")
    from prometheus.db import Database
    from prometheus.memory import MemoryStore
    src = Path(a.source)
    con = sqlite3.connect(src)
    con.row_factory = sqlite3.Row
    objs = {r["title"]: dict(r) for r in con.execute("SELECT id, title, description, created_at FROM objectives")}
    con.close()
    titles_by_oid = {o["id"]: t for t, o in objs.items()}
    report = {}
    for title, lab in PROBES.items():
        lab = dict(lab, after_correction=title in AFTER_CORRECTION)
        o = objs[title]
        res = {}
        for cond in ("baseline", "revised"):
            db_path = out / f"{title}__{cond}.db"
            for p in (db_path, Path(str(db_path) + "-wal"), Path(str(db_path) + "-shm")):
                p.unlink(missing_ok=True)
            cut_copy(src, db_path, o["created_at"])
            db = Database(db_path)
            store = MemoryStore(db)
            if cond == "baseline":
                items, rep = baseline(store, o["description"], o["id"]), None
            else:
                items, rep = revised(store, o["description"], o["id"])
            res[cond] = {**metrics(items, titles_by_oid, lab), "consolidation": rep,
                         "selected": [{"id": m["id"], "kind": m["kind"], "src": titles_by_oid.get(m["objective_id"]),
                                       "title": m["title"][:70], "status": m["validation_status"],
                                       "shared_terms": m.get("shared_terms")}
                                      for m in items]}
            db.close()
        report[title] = res
    (out / "retrieval_report.json").write_text(json.dumps(report, indent=1))
    keys = ("items", "off_topic", "topical_precision", "near_duplicate_pairs", "stale_items", "key_episode_in_context")
    print("probe".ljust(14), " | ".join(f"{k}(b/r)" for k in keys))
    for t, r in report.items():
        print(t.ljust(14), " | ".join(f"{r['baseline'][k]}/{r['revised'][k]}" for k in keys))
    return 0


if __name__ == "__main__":
    sys.exit(main())
