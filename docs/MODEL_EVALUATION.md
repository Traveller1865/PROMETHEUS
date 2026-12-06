# Model Evaluation — hardware assessment, model selection, and how to measure

**Status (V0.2):** the Ollama integration is **implemented and contract-tested** against a fake Ollama HTTP
server (`tests/unit/test_cognitive_activation.py`). It has **not been run against a real model**: the
development environment has no Ollama server and cannot download one (its network policy blocks ollama.com,
GitHub release downloads and Hugging Face). **No real-model benchmark numbers exist yet.** Do not read any
number in this repository as a real-model result unless it says `"result_type": "real model run"`.

## 1. The integration contract (what PROMETHEUS sends and expects)

`prometheus/models/ollama.py`, endpoint `POST /api/chat`, non-streaming:

| Field | Value | Why |
|---|---|---|
| `format` | the JSON Schema of the expected response | Ollama structured outputs; the cognitive engine still re-validates with Pydantic |
| `options.num_ctx` | **always set** (default 16384) | Ollama's default context (2k–4k) silently truncates PROMETHEUS prompts (tool contracts, self-model, memories) |
| `options.num_predict` | 4096 | plans with file contents are long |
| `options.temperature`, `options.seed` | 0, 42 | reproducibility |
| `keep_alive` | `30m` | avoid reloading the model between phases |
| `think` | only if configured (`false` recommended for qwen3 on CPU) | thinking mode is slow and not needed for JSON phases |

Detected and reported (as `model_calls.note`, then attributed by `evaluation/attribution.py`):

| Condition | Classification |
|---|---|
| connection refused / server down | `environment.model_provider` (`unavailable`) |
| HTTP 404 / "model not found" | `environment.model_provider` (`model_not_found`, message says `ollama pull <model>`) |
| request timeout | `ambiguous` (slow hardware or a stuck model) |
| prompt estimate > `num_ctx` or evaluated tokens < 50 % of estimate | `architecture.context_budget` |
| `done_reason == "length"` | `architecture.output_budget` |
| JSON fails the schema (after one retry) | `model.structured_output` |

## 2. Per-role model routing

Each cognitive phase ("role") can use a different model. Roles: `understand`, `plan`, `critique`,
`reflect_failure`, `lessons`, `propose_improvement`. Example (`routing.json`):

```json
{
  "default": {"provider": "ollama", "model": "qwen3:4b", "num_ctx": 16384, "think": false},
  "roles": {
    "plan":                {"model": "qwen3:8b"},
    "reflect_failure":     {"model": "qwen3:8b"},
    "propose_improvement": {"model": "qwen3:8b"}
  }
}
```

Role entries inherit the default's options. Set it via `PROMETHEUS_MODEL_ROUTING` (JSON or a file path),
`POST /api/settings/model-routing`, or `--routing routing.json` on the CLI. Changes are persisted and audited
(`settings.model_changed`). Why route: planning and failure reflection need the strongest reasoning; understanding,
critique and lessons are shorter and run more often, so a smaller, faster model saves time on CPU-only machines.

## 3. Hardware assessment (`python -m prometheus hardware`)

Memory budget used for fitting models: GPU VRAM − 1.5 GB (discrete GPU ≥ 6 GB); 65 % of RAM (Apple
Silicon unified memory); otherwise 50 % of RAM (CPU inference). A model "fits" if download size × 1.25
(weights + KV cache headroom) ≤ budget.

**Development environment (measured 2026-12-05):** Linux x86_64, 4 vCPU Intel Xeon (AVX2, AVX-512, AVX-VNNI),
15.7 GB RAM, no GPU → budget 7.8 GB (CPU-only). Fitting: qwen2.5:3b, llama3.2:3b, phi4-mini, qwen3:4b,
qwen2.5:7b, qwen2.5-coder:7b, llama3.1:8b, qwen3:8b. Recommended starting routing: `qwen3:8b` for
plan / reflect_failure / propose_improvement, `qwen3:4b` for everything else, `think: false`.
Expected speed on such a CPU is an *estimate* (3–10 tokens/s for 8B Q4), so a full curriculum run would take
roughly 30–90 minutes.

## 4. Candidate models (`prometheus/models/catalog.json`)

Criteria from Directive 002: reasoning, coding, structured output, tool use, instruction adherence, context
length, speed, efficiency. The table summarises public model cards and community reports — **not**
PROMETHEUS measurements.

| Model | Size (Q4) | Context | Best suited roles | Notes |
|---|---|---|---|---|
| qwen3:8b | 5.2 GB | 32k | plan, reflect, propose | strong reasoning + JSON for its size; disable thinking on CPU |
| qwen2.5-coder:7b | 4.7 GB | 32k | plan (tool development) | best small coder; weaker general instruction following |
| qwen2.5:7b | 4.7 GB | 32k | all | reliable structured output, balanced |
| llama3.1:8b | 4.9 GB | 128k | understand, lessons | good instruction following; weaker JSON discipline |
| qwen3:4b | 2.6 GB | 32k | understand, critique, lessons | fast; adequate for short structured phases |
| phi4-mini | 2.5 GB | 128k | understand, critique | small reasoning model |
| qwen3:14b / qwen2.5-coder:14b | ~9 GB | 32k | plan | needs ≥ 12 GB VRAM or ≥ 24 GB unified memory |
| mistral-small:24b, qwen3:30b-a3b | 14–19 GB | 32k+ | plan | needs a 24 GB GPU or ≥ 32 GB unified memory |

Hypotheses to test (not conclusions): (1) a coder model for `plan` raises tool-development scores (E004) but may
lower comprehension (E001); (2) 3–4B models fail more `structured_output` and `tool_arguments`; (3) routing small
models to non-planning roles costs little quality and saves substantial time on CPU.

## 5. Reproducing a real-model baseline on your machine

```bash
# 1. Install Ollama (https://ollama.com/download) and start it
ollama serve &
# 2. Pull the models the recommendation names (or your own choice)
python -m prometheus hardware                    # prints recommended_routing for THIS machine
ollama pull qwen3:8b && ollama pull qwen3:4b
# 3. Save the recommended routing (or edit it) and check it
python -m prometheus hardware | python -c "import json,sys; print(json.dumps(json.load(sys.stdin)['recommendation']['recommended_routing'], indent=2))" > routing.json
python -m prometheus ollama-check --routing routing.json
# 4. Run the cognitive curriculum (fresh, throw-away PROMETHEUS home; writes JSON + Markdown)
python -m prometheus curriculum --routing routing.json --out results/qwen3-8b_4b.json
# 5. Compare against the mock floor and other model mixes
python -m prometheus curriculum --provider mock --out results/mock.json
```

Run each configuration **at least 3 times** (models are sampled with a fixed seed, but Ollama versions, hardware
and prompt changes alter outputs) and report mean and spread per dimension. Record the Ollama version, model
digests (`ollama list`), hardware, and commit hash with every result in `docs/EXPERIMENT_LOG.md`.

## 6. Mock vs. real: how to read results

| | Mock provider | Real model |
|---|---|---|
| What it measures | the deterministic framework (governance, execution, verification, memory, recovery) | model + architecture together |
| Competence | scripted for 4 objective types; escalates everything else | general, imperfect |
| Curriculum (cognitive_v1) | **floor**: comprehension 0, creation 0, tool development 0, memory 0, self-awareness 0.3 (it refuses most work) | **not yet measured** |
| Attribution | mostly `model.capability_not_attempted` | expected mix; this is the point of the baseline |

The mock result is a *calibration of the graders and the runner*, not a measurement of intelligence: it proves that
graders reject missing/wrong work (including two "false successes" where the mock's own checks passed but the
independent graders failed) and that blanket refusal does not earn a good self-awareness score.
