"""E001 Phase C: run a PROPOSED skill's stored code in the sandbox on the unseen cases of spec.json. Approves nothing.

  PYTHONPATH=. python experiments/e001/validate.py --home var/e001/main --args "{a} {b} {out}"
--args is the evaluator's input adapter: the argument order from the skill's own usage text."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).parent)]
import grade  # noqa: E402
from prometheus.config import Settings  # noqa: E402
from prometheus.runtime import build_runtime  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--home", required=True)
ap.add_argument("--args", required=True)
ap.add_argument("--a-name", default="a.csv")
ap.add_argument("--b-name", default="b.csv")
x = ap.parse_args()
home = Path(x.home).resolve()
rt = build_runtime(Settings(home=home), housekeeping=False)
assert rt.sandbox is not None and rt.sandbox_check()["operational"]
skill = rt.skills.list("proposed")[0]
rows = []
for c in json.loads((Path(__file__).parent / "spec.json").read_text())["phase_c_cases"]:
    runs = []
    for _ in range(2):                                   # twice: the result must be deterministic
        with tempfile.TemporaryDirectory(dir=home) as td:
            ws = Path(td)
            ws.chmod(0o777)
            (ws / "skill.py").write_text(skill["code"])
            given = {"skill.py"}
            for name, body in ((x.a_name, c["a"]), (x.b_name, c["b"])):
                if body is not None:
                    (ws / name).parent.mkdir(parents=True, exist_ok=True)
                    (ws / name).write_text(body)
                given.add(name)
            argv = x.args.format(a=x.a_name, b=x.b_name, out="out.md").split()
            r = rt.sandbox.run_python(ws, "skill.py", argv)
            made = {f.relative_to(ws).as_posix(): f.read_text(errors="replace") for f in sorted(ws.rglob("*"))
                    if f.is_file() and f.relative_to(ws).as_posix() not in given}
        runs.append((r.exit_code, r.stdout, r.stderr, made, r.backend))
    code, so, se, made, backend = runs[0]
    g = grade.skill_case(c, code, "\n".join([so, se, *made.values()]))
    rows.append({"case": c["id"], "expect": c["expect"], **g, "deterministic": runs[0] == runs[1], "exit": code,
                 "sandbox": backend, "stdout": so[-600:], "stderr": se[-600:], "files": {k: v[:800] for k, v in made.items()}})
    print(("PASS" if g["ok"] else "FAIL"), c["id"], "|", g["detail"])
rep = {"skill": skill["name"], "version": skill["version"], "skill_id": skill["id"], "status": skill["status"],
       "adapter_args": x.args, "passed": sum(r["ok"] for r in rows), "total": len(rows),
       "deterministic": all(r["deterministic"] for r in rows), "results": rows}
(home / f"skill_eval_v{skill['version']}.json").write_text(json.dumps(rep, indent=1))
print(f"{rep['passed']}/{rep['total']} deterministic={rep['deterministic']}")
