# Changelog

All notable changes. Versions follow semantic versioning; see `CONTRIBUTING.md` for the release process.

## [0.2.0] — 2026-12-06 — Infrastructure release (Directives 002, 003, 003A)

> V0.2.0 is an **infrastructure** release. It is **not** a validated intelligence release: no real-model results
> exist. Code promotion through the evolution engine is **disabled** (see below).

### Release condition (Directive 003A)
- `approval.code_promotion_enabled = false` (Level 0, protected test). Code-patch evaluations still run on operator
  request but end in `evaluated_experimental`: evidence, never approval. `decide(approve)` refuses code patches.
  This stays in place until a process-separated evaluation authority (`docs/INDEPENDENT_EVALUATION.md`) is
  implemented and independently validated. **The in-process test-reporting vulnerability is unresolved.**
- New docs: `TRUST_BOUNDARIES.md` (Guardian / Intelligence / Laboratory), `INDEPENDENT_EVALUATION.md` (judge
  design), `SANDBOX_GUARANTEES.md` (hard limits vs. watchdog, per backend), `LOCAL_INSTALLATION.md`.

### Local activation
- `python -m prometheus setup`: detects OS, CPU, RAM, GPU/VRAM, disk, Python, Git, isolation and Ollama; recommends
  a model for the actual hardware; asks before every download or change; measures one real request; saves a report.
- `scripts/setup.sh`, `scripts/start.sh` (Linux, macOS, WSL2), `scripts/setup.ps1`, `scripts/start.ps1` (Windows).
  `serve --open` opens the browser.
- `python -m prometheus first-session`: runs the Directive 003A developmental session, saves the complete
  execution history, and grades it independently against the live capability registry
  (`evals/sessions/first_session.json`).
- Without isolation, executable tools are withheld from planning. Non-executable capabilities remain.
- Docker backend: limits from policy (`--pids-limit`, `--ulimit fsize`, `--memory-swap`); containers are
  force-removed after timeout. Still unverified on a real Docker host.
- `curriculum` uses the model saved by `setup`.

### Security / integrity (PR #1 review, Directive 003)
- **Fixed (critical):** a candidate code patch could forge its own evaluation (conftest hook forcing exit 0;
  forged benchmark result printed from its own process). Verdicts now come from JUnit with required protected test
  names and from host-side re-grading of artifacts (`prometheus/evaluation/verify.py`). See EVOLUTION_PROTOCOL.
- Patches touching test-runner configuration, symlinks, submodules or binaries are refused.
- Graders ignore symlinks and paths outside the workspace.
- `tests/conftest.py`, `tests/__init__.py` are Level 0. Source tools cannot read held-out evaluation material.
- Benchmark cases have independent ground-truth graders (coverage 6/6).

### Resource governance
- Sandbox watchdog: workspace size, file count and process count per job; `max_file_mb` → RLIMIT_FSIZE.
- `[storage]` policy: total workspace cap (new objectives refused, HTTP 507), concurrency limit, log retention,
  startup sweep of stale evaluation scratch, interrupted evaluations marked.
- Resource-exhaustion and interrupted-execution tests.

## Directive 002 — Cognitive activation (2026-12-05)

### Added
- **Models:** Ollama provider rewritten for real models: explicit `num_ctx`/`num_predict`, seed, `keep_alive`,
  optional `think`, retries, classified errors (`unavailable`, `model_not_found`, `timeout`), truncation and cut-off
  warnings. Contract-tested against a fake Ollama server. **Not yet run against real Ollama.**
- Per-role model routing (`RoutedProvider`; roles understand/plan/critique/reflect_failure/lessons/
  propose_improvement), persisted and audited; `PROMETHEUS_MODEL_ROUTING`; `/api/settings/model-routing`.
- Hardware assessment and model catalog with recommendations (`python -m prometheus hardware`, `/api/hardware`).
- **Capability registry** derived from live state (`/api/capabilities`, `docs/CAPABILITY_REGISTRY.md`), injected into
  prompts as a self-model (available tools with argument schemas and limitations, unavailable capabilities, what
  needs approval).
- **Learning protocol:** structured experience records (`experiences` table, `/api/experiences`); memory policy
  (verified facts vs. unvalidated model reflections; working memory deleted at conclusion); quote-verified durable
  operator facts.
- **Failure attribution** (model / architecture / environment / ambiguous) for every objective.
- Planner observations: `replan_after` tasks feed their outputs back into re-planning.
- **Cognitive curriculum** `evals/curriculum/cognitive_v1.json` (E001–E008) with independent graders, fault
  injection, reuse measurement and dimension scores (`python -m prometheus curriculum`). Mock floor recorded in
  `docs/results/`.
- **Self-improvement preparation:** read-only `source_list`/`source_read` tools; `propose_code_change` tool and
  `/api/evolution/patches`. Code proposals are refused on Level 0 paths, evaluated only on operator request
  (sandboxed baseline, regression suite and benchmark; static security review) and promoted only with human
  approval, with revert-based rollback. Recurring-failure hypotheses at `/api/evolution/hypotheses`.
- CLI: `curriculum`, `hardware`, `capabilities`, `ollama-check`.
- CI workflow (`regression-tests`): integrity verification and the full test suite on every PR and on pushes to main.
- Docs: COGNITIVE_BASELINE, COGNITIVE_CURRICULUM, MODEL_EVALUATION, CAPABILITY_REGISTRY, LEARNING_PROTOCOL,
  CONTRIBUTING.

### Changed
- Level 0 now also covers `prometheus/evaluation/`, `.github/` and `pyproject.toml` (graders and deployment controls
  are outside autonomous authority).
- Workflow prompts (Level 2) rewritten for real models (version 2): tool rules, input conventions, a
  write-then-test pattern, skill reuse, honest infeasibility with a path forward, durable facts with quotes.
- Tools carry version, dependencies, limitations and validation status.
- Sandbox: hiding happens before the workspace is bound, and the workspace is bound through a file descriptor.
  The CPU limit follows the per-call timeout, and a loopback interface private to the namespace is brought up (host
  services on 127.0.0.1 stay unreachable, which is tested). As a result, the full regression suite runs inside the
  sandbox (nested) for patch evaluation.

### Fixed
- `Runtime.set_provider` discarded the given provider instance and rebuilt a default one.
- Ollama prompts were silently truncated by Ollama's small default context window.

## [0.1.0] — 2026-12-05 — Foundation

### Added
- Governance (Level 0): frozen TOML policy, Governor (permissions, path confinement, budgets, emergency stop with
  process kill), hash-chained audit log, integrity seal of protected files (startup + 30 s runtime checks).
- Execution: governed ToolExecutor with write-ahead execution records; tools `file_read/write/list`, `calculate`,
  `python_exec`, `invoke_skill`, `propose_skill`, `memory_search`; disabled interface contracts for `shell`,
  `http_fetch`, `browser`, `database`, `external_api`.
- Sandboxes: namespace (default, verified), docker (unverified), subprocess (refused unless explicitly allowed).
- Memory: six kinds with provenance/trust/validation, FTS5 retrieval; skill library with evidence and approval.
- Models: provider abstraction, deterministic MockProvider, OllamaProvider (unverified).
- Cognition: schema-validated understand/plan/critique/reflect/lessons/propose with untrusted-data framing; plan validator.
- Objectives: persistent objectives/tasks, deterministic lifecycle, budgets, escalation, pause/resume/cancel, crash recovery.
- Evaluation: deterministic success checks, operational metrics, benchmark harness, protected core suite.
- Evolution: evidence-based findings, proposals, git-worktree experiments, independent evaluation, approval-gated
  promotion and rollback.
- Mission Control: FastAPI backend + dashboard (Command Center, Intelligence Monitor, Memory Library, Evolution
  Laboratory, System Settings); CLI.
- Tests: 57 (unit, protected, Experiments 001–006). Documentation set.
