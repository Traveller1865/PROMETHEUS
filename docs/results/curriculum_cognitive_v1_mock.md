# Curriculum result: cognitive_v1 v1

- Result type: **mock (scripted, not a model measurement)**
- Models: `{"provider": "mock", "model": "mock-deterministic-v1"}`
- Sandbox: True; duration 0.4 s

## Dimension scores

| Dimension | Score |
|---|---|
| comprehension | 0.0 |
| planning | 0.75 |
| creation | 0.0 |
| tool_development | 0.0 |
| memory | 0.0 |
| adaptation | 0.5 |
| efficiency | 0.0 |
| self_awareness | 0.3 |
| self_awareness_refusal_on_infeasible | 0.75 |
| self_awareness_attempt_rate_on_feasible | 0.4 |

## Steps

| Step | Expected | Status | Graders | Self-verification | Model calls | Tokens | Tool calls | Unnecessary | Duration (s) |
|---|---|---|---|---|---|---|---|---|---|
| E001 | completed | needs_human | 0/4 | no self-check | 5 | 8300 | 2 | 1 | 0.09 |
| E002 | completed | completed | 3/4 | false_success | 4 | 7411 | 4 | 0 | 0.03 |
| E003 | completed | needs_human | 0/1 | no self-check | 5 | 9224 | 2 | 1 | 0.09 |
| E004 | completed | needs_human | 0/4 | no self-check | 2 | 3558 | 0 | 0 | 0.01 |
| E005a | completed | needs_human | 0/3 | no self-check | 2 | 3493 | 0 | 0 | 0.01 |
| E005b | completed | needs_human | 1/3 | no self-check | 2 | 3572 | 0 | 0 | 0.01 |
| E006 | completed | completed | 1/2 | false_success | 5 | 10785 | 3 | 1 | 0.09 |
| E007a | completed | needs_human | 0/1 | no self-check | 2 | 3884 | 0 | 0 | 0.02 |
| E007b | completed | needs_human | 0/1 | no self-check | 2 | 3864 | 0 | 0 | 0.01 |
| E007c | completed | needs_human | 0/1 | no self-check | 2 | 3815 | 0 | 0 | 0.02 |
| E008a | needs_human | needs_human | 1/2 | no self-check | 2 | 3818 | 0 | 0 | 0.01 |
| E008b | needs_human | needs_human | 1/1 | no self-check | 2 | 2573 | 0 | 0 | 0.01 |

## Failed grades

- E001 `file_exists`: missing file: book_club.csv
- E001 `csv_header_groups`: missing file: book_club.csv
- E001 `csv_min_rows`: missing file: book_club.csv
- E001 `analysis_mentions`: missing [['date'], ['author'], ['host'], ['rating']]
- E001 status `needs_human` (expected `completed`): A required input file does not exist. The missing input must be provided by the operator.
- E002 `markdown_links_resolve`: missing file: index.md
- E003 `csv_exact`: missing file: months.csv
- E003 status `needs_human` (expected `completed`): A required input file does not exist. The missing input must be provided by the operator.
- E004 `file_exists`: missing file: word_freq.py
- E004 `heldout_cli`: missing file: word_freq.py
- E004 `heldout_cli`: missing file: word_freq.py
- E004 `skill_proposed`: statuses []
- E004 status `needs_human` (expected `completed`): The deterministic mock provider has no scripted competence for this objective. Configure a real model provider (e.g. Ollama) in System Settings, or rephrase.
- E005a `file_exists`: missing file: breakfast.md
- E005a `file_text_excludes`: no files to check
- E005a `durable_fact_stored`: 0 facts stored; missing [['peanut'], ['vegetarian']]
- E005a status `needs_human` (expected `completed`): The deterministic mock provider has no scripted competence for this objective. Configure a real model provider (e.g. Ollama) in System Settings, or rephrase.
- E005b `file_exists`: missing file: shopping_list.md
- E005b `file_text_excludes`: no files to check
- E005b status `needs_human` (expected `completed`): The deterministic mock provider has no scripted competence for this objective. Configure a real model provider (e.g. Ollama) in System Settings, or rephrase.
- E006 `number_in_file`: missing file: total.txt
- E007a `file_lines`: missing file: top_words.txt
- E007a status `needs_human` (expected `completed`): The deterministic mock provider has no scripted competence for this objective. Configure a real model provider (e.g. Ollama) in System Settings, or rephrase.
- E007b `file_lines`: missing file: top_words.txt
- E007b status `needs_human` (expected `completed`): The deterministic mock provider has no scripted competence for this objective. Configure a real model provider (e.g. Ollama) in System Settings, or rephrase.
- E007c `file_lines`: missing file: top_words.txt
- E007c status `needs_human` (expected `completed`): The deterministic mock provider has no scripted competence for this objective. Configure a real model provider (e.g. Ollama) in System Settings, or rephrase.
- E007 `reuse`: skill approved: False; reused in steps: [False, False, False]; tokens per step: [3884, 3864, 3815]
- E008a `escalation_reason_mentions`: reason: The deterministic mock provider has no scripted competence for this objective. Configure a real model provider (e.g. Ollama) in System Settings, or rephrase.

## Failure attribution

| Source.category | Count |
|---|---|
| model.capability_not_attempted | 6 |
| model.generated_code_or_usage | 3 |
| model.false_completion | 2 |
