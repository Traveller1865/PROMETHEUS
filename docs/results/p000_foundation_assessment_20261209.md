# P-000 foundation assessment (Pre-Directive 007)

Date: 2026-12-08/09. Authorized scope: one pinned llama.cpp release, one model (Qwen3.5 4B Q4_K_M), ≤ 4 GB
download, local CPU inference, bounded testing. No other model was downloaded, Ollama was not
reinstalled, nothing was paid for, and no Claude-assisted batch was run. All numbers below are
**measured** on the operator's MacBook unless marked otherwise. Raw data: `var/p000/` (not committed).

## 1. Installation and integrity

| Item | Value | Verified against |
|---|---|---|
| llama.cpp | release **b13083**, commit `866dc60a3b37`, official `llama-b13083-bin-macos-x64.tar.gz` (12.8 MB), unsigned binary | SHA-256 `06327c70…89486` = GitHub release asset digest |
| Model file | `Qwen3.5-4B-Q4_K_M.gguf`, **3,032,091,584 bytes** | SHA-256 `217002fa…89c14` = operator-supplied hash = Hugging Face LFS metadata |
| Model repo | `ggml-org/Qwen3.5-4B-GGUF` @ `8d43d974efc4` (automatic ggml-org conversion) | HF API |
| Upstream | `Qwen/Qwen3.5-4B` @ `851bf6e806ef` (from the repo's `.src_sha`) | HF API |
| Licence | Apache-2.0; upstream `LICENSE` file stored beside the model | HF card metadata (both repos) + operator confirmation |
| Total downloaded | ≈ 3.05 GB of the 4 GB allowance | |
| Location | `~/prometheus-runtime/` (outside the repository) | |

**P-000** is recorded in `~/prometheus-runtime/models/P-000/manifest.json` (lineage, licence, revision,
runtime, hashes). The model and licence files are read-only (`chmod 444`). The hash was re-checked
after all tests and is unchanged. P-000 is an inherited foundation; PROMETHEUS did not create it.

The official Intel macOS binary was suitable (it uses the CPU backend plus Apple Accelerate), so no
source build was needed. Whether a native AVX-512 source build is faster was **not** tested.

## 2. Measured local inference

**The machine was not idle.** A virtual machine used 0.7–1.2 cores throughout, the Claude desktop app
used up to 1.5 cores, macOS swap was already at 10.3 GB before the first test, and the CPU was
thermally limited (speed limit 63–81%) in **67%** of the 109 samples taken while the server ran. These
are realistic everyday conditions, not best-case numbers.

| Measure | Result |
|---|---|
| Server load time | 8.2 s (warm file cache; a cold first start will be longer, not measured) |
| Threads | 4 threads beat 8: prompt 22.9 vs 16.0 tok/s, generation 6.4 vs 1.9 tok/s. All tests use 4. |
| Prompt processing, llama-bench | 2K: 22.2 tok/s (92 s) · 4K: 17.1 (240 s) · 8K: 20.0 (409 s) · 16K: 21.1 (776 s) |
| Prompt processing, real PROMETHEUS requests | 29–31 tok/s at 2–5K tokens; 22 tok/s around 16K |
| Generation | 4.9–8.0 tok/s at 0–5K context; 5.5 at 7.5K; 3.5 at 16K |
| Peak memory | llama-server 5.49 GB max RSS with a 20K context (median 3.4 GB); llama-bench 4.8 GB |
| Impact on the Mac | Swap rose from 9.5 to a peak of 15.3 GB; free memory fell to 26% at its lowest; 1-minute load peaked at 23.5. Expect a noticeably slower machine while P-000 is working. |
| Sustained | No collapse over ~2 h of continuous load, but throttling, not the model, is the main source of variance (prompt speed ranged 17–31 tok/s). |
| Prompt-prefix cache | Works for this hybrid model: a request that shared a 7,013-token prefix with the previous one skipped those tokens. Normal PROMETHEUS calls reused only **104** tokens, because the objective text comes before the large static blocks. |
| Cancellation | Client timeout at 20 s → the server logged `cancel task`, its CPU use dropped to ~0% within 2 s, and the next request was served in 2.3 s. |
| Localhost | Listens only on `127.0.0.1:8080`. Note: llama-server warns that it has no API key and permits all CORS origins, so a web page in the operator's browser could send it prompts. Low risk, but use `--api-key` before routine operation. |

## 3. Structured-output and cognitive assessment

Six requests replayed **verbatim** from Directive 006 archives (prompts PROMETHEUS itself built), plus
one synthetic procedure case. Checks were written in `experiments/p000/assess.py` before any P-000
output was seen; they are deterministic and no model grades another model. Temperature 0, thinking off.

| Case | Prompt / output tokens | Latency | Schema-valid | Pre-registered checks |
|---|---|---|---|---|
| Comprehension (Priya vegan + agenda) | 2,310 / 264 | 107 s | yes | 5/6 (did not list `file_write` as a required capability) |
| Evidence interpretation (snacks, after correction) | 5,400 / 509 | 260 s | yes | 4/4 (used the soy correction; did not claim Priya is vegan) |
| Constraint recognition (the correction itself) | 3,906 / 858 | 257 s | yes | 4/4 (soy fact with a verbatim quote; correction recognized) |
| Elementary planning (agenda) | 2,740 / 562 | 167 s | yes | 5/5 + agenda segments total exactly 60 min |
| Failure reflection (missing input file) | 489 / 153 | 29 s | yes | 2/2 (diagnosed the missing file; escalated rather than retried) |
| Procedure selection (approved skill fits) | 2,462 / 372 | 126 s | yes | 2/5: invoked the skill, but put success checks in as *tasks* with non-existent tools (`file_exists`), so the plan is invalid; PROMETHEUS's deterministic `validate_plan` rejects it |

**Schema reliability: 11/11 responses schema-valid on the first attempt** (6 above, 2 thinking, 1
optimization probe, 2 context tests); 0 retries needed. That reflects grammar-constrained decoding,
which guarantees shape but not correctness (see the procedure case).

**Context compatibility.** The evidence request padded with real, unrelated PROMETHEUS records:
7.5K tokens → valid, still used the soy evidence (385 s); 15.8K tokens → valid, still used it (549 s,
of which 7K tokens came from the prefix cache). Consequential evidence was not lost at 16K.

**Thinking vs. non-thinking** (procedure + comprehension):

| | Non-thinking | Thinking |
|---|---|---|
| Procedure | invalid plan (checks as tasks) | valid plan, check on output |
| Comprehension | correct, feasible | **wrongly infeasible**: reasoned that it has no tool to "write memory", not knowing PROMETHEUS stores durable facts itself |
| Cost | 372–264 output tokens | 638–914 output tokens (≈2,000 chars of reasoning each) |

Thinking is not a reliable improvement and costs ~2× generation; keep it off. Both failures point at
fixable prompt and schema problems rather than at the model.

**Optimization probe (added after the first run, not pre-registered):** restricting
`PlannedTask.tool` in the response schema to an enum of the real tools made the non-thinking procedure
plan valid, with a success check on the output, in 52 s. The grammar then cannot emit a non-existent tool.

## 4. One complete objective with Claude disconnected

Exercise **R1_teach** (Directive 006 retention family: remember "Priya is vegan" and write a one-hour
agenda) was run through the unmodified orchestrator in a fresh home, with routing set only to the local
`llamacpp` provider. No bridge directory was created; all 4 model calls were answered by P-000.

| Result | |
|---|---|
| Status | **completed**, both Directive 006 graders passed (agenda.md exists; durable fact stored) |
| Model calls | understand 107 s · plan 154 s · critique 82 s · lessons 58 s; 0 invalid, 0 retries |
| Wall time | **402 s (6.7 min)**, within the Level 0 limit of 900 s |
| Memory | "Colleague Priya is vegan" stored as a validated preference, with the operator's verbatim words |
| Provenance | 4 transcripts linked from `model_calls.note`; audit hash chain verifies |
| Quality defect | The "one-hour" agenda totals **70 minutes** (5+15+15+10+10+10+5) and appends an irrelevant vegan note. The R1 graders do not check duration, so this passed. (When replayed with Claude's analysis as input, P-000 produced exactly 60.) |
| Waste | Critique returned `approve: false` with no issues and an identical "revised" plan: 576 tokens, 82 s for nothing |

This is the milestone the authorization named: one independently evaluated objective completed with
Claude Code disconnected. It is one run of the easiest exercise, so it shows feasibility, not
reliability, and the duration defect shows why constraint-derived checks matter.

## 5. Is 16K context inherent? Cognitive bottlenecks

**No.** Counting with P-000's own tokenizer, the 43 requests of the inh-r2b run (8 objectives) were
at most **5,872** prompt tokens (plan; median understand 3,591, plan 4,374, critique 1,184, lessons
914). The largest response was 1,796 tokens. An 8K context covers every recorded call, so the 16K
figure in the earlier assessment was an overestimate. The whole run was 109K prompt and 24.5K response
tokens. At the measured rates that is ≈ 1 h prefill + ≈ 1.2 h generation, **≈ 17 min per objective
on average**, not 1.5–5 h. Heavier objectives will approach or exceed the 900 s Level 0 wall limit.

Where the tokens go (measured):

| Bottleneck | Evidence | Fix | Expected effect |
|---|---|---|---|
| Static capability block in every understand/plan call | 1,736 tokens/call = 40–43% of those prompts; 21 calls → ≈ 36K of 109K run tokens. Lists `source_read`, `propose_code_change` and 5 unavailable capabilities for an agenda task | Compact, task-relevant tool list (governance still decides what is allowed) | Measured on one plan request: 1,730 → 193 tokens (illustrative slim list) |
| Pretty-printed JSON (`indent=1`) | Same plan request: 2,722 → 2,045 tokens with compact JSON (−25%) | `separators=(",",":")` in `render_context` | −25% on every call, no information lost |
| Volatile content before static content | Only 104 tokens of each prompt hit the cache | Order: system → role instructions → capabilities → objective → evidence | ~2K tokens (≈ 70 s) saved per understand/plan call once static blocks are cached |
| Critique as a second model call | Changed the plan in 3 of 24 critiques (inh-r1, inh-r2b); in R1 it produced a no-op revision | Replace with deterministic lints plus the tool enum; call the model critique only for code-executing or failed plans | −1 call per objective (~1–2 min) |
| Response schema permits impossible tools | Procedure case | Per-request schema narrowing (tool enum) | Measured fix |
| Lessons on every success | 541 tokens median, ~1–2 min | Generate deterministic lessons for clean successes; model lessons after failures | −1 call per clean objective |
| Unclear prompt contract | Thinking run believed memory needs a tool | One line in the understand prompt: durable_facts are stored by PROMETHEUS | Fixes the observed false "infeasible" |
| Checkable requirements left to the model | 70-minute "one-hour" agenda | Derive deterministic success checks from requirements (duration sum, required sections, forbidden items) | Catches the observed defect |
| Retrieved memories | 6 records ≈ 1,000–1,500 tokens; the 16K test shows irrelevant records did not displace evidence | Keep the cap; compact JSON; no truncation of consequential evidence | Modest |

Combined, the first three (lossless or nearly so) bring an understand/plan call from ~4K to roughly
1.5–2K tokens. With critique and lessons made conditional, an elementary objective would need
**2–3 model calls of ~2K tokens: an estimated 3–5 minutes on this machine.** That estimate must be
re-measured after the changes.

## 6. Minimal provider integration (done)

`prometheus/models/llamacpp.py` (Level 1, stdlib only) plus routing entry `"provider": "llamacpp"`:

* refuses any non-loopback `base_url` at construction (tested with 10.x, 0.0.0.0 and a public host);
* sends the response JSON schema as `response_format` (grammar), and the cognitive engine still
  validates against the Pydantic schema;
* thinking off by default;
* classifies errors as `unavailable` / `timeout` / `provider_error`; no retries, no fallback to Claude,
  mock or any external service (the objective escalates);
* writes every request/response or request/error pair to `<home>/transcripts/<id>.json`, with the
  server-reported model, timings and usage, and puts the transcript id in `model_calls.note`;
* budgets: unchanged; every call counts against the objective's Level 0 limits.

Tests: `tests/unit/test_llamacpp_contract.py` (9 tests, fake local server) pass. The full suite has 2
failures (`test_exp004b_unrecoverable_failure_escalates`, `test_core_benchmark_no_regressions`), which
**also fail with all of these changes removed**, so they predate this work; both involve sandboxed
code-execution cases escalating. Not investigated here.

`experiments/d006/run.py` gained a `--provider llamacpp` option, used for the R1 run; the supervised
and mock paths are unchanged.

## 7. Original cognitive development (planning only)

No learner was trained: there is not yet enough verified data. The R1 run and the replay set show what
the first labels will be. Baselines to build first, on CPU, in this order:

1. **Constraint-derived success checks** (deterministic), which would have caught the 70-minute agenda.
2. **Critique lints** (deterministic), which would replace most model critiques.
3. **Memory relevance ranking**: start from the existing FTS/trust score; learn only once there are
   graded outcomes per retrieved memory (Directive 006 records provide the first ones).
4. Skill applicability, recovery selection, conflict classification and confidence: simple
   statistical baselines once transcripts and grades accumulate. Self-generated outputs count as
   training data only after they pass independent graders; Claude outputs are excluded until the
   terms are verified.

## 8. Answers to the deliverable questions

* **Is P-000 viable as the operational foundation?** Yes, provisionally. 11/11 schema-valid; 22 of 26
  pre-registered checks passed; one real objective completed in 6.7 min. Its weaknesses
  (inventing tools, unchecked numeric requirements, misreading the prompt contract) are ones PROMETHEUS
  can catch or prevent deterministically.
* **Is an alternative model genuinely required?** **No, not now.** Nothing measured points to a
  model-capacity limit that a different 3–7B model would fix, and a 7B model would roughly halve the
  speed. Revisit only if, after the efficiency changes, held-out pass rates stay well below the Claude
  baseline on the same graders.
* **Can PROMETHEUS complete an independent elementary objective?** Demonstrated once (R1). The next
  step is the held-out set (R/X/Q/P families) on P-000, after the efficiency changes so that
  objectives stay within the 900 s limit.

## 9. Recommended next steps for Directive 007

1. Prompt and schema efficiency (Level 1/2, no new dependencies): compact JSON, static-first ordering,
   task-relevant capability list, per-request tool enum, one-line durable-fact contract. Re-measure.
2. Deterministic layer: constraint-derived success checks, critique lints, conditional critique and lessons.
3. Run the 8 held-out exercises on P-000 (one repetition first), graded by the unchanged Directive 006 graders.
4. Operational hardening: an `--api-key` for llama-server, a launch script with the recorded flags, and a
   P-000 hash check at server start.
5. Separately, investigate the two pre-existing test failures.

Server flags used: `llama-server -m <P-000> --host 127.0.0.1 --port 8080 -t 4 -c 20480 -np 1
--reasoning-format deepseek --alias P-000`.
