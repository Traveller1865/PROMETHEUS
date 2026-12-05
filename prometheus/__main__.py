"""PROMETHEUS command line.

  python -m prometheus serve [--host 127.0.0.1] [--port 8765]
  python -m prometheus run "objective text"          # synchronous, prints outcome
  python -m prometheus integrity --verify | --seal   # Level 0 integrity (seal = human action)
  python -m prometheus benchmark                     # protected suite against the live workflow
  python -m prometheus token                         # print the operator token
"""

from __future__ import annotations

import argparse
import json
import sys

from .config import Settings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="prometheus")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    r = sub.add_parser("run")
    r.add_argument("objective")
    i = sub.add_parser("integrity")
    g = i.add_mutually_exclusive_group(required=True)
    g.add_argument("--verify", action="store_true")
    g.add_argument("--seal", action="store_true")
    sub.add_parser("benchmark")
    sub.add_parser("token")
    a = ap.parse_args(argv)
    settings = Settings()

    if a.cmd == "serve":
        import uvicorn

        from .api.app import create_app
        app = create_app(settings)
        print(f"PROMETHEUS Mission Control on http://{a.host}:{a.port}")
        print(f"Operator token: {app.state.token}  (stored in {settings.token_path})")
        uvicorn.run(app, host=a.host, port=a.port, log_level="warning")
        return 0
    if a.cmd == "run":
        from .objectives import Orchestrator
        from .runtime import build_runtime
        from .schemas import ObjectiveCreate
        rt = build_runtime(settings)
        orch = Orchestrator(rt)
        orch.recover()
        oid = orch.submit(ObjectiveCreate(description=a.objective), actor="operator-cli")
        obj = orch.run(oid)
        print(json.dumps({"id": oid, "status": obj["status"], "reason": obj["status_reason"],
                          "evaluation": obj["evaluation"], "workspace": str(rt.workspace(oid))}, indent=2))
        return 0 if obj["status"] == "completed" else 1
    if a.cmd == "integrity":
        from .governance import integrity
        if a.seal:
            print(f"Sealed {integrity.seal(settings.project_root)}")
            return 0
        ok, problems = integrity.verify(settings.project_root)
        print("OK" if ok else "FAILED:\n  " + "\n  ".join(problems))
        return 0 if ok else 1
    if a.cmd == "benchmark":
        from .evaluation.harness import run_suite
        res = run_suite(settings.project_root / "evals/benchmarks/core.json", settings.workflow_path)
        print(json.dumps(res["aggregate"], indent=2))
        return 0 if res["aggregate"]["success_rate"] == 1.0 else 1
    if a.cmd == "token":
        from .api.app import load_or_create_token
        settings.ensure_dirs()
        print(load_or_create_token(settings.token_path))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
