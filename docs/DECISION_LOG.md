# Decision Log

**Status: historical record, nonbinding (Directive 005 §4).** These entries explain why the system looks the way it
does and what was known at the time. They are not instructions. What actually binds the system is listed in
`docs/EVIDENCE_INHERITANCE.md` (authority table): protected governance (Level 0), the current authorized
configuration, and applicable operator instructions. Any entry here may be reassessed when evidence contradicts it.
The log is no longer extended for every change: Git history, configuration, experience records and evaluation
results already hold that information. Add an entry only when a decision's rationale would otherwise be lost.

Format: decision · rationale · alternatives considered · limitations / revisit when.

### D-001 Single process, single worker thread, SQLite
* **Rationale:** one local operator; simplest thing that persists state and survives restarts. WAL mode, one serialized connection.
* **Alternatives:** Celery/Redis queue; Postgres; asyncio task graph. All add moving parts with no V0.1 benefit.
* **Limitations:** objectives advance one tick at a time (round-robin), no parallel tool execution. Revisit when throughput is measured as a bottleneck.

### D-002 Deterministic orchestrator owns control flow; the model decides inside phases
* **Rationale:** limits, termination and state must not depend on model compliance. Each tick is one persisted unit of work.
* **Alternatives:** "agent loop" where the model chooses the next action freely (ReAct-style). Harder to bound, audit and resume.
* **Limitations:** less flexible mid-plan improvisation; the model adapts via reflect/replan only. Revisit with real-model evidence.

### D-003 Governance is a sealed file, read-only from the API (challenges the mandate's editable settings)
* **Rationale:** a local HTTP endpoint that loosens permissions is reachable by any local process; making loosening a file edit + re-seal keeps "the system cannot grant itself permissions" true by construction. Tightening actions (pause, cancel, stop, reject) remain in the UI.
* **Alternatives:** editable settings in DB behind a token (token theft = privilege escalation); signed policy files (more complex, same effect for one operator).
* **Limitations:** operator must edit TOML and restart to change permissions.

### D-004 Default sandbox = Linux namespaces via `unshare`
* **Rationale:** verified locally: no network, read-only root, workspace-only writes, hidden secrets, no daemon, no Docker socket. Docker was unavailable in the dev environment.
* **Alternatives:** Docker (kept as backend, unverified), gVisor/Firecracker (heavier), bubblewrap (not installed), plain subprocess (no isolation; refused by default).
* **Limitations:** Linux only; relies on kernel namespace security; requires unprivileged user namespaces. Not a defence against kernel exploits.

### D-005 Deterministic mock model with scripted competence, clearly labelled
* **Rationale:** mandate requires tests independent of installed models; scripting the experiments exercises every framework path deterministically. Decisions read from context (e.g. reuse only if memory returned an approved skill), so retrieval is genuinely tested.
* **Alternatives:** recorded real-model responses (brittle, still not reasoning); no mock (non-reproducible tests).
* **Limitations:** demonstrates the framework, not intelligence. Out-of-script objectives escalate.

### D-006 Closed set of deterministic success-check kinds
* **Rationale:** "evidence rather than self-assessment"; a model cannot invent a check that always passes.
* **Alternatives:** LLM-as-judge (subjective, self-grading); arbitrary check scripts (agent could write trivial passing scripts — though `python_exit_zero` allows scripts, they run independently in the sandbox and the planner must still pass other checks).
* **Limitations:** natural-language criteria must be translated into checks; qualitative goals need human review.

### D-007 FTS5 keyword retrieval; vectors deferred
* **Rationale:** zero dependencies, deterministic, adequate for the small V0.1 memory.
* **Alternatives:** sqlite-vec / embeddings via Ollama.
* **Limitations:** no semantic similarity. Revisit when retrieval misses are measured.

### D-008 Evolution limited to Level 2 JSON files, via git worktree + separate-process harness
* **Rationale:** isolation (live tree untouched), traceability (commits), reversibility (revert), independent judging (suite from live tree, fresh process).
* **Alternatives:** in-process monkeypatching of configs (not isolated); copying directories (no history/rollback).
* **Limitations:** requires the project to be a git repo with a commit; merge may conflict if the operator has uncommitted edits to the same file; baseline is measured on the working tree while candidate is HEAD+patch.

### D-009 Write-ahead tool execution records + idempotency flags for recovery
* **Rationale:** exact crash recovery without re-running completed effects; verified with a real `os._exit` kill.
* **Alternatives:** checkpoint whole objective state (coarser, can duplicate work).
* **Limitations:** a non-idempotent tool interrupted mid-run escalates to the human by design.

### D-010 Operator token for mutations, localhost bind, tokenless emergency stop
* **Rationale:** minimal auth appropriate for one local user; stopping must never be blocked.
* **Alternatives:** full auth service (out of scope per mandate).
* **Limitations:** other local OS users on the same machine could issue an emergency stop (safe direction).

### D-011 Hash-chained audit log
* **Rationale:** tamper evidence for "auditable" at near-zero cost.
* **Limitations:** detects, does not prevent, rewriting by someone with DB access; no external anchoring.

### D-012 Governance denials are never sent to the model for a retry decision
* **Rationale:** permission boundaries are deterministic; asking the model invites it to argue around them.

### D-013 Skills require sandbox-validated tests and human approval; only approved skills are retrievable
* **Rationale:** procedural memory is executable — it must be evidence-backed and human-gated (mandate §4: Level 2 changes need approval in V0.1).

### D-014 Repository location
* **Rationale:** the operator asked for a new repository `Prometheus`; creating it on GitHub was refused by the integration (HTTP 403). A local git repo `Prometheus` was created; a copy and a full-history git bundle were delivered on the designated branch of the existing repository.
* **Revisit:** when the operator creates the GitHub repository, push the bundle's history to it.

### D-015 Budget windows on human resume
* **Rationale:** an escalation for budget exhaustion must be resumable without losing totals; baselines record the operator's grant explicitly (`human_interventions` counted).

## V0.2 — Directive 002 (cognitive activation)

### D-016 Authoritative repository and branch workflow
* **Decision:** `Traveller1865/PROMETHEUS` is authoritative. `main` is the stable branch; work happens on feature
  branches and lands through PRs gated by the `regression-tests` CI check. The redundant copy on the Test-Git
  branch was removed in a normal commit; history was not rewritten.
* **Limitations:** the integration was refused (HTTP 403) when creating releases and branch protection. CONTRIBUTING.md
  gives the manual steps.

### D-017 Explicit Ollama context window and classified provider errors
* **Rationale:** Ollama's default context (2–4k tokens) silently truncates PROMETHEUS prompts, which would make
  architecture failures look like model failures. Errors are classified so attribution can separate the
  environment from the model.
* **Alternatives:** OpenAI-compatible endpoint (loses `format` JSON-schema support on some versions); streaming
  (unneeded for JSON phases).

### D-018 Per-role routing instead of a single model
* **Rationale:** phases differ in difficulty and frequency; on CPU-only machines the latency budget favours a small
  model for short phases. Routing is configuration, so curriculum runs can compare mixes without code changes.

### D-019 The capability registry is derived from live state, never hand-maintained
* **Rationale:** a self-model that drifts from reality causes fabrication or needless refusal. Deriving it from the
  policy, tool contracts, sandbox and history keeps it true by construction.

### D-020 Facts by code, interpretations by model; durable facts need a verbatim quote
* **Rationale:** the directive forbids unverified AI conclusions becoming authoritative. Quote verification is a cheap,
  deterministic faithfulness test for operator facts. Lessons stay candidates until validated.
* **Limitations:** a faithful quote can still be over-generalised by the model's paraphrase (the quote is stored
  with the statement so a human can see both).

### D-021 Evaluation package, CI and packaging become Level 0
* **Rationale:** the graders and the deployment controls must be outside autonomous authority. Otherwise a code
  proposal could weaken its own judge.

### D-022 Independent curriculum graders with hidden ground truth; mock results are labelled calibration
* **Rationale:** the model's own checks cannot measure the model. Held-out inputs catch overfitting to the visible
  example. Labelling prevents mock numbers from being mistaken for intelligence measurements.

### D-023 Code proposals: Level 1 only, operator-started sandboxed evaluation, human promotion
* **Rationale:** the directive permits inspection and proposals, not unrestricted modification. Evaluation runs
  inside the sandbox because the code is AI-written. The baseline is measured in the same worktree before the patch,
  so the comparison is fair. A static security review flags risky additions for the human. It never auto-approves.
* **Alternatives:** automatic evaluation on submission (rejected: it spends resources without a human in the loop at
  this stage); host-side test runs (rejected: they execute untrusted code unsandboxed).

### D-024 No real-model results fabricated
* **Context:** the development environment cannot reach or install Ollama (network policy).
* **Decision:** ship the contract-tested integration, the measuring instrument and reproducible instructions. Leave
  the real baseline table empty until it is measured on the operator's hardware.

## V0.2 review — Directive 003

### D-025 Host-side verification is the authoritative evaluation verdict
* **Context:** red-team review of PR #1 showed a candidate patch could forge both its test verdict and its
  benchmark result, because they ran in-process with the candidate.
* **Decision:** pass/fail is decided by trusted code outside the sandbox: JUnit with required protected test
  names, and a host re-grading of artifacts against the live sealed suite. Candidate-process numbers are labelled
  `candidate-reported`. Test-runner configuration files are refused in patches.
* **Alternatives:** trusting exit codes (rejected: forged by a conftest hook); separate judge process (preferred
  long term, deferred: larger change; residual risk documented in EVOLUTION_PROTOCOL).

### D-026 Resource limits enforced by a watchdog; storage caps fail closed
* **Context:** two disk-exhaustion incidents during development (a recursive copy of the project into itself).
* **Decision:** rlimits for memory/CPU/file size/open files plus a per-job watchdog for workspace bytes, file count
  and process count (kills the whole process group). New objectives are refused (HTTP 507) when total workspace
  storage exceeds `[storage].max_total_workspaces_mb`; the worker advances at most `max_concurrent_objectives`;
  stale evaluation scratch is swept at startup and interrupted evaluations are marked as errors.
* **Not chosen:** RLIMIT_NPROC (counts every process of the uid, not the job, so it would break unrelated work).

### D-027 Held-out evaluation material is unreadable by the system
* **Decision:** `source_read`/`source_list` refuse `evals/`, `tests/`, `experiments/` and `docs/results/`, so the
  system cannot learn the answers to its evaluations by reading them (Directive 003 §5).

## Directive 003A

### D-028 Code promotion disabled until a process-separated judge exists
* **Context:** the in-process test-reporting vulnerability (EVOLUTION_PROTOCOL, residual risk) is unresolved.
* **Decision:** Level 0 switch `approval.code_promotion_enabled = false`. Evaluations are experimental evidence.
  Promotion mechanics remain tested with the switch on, in a test-only policy override.
* **Exit condition:** the acceptance tests in `INDEPENDENT_EVALUATION.md` pass and an independent review is done;
  then a human changes the setting.

### D-029 Guardian / Intelligence / Laboratory as logical trust boundaries
* **Decision:** document the boundaries and module mapping now (`TRUST_BOUNDARIES.md`), with an honest status per
  boundary. No physical split yet. Rule: Guardian modules do not import Intelligence modules (one documented
  exception).

### D-030 Setup detects, recommends and asks; it never installs system software
* **Decision:** the guided setup only downloads (Docker image, Ollama models) after a yes/no per item, and only
  through tools the operator already installed. It does not install Ollama or Docker and does not change OS
  security settings.

### D-031 First session graded against the live capability registry
* **Decision:** an open-ended self-assessment is graded on verifiable properties: claims match the registry on this
  host, conclusions rest on successful inspection actions, and the required structure is present. The value of
  the proposals is judged by a human. The deliverable spec adds only a file name and section names.

## Directive 004B

### D-032 Supervised relay provider for framework validation
* **Context:** local inference is impractical on the operator's current hardware; the framework still needs real
  (non-scripted) reasoning to be validated.
* **Decision:** add a provider-neutral, file-based `supervised` provider (`docs/SUPERVISED_REASONING.md`). The
  responder names itself and is recorded as the model. No vendor SDK, network, key or authentication.
* **Limits:** results validate the framework, not PROMETHEUS's own intelligence. Learning measurements require a
  stateless responder per request.

### D-033 The sandbox never pulls images implicitly
* **Decision:** `docker run --pull=never`. Image downloads happen only through setup, after the operator says yes
  (consistent with D-030).
