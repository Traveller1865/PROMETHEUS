# PROMETHEUS

**Personal Autonomous Intelligence System — V0.1 foundation**

A locally hosted, model-independent framework in which a persistent intelligence can accept
objectives, plan, act through governed tools, verify its own output with evidence, remember,
reuse what it built, recover from failure, and propose measured improvements to its own
workflows — all under a protected human-controlled governance layer.

> **What V0.1 is and is not.** V0.1 is the *operating environment*, not the intelligence.
> It ships with a **deterministic mock model** whose competence is scripted for the six
> V0.1 experiments; anything else it honestly escalates to you. Plug in a local model
> (Ollama) to get real reasoning inside the same governed framework.

## Quick start

```bash
pip install -e ".[dev]"          # fastapi, uvicorn, pydantic, pytest, httpx
python -m pytest                 # 57 tests, ~15 s (namespace-sandbox tests skip if unshare is unavailable)
python -m prometheus serve       # Mission Control at http://127.0.0.1:8765 ; prints the operator token
```

Paste the printed operator token into **System Settings → Operator token** in the dashboard.
Every state-changing action requires it.

Other commands:

```bash
python -m prometheus run "Create a structured weekly meal-planning template and save it as a Markdown document."
python -m prometheus benchmark            # protected benchmark suite against the live workflow
python -m prometheus integrity --verify   # check Level 0 files against the seal
python -m prometheus integrity --seal     # HUMAN action after intentionally editing Level 0 files
```

To use a real local model: install [Ollama](https://ollama.com), `ollama pull llama3.1:8b`, then pick
`ollama` in System Settings (or `PROMETHEUS_MODEL_PROVIDER=ollama`).

Requirements: Linux with unprivileged user namespaces (`unshare -rn` must work) for the default
sandbox, or a running Docker daemon. If neither is available, code execution is **refused**
(by policy), and everything else still works.

## Capability status

| Capability | Status | Evidence |
|---|---|---|
| Objective lifecycle (understand → plan → execute → evaluate → reflect → learn) | **Implemented, verified** | `tests/unit/test_cognition_orchestrator.py`, Exp 001 |
| Persistent objectives, crash recovery without duplicate execution | **Implemented, verified** | Exp 006 (real `os._exit` kill mid-run) |
| Governance: frozen policy, tool permissions, budgets, emergency stop, approvals | **Implemented, verified** | `tests/unit/test_governance.py`, `test_api.py` |
| Integrity sealing of Level 0 files (startup + runtime) | **Implemented, verified** | `test_integrity_*`, protected tests |
| Hash-chained audit log of every decision and tool call | **Implemented, verified** | `test_audit_chain_detects_tampering` |
| Namespace sandbox (no network, read-only FS, hidden data/home, rlimits, timeout) | **Implemented, verified** | `tests/unit/test_sandbox.py` |
| Docker sandbox backend | Implemented, **unverified** (no Docker daemon in dev env) | — |
| File tools, calculator, sandboxed Python, skills, memory search | **Implemented, verified** | `tests/unit/test_tools.py` |
| Memory (6 kinds, provenance, trust, validation) with FTS5 retrieval | **Implemented, verified** | `tests/unit/test_memory.py` |
| Skill library with test evidence + human approval + reuse | **Implemented, verified** | Exp 002, Exp 003 |
| Failure diagnosis, revision, bounded retry, escalation | **Implemented, verified** | Exp 004 a/b/c |
| Deterministic success checks (evidence-based verification) | **Implemented, verified** | all experiments |
| Benchmark harness + protected regression suite | **Implemented, verified** | `tests/protected/` |
| Evolution: evidence → proposal → git worktree experiment → independent eval → approval → merge/rollback | **Implemented, verified** (Level 2 JSON workflow files only) | Exp 005 |
| Mission Control dashboard (5 views) | **Implemented, manually verified** (screenshots, no console errors) | — |
| Reasoning / planning / reflection decisions | **MOCKED** (scripted rules over context) | `prometheus/models/mock.py` |
| Ollama provider | Implemented, **unverified** (no Ollama in dev env) | — |
| Shell, HTTP fetch, browser, database, external API tools | **Planned** — contract only, denied by governance | — |
| Vector retrieval, Level 1 self-modification, parallel execution | **Planned** | `docs/DEVELOPMENT_ROADMAP.md` |

## Repository map

```
config/governance.toml          LEVEL 0 policy (human only), sealed in config/protected_manifest.json
evals/benchmarks/core.json      LEVEL 0 protected benchmark suite
prometheus/governance/          LEVEL 0 governor, audit log, integrity
prometheus/workflows/           LEVEL 2 workflow + prompts (the evolution engine's sandbox for change)
prometheus/{cognition,execution,memory,objectives,evaluation,evolution,models,api}/   LEVEL 1 engines
tests/protected/                LEVEL 0 tests that approve changes
tests/unit/, tests/experiments/ unit tests and executable Experiments 001-006
docs/                           authoritative project documents (see below)
```

## Documents

[Project Charter](docs/PROJECT_CHARTER.md) · [Architecture](docs/ARCHITECTURE.md) ·
[System Constitution](docs/SYSTEM_CONSTITUTION.md) · [Memory Specification](docs/MEMORY_SPECIFICATION.md) ·
[Tool Protocol](docs/TOOL_PROTOCOL.md) · [Evaluation Framework](docs/EVALUATION_FRAMEWORK.md) ·
[Evolution Protocol](docs/EVOLUTION_PROTOCOL.md) · [Development Roadmap](docs/DEVELOPMENT_ROADMAP.md) ·
[Decision Log](docs/DECISION_LOG.md) · [Experiment Log](docs/EXPERIMENT_LOG.md) · [Changelog](CHANGELOG.md)
