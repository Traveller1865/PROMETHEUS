"""Deterministic constraint representation and verification (Directive 007 §7). No model is involved.

Where a constraint comes from decides its authority:
  * verified   a narrow, literal pattern matched the OPERATOR'S OWN words; the quote is kept. Mandatory: an objective
               cannot complete while it is unsatisfied or cannot be measured.
  * ambiguous  a pattern matched but its scope or value is unclear (two totals, several files, "per person").
               Reported, never enforced.
  * proposed   the model's reading of the requirements (analysis.requirements / constraints). Reported as unverified
               interpretation, never authoritative.
Anything the patterns do not recognise is simply not covered: silence here is not evidence of success.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Literal

from pydantic import BaseModel

WORDNUM = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
WORDNUM |= {"a": 1, "an": 1, "fifteen": 15, "twenty": 20, "thirty": 30, "forty-five": 45, "sixty": 60, "ninety": 90}
NUM = r"(?:\d+(?:\.\d+)?|" + "|".join(sorted(WORDNUM, key=len, reverse=True)) + ")"
CNT = r"(?:\d+|" + "|".join(w for w in sorted(WORDNUM, key=len, reverse=True) if w not in ("a", "an", "zero")) + ")"
FILE = re.compile(r"(?<![\w/])([\w-]+(?:/[\w-]+)*\.(?:md|txt|csv|json))\b")
MAX_OP = r"(?:at most|no more than|not more than|up to|within|a maximum of|maximum|max\.?|not exceed(?:ing)?)"
LT_OP = r"(?:under|below|less than|fewer than)"
MIN_OP = r"(?:at least|no fewer than|no less than|a minimum of|minimum)"
DOC = r"(?:agenda|schedule|timetable|run ?sheet|programme|program|itinerary)"


class Constraint(BaseModel):
    kind: Literal["file_required", "total_duration", "max_total_cost", "item_count", "word_count", "required_sections",
                  "required_columns", "excluded_terms", "order"]
    path: str | None = None
    params: dict[str, Any] = {}
    quote: str
    status: Literal["verified", "ambiguous"] = "verified"
    note: str = ""

    def label(self) -> str:
        return f"{self.kind}({self.path or '?'}) from \"{self.quote}\""


def _n(x: str) -> float:
    x = x.lower()
    return float(WORDNUM[x]) if x in WORDNUM else float(x.replace(",", ""))


def _op(word: str) -> str:
    w = word.lower().strip()
    return "<" if re.fullmatch(LT_OP, w) else "<=" if re.fullmatch(MAX_OP, w) else ">=" if re.fullmatch(MIN_OP, w) else "=="


def _cmp(value: float, op: str, target: float) -> bool:
    return {"<": value < target, "<=": value <= target, ">=": value >= target, "==": abs(value - target) < 1e-6}[op]


def _split_list(s: str) -> list[str]:
    return [p.strip(" '\"`*") for p in re.split(r",\s*(?:and\s+|or\s+)?|\s+and\s+|\s+or\s+", s) if p.strip(" '\"`*")]


# ------------------------------------------------------------------ extraction
def extract(description: str, extra: list[str] = ()) -> list[Constraint]:
    """Constraints literally stated in the operator's description, success criteria and constraints."""
    text = "\n".join([description, *extra])
    outputs = list(dict.fromkeys(f for f in FILE.findall(text) if not f.startswith("inputs/")))
    sentences = [s for s in re.split(r"(?<=[.!?;])\s+|\n+", text) if s.strip()]
    found: list[Constraint] = []

    def add(kind: str, quote: str, sentence: str, status: str = "verified", note: str = "", **params) -> None:
        local = [f for f in FILE.findall(sentence) if f in outputs]
        local = list(dict.fromkeys(local)) or outputs
        path = local[0] if len(local) == 1 else None
        if path is None and status == "verified":
            status, note = "ambiguous", "no single output file to check" if outputs else "no output file is named"
        found.append(Constraint(kind=kind, path=path, params=params, quote=quote.strip(), status=status, note=note))

    for s in sentences:
        for m in re.finditer(r"\b(?:write|create|produce|save|generate|into|as|convert|build|prepare)\b[^.]*?" + FILE.pattern, s, re.I):
            f = m.group(1)
            if f in outputs and not any(c.kind == "file_required" and c.path == f for c in found):
                found.append(Constraint(kind="file_required", path=f, quote=f))
        _durations(s, text, add)
        _costs(s, add)
        for m in re.finditer(rf"\b(exactly|{MAX_OP}|{LT_OP}|{MIN_OP})\s+({CNT})\s+((?:[\w-]+\s+){{0,2}}?)(words?|items?|questions?|"
                             r"risks?|steps?|bullets?|bullet points|tasks?|ideas?|tips?|rows?|dishes|options?|goals?|"
                             r"actions?|activities|points?)\b", s, re.I):
            if m.group(4).lower().startswith("word"):
                add("word_count", m.group(0), s, op=_op(m.group(1)), n=_n(m.group(2)))
            else:
                add("item_count", m.group(0), s, op=_op(m.group(1)), n=_n(m.group(2)), noun=m.group(4).lower())
        for m in re.finditer(r"\b(?:with|has|have|using|include|contain)\s+(?:exactly\s+)?the\s+(sections|headings|columns)\s+([^.;:\n]+)", s, re.I):
            names = _split_list(m.group(2))
            if names and all(len(n.split()) <= 5 for n in names):
                kind = "required_columns" if m.group(1).lower() == "columns" else "required_sections"
                add(kind, m.group(0), s, names=names)
        for m in re.finditer(r"\bunder the (?:heading|section) ['\"]?([A-Z][\w &-]*?)['\"]?(?=[.,;:]|$|\s+(?:with|and|in)\b)", s):
            add("required_sections", m.group(0), s, names=[m.group(1).strip()])
        for m in re.finditer(r"\b(?:do not|don't|must not|never|without)\s+(?:mention(?:ing)?|us(?:e|ing) the words?|"
                             r"contain(?:ing)? the words?)\s+([^.;:\n]+)", s, re.I):
            terms = _split_list(m.group(1))
            if all(len(t.split()) <= 3 for t in terms):
                add("excluded_terms", m.group(0), s, terms=terms)
            else:
                add("excluded_terms", m.group(0), s, "ambiguous", "the excluded item is not a literal term", terms=terms)
        for m in re.finditer(r"\b(?:put|place|list|cover|schedule)\s+(?:the\s+)?([\w -]{2,40}?)\s+before\s+(?:the\s+)?"
                             r"([\w -]{2,40}?)(?=[.,;:]|$|\s+and\b)", s, re.I):
            add("order", m.group(0), s, first=m.group(1), then=m.group(2))
    return _resolve(found)


def _durations(s: str, text: str, add) -> None:
    def minutes(n: str, unit: str) -> float:
        return _n(n) * (60 if unit.lower().startswith("h") else 1)
    s2 = re.sub(r"\bhalf[- ](?:an[- ])?hour\b", "30-minute", s, flags=re.I)
    s2 = re.sub(r"\b(?:an[- ])?hour[- ]long\b", "1-hour", s2, flags=re.I)
    unit = r"(hours?|hrs?|minutes?|mins?)"
    pats = [rf"\b({NUM})[- ]{unit}(?:[- ]long)?\s+(?:[\w-]+\s+){{0,3}}?{DOC}\b"]
    if re.search(rf"\b{DOC}\b", text, re.I):
        pats += [rf"\b({NUM})[- ]{unit}(?:[- ]long)?\s+(?:[\w-]+\s+){{0,3}}?(?:meeting|workshop|session|training|class|call|retrospective|kick-?off)\b",
                 rf"\b(?:total(?:ling|s|ing)?(?: of)?|lasts?|lasting|take|takes|runs? for|add up to)\s+(?:exactly\s+)?({NUM})[- ]{unit}\b"]
    for p in pats:
        for m in re.finditer(p, s2, re.I):
            before = s2[:m.start()]
            q = re.search(rf"({MAX_OP}|{LT_OP}|{MIN_OP})\s+(?:a\s+|an\s+)?$", before, re.I)
            add("total_duration", (q.group(0) if q else "") + m.group(0), s, op=_op(q.group(1)) if q else "==",
                minutes=minutes(m.group(1), m.group(2)))


def _costs(s: str, add) -> None:
    for m in re.finditer(rf"\b({MAX_OP}|{LT_OP}|budget(?: is| of)?|spend)\s+(?:a total of\s+)?([$€£])\s?(\d[\d,]*(?:\.\d+)?)([^.;]{{0,25}})", s, re.I):
        each = re.search(r"\b(?:per|each|a head|apiece)\b", m.group(4), re.I)
        op = "<" if re.fullmatch(LT_OP, m.group(1), re.I) else "<="
        add("max_total_cost", m.group(0)[:len(m.group(0)) - len(m.group(4))], s, "ambiguous" if each else "verified",
            "limit is per unit, not a total" if each else "", op=op, amount=_n(m.group(3)), currency=m.group(2))


def _resolve(found: list[Constraint]) -> list[Constraint]:
    """Merge duplicates; two different totals for one file are ambiguous, never a guess."""
    out: list[Constraint] = []
    for c in found:
        if not any(o.kind == c.kind and o.path == c.path and o.params == c.params for o in out):
            out.append(c)
    for kind in ("total_duration", "max_total_cost"):
        same = [c for c in out if c.kind == kind and c.status == "verified"]
        for path in {c.path for c in same}:
            group = [c for c in same if c.path == path]
            if len(group) > 1:
                for c in group:
                    c.status, c.note = "ambiguous", f"{len(group)} different values are stated"
    return out


# ------------------------------------------------------------------ measuring a deliverable
# A summary line is recognised by its LABEL ("Total: 60 min", "**Duration:** 1 hour"), never by a word inside a
# title: "Budget Discussion (10 mins)" is a segment.
TOTAL_LINE = re.compile(r"^[\s#>*_|+\d.)-]*(?:(?:grand|estimated|overall|meeting|session|planned)\s+)?"
                        r"(?:total|overall|duration|length|budget|remaining|limit|sum|time)(?:\s+(?:time|duration|cost|"
                        r"length|amount|spent|budget|remaining|limit|left))?\s*[*_]*\s*(?:[:=|(–—-]|$)", re.I)
DUR = re.compile(r"(\d+(?:\.\d+)?)\s*-?\s*(hours?|hrs?|h|minutes?|mins?|min|m)\b", re.I)
RANGE = re.compile(r"(?<![\d:])(\d{1,2}):(\d{2})\s*(am|pm)?\s*(?:-|–|—|to)\s*(\d{1,2}):(\d{2})\s*(am|pm)?", re.I)


def _line_level(line: str) -> tuple[str, int] | None:
    """Structural level of a schedule line: heading depth, list indent or table row."""
    if m := re.match(r"^\s{0,3}(#{1,6})\s", line):
        return "h", len(m.group(1))
    if line.strip().startswith("|"):
        return "t", 0
    if m := re.match(r"^(\s*)(?:[-*+]|\d+[.)])\s", line):
        return "l", len(m.group(1).expandtabs(4))
    if re.match(r"^\s*\*\*", line) or RANGE.search(line[:20]):
        return "b", 0
    return None


def _line_minutes(line: str) -> tuple[float | None, tuple[int, int] | None, bool]:
    """(minutes, (start, end), consistent). A time range and a written duration on one line must agree."""
    rng = None
    if m := RANGE.search(line):
        def clock(h, mi, ap):
            h = int(h) % 12 + (12 if ap.lower() == "pm" else 0) if ap else int(h)
            return h * 60 + int(mi)
        ap2 = m.group(6) or m.group(3)
        a, b = clock(m.group(1), m.group(2), m.group(3) or None), clock(m.group(4), m.group(5), ap2)
        if m.group(3) is None and m.group(6):
            a = min((clock(m.group(1), m.group(2), x) for x in ("am", "pm")), key=lambda v: (v > b, b - v))
        if b <= a:
            b += 12 * 60
        rng = (a, b)
    rest = RANGE.sub(" ", line)
    durs = [float(n) * (60 if u.lower().startswith("h") else 1) for n, u in DUR.findall(rest)]
    if rng:
        return rng[1] - rng[0], rng, (not durs or durs[-1] == rng[1] - rng[0])
    return (durs[-1], None, True) if len(durs) == 1 else (None, None, not durs)


def measure_duration(text: str) -> tuple[float | None, str]:
    """Scheduled minutes = the sum over the outermost structural level that carries at least two durations."""
    levels: dict[tuple[str, int], list[float]] = {}
    spans: dict[tuple[str, int], list[tuple[int, int]]] = {}
    for line in text.splitlines():
        lvl = _line_level(line)
        if lvl is None or (TOTAL_LINE.search(line) and not RANGE.search(line)):
            continue
        mins, rng, ok = _line_minutes(line)
        if not ok:
            return None, f"a line states two different durations: {line.strip()[:80]!r}"
        if mins:
            levels.setdefault(lvl, []).append(mins)
            if rng:
                spans.setdefault(lvl, []).append(rng)
    order = {"h": 0, "t": 1, "b": 2, "l": 3}
    usable = sorted((k for k, v in levels.items() if len(v) >= 2), key=lambda k: (order[k[0]], k[1]))
    if not usable:
        return None, "no schedule with at least two timed segments was found"
    lvl = usable[0]
    rs = sorted(spans.get(lvl, []))
    if any(b[0] < a[1] for a, b in zip(rs, rs[1:])):
        return None, "time slots overlap"
    if len(rs) == len(levels[lvl]) and any(b[0] > a[1] for a, b in zip(rs, rs[1:])):
        return None, "time slots leave gaps"
    segs = levels[lvl]
    return sum(segs), " + ".join(f"{x:g}" for x in segs) + f" = {sum(segs):g} minutes"


def _rows(text: str) -> list[str]:
    """Top-level list items and table body rows."""
    out, prev_table = [], False
    for line in text.splitlines():
        is_table = line.strip().startswith("|")
        if is_table and prev_table and not re.fullmatch(r"[\s|:-]+", line):
            out.append(line.strip())
        prev_table = is_table
        if re.match(r"^\s{0,1}(?:[-*+]|\d+[.)])\s+\S", line):
            out.append(line.strip())
    return out


def measure_cost(text: str, currency: str) -> tuple[float | None, str]:
    money = re.compile(re.escape(currency) + r"\s?(\d[\d,]*(?:\.\d+)?)")
    items, totals = [], []
    for line in text.splitlines():
        vals = [float(v.replace(",", "")) for v in money.findall(line)]
        if vals and re.search(r"\b(?:grand |estimated )?total\b", line, re.I):
            totals.append(vals[-1])
    for r in _rows(text):
        vals = [float(v.replace(",", "")) for v in money.findall(r)]
        if vals and not TOTAL_LINE.search(r):
            items.append(vals[-1])  # the last amount of a row is its subtotal
    if not items:
        return None, f"no itemised {currency} amounts were found"
    s = round(sum(items), 2)
    if totals and abs(totals[-1] - s) > 0.01:
        return None, f"stated total {currency}{totals[-1]:g} does not equal the items' sum {currency}{s:g}"
    return s, f"items sum to {currency}{s:g}"


def headings(text: str) -> list[str]:
    return [re.sub(r"[*_`:]+", "", m.group(1)).strip() for m in re.finditer(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*$", text, re.M)]


def _section_about(text: str, noun: str) -> str | None:
    """Body of the only section whose heading names the counted thing ("Risks" for "three risks")."""
    stem = noun.lower().rstrip("s")
    parts = re.split(r"^(\s{0,3}#{1,6}\s+.+)$", text, flags=re.M)
    hits = [parts[i + 1] for i in range(1, len(parts) - 1, 2) if re.search(rf"\b{re.escape(stem)}", parts[i], re.I)]
    return hits[0] if len(hits) == 1 and _rows(hits[0]) else None


def check(c: Constraint, text: str | None) -> dict:
    """{'ok': bool, 'detail': str}. Not measurable counts as not satisfied."""
    p = c.params
    if text is None or not text.strip():
        return {"ok": False, "detail": f"{c.path} is missing or empty"}
    if c.kind == "file_required":
        if c.path.endswith(".json"):
            try:
                json.loads(text)
            except ValueError as e:
                return {"ok": False, "detail": f"not valid JSON: {e}"}
        return {"ok": True, "detail": "present"}
    if c.kind == "total_duration":
        v, why = measure_duration(text)
        if v is None:
            return {"ok": False, "detail": f"cannot verify the duration: {why}"}
        ok, gap = _cmp(v, p["op"], p["minutes"]), p["minutes"] - v
        fix = "" if ok else f" ({'add' if gap > 0 else 'remove'} {abs(gap):g} minutes)"
        return {"ok": ok, "detail": f"{why}; required {p['op']} {p['minutes']:g} minutes{fix}"}
    if c.kind == "max_total_cost":
        v, why = measure_cost(text, p["currency"])
        if v is None:
            return {"ok": False, "detail": f"cannot verify the cost: {why}"}
        return {"ok": _cmp(v, p["op"], p["amount"]), "detail": f"{why}; required {p['op']} {p['currency']}{p['amount']:g}"}
    if c.kind == "word_count":
        n = len(re.findall(r"\b[\w'’-]+\b", text))
        return {"ok": _cmp(n, p["op"], p["n"]), "detail": f"{n} words; required {p['op']} {p['n']:g}"}
    if c.kind == "item_count":
        scope = _section_about(text, p["noun"])
        n = len(_rows(scope if scope is not None else text))
        return {"ok": _cmp(n, p["op"], p["n"]), "detail": f"{n} top-level {p['noun']}; required {p['op']} {p['n']:g}"}
    if c.kind == "required_sections":
        have = {h.lower() for h in headings(text)}
        missing = [n for n in p["names"] if n.lower() not in have]
        return {"ok": not missing, "detail": f"missing sections: {missing}" if missing else "all sections present"}
    if c.kind == "required_columns":
        heads = [[x.strip(" *`").lower() for x in ln.strip().strip("|").split("|")] for ln in text.splitlines()
                 if ln.strip().startswith("|")] or [[x.strip().lower() for x in text.splitlines()[0].split(",")]]
        missing = [n for n in p["names"] if n.lower() not in heads[0]]
        return {"ok": not missing, "detail": f"missing columns: {missing}" if missing else "all columns present"}
    if c.kind == "excluded_terms":
        hit = [t for t in p["terms"] if re.search(rf"\b{re.escape(t)}\b", text, re.I)]
        return {"ok": not hit, "detail": f"contains excluded terms: {hit}" if hit else "no excluded term"}
    if c.kind == "order":
        lines = [ln.lower() for ln in text.splitlines() if _line_level(ln)]
        pos = [next((i for i, ln in enumerate(lines) if t.lower().strip() in ln), None) for t in (p["first"], p["then"])]
        if None in pos:
            return {"ok": False, "detail": f"cannot find both {p['first']!r} and {p['then']!r}"}
        return {"ok": pos[0] < pos[1], "detail": f"{p['first']!r} at {pos[0]}, {p['then']!r} at {pos[1]}"}
    return {"ok": False, "detail": f"no check for {c.kind}"}


def check_all(constraints: list[Constraint], read: Callable[[str], str | None]) -> list[dict]:
    """Evaluation entries for every VERIFIED constraint."""
    out = []
    for c in constraints:
        if c.status == "verified":
            r = check(c, read(c.path))
            out.append({"kind": f"constraint:{c.kind}", **r, "description": f"operator said: \"{c.quote}\"", "path": c.path})
    return out
