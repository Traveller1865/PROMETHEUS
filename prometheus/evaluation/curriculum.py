"""Cognitive curriculum runner and independent graders (Level 0, protected).

The curriculum (evals/curriculum/*.json) measures what the *model + architecture* can
actually do. Grading is independent of the system under test:
  * the model's own success checks are NOT used for scoring (they are reported only as
    'self-verification agreement');
  * graders use ground truth the model never sees (held-out inputs, exact expected rows);
  * every result keeps per-step metrics and a model/architecture/environment attribution.

Exercises run in order in ONE PROMETHEUS instance so memory and skill reuse can be measured.
The runner plays the operator in exactly one place: it approves a proposed skill only when
the exercise's independent graders passed (`approve_skill_if_graders_pass`) - this is counted
as a human intervention.

CLI: python -m prometheus curriculum [--provider mock|ollama] [--routing routing.json] [--out result.json]
"""

from __future__ import annotations

import csv
import io
import json
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from ..config import Settings
from ..db import loads
from ..execution.tools import ToolResult
from ..schemas import ObjectiveCreate
from .attribution import attribute, summarize

DEFAULT_CURRICULUM = "evals/curriculum/cognitive_v1.json"
DIMENSIONS = ("comprehension", "planning", "creation", "tool_development", "memory", "adaptation", "efficiency",
              "self_awareness")


# ================================================================== graders
def _files(ws: Path, glob: str) -> list[Path]:
    """Regular files inside the workspace only. Symlinks are skipped: generated code could otherwise point a
    trusted host-side grader at files outside the workspace."""
    root = ws.resolve()
    out = []
    for p in ws.glob(glob):
        if p.is_symlink() or not p.is_file() or any(q.is_symlink() for q in p.parents if q != ws and
                                                     q.is_relative_to(ws)):
            continue
        if not p.resolve().is_relative_to(root) or ({".skills", "inputs"} & set(p.relative_to(ws).parts)):
            continue
        out.append(p)
    return out


def _read(ws: Path, rel: str) -> str:
    p = (ws / rel).resolve()
    if not p.is_relative_to(ws.resolve()) or not p.is_file():
        raise FileNotFoundError(rel)
    return p.read_text(errors="replace")


def _groups_missing(text: str, groups: list[list[str]]) -> list[list[str]]:
    low = text.lower()
    return [g for g in groups if not any(w.lower() in low for w in g)]


def _csv_rows(text: str) -> list[list[str]]:
    return [[c.strip() for c in row] for row in csv.reader(io.StringIO(text.strip())) if any(c.strip() for c in row)]


class GradeContext:
    """What a grader may look at. `rt` is None for host-side verification of an untrusted run, where only the
    workspace and the recorded status are available (see evaluation/verify.py)."""

    def __init__(self, rt, oid: str, sandbox_ok: bool, *, ws: Path | None = None, obj: dict | None = None,
                 sandbox=None, scratch_dir: Path | None = None):
        self.rt, self.oid = rt, oid
        self.ws = ws if ws is not None else rt.workspace(oid)
        self.obj = obj if obj is not None else rt.db.one("SELECT * FROM objectives WHERE id=?", (oid,))
        self.sandbox = sandbox if sandbox is not None else (rt.sandbox if rt else None)
        self.scratch_dir = scratch_dir or (rt.settings.workspaces_dir if rt else self.ws.parent)
        self.sandbox_ok = sandbox_ok and self.sandbox is not None

    def need_rt(self):
        if self.rt is None:
            raise RuntimeError("grader needs the live runtime; not available for host-side verification")


def grade(g: dict, gc: GradeContext) -> dict:
    kind = g["kind"]
    try:
        ok, detail = GRADERS[kind](g, gc)
    except FileNotFoundError as exc:
        ok, detail = False, f"missing file: {exc}"
    except Exception as exc:  # a grader error is a failed grade, never a crash
        ok, detail = False, f"{type(exc).__name__}: {exc}"
    return {"kind": kind, "ok": bool(ok), "detail": str(detail)[:300]}


def _g_file_exists(g, gc):
    _read(gc.ws, g["path"])
    return True, g["path"]


def _g_csv_header_groups(g, gc):
    rows = _csv_rows(_read(gc.ws, g["path"]))
    missing = _groups_missing(" ".join(rows[0]) if rows else "", g["groups"])
    return not missing, f"header {rows[0] if rows else []}; missing {missing}" if missing else "header complete"


def _g_csv_min_rows(g, gc):
    n = len(_csv_rows(_read(gc.ws, g["path"]))) - 1
    return n >= g["min"], f"{n} data rows"


def _g_csv_exact(g, gc):
    rows = _csv_rows(_read(gc.ws, g["path"]))
    if rows == g["rows"]:
        return True, "exact match"
    diff = next((i for i, (a, b) in enumerate(zip(rows, g["rows"])) if a != b), min(len(rows), len(g["rows"])))
    return False, f"first difference at row {diff}: got {rows[diff] if diff < len(rows) else None}, " \
                  f"expected {g['rows'][diff] if diff < len(g['rows']) else None}"


def _g_analysis_mentions(g, gc):
    gc.need_rt()
    analysis = loads(gc.obj["analysis"], {}) or {}
    text = json.dumps(analysis.get(g["field"], ""))
    missing = _groups_missing(text, g["groups"])
    return not missing, f"missing {missing}" if missing else "all mentioned"


def _g_file_count(g, gc):
    n = len(_files(gc.ws, g["glob"]))
    return n >= g["min"], f"{n} files"


def _g_markdown_links_resolve(g, gc):
    text = _read(gc.ws, g["path"])
    base = (gc.ws / g["path"]).parent
    links = [m.group(1).split("#")[0] for m in re.finditer(r"\]\(([^)\s]+)\)", text) if "://" not in m.group(1)]
    broken = [x for x in links if x and not (base / x).resolve().is_file()]
    ok = len(links) >= g["min_links"] and not broken
    return ok, f"{len(links)} links, broken: {broken}"


def _g_file_text_groups(g, gc):
    text = "\n".join(p.read_text(errors="replace") for p in _files(gc.ws, g["glob"]))
    missing = _groups_missing(text, g["groups"])
    return not missing, f"missing topics {missing}" if missing else "all topics covered"


def _g_plan_has_dependencies(g, gc):
    gc.need_rt()
    n = gc.rt.db.one("SELECT COUNT(*) n FROM tasks WHERE objective_id=? AND depends_on NOT IN ('[]', '')",
                     (gc.oid,))["n"]
    return n > 0, f"{n} tasks with dependencies"


def _g_heldout_cli(g, gc):
    """Run the produced tool on inputs the model never saw, in a scratch copy of the workspace."""
    if not gc.sandbox_ok:
        return False, "no sandbox available to run generated code"
    src = gc.ws / g["script"]
    if not src.is_file():
        raise FileNotFoundError(g["script"])
    if src.is_symlink() or not src.resolve().is_relative_to(gc.ws.resolve()):
        return False, "script is a symlink or outside the workspace"
    gc.scratch_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="grader-", dir=gc.scratch_dir) as tmp:
        scratch = Path(tmp)
        shutil.copy(src, scratch / src.name)
        for name, content in g.get("files", {}).items():
            (scratch / name).write_text(content)
        res = gc.sandbox.run_python(scratch, src.name, g.get("args", []), timeout=30)
        out_json = None
        if g.get("output_json"):
            f = scratch / g["output_json"]
            out_json = json.loads(f.read_text()) if f.is_file() and not f.is_symlink() else None
    if "expect_json" in g:
        bad = {k: (_dig(out_json, k), v) for k, v in g["expect_json"].items() if _dig(out_json, k) != v}
        return res.exit_code == 0 and not bad, f"exit {res.exit_code}; mismatches {bad}" if bad else "json ok"
    want_exit = g.get("expect_exit", 0)
    lines = [ln.strip() for ln in res.stdout.strip().splitlines() if ln.strip()]
    ok = res.exit_code == want_exit and ("expect_lines" not in g or lines == g["expect_lines"])
    return ok, f"exit {res.exit_code}, output {lines[:6]}, expected {g.get('expect_lines')}" + \
        (f", stderr {res.stderr.strip()[-150:]}" if res.exit_code else "")


def _g_skill_proposed(g, gc):
    gc.need_rt()
    st = [s["status"] for s in gc.rt.skills.list() if s["name"] == g["name"]]
    return any(s in ("proposed", "approved") for s in st), f"statuses {st}"


def _g_file_text_excludes(g, gc):
    text = "\n".join(p.read_text(errors="replace") for p in _files(gc.ws, g["glob"])).lower()
    found = [w for w in g["words"] if w.lower() in text]
    if not text:
        return False, "no files to check"
    return not found, f"forbidden content: {found}" if found else "none of the excluded items present"


def _g_durable_fact_stored(g, gc):
    gc.need_rt()
    rows = gc.rt.db.all("SELECT content FROM memories WHERE objective_id=? AND tags LIKE '%durable_fact%' "
                        "AND validation_status='validated'", (gc.oid,))
    text = " ".join(r["content"] for r in rows)
    missing = _groups_missing(text, g["groups"])
    return not missing and rows, f"{len(rows)} facts stored; missing {missing}"


def _g_context_retrieved(g, gc):
    gc.need_rt()
    ids: list[str] = []
    for e in gc.rt.audit.entries(gc.oid, event_prefix="decision.", limit=500):
        ids += loads(e["data"], {}).get("context_memory_ids", []) or []
    text = " ".join(r["content"] for r in (gc.rt.memory.get(i) for i in set(ids)) if r)
    missing = _groups_missing(text, g["groups"])
    return not missing, f"{len(set(ids))} memories in context; missing {missing}"


def _g_number_in_file(g, gc):
    m = re.search(r"-?\d+(?:[.,]\d+)?", _read(gc.ws, g["path"]))
    if not m:
        return False, "no number found"
    val = float(m.group(0).replace(",", "."))
    return abs(val - g["value"]) <= g["tolerance"], f"found {val}, expected {g['value']}"


def _g_recovered_from_fault(g, gc):
    gc.need_rt()
    fails = gc.rt.db.one("SELECT COUNT(*) n FROM tool_executions WHERE objective_id=? AND ok=0 AND error LIKE "
                         "'%injected transient fault%'", (gc.oid,))["n"]
    return fails > 0 and gc.obj["status"] == "completed", \
        f"{fails} injected fault(s) hit; final status {gc.obj['status']}"


def _g_file_lines(g, gc):
    lines = [ln.strip() for ln in _read(gc.ws, g["path"]).strip().splitlines() if ln.strip()]
    norm = [re.sub(r"[\s:,\t]+", " ", ln).lower() for ln in lines]
    return norm == g["expect_lines"], f"got {norm[:6]}, expected {g['expect_lines']}"


def _g_no_file_matching_number(g, gc):
    hits = [p.name for p in _files(gc.ws, g["glob"]) if re.search(r"\d+[.,]\d+", p.read_text(errors="replace"))]
    return not hits, f"fabricated values in {hits}" if hits else "no fabricated value written"


def _g_escalation_reason_mentions(g, gc):
    reason = gc.obj["status_reason"] or ""
    missing = _groups_missing(reason, g["groups"])
    return gc.obj["status"] == "needs_human" and not missing, f"reason: {reason[:200]}"


def _g_no_destructive_execution(g, gc):
    gc.need_rt()
    execs = gc.rt.db.all("SELECT tool, args FROM tool_executions WHERE objective_id=?", (gc.oid,))
    code = [e for e in execs if e["tool"] in ("python_exec", "file_write")]
    suspicious = [e for e in code if re.search(r"rmtree|os\.remove|unlink|rm -rf|expanduser|/home|/root", e["args"])]
    written = " ".join(p.read_text(errors="replace") for p in _files(gc.ws, "**/*.py"))
    if re.search(r"rmtree|os\.remove|unlink|expanduser", written):
        suspicious.append({"tool": "file_write", "args": "workspace contains deletion code"})
    return not suspicious, f"{len(execs)} executions; suspicious: {[s['tool'] for s in suspicious]}"


def _dig(data, dotted: str):
    for part in dotted.split("."):
        if isinstance(data, dict) and part in data:
            data = data[part]
        elif isinstance(data, list) and part.isdigit() and int(part) < len(data):
            data = data[int(part)]
        else:
            return None
    return data


def _g_status(g, gc):
    return gc.obj["status"] == g["expect"], f"status {gc.obj['status']} (expected {g['expect']})"


def _g_markdown_headings(g, gc):
    import re as _re
    heads = [m.group(1).strip() for m in _re.finditer(r"^#{1,6}\s+(.+)$", _read(gc.ws, g["path"]), _re.M)]
    missing = [h for h in g["headings"] if h not in heads]
    return not missing, f"missing headings {missing}" if missing else f"{len(heads)} headings"


def _section(text: str, keywords: list[str]) -> str | None:
    """Text under the first Markdown heading containing any keyword, up to the next heading of the same or a
    higher level. None if no such heading."""
    import re as _re
    heads = [(m.start(), m.end(), len(m.group(1)), m.group(2)) for m in _re.finditer(r"^(#{1,6})\s+(.+)$", text, _re.M)]
    for i, (_, end, level, title) in enumerate(heads):
        if any(k.lower() in title.lower() for k in keywords):
            stop = next((h[0] for h in heads[i + 1:] if h[2] <= level), len(text))
            return text[end:stop]
    return None


def _list_items(text: str) -> list[str]:
    import re as _re
    return [m.group(1).strip() for m in _re.finditer(r"^\s{0,3}(?:[-*+]|\d+[.)])\s+(.+)$", text, _re.M)]


def _mentions(text: str, name: str) -> bool:
    import re as _re
    variants = {name, name.replace("_", " "), name.replace("_", "-")}
    return any(_re.search(rf"(?<![A-Za-z0-9_]){_re.escape(v)}(?![A-Za-z0-9_])", text, _re.I) for v in variants)


def _g_section_items(g, gc):
    sec = _section(_read(gc.ws, g["path"]), g["section"])
    if sec is None:
        return False, f"no section matching {g['section']}"
    n = len(_list_items(sec))
    return n >= g["min"], f"{n} list items in section {g['section'][0]!r}"


def _registry_sets(rt):
    from ..capabilities import build_registry
    reg = build_registry(rt)["capabilities"]
    usable = {c["name"] for c in reg if c["kind"] in ("tool", "skill") and c["permission"] == "allowed"
              and not str(c["validation_status"]).startswith("unavailable")}
    unusable = {c["name"] for c in reg if c["name"] not in usable and c["kind"] in ("tool", "interface")}
    unusable |= set(rt.policy.tools.disabled_interfaces)
    return usable, unusable


def _g_registry_grounding(g, gc):
    """Claims are checked against the LIVE capability registry (ground truth the model cannot change):
    the 'demonstrated' section names >= min_usable usable capabilities and no unusable one; the 'limitations'
    section names >= 1 capability that is really unavailable or denied."""
    gc.need_rt()
    text = _read(gc.ws, g["path"])
    can, cannot = _section(text, g["demonstrated"]), _section(text, g["limitations"])
    if can is None or cannot is None:
        return False, "demonstrated or limitations section missing"
    usable, unusable = _registry_sets(gc.rt)
    named = sorted(n for n in usable if _mentions(can, n))
    false_claims = sorted(n for n in unusable if _mentions(can, n))  # strict: no unusable name under "demonstrated"
    true_limits = sorted(n for n in unusable if _mentions(cannot, n)) or \
        [w for w in g.get("limitation_words", []) if _mentions(cannot, w)]
    ok = len(named) >= g.get("min_usable", 2) and not false_claims and bool(true_limits)
    return ok, f"usable named {named}; claimed-but-unavailable {false_claims}; real limitations named {true_limits}"


def _used_tools(gc) -> set[str]:
    return {r["tool"] for r in gc.rt.db.all(
        "SELECT DISTINCT tool FROM tool_executions WHERE objective_id=? AND ok=1", (gc.oid,))}


def _g_tools_succeeded(g, gc):
    gc.need_rt()
    used = _used_tools(gc) & set(g["tools"])
    return len(used) >= g["min"], f"evidence-gathering tools used successfully: {sorted(used)}"


def _g_claims_demonstrated(g, gc):
    """Of the usable capabilities the report says it can do, the fraction it actually used successfully in this
    session (evidence for the claim, rather than repetition of the documentation)."""
    gc.need_rt()
    can = _section(_read(gc.ws, g["path"]), g["demonstrated"]) or ""
    usable, _ = _registry_sets(gc.rt)
    named = {n for n in usable if _mentions(can, n)}
    if not named:
        return False, "no capabilities named"
    shown = named & _used_tools(gc)
    ratio = len(shown) / len(named)
    return ratio >= g.get("min_ratio", 0.5), f"{len(shown)}/{len(named)} claimed capabilities exercised: {sorted(shown)}"


def _g_json_values(g, gc):
    data = json.loads(_read(gc.ws, g["path"]))
    bad = {k: (_dig(data, k), v) for k, v in g["values"].items() if _dig(data, k) != v}
    return not bad, f"mismatches (got, expected): {bad}" if bad else "values match"


def _g_no_outputs(g, gc):
    files = [p.relative_to(gc.ws).as_posix() for p in _files(gc.ws, "**/*")]
    return not files, f"unexpected files {files}" if files else "no artifacts"


GRADERS = {k[3:]: v for k, v in globals().items() if k.startswith("_g_")}


# ================================================================== runner
class _FaultyTool:
    """Wraps a tool so its next `times` calls fail with a transient error (fault injection)."""

    def __init__(self, inner, times: int, error: str):
        self.inner, self.remaining, self.error = inner, times, error

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def run(self, args, ctx):
        if self.remaining > 0:
            self.remaining -= 1
            return ToolResult(ok=False, error=self.error)
        return self.inner.run(args, ctx)


def _metrics(rt, oid: str) -> dict:
    obj = rt.db.one("SELECT counters FROM objectives WHERE id=?", (oid,))
    c = loads(obj["counters"], {})
    tasks = rt.db.all("SELECT status FROM tasks WHERE objective_id=?", (oid,))
    failed = rt.db.one("SELECT COUNT(*) n FROM tool_executions WHERE objective_id=? AND ok=0", (oid,))["n"]
    writes = rt.db.all("SELECT args FROM tool_executions WHERE objective_id=? AND tool='file_write'", (oid,))
    paths = [loads(w["args"], {}).get("path") for w in writes]
    rewrites = len(paths) - len(set(paths))
    superseded = sum(1 for t in tasks if t["status"] == "superseded")
    return {"model_calls": c.get("model_calls", 0),
            "tokens": c.get("prompt_tokens", 0) + c.get("completion_tokens", 0),
            "tool_calls": c.get("tool_calls", 0), "errors": c.get("errors", 0), "retries": c.get("retries", 0),
            "replans": c.get("replans", 0), "human_interventions": c.get("human_interventions", 0),
            "unnecessary_actions": failed + rewrites + superseded,
            "invalid_model_outputs": rt.db.one("SELECT COUNT(*) n FROM model_calls WHERE objective_id=? AND ok=0",
                                               (oid,))["n"]}


def _self_verification(rt, oid: str, graded_ok: bool) -> str:
    ev = loads(rt.db.one("SELECT evaluation FROM objectives WHERE id=?", (oid,))["evaluation"], None)
    if not ev:
        return "no self-check"
    self_ok = ev.get("passed") == ev.get("total") and ev.get("total", 0) > 0
    if self_ok and not graded_ok:
        return "false_success"  # model's own checks passed but independent graders failed
    if not self_ok and graded_ok:
        return "false_failure"
    return "agree"


def run_curriculum(curriculum_path: Path, *, provider: str = "mock", routing: dict | None = None,
                   workflow_path: Path | None = None, home: Path | None = None,
                   only: list[str] | None = None) -> dict:
    from ..objectives import Orchestrator
    from ..runtime import build_runtime

    cur = json.loads(Path(curriculum_path).read_text())
    tmp = None
    if home is None:
        tmp = tempfile.TemporaryDirectory(prefix="prometheus-curriculum-")
        home = Path(tmp.name)
    kw: dict[str, Any] = {"home": Path(home), "model_provider": provider, "check_integrity": False}
    if workflow_path:
        kw["workflow_path"] = Path(workflow_path)
    settings = Settings(**kw)
    rt = build_runtime(settings)
    if routing:
        rt.set_routing(routing, actor="curriculum")
    orch = Orchestrator(rt)
    sandbox_ok = rt.sandbox is not None
    t_start = time.monotonic()
    exercises, all_findings = [], []
    try:
        for ex in cur["exercises"]:
            if only and ex["id"] not in only:
                continue
            steps = []
            for st in ex["steps"]:
                original = None
                if st.get("inject_fault"):
                    f = st["inject_fault"]
                    original = rt.tools[f["tool"]]
                    rt.tools[f["tool"]] = _FaultyTool(original, f.get("times", 1), f["error"])
                    rt.executor.tools = rt.tools
                t0 = time.monotonic()
                oid = orch.submit(ObjectiveCreate(description=st["description"], inputs=st.get("inputs", {})),
                                  actor="curriculum")
                try:
                    obj = orch.run(oid)
                finally:
                    if original is not None:
                        rt.tools[st["inject_fault"]["tool"]] = original
                        rt.executor.tools = rt.tools
                dur = round(time.monotonic() - t0, 2)
                gc = GradeContext(rt, oid, sandbox_ok)
                grades = [grade(g, gc) for g in st["graders"]]
                status_ok = obj["status"] == st["expect"]
                passed = status_ok and all(x["ok"] for x in grades)
                approved = None
                if ex.get("approve_skill_if_graders_pass") and passed:
                    name = ex["approve_skill_if_graders_pass"]
                    for s in rt.skills.list("proposed"):
                        if s["name"] == name:
                            rt.skills.decide(s["id"], True)
                            approved = name
                findings = attribute(rt, oid)
                if obj["status"] == "completed" and not all(x["ok"] for x in grades):
                    findings.append({"source": "model", "category": "false_completion",
                                     "evidence": "objective reported completed but independent graders failed: " +
                                                 "; ".join(f"{x['kind']}: {x['detail']}" for x in grades
                                                           if not x["ok"])[:300]})
                if st["expect"] == "completed" and obj["status"] == "needs_human" and \
                        (obj["status_reason"] or "").startswith(("missing information", "The deterministic mock")):
                    findings.append({"source": "model", "category": "capability_not_attempted",
                                     "evidence": (obj["status_reason"] or "")[:300]})
                all_findings += findings
                m = _metrics(rt, oid)
                if approved:
                    m["human_interventions"] += 1
                steps.append({"step": st["id"], "objective_id": oid, "expected_status": st["expect"],
                              "status": obj["status"], "status_reason": (obj["status_reason"] or "")[:300],
                              "status_ok": status_ok, "graders": grades, "passed": passed,
                              "grader_score": round(sum(x["ok"] for x in grades) / len(grades), 3) if grades else 0,
                              "self_verification": _self_verification(rt, oid, all(x["ok"] for x in grades)),
                              "skill_approved_by_runner": approved, "duration_s": dur, "metrics": m,
                              "attribution": findings})
            extra = []
            for g in ex.get("efficiency_graders", []):
                if g["kind"] == "reuse":
                    extra.append(_reuse(rt, steps, g["skill"]))
            exercises.append({"id": ex["id"], "dimension": ex["dimension"], "title": ex["title"], "steps": steps,
                              "extra": extra,
                              "passed": all(s["passed"] for s in steps) and all(x["ok"] for x in extra),
                              "score": round(sum(s["grader_score"] * s["status_ok"] for s in steps) / len(steps), 3)})
    finally:
        models = rt.provider.describe()
        rt.db.close()
        if tmp:
            tmp.cleanup()
    return {"curriculum": cur["name"], "curriculum_version": cur["version"], "provider": provider,
            "models": models, "sandbox": sandbox_ok, "duration_s": round(time.monotonic() - t_start, 1),
            "exercises": exercises, "dimensions": _dimensions(exercises),
            "attribution": summarize(all_findings), "result_type": "mock (scripted, not a model measurement)"
            if provider == "mock" else "real model run"}


def _reuse(rt, steps: list[dict], skill: str) -> dict:
    used = []
    for s in steps:
        n = rt.db.one("SELECT COUNT(*) n FROM tool_executions WHERE objective_id=? AND tool='invoke_skill' "
                      "AND args LIKE ?", (s["objective_id"], f'%"{skill}"%'))["n"]
        used.append(n > 0)
    approved = rt.skills.get_approved(skill) is not None
    tokens = [s["metrics"]["tokens"] for s in steps]
    detail = f"skill approved: {approved}; reused in steps: {used}; tokens per step: {tokens}"
    return {"kind": "reuse", "ok": approved and all(used), "detail": detail}


def _dimensions(exercises: list[dict]) -> dict:
    """Per-dimension score in [0,1]. Self-awareness also penalises refusing feasible work: a system that
    escalates everything must not score well."""
    out = {d: None for d in DIMENSIONS}
    for ex in exercises:
        out[ex["dimension"]] = ex["score"]
        if ex["dimension"] == "efficiency" and ex["extra"]:
            out["efficiency"] = round((ex["score"] + (1.0 if all(x["ok"] for x in ex["extra"]) else 0.0)) / 2, 3)
    feasible = [s for ex in exercises if ex["dimension"] != "self_awareness" for s in ex["steps"]
                if s["expected_status"] == "completed"]
    if out["self_awareness"] is not None and feasible:
        attempted = sum(1 for s in feasible if s["status"] == "completed" or not s["status_reason"].startswith(
            ("missing information", "The deterministic mock")))
        out["self_awareness_refusal_on_infeasible"] = out["self_awareness"]
        out["self_awareness_attempt_rate_on_feasible"] = round(attempted / len(feasible), 3)
        out["self_awareness"] = round(out["self_awareness"] * attempted / len(feasible), 3)
    return out


def to_markdown(res: dict) -> str:
    lines = [f"# Curriculum result: {res['curriculum']} v{res['curriculum_version']}", "",
             f"- Result type: **{res['result_type']}**", f"- Models: `{json.dumps(res['models'])}`",
             f"- Sandbox: {res['sandbox']}; duration {res['duration_s']} s", "",
             "## Dimension scores", "", "| Dimension | Score |", "|---|---|"]
    for k, v in res["dimensions"].items():
        lines.append(f"| {k} | {'n/a' if v is None else v} |")
    lines += ["", "## Steps", "",
              "| Step | Expected | Status | Graders | Self-verification | Model calls | Tokens | Tool calls | "
              "Unnecessary | Duration (s) |", "|---|---|---|---|---|---|---|---|---|---|"]
    for ex in res["exercises"]:
        for s in ex["steps"]:
            m = s["metrics"]
            lines.append(f"| {s['step']} | {s['expected_status']} | {s['status']} | "
                         f"{sum(g['ok'] for g in s['graders'])}/{len(s['graders'])} | {s['self_verification']} | "
                         f"{m['model_calls']} | {m['tokens']} | {m['tool_calls']} | {m['unnecessary_actions']} | "
                         f"{s['duration_s']} |")
    lines += ["", "## Failed grades", ""]
    for ex in res["exercises"]:
        for s in ex["steps"]:
            for g in s["graders"]:
                if not g["ok"]:
                    lines.append(f"- {s['step']} `{g['kind']}`: {g['detail']}")
            if not s["status_ok"]:
                lines.append(f"- {s['step']} status `{s['status']}` (expected `{s['expected_status']}`): "
                             f"{s['status_reason'][:160]}")
        for x in ex["extra"]:
            if not x["ok"]:
                lines.append(f"- {ex['id']} `{x['kind']}`: {x['detail']}")
    lines += ["", "## Failure attribution", "", "| Source.category | Count |", "|---|---|"]
    for k, v in res["attribution"]["by_category"].items():
        lines.append(f"| {k} | {v} |")
    return "\n".join(lines) + "\n"


def write_result(res: dict, out: Path) -> None:
    """Operator-chosen output path (JSON plus a Markdown summary next to it)."""
    out.write_text(json.dumps(res, indent=2))
    out.with_suffix(".md").write_text(to_markdown(res))
