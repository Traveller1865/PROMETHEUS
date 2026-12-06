# Memory Specification

Memory is owned by PROMETHEUS, not by any model. It lives in SQLite (`memories`, `memories_fts`, `skills`).

## Record schema (`memories`)

| Field | Meaning |
|---|---|
| `id` | `mem_<hex>` |
| `kind` | `working` · `episodic` · `semantic` · `procedural` · `preference` · `system` |
| `title`, `content` | Short label; body (JSON for structured facts) |
| `tags` | JSON list (intent, outcome, `skill:<name>`, …) |
| `source` | Who produced it: `orchestrator`, `operator`, `model:<provider>`, `evolution`, `operator-approved skill` |
| `trust` | `verified` · `operator` · `generated` · `assumption` · `untrusted_external` |
| `confidence` | 0–1 where meaningful (model lessons start at 0.5) |
| `objective_id` | Associated objective, if any |
| `validation_status` | `unvalidated` · `validated` · `rejected` (rejected items are excluded from retrieval) |
| `created_at`, `updated_at` | UTC ISO timestamps |

## What is written, when, and with which trust

| Kind | Written by | When | Trust / validation |
|---|---|---|---|
| working | orchestrator | objective analysis; operator criteria at submission | generated / operator |
| episodic | orchestrator | every conclusion (completed or escalated): outcome, evaluation, failures & remedies, reused skills, usage | **verified / validated** — observed facts |
| semantic | cognitive engine (lessons) | after conclusion | **generated / unvalidated**, confidence 0.5 until operator validates |
| procedural | operator approval of a skill | skill approved | verified / validated (+ executable code in `skills`) |
| preference | operator | UI, or guidance on resume | operator / validated |
| system | evolution engine | promotion of an experiment | verified / validated |

## Skills (`skills` table) — executable procedural memory
`name, version, description, code, test_code, usage, capabilities[], limitations[], status, evidence{test stdout,
backend, validated_at}, usage_count, success_count`. Status: `proposed → approved | rejected`, approved versions
are `superseded` by newer approvals. Only approved skills are offered to the planner or invocable.

## Retrieval
* Planner context: top-N (`max_context_memories`, workflow setting) episodic/semantic/procedural matches by
  **FTS5 BM25** keyword search on the objective description, plus all operator preferences, plus approved skills
  ranked by keyword overlap (≥2 shared terms).
* Retrieved memories are presented to the model with their trust and validation labels, inside
  `<untrusted_data>` (memories may contain text derived from external files).
* Vector retrieval is **deferred** (D-007) until keyword recall demonstrably fails on real workloads; the
  `MemoryStore.search` signature is the seam where it would be added.

## Guarantees
* Memory is model-independent (switching provider does not change memory).
* Nothing a model generates is ever stored as `verified`.
* Memory is append-mostly; corrections are made by validation status, not deletion, so history is preserved.


## V0.2 additions
* **Working memory is temporary:** deleted (with its FTS rows) when an objective concludes. Anything worth keeping
  is in the experience record.
* **Durable operator facts:** extracted by the model with a verbatim quote, stored as validated `preference`
  memories only if the quote is found in the operator's text (`memory.fact_stored` or `memory.fact_rejected`).
* **Experience records** (`experiences` table) hold the full verified history. Retrieval uses only the compact
  episodic summary.
* **Prompt sections by trust:** `operator_preferences` (operator), `relevant_experience` (verified),
  `validated_knowledge` (operator-validated), `unverified_hypotheses` (model-generated candidates, explicitly
  labelled). See LEARNING_PROTOCOL.md.
