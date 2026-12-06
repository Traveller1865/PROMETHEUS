# PROMETHEUS

**Personal Autonomous Intelligence System — V0.2 cognitive activation**

A locally hosted, model-independent framework in which a persistent intelligence can accept
objectives, plan, act through governed tools, verify its own output with evidence, remember,
reuse what it built, recover from failure, and propose measured improvements to its own
workflows — all under a protected human-controlled governance layer.

> **What this is and is not.** PROMETHEUS is the *operating environment* for an intelligence. It ships with a
> **deterministic mock model** whose competence is scripted for the V0.1 experiments; anything else it honestly
> escalates. V0.2 adds a contract-tested Ollama integration with per-role model routing, a capability
> self-model, structured learning, and a protected cognitive curriculum to measure real models. **No real-model
> results exist yet**: the development environment cannot run Ollama. See `docs/COGNITIVE_BASELINE.md`.

## Install on your computer

See **`docs/LOCAL_INSTALLATION.md`**: `bash scripts/setup.sh` (Windows: `scripts\setup.ps1`) detects your hardware,
recommends a local model, and asks before every download or change. Then run `bash scripts/start.sh` and
`python -m prometheus first-session`.

> **Release status:** V0.2.0 is an **infrastructure release**, not a validated intelligence release. Code
> promotion by the evolution engine is disabled until the evaluator is process-separated
> (`docs/INDEPENDENT_EVALUATION.md`). Trust boundaries: `docs/TRUST_BOUNDARIES.md`.

## Quick start (development)

```bash
pip install -e ".[dev]"          # fastapi, uvicorn, pydantic, pytest, httpx
python -m pytest                 # full suite (namespace-sandbox tests skip without unshare) (namespace-sandbox tests skip if unshare is unavailable)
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
python -m prometheus hardware             # hardware assessment + recommended model routing
python -m prometheus capabilities --markdown   # capability registry (what it can / cannot / may do)
python -m prometheus curriculum [--routing routing.json] --out res.json   # cognitive curriculum E001-E008
python -m prometheus ollama-check --routing routing.json                  # verify Ollama server + models
```

To use real local models: install [Ollama](https://ollama.com), run `python -m prometheus hardware`, pull the
recommended models, and set the routing (`PROMETHEUS_MODEL_ROUTING=routing.json` or System Settings / API).
Full procedure: `docs/MODEL_EVALUATION.md`.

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
| Ollama provider (num_ctx, seed, error kinds, truncation detection) | Implemented, **contract-tested only** (fake server; no real Ollama in dev env) | `test_ollama_*` |
| Per-role model routing, hardware assessment, model catalog | **Implemented, verified**; recommendations **not benchmarked** | `test_routing_*`, `test_hardware_*` |
| Capability registry / self-model in prompts | **Implemented, verified** | `test_capability_registry_*`, `docs/CAPABILITY_REGISTRY.md` |
| Experience records, memory policy, quote-verified durable facts | **Implemented, verified** | `test_experience_record_*`, `test_durable_facts_*` |
| Failure attribution (model / architecture / environment) | **Implemented, verified** (heuristic rules) | `test_ollama_end_to_end_*`, curriculum |
| Cognitive curriculum E001–E008 with independent graders | **Implemented, calibrated**; mock floor measured; **real-model baseline not measured** | `test_graders_*`, `docs/results/` |
| Read-only source inspection; code-change proposals with sandboxed regression evaluation, human-approved promotion | **Implemented, verified** (Level 0 refused) | `tests/unit/test_evolution_prep.py` |
| Shell, HTTP fetch, browser, database, external API tools | **Planned** — contract only, denied by governance | — |
| Vector retrieval, autonomous (unapproved) self-modification, parallel execution | **Planned / not permitted** | `docs/DEVELOPMENT_ROADMAP.md` |

## Repository map

```
config/governance.toml          LEVEL 0 policy (human only), sealed in config/protected_manifest.json
evals/benchmarks/core.json      LEVEL 0 protected benchmark suite
evals/curriculum/               LEVEL 0 cognitive curriculum (exercises + ground truth)
prometheus/governance/          LEVEL 0 governor, audit log, integrity
prometheus/evaluation/          LEVEL 0 checks, harness, curriculum graders, attribution
.github/, pyproject.toml        LEVEL 0 CI and packaging (deployment controls)
prometheus/workflows/           LEVEL 2 workflow + prompts (the evolution engine's sandbox for change)
prometheus/{cognition,execution,memory,objectives,evolution,models,api}/   LEVEL 1 engines
tests/protected/                LEVEL 0 tests that approve changes
tests/unit/, tests/experiments/ unit tests and executable Experiments 001-006
docs/results/                   recorded curriculum results (labelled mock vs. real)
docs/                           authoritative project documents (see below)
```

## Documents

[Project Charter](docs/PROJECT_CHARTER.md) · [Architecture](docs/ARCHITECTURE.md) ·
[System Constitution](docs/SYSTEM_CONSTITUTION.md) · [Memory Specification](docs/MEMORY_SPECIFICATION.md) ·
[Tool Protocol](docs/TOOL_PROTOCOL.md) · [Evaluation Framework](docs/EVALUATION_FRAMEWORK.md) ·
[Evolution Protocol](docs/EVOLUTION_PROTOCOL.md) · [Development Roadmap](docs/DEVELOPMENT_ROADMAP.md) ·
[Decision Log](docs/DECISION_LOG.md) · [Experiment Log](docs/EXPERIMENT_LOG.md) · [Changelog](CHANGELOG.md)

V0.2: [Cognitive Baseline](docs/COGNITIVE_BASELINE.md) · [Cognitive Curriculum](docs/COGNITIVE_CURRICULUM.md) ·
[Model Evaluation](docs/MODEL_EVALUATION.md) · [Capability Registry](docs/CAPABILITY_REGISTRY.md) ·
[Learning Protocol](docs/LEARNING_PROTOCOL.md) · [Contributing & Releasing](CONTRIBUTING.md)
