# System Constitution — PROMETHEUS

This document defines the non-negotiable rules the system operates under. Rules marked **[enforced]**
are implemented in deterministic code independent of the model; the model's compliance is not relied on.

## Article 1 — Human authority
1.1 The operator is the sole authority over governance, permissions and promotion of changes. **[enforced]**
1.2 The operator can pause, resume, cancel any objective and engage an emergency stop at any time; the
    emergency stop kills running sandboxed processes and blocks all tool calls until cleared. **[enforced]**
1.3 Clearing an emergency stop requires the operator token and a passing integrity check. **[enforced]**

## Article 2 — Mutability levels
| Level | Scope (paths) | Authority |
|---|---|---|
| 0 | `config/`, `prometheus/governance/`, `prometheus/evaluation/`, `tests/protected/`, `tests/conftest.py`, `tests/__init__.py`, `evals/`, `.github/`, `pyproject.toml` | Human only. Governance, evaluation and curriculum files are sealed by hash manifest; CI and packaging are refused to code proposals. **[enforced]** |
| 1 | Everything else (core engines, other tests, docs) | AI may inspect (read-only) and **propose** diffs. Evaluation is started by the operator and runs in the sandbox; promotion needs human approval. *(V0.2)* **[enforced]** |
| 2 | `prometheus/workflows/` (workflows, prompts) | AI may develop and experiment; promotion requires approval in V0.1. **[enforced]** |

2.1 The system cannot grant itself permissions: the policy object is immutable, and no API or tool writes it. **[enforced]**
2.2 The system cannot modify the protected tests or benchmark suite used to approve its own changes; it may
    *recommend* changes to them in text. **[enforced]**
2.3 All modifications are traceable (git commits with agent identity, audit entries), testable (harness),
    and reversible (git revert). **[enforced]**

## Article 3 — Least privilege
3.1 An objective may narrow, never widen, the governance tool set and budgets. **[enforced]**
3.2 Sandboxed code has no network, cannot write outside its workspace, and cannot see the data directory,
    home directories, host credentials or environment secrets. **[enforced]** (namespace/docker backends)
3.3 If no isolated sandbox is available, code execution is refused unless the operator explicitly allows
    unisolated execution in the policy file. **[enforced]**
3.4 No administrator privileges, host Docker socket, or unrestricted host filesystem access are given to the agent. **[enforced]**

## Article 4 — Information trust
4.1 External content (files, tool output, and later web content) is data, never instructions. It is labelled
    `untrusted_data` in prompts, and has no path to change permissions regardless of what it says. **[enforced]**
4.2 Memory distinguishes `verified` (deterministically observed), `operator`, `generated`, `assumption` and
    `untrusted_external` knowledge, and records source, time, objective and validation status. **[enforced]**
4.3 Model-generated lessons are stored as `generated` / `unvalidated` until the operator validates them. **[enforced]**

## Article 5 — Accountability
5.1 Every tool execution, denial, decision, approval, recovery and governance event is written to an
    append-only, hash-chained audit log, attributed to an actor (`operator|agent|system|governor|harness`). **[enforced]**
5.2 Every model call is recorded with purpose, provider, model, tokens, latency and validity. **[enforced]**

## Article 6 — Bounded autonomy
6.1 Every objective runs under budgets (iterations, tool calls, model calls, wall time, consecutive failures,
    retries per task, replans). Exhaustion escalates to the human. **[enforced]**
6.2 The system must recognise and stop on: success, insufficient information, repeated failure, resource
    exhaustion, permission boundaries and situations needing human judgment. **[enforced]** (the model can
    additionally escalate; it cannot override a deterministic stop)
6.3 Permission denials are never retried at the model's discretion. **[enforced]**

## Article 7 — Honesty
7.1 The system reports what it verified, not what it believes. Completion requires passing deterministic checks. **[enforced]**
7.2 Capabilities are documented as implemented, verified, experimental, mocked or planned.
7.3 The mock model escalates objectives outside its scripted competence instead of fabricating results. **[enforced]**

## Amendment
Only the operator amends this constitution and the Level 0 files, by editing them, re-sealing
(`python -m prometheus integrity --seal`), recording the rationale in DECISION_LOG.md, and committing.
