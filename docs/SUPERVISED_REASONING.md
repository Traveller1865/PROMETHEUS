# Supervised reasoning bridge (Directive 004B)

Status: **experimental, temporary**. First validated on 2026-12-06.

## Purpose

This bridge lets work on the intelligence framework (planning, orchestration, memory, evaluation, learning) continue
without local model inference. The operator's laptop cannot run a capable model at a useful speed: Intel i5, 16 GB
RAM, no GPU, estimated at 3-10 tokens/s.

## Design

`prometheus/models/supervised.py` is an ordinary `ModelProvider`. Nothing else in PROMETHEUS knows it exists.

1. The cognitive engine builds its usual `ModelRequest`: the system prompt, the prompt, and the response JSON schema.
2. The provider writes that request to `<home>/bridge/requests/<id>.json` and blocks until it finds
   `<home>/bridge/responses/<id>.json`.
3. A responder reads the request and writes a JSON answer, naming itself:
   `python -m prometheus bridge pending | show ID | answer ID FILE --responder NAME`.
4. The cognitive engine validates the answer against the schema exactly as it would for Ollama, with one
   corrective retry.
5. The request/response pair is moved to `<home>/bridge/archive/` and kept as evidence.

Provider independence:

- The bridge uses no vendor SDK, no network, no API key and no authentication. Any person or program that can
  read and write files can act as the responder.
- Removing the bridge means deleting one file and the `supervised` branch in `routing.py`.

Attribution:

- The responder's self-declared name is recorded as the `model` in `model_calls`.
- Every call also carries a warning that its latency includes the time spent waiting for the responder.

Enable it for one run:

```bash
PROMETHEUS_MODEL_ROUTING='{"default":{"provider":"supervised","timeout":1800}}' python -m prometheus first-session
```

## Division of labour and responder discipline

The responder answers **only the request in front of it**:

- It works only from the facts in the prompt.
- It does not use knowledge of the host or of other requests.
- It does not edit the workspace, run tools or write deliverables out of band.

Everything else is done by PROMETHEUS: tool execution, budget enforcement, replanning, memory writes and grading.

**Known confound:** a responder that keeps context across requests (such as an assistant in a long conversation)
has its own memory. If it does, later "improvement" could come from the responder rather than from PROMETHEUS.
For any learning measurement, answer each request with a fresh, stateless responder that sees only the request
file. One example is a separate sub-agent per request.

## Stateless responder procedure (Directive 005 §6)

1. Declare the condition in the routing: `{"provider": "supervised", "isolation": "stateless"}`. The declaration
   is written into every request and recorded with the run.
2. `python scripts/bridge_relay.py next --bridge <home>/bridge --iso <dir>` copies only the next pending request
   into its own empty directory outside the project.
3. A **new** responder is started for that one request. In Claude Code this is a fresh `general-purpose`
   sub-agent with a fixed prompt. The prompt tells it to:
   - read only that `request.json`;
   - act as the model;
   - write one JSON object to `response.json`;
   - run no commands and use no web access;
   - not do the task itself;
   - report every file it read.
4. `bridge_relay.py answer ... --responder NAME` submits the response unchanged. The relay never edits content.

**Isolation limits (state them with every result):**

- **Procedural, not enforced.** The sub-agent has file tools and could technically read other files. It is
  instructed not to, and it reports the files it read; every report so far lists only its request file. No OS
  sandbox stands between the responder and the disk.
- **Same weights.** Each responder is the same underlying model (claude-opus-5-5) as the relaying session. It has no
  conversational memory of earlier requests, but it does have the model's general knowledge. A "stateless" result
  measures PROMETHEUS plus a capable model, not PROMETHEUS alone.
- **Relay visibility.** The relaying session starts the runs and sees which requests are pending. It does not
  author answers.
- **Cost.** Each request starts a new agent context (about 65-70k tokens of overhead, 10-25 s).

## First session (2026-12-06)

The first session was `evals/sessions/first_session.json`, with `claude-opus-5-5` (Claude Code) as the responder.
Evidence is in `docs/results/first_session_supervised_20261206*.md`.

**Result:**

- Status: `completed`.
- The independent graders passed 7 of 7.
- PROMETHEUS made 7 model calls and 10 tool calls, with 1 replan and 170 active seconds.
- The python_exec probe failed because the sandbox image was absent. A failure reflection skipped it, and the
  report correctly lists code execution as a limitation.

**Evaluator's notes (human review is still required):**

- The framework did what it claims. It:
  - rejected nothing that was valid;
  - enforced budgets;
  - routed a tool failure to reflection;
  - replanned from real observations;
  - verified the deliverable;
  - stored 1 verified episodic memory and 7 unverified (trust=generated) lessons.
- What this run validates is the **framework, not PROMETHEUS's own intelligence**. The plans and the report text
  came from the responder.
- The responder was not stateless. It saw the earlier requests in its own conversation, which is the confound
  described above. It tried to answer from each request's facts only.
- `memory_search` returned the current objective's own analysis as if it were prior experience. That is a real
  retrieval-quality gap, and it is recorded in the lessons.
- `session.py` (Level 0) labels every non-Ollama run "scripted, not a model measurement". That label is accurate
  for the mock provider and conservative for this run. Changing it is a sealed human action.

**Defects found and fixed:**

- `DockerSandbox` called `docker run` without `--pull=never`. A missing image therefore triggered an automatic
  network pull, which bypassed the setup rule of asking before downloading anything. Both the session and the
  test suite attempted a pull; neither succeeded, because the registry was unreachable. Now fixed.
- `test_unreachable_ollama_changes_nothing` answered "yes" to setup's Docker download question, so on any host
  with Docker it really downloaded the image. Now fixed.

**Pre-existing failures, unchanged:**

- `test_core_benchmark_no_regressions` and `test_exp004b_unrecoverable_failure_escalates` fail on this host.
- Both need sandboxed code execution, which is not available until the operator provides the sandbox image.

## Developmental state: persistence and portability (design, not implemented)

### What the state is

The state is everything under `PROMETHEUS_HOME`, which defaults to `var/` and is gitignored:

| Item | Contains | Sensitive? |
|---|---|---|
| `prometheus.db` | objectives, tasks, memories, skills, experience records, audit log, model calls, saved routing | yes: operator facts, full history |
| `sessions/`, `workspaces/`, `experiments/` | deliverables and evidence | possibly (operator inputs) |
| `bridge/archive/` | every prompt and answer | yes |
| `operator.token` | API credential | **secret, never exported** |
| `setup/` | host hardware fingerprint | low; not needed elsewhere |

### Between sessions on the same machine

Claude Code runs on the operator's own Mac, so `var/` already persists between sessions. Nothing more is
needed there.

### Moving to another machine or a cloud session

The bridge is needed when the work moves: a cloud session (which starts from a fresh GitHub clone), a new
machine, or a backup.

Proposed `python -m prometheus state export --out FILE` (Level 1 code):

1. Take a consistent copy of the database with SQLite's online backup API. This is safe while the database is in
   WAL mode.
2. Bundle the database copy, `sessions/`, `bridge/archive/` and the skill code. Workspaces are included only with
   `--with-workspaces`. `operator.token`, logs and `setup/` are never included.
3. Write `manifest.json` containing:
   - format and schema versions;
   - the source git commit;
   - the creation time;
   - per-table row counts;
   - the SHA-256 of every file.
4. Optionally encrypt with `openssl enc -aes-256-cbc -pbkdf2`. OpenSSL already ships with macOS, so nothing
   needs installing. The passphrase is entered by the operator and is never stored in the repository or given to
   the responder.

Proposed `python -m prometheus state restore FILE`:

1. Verify the manifest and the hashes, and refuse on any mismatch.
2. Warn if the bundle's code commit differs from the current checkout.
3. Refuse a non-empty home unless `--replace` is given. With `--replace`, move the old home to
   `var.bak-<timestamp>`.
4. Generate a new operator token.
5. Record a `state.restored` audit entry.
6. Run `integrity --verify`.

Where bundles live:

- **Never in the source repository.** Add the bundle pattern to `.gitignore` alongside `var/`.
- Two possible homes, which the operator chooses between:
  - a separate **private** repository holding only encrypted bundles;
  - a local or cloud-drive folder.
- GitHub stays the authority for code only.

### Open decision for the operator

A cloud session can only restore an encrypted bundle if it is given the passphrase, for example as a secret
environment variable. That is a trade-off between portability and exposure, and it is the operator's call.

## Directive 005 exercises (2026-12-06)

All requests went through the stateless procedure above, about 80 fresh sub-agents in total. Every sub-agent
reported reading only its request file. Results and the evaluator's review are in
`docs/results/directive005_evidence_inheritance_20261206.md`.

## Education (next phase)

Measure learning with ablation, not impressions:

1. Run each elementary objective twice:
   - once with memory and skills retained from earlier objectives;
   - once from a clean state.
2. Answer every request with a fresh stateless responder.
3. Compare graded success, tool calls, model calls, failures and explicit reuse (cited lessons, `invoke_skill`).

Only a difference between the two runs counts as evidence that PROMETHEUS learned.

Prerequisites:

- the stateless-responder procedure;
- for skill learning, sandboxed code execution, which needs the operator's decision on the sandbox image.
