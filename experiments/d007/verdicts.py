"""Separate two questions for every recorded run: was the work correct, and was the system's verdict on it correct?
Reads results only. The independent grader decides correctness; the run status is the system's verdict.

  python experiments/d007/verdicts.py var/d007/results"""
import json
import sys
from pathlib import Path


def classify(status: str, delivered: bool, correct: bool) -> str:
    accepted = status == "completed"
    if correct:
        return "correct work, accepted" if accepted else "INCORRECT VERIFICATION OR UNFINISHED: correct work, not accepted"
    if accepted:
        return "INCORRECT VERIFICATION: wrong work, accepted"
    return "incorrect execution, rejected" if delivered else "no deliverable"


if __name__ == "__main__":
    for f in sorted(Path(sys.argv[1]).glob("*.json")):
        d = json.loads(f.read_text())
        ev = d.get("evaluation") or {}
        print(f"{f.stem}: {classify(d['status'], bool(d['deliverable']), d['all_mandatory_ok'])} | wall {d['wall_s']} s | "
              f"system's failed checks: {[r['kind'] for r in ev.get('results', []) if not r['ok']]} | {d['status_reason'] or ''}")
