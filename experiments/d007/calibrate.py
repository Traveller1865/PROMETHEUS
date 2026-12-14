"""Calibrate the production constraint checker and the independent grader on labelled examples.
Usage: PYTHONPATH=. python experiments/d007/calibrate.py"""
import json
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).parent)]
import grader  # noqa: E402
from prometheus.cognition.constraints import check, extract  # noqa: E402

GRADER = {"total_duration": lambda c: {"kind": "minutes", "n": c.params["minutes"], "op": c.params["op"]},
          "max_total_cost": lambda c: {"kind": "money_max", "n": c.params["amount"]},
          "required_sections": lambda c: {"kind": "titles", "names": c.params["names"]},
          "item_count": lambda c: {"kind": "items", "under": c.params["noun"], "n": c.params["n"], "op": c.params["op"]},
          "word_count": lambda c: {"kind": "words_max", "n": c.params["n"]},
          "excluded_terms": lambda c: {"kind": "absent", "words": c.params["terms"]},
          "order": lambda c: {"kind": "before", "first": c.params["first"], "then": c.params["then"]}}
data = json.loads((Path(__file__).parent / "calibration.json").read_text())
bad = {"checker": [], "grader": [], "extraction": []}
graded = 0
for case in data["cases"]:
    cs = [c for c in extract(case["objective"]) if c.kind == case["kind"] and c.status == "verified"]
    if len(cs) != 1:
        bad["extraction"].append((case["id"], [c.model_dump() for c in extract(case["objective"])]))
        continue
    r = check(cs[0], case["text"])
    if r["ok"] != case["ok"]:
        bad["checker"].append((case["id"], r["detail"]))
    if case["kind"] in GRADER:
        graded += 1
        g = grader.grade(GRADER[case["kind"]](cs[0]), case["text"])
        if g["ok"] != case["ok"]:
            bad["grader"].append((case["id"], g["detail"]))
for x in data["extraction"]:
    got = [c.status for c in extract(x["objective"]) if c.kind == x["kind"]]
    if (got[0] if got else None) != x["status"]:
        bad["extraction"].append((x["objective"], got))
n = len(data["cases"])
print(f"checker {n - len(bad['checker'])}/{n}  grader {graded - len(bad['grader'])}/{graded}  "
      f"extraction problems {len(bad['extraction'])}")
for k, v in bad.items():
    for b in v:
        print(k, b)
sys.exit(1 if any(bad.values()) else 0)
