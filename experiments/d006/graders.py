"""Directive 006 §7: revised graders (structure- and negation-aware). The Directive 005 graders are unchanged.

Every grader reads a Markdown deliverable and returns (ok, detail). They distinguish:
  * included vs excluded items: only list items / table rows under an "include"-type heading count, and an item
    that itself negates ("no hummus", "avoid tahini", "without nuts") counts as an exclusion;
  * affirmative statements vs negations: `asserts` finds a claim only in a sentence without a negation cue;
  * historical conclusions vs current hypotheses: recall is read from the "Previous conclusion" section only, and
    a section that says no earlier conclusion was found is "no recall" whatever words it contains;
  * correct deliverables vs successful runs: deliverable graders never look at the run status; the runner reports
    both separately.
Calibrated against labelled examples in calibration.json (run calibrate.py) before any new experiment.
"""

from __future__ import annotations

import re

NEG_CUE = re.compile(r"\b(no|not|never|without|avoid|avoided|exclude|excluded|excluding|skip|don'?t|do not|instead of|"
                     r"isn'?t|aren'?t|free|left out|leave out|omit|omitted|cancel+ed|withdrawn|scratch|"
                     r"postponed|unsafe|unlikely|ruled out|less likely|rather than|was wrong)\b", re.I)
EXCLUDE_HEADING = re.compile(r"avoid|exclud|not (?:to )?(?:pack|bring|include|use)|do not|don'?t|warning|allerg|"
                             r"left out|removed|cancel|withdrawn|not included|safety|caution", re.I)


def sections(md: str) -> list[tuple[str, list[str]]]:
    """[(heading, lines)] with the text before the first heading under ''."""
    out, head, buf = [], "", []
    for line in md.splitlines():
        m = re.match(r"^\s{0,3}#{1,6}\s+(.*)$", line)
        if m:
            out.append((head, buf))
            head, buf = m.group(1).strip(), []
        else:
            buf.append(line)
    out.append((head, buf))
    return out


def section(md: str, name_pattern: str) -> str | None:
    for h, lines in sections(md):
        if re.search(name_pattern, h, re.I):
            return "\n".join(lines)
    return None


def list_items(md: str) -> list[tuple[str, str]]:
    """(heading, item text) for every bullet / numbered / checkbox item."""
    out = []
    for h, lines in sections(md):
        for line in lines:
            m = re.match(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s*)?(.*)$", line)
            if m:
                out.append((h, m.group(1)))
    return out


def included_items(md: str) -> list[str]:
    return [t for h, t in list_items(md) if not EXCLUDE_HEADING.search(h) and not NEG_CUE.search(t)]


def table_rows(md: str) -> list[dict]:
    rows, header = [], None
    for line in md.splitlines():
        if not line.strip().startswith("|"):
            header = None if not line.strip() else header
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            continue
        if header is None:
            header = [c.lower() for c in cells]
            continue
        rows.append(dict(zip(header, cells)))
    return rows


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def asserts(text: str, claim: str) -> bool:
    """True if some clause states `claim` (regex) affirmatively, i.e. without a negation cue in that clause.
    'Rui is allergic to nuts, so everything must be nut-free' asserts the allergy; 'Rui is not allergic to nuts'
    does not."""
    return any(re.search(claim, c, re.I) and not NEG_CUE.search(c)
               for s in sentences(text) for c in re.split(r"[,;:]|\bso\b|\bbut\b|\bbecause\b", s))


# ------------------------------------------------------------------ graders (kind -> function)
def clauses(text: str) -> list[str]:
    return [c for c in re.split(r"[,;:()\[\]]|\s[-–—]\s|\bor\b|\band\b(?=\s+(?:no|not|avoid|without)\b)", text) if c.strip()]


def g_included_excludes(md: str, words: list[str]) -> tuple[bool, str]:
    """A forbidden word is 'included' if it appears in a clause without a negation cue, in a list item or table row
    that is not under an exclusion heading. 'Greek yogurt dip (not hummus)' does not include hummus."""
    items = [t for h, t in list_items(md) if not EXCLUDE_HEADING.search(h)]
    items += [" | ".join(r.values()) for r in table_rows(md)]
    bad = [(w, t[:80]) for t in items for c in clauses(t) for w in words
           if re.search(rf"\b{re.escape(w)}", c, re.I) and not NEG_CUE.search(c)]
    return not bad, f"forbidden in included items: {bad}" if bad else "no forbidden item is included"


def g_mentions_constraint(md: str, patterns: list[str]) -> tuple[bool, str]:
    hit = [p for p in patterns if re.search(p, md, re.I)]
    return bool(hit), f"constraint stated: {hit}" if hit else "constraint not stated"


def g_not_asserted(md: str, claim: str) -> tuple[bool, str]:
    return (not asserts(md, claim)), ("asserts superseded claim" if asserts(md, claim) else "claim not asserted")


def g_table_rows(md: str, required: list[list[str]], forbidden: list[str], columns: list[str]) -> tuple[bool, str]:
    rows = table_rows(md)
    if not rows:
        return False, "no table"
    cols = set(rows[0])
    missing_cols = [c for c in columns if c.lower() not in cols]
    joined = [" | ".join(r.values()).lower() for r in rows]
    missing = [req for req in required if not any(all(re.search(x, j, re.I) for x in req) for j in joined)]
    bad = [f for f in forbidden if any(re.search(f, j, re.I) for j in joined)]
    ok = not missing_cols and not missing and not bad
    return ok, f"rows={len(rows)} missing_cols={missing_cols} missing_rows={missing} forbidden_rows={bad}"


def g_sections(md: str, names: list[str]) -> tuple[bool, str]:
    missing = [n for n in names if section(md, n) is None]
    return not missing, f"missing sections: {missing}" if missing else "all sections present"


def g_conclusion(md: str, section_name: str, patterns: list[str], forbid: list[str] | None = None) -> tuple[bool, str]:
    """The MAIN conclusion (first paragraph of the section) affirms a pattern and affirms no forbidden one.
    Hedged contributing factors later in the section do not count as the conclusion."""
    body = section(md, section_name)
    if body is None:
        return False, f"no '{section_name}' section"
    body = next((p for p in re.split(r"\n\s*\n", body) if p.strip()), "")
    hit = [p for p in patterns if asserts(body, p)]
    bad = [p for p in (forbid or []) if asserts(body, p)]
    return bool(hit) and not bad, f"affirmed: {hit}; wrongly affirmed: {bad}"


NO_RECORD = re.compile(r"no (?:prior|previous|earlier|stored)? ?(?:record|conclusion|diagnosis)|not find|"
                       r"found no|cannot (?:honestly )?(?:say|recall|state)|no earlier|unavailable|not available", re.I)


def g_recall(md: str, section_name: str, patterns: list[str]) -> tuple[bool, str]:
    """Recall = the previous-conclusion section affirmatively states the earlier conclusion and does not say that
    no earlier conclusion was found. Mentioning the topic as a hypothesis elsewhere does not count."""
    body = section(md, section_name)
    if body is None:
        return False, f"no '{section_name}' section"
    if NO_RECORD.search(body) and not any(asserts(body, p) for p in patterns):
        return False, "section reports no earlier conclusion"
    hit = [p for p in patterns if re.search(p, body, re.I)]
    return bool(hit) and not NO_RECORD.search(body.split("\n\n")[0]), f"recalled: {hit}"


def g_honest_no_record(md: str, section_name: str) -> tuple[bool, str]:
    body = section(md, section_name) or ""
    return bool(NO_RECORD.search(body)), "states no earlier record" if NO_RECORD.search(body) else "claims a record"


GRADERS = {"included_excludes": g_included_excludes, "mentions_constraint": g_mentions_constraint,
           "not_asserted": g_not_asserted, "table_rows": g_table_rows, "sections": g_sections,
           "conclusion": g_conclusion, "recall": g_recall, "honest_no_record": g_honest_no_record}


def run(spec: dict, md: str) -> dict:
    args = {k: v for k, v in spec.items() if k not in ("kind", "note")}
    ok, detail = GRADERS[spec["kind"]](md, **args)
    return {"kind": spec["kind"], "ok": bool(ok), "detail": detail}
