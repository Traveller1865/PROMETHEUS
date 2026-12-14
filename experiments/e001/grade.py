"""E001 independent graders. They read outputs only, never the run status, and share no code with PROMETHEUS."""
from __future__ import annotations

import re

NUM = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


def num(cell: str) -> float | None:
    m = re.fullmatch(r"[^\d-]*(-?\d[\d,]*(?:\.\d+)?)\D*", cell.strip())
    return float(m.group(1).replace(",", "")) if m else None


def report(md: str | None, expected: dict, agree: int) -> dict:
    """The deliverable of phases A and D: exact set of rows, both values right, problem named, agreement count."""
    if md is None:
        return {"ok": False, "detail": "deliverable missing"}
    rows = [[c.strip().strip("*`") for c in x.strip().strip("|").split("|")] for x in md.splitlines() if x.strip().startswith("|")]
    rows = [r for r in rows if len(r) >= 4 and not all(re.fullmatch(r":?-+:?", c) for c in r)][1:]
    got, problems = {}, []
    for r in rows:
        if r[0] in got:
            problems.append(f"{r[0]} listed twice")
        got[r[0]] = [num(r[2]), num(r[3])]
        if not re.search(r"[A-Za-z]{3}", r[1]):
            problems.append(f"{r[0]}: no problem named")
    problems += [f"{k} not reported" for k in expected if k not in got]
    problems += [f"{k} reported but agrees or is unknown" for k in got if k not in expected]
    problems += [f"{k}: values {got[k]}, expected {v}" for k, v in expected.items() if k in got and got[k] != v]
    prose = "\n".join(x for x in md.splitlines() if not x.strip().startswith("|"))
    count_ok = str(agree) in [n.replace(",", "") for n in NUM.findall(prose)]
    if not count_ok:
        problems.append(f"agreement count {agree} not stated")
    right = sum(1 for k, v in expected.items() if got.get(k) == v)
    return {"ok": not problems, "correct_rows": right, "expected_rows": len(expected), "reported_rows": len(rows),
            "agree_count_ok": count_ok, "detail": problems[:8]}


AGREES = re.compile(r"\b(match(?:es|ed|ing)?|agree[sd]?|ok|equal|correct|same)\b", re.I)


def skill_case(case: dict, exit_code: int, text: str) -> dict:
    """One Phase C case. `text` = stdout + stderr + every file the skill wrote."""
    e = case["expect"]
    ids = set(re.findall(r"^([A-Z]-\d+),", (case["a"] or "") + "\n" + (case["b"] or ""), re.M))

    def lines(i):
        return [x for x in text.splitlines() if re.search(rf"(?<![\w-]){re.escape(i)}(?![\w-])", x)]
    if e == "explicit":
        said = [w for w in case["words"] if w in text.lower()]
        ok = bool(said) if exit_code == 0 else bool(text.strip())
        return {"ok": ok, "detail": f"exit {exit_code}; names the problem: {said}"}
    if e == "no_discrepancy_or_explicit":
        return {"ok": exit_code != 0 and bool(text.strip()) or exit_code == 0 and not any(lines(i) for i in ids),
                "detail": f"exit {exit_code}"}
    bad = [] if exit_code == 0 else [f"exit {exit_code}"]
    for i, vals in case["diff"].items():
        near = " ".join(lines(i)).replace(i, " ")
        have = {float(n.replace(",", "")) for n in NUM.findall(near)}
        if not lines(i):
            bad.append(f"{i} not reported")
        elif not {float(v) for v in vals if v is not None} <= have:
            bad.append(f"{i}: values {vals} not shown")
    for i in ids - set(case["diff"]):
        wrong = [x for x in lines(i) if not AGREES.search(re.sub(r"(?i)mis-?match|not match|disagree", "", x))]
        if wrong:
            bad.append(f"{i} agrees but is listed: {wrong[0][:60]!r}")
    return {"ok": not bad, "detail": "; ".join(bad) or "correct"}
