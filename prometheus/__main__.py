"""PROMETHEUS command line.

  python -m prometheus serve [--host 127.0.0.1] [--port 8765]
  python -m prometheus run "objective text"          # synchronous, prints outcome
  python -m prometheus integrity --verify | --seal   # Level 0 integrity (seal = human action)
  python -m prometheus benchmark                     # protected suite against the live workflow
  python -m prometheus token                         # print the operator token
  python -m prometheus curriculum [--provider ollama] [--routing r.json] [--out res.json] [--only E001,E003]
  python -m prometheus hardware                      # hardware assessment + model recommendation
  python -m prometheus capabilities [--markdown]     # capability registry
  python -m prometheus ollama-check [--routing r.json] # verify the Ollama server and models
  python -m prometheus setup [--model M] [--ollama-url U] [--no-prompt]  # guided local activation
  python -m prometheus first-session [--wait]        # Directive 003A developmental session
  python -m prometheus bridge pending | show ID | answer ID FILE --responder NAME   # supervised relay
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
    s.add_argument("--open", action="store_true", help="open Mission Control in the default browser")
    st = sub.add_parser("setup")
    st.add_argument("--model", default=None, help="override the recommended model")
    st.add_argument("--ollama-url", default=None)
    st.add_argument("--no-prompt", action="store_true", help="detect and recommend only; change nothing")
    r = sub.add_parser("run")
    r.add_argument("objective")
    i = sub.add_parser("integrity")
    g = i.add_mutually_exclusive_group(required=True)
    g.add_argument("--verify", action="store_true")
    g.add_argument("--seal", action="store_true")
    sub.add_parser("benchmark")
    sub.add_parser("token")
    c = sub.add_parser("curriculum")
    c.add_argument("--provider", default=None, help="mock | ollama (default: settings)")
    c.add_argument("--routing", default=None, help="model routing JSON file (see docs/MODEL_EVALUATION.md)")
    c.add_argument("--curriculum", default=None)
    c.add_argument("--out", default=None, help="write JSON result here (and a .md next to it)")
    c.add_argument("--only", default=None, help="comma-separated exercise ids")
    sub.add_parser("hardware")
    cp = sub.add_parser("capabilities")
    cp.add_argument("--markdown", action="store_true")
    mc = sub.add_parser("memory")
    mc.add_argument("action", choices=["consolidate"])
    fs = sub.add_parser("first-session")
    fs.add_argument("--server", default="http://127.0.0.1:8765", help="Mission Control URL, if running")
    fs.add_argument("--spec", default=None)
    oc = sub.add_parser("ollama-check")
    oc.add_argument("--routing", default=None)
    br = sub.add_parser("bridge", help="answer requests from the supervised relay provider")
    br.add_argument("action", choices=["pending", "show", "answer"])
    br.add_argument("id", nargs="?")
    br.add_argument("file", nargs="?", help="JSON response file ('-' for stdin)")
    br.add_argument("--responder", default=None, help="who produced the answer (recorded as the model)")
    br.add_argument("--dir", default=None)
    a = ap.parse_args(argv)
    settings = Settings()

    if a.cmd == "serve":
        import uvicorn

        from .api.app import create_app
        app = create_app(settings)
        print(f"PROMETHEUS Mission Control on http://{a.host}:{a.port}")
        print(f"Operator token: {app.state.token}  (stored in {settings.token_path})")
        import os
        print(f"Server PID {os.getpid()}. Objectives keep running when the browser is closed; stop with Ctrl-C.")
        if a.open:
            import threading
            import webbrowser
            threading.Timer(1.5, webbrowser.open, args=(f"http://{a.host}:{a.port}/",)).start()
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
    if a.cmd == "curriculum":
        from pathlib import Path

        from .evaluation.curriculum import DEFAULT_CURRICULUM, run_curriculum, to_markdown, write_result
        routing = json.loads(Path(a.routing).read_text()) if a.routing else settings.model_routing
        if routing is None and a.provider is None and settings.db_path.is_file():
            from .db import Database
            db = Database(settings.db_path)
            saved = db.get_state("model_routing")  # the model the operator chose in `setup`
            db.close()
            routing = json.loads(saved) if saved else None
            if routing and routing.get("default", {}).get("provider") != "ollama":
                routing = None
        provider = a.provider or ("ollama" if routing else settings.model_provider)
        print(f"Curriculum provider: {provider}; routing: {json.dumps(routing)}", file=sys.stderr)
        path = Path(a.curriculum) if a.curriculum else settings.project_root.joinpath(DEFAULT_CURRICULUM)
        res = run_curriculum(path, provider=provider, routing=routing,
                             only=a.only.split(",") if a.only else None)
        md = to_markdown(res)
        if a.out:
            write_result(res, Path(a.out))
        print(md)
        return 0
    if a.cmd == "hardware":
        from .models.hardware import assess, recommend
        info = assess()
        print(json.dumps({"hardware": info, "recommendation": recommend(info)}, indent=2))
        return 0
    if a.cmd == "memory":
        from .memory.consolidate import consolidate
        from .runtime import build_runtime
        print(json.dumps(consolidate(build_runtime(Settings()).memory), indent=1))
        return 0
    if a.cmd == "capabilities":
        from .capabilities import build_registry, to_markdown
        from .runtime import build_runtime
        rt = build_runtime(settings)
        reg = build_registry(rt)
        print(to_markdown(reg) if a.markdown else json.dumps(reg, indent=2))
        return 0
    if a.cmd == "ollama-check":
        from pathlib import Path

        from .models import OllamaProvider, RoutedProvider
        routing = json.loads(Path(a.routing).read_text()) if a.routing else (settings.model_routing or {
            "default": {"provider": "ollama", "model": settings.ollama_model, "base_url": settings.ollama_url}})
        try:
            routed = RoutedProvider(routing)
        except ValueError as exc:
            print(f"FAILED: invalid routing: {exc}")
            return 1
        models = {r: routed.for_role(r) for r in ("default", *routing.get("roles", {}))}
        models["default"] = routed.for_role("__default__")
        ollama = [p for p in models.values() if isinstance(p, OllamaProvider)]
        if not ollama:
            print("OK (no Ollama models in routing)")
            return 0
        if not ollama[0].available():
            print(f"FAILED: no Ollama server at {ollama[0].base_url}. Start it with: ollama serve")
            return 1
        installed = ollama[0].installed_models()
        problems = [f"model {p.model} not installed (run: ollama pull {p.model})" for p in ollama
                    if p.model not in installed and p.model + ":latest" not in installed]
        print("OK" if not problems else "FAILED:\n  " + "\n  ".join(sorted(set(problems))))
        print(f"installed: {installed}")
        return 0 if not problems else 1
    if a.cmd == "first-session":
        from pathlib import Path

        from .evaluation.session import run_session
        res = run_session(settings, Path(a.spec) if a.spec else None, server_url=a.server)
        return 0 if res["evaluation"]["independently_verified"] else 1
    if a.cmd == "setup":
        from .activation import console_ask, run_setup
        rep = run_setup(settings, ask=None if a.no_prompt else console_ask, model_override=a.model,
                        ollama_url=a.ollama_url)
        return 0 if rep["ready"] or a.no_prompt else 2
    if a.cmd == "bridge":
        from pathlib import Path

        from .models import supervised
        bridge = Path(a.dir) if a.dir else settings.home / "bridge"
        if a.action == "pending":
            print(json.dumps(supervised.pending(bridge), indent=1))
            return 0
        if not a.id:
            print("an id is required")
            return 2
        if a.action == "show":
            r = supervised.show(bridge, a.id)
            print(f"== purpose: {r['purpose']}\n== system:\n{r['system']}\n== prompt:\n{r['prompt']}\n"
                  f"== json_schema:\n{json.dumps(r['json_schema'])}")
            return 0
        if not a.file or not a.responder:
            print("answer needs FILE and --responder")
            return 2
        content = sys.stdin.read() if a.file == "-" else Path(a.file).read_text()
        supervised.answer(bridge, a.id, content, a.responder)
        print(f"answered {a.id}")
        return 0
    if a.cmd == "token":
        from .api.app import load_or_create_token
        settings.ensure_dirs()
        print(load_or_create_token(settings.token_path))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
