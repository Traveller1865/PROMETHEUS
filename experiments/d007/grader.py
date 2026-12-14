"""Directive 007 independent grader. Deliberately shares no code with prometheus/cognition/constraints.py: the
production checker must not grade itself. Expected values are fixed in the exercise file before any run.
"""

from __future__ import annotations

import re


def schedule_minutes(md: str) -> int | None:
    """Sum the timed segments. Uses the shallowest kind of line that is timed at least twice."""
    groups: dict[str, list[int]] = {}
    for raw in md.split("\n"):
        line = raw.rstrip()
        bare = re.sub(r"[#*_|`>]", " ", line).strip()
        if not bare or re.match(r"(?i)(?:\S+ )?(total|duration|overall|length|time)\b[^a-z]*\d", bare):
            continue
        kind = ("1head" + str(len(line.lstrip()) - len(line.lstrip().lstrip("#"))) if line.lstrip().startswith("#") else "2table" if line.lstrip().startswith("|")
                else "3bold" if line.startswith("**") else "4item" if re.match(r"([-*+]|\d+[.)])\s", line)
                else "5sub" if re.match(r"\s+([-*+]|\d+[.)])\s", line) else None)
        clock = re.search(r"\b(\d{1,2}):(\d\d)\s*(?:[AaPp][Mm])?\s*(?:[-–—]|to)\s*(\d{1,2}):(\d\d)", line)
        if kind is None and not clock:
            continue
        kind = kind or "3bold"
        if clock:
            h1, m1, h2, m2 = map(int, clock.groups())
            v = (h2 * 60 + m2) - (h1 * 60 + m1)
            v += 720 if v <= 0 else 0
            said = re.search(r"(\d+)\s*min", line)
            if said and int(said.group(1)) != v:
                return None
        else:
            hits = re.findall(r"(\d+(?:\.\d+)?)[\s-]*(hour|hr|min)", line, re.I)
            if len(hits) != 1:
                continue
            v = float(hits[0][0]) * (1 if hits[0][1].lower() == "min" else 60)
        groups.setdefault(kind, []).append(round(v))
    for k in sorted(groups):
        if len(groups[k]) >= 2:
            return sum(groups[k])
    return None


def clock_is_contiguous(md: str) -> bool:
    t = [tuple(map(int, m)) for m in re.findall(r"\b(\d{1,2}):(\d\d)\s*(?:[AaPp][Mm])?\s*(?:[-–—]|to)\s*(\d{1,2}):(\d\d)", md)]
    return all((a[2] % 12, a[3]) == (b[0] % 12, b[1]) for a, b in zip(t, t[1:]))


def money_sum(md: str) -> float | None:
    got, said = [], None
    for line in md.split("\n"):
        amounts = [float(x.replace(",", "")) for x in re.findall(r"\$\s?([\d,]+(?:\.\d+)?)", line)]
        if not amounts:
            continue
        if re.search(r"(?i)\btotal\b", line):
            said = amounts[-1]
        elif re.match(r"\s*([-*+|]|\d+[.)])", line) and not re.match(r"(?i)[\s|*-]*(budget|limit|remaining)\b\s*[:|(*]", line):
            got.append(amounts[-1])
    if not got or (said is not None and abs(said - sum(got)) > 0.01):
        return None
    return round(sum(got), 2)


def titles(md: str) -> list[str]:
    return [re.sub(r"[#*_:`]", "", x).strip().lower() for x in md.split("\n") if x.lstrip().startswith("#")]


def items_under(md: str, title: str) -> int | None:
    on, n = False, 0
    seen = False
    for line in md.split("\n"):
        if line.lstrip().startswith("#"):
            on = title.lower() in line.lower()
            seen |= on
        elif on and re.match(r"([-*+]|\d+[.)])\s+\S", line):
            n += 1
    return n if seen else None


def grade(spec: dict, md: str | None) -> dict:
    k = spec["kind"]
    if md is None:
        return {"kind": k, "ok": False, "detail": "deliverable missing"}
    if k == "minutes":
        v = schedule_minutes(md)
        ok = v is not None and clock_is_contiguous(md) and (v <= spec["n"] if spec.get("op") == "<=" else v == spec["n"])
        return {"kind": k, "ok": ok, "detail": f"{v} minutes, required {spec.get('op', '==')} {spec['n']}"}
    if k == "money_max":
        v = money_sum(md)
        return {"kind": k, "ok": v is not None and v <= spec["n"], "detail": f"${v}, limit ${spec['n']}"}
    if k == "titles":
        miss = [t for t in spec["names"] if t.lower() not in titles(md)]
        return {"kind": k, "ok": not miss, "detail": f"missing {miss}"}
    if k == "items":
        v = items_under(md, spec["under"])
        ok = v is not None and {"==": v == spec["n"], ">=": v >= spec["n"], "<=": v <= spec["n"]}[spec.get("op", "==")]
        return {"kind": k, "ok": ok, "detail": f"{v} items under {spec['under']!r}, required {spec.get('op', '==')} {spec['n']}"}
    if k == "words_max":
        v = len(md.split())
        return {"kind": k, "ok": v <= spec["n"], "detail": f"{v} words, limit {spec['n']}"}
    if k == "absent":
        hit = [w for w in spec["words"] if re.search(rf"(?i)\b{re.escape(w)}\b", md)]
        return {"kind": k, "ok": not hit, "detail": f"found {hit}"}
    if k == "present":
        miss = [w for w in spec["patterns"] if not re.search(w, md, re.I)]
        return {"kind": k, "ok": not miss, "detail": f"missing {miss}"}
    if k == "before":
        low = "\n".join(x for x in md.lower().split("\n") if re.match(r"\s*([#|*+-]|\d)", x))
        a, b = re.search(spec["first"], low), re.search(spec["then"], low)
        return {"kind": k, "ok": bool(a and b and a.start() < b.start()), "detail": f"{a and a.start()} < {b and b.start()}"}
    if k == "table":
        rows = [[c.strip().lower() for c in x.strip().strip("|").split("|")] for x in md.split("\n") if x.strip().startswith("|")]
        rows = [r for r in rows if not all(re.fullmatch(r":?-+:?", c) for c in r)]
        want = [[c.lower() for c in r] for r in spec["rows"]]
        return {"kind": k, "ok": rows == want, "detail": f"{len(rows)} rows, expected {len(want)}; equal={rows == want}"}
    raise ValueError(k)
