# Capability Registry (generated)

Generated 2026-12-05T23:37:23.586+00:00 from live state. Sandbox: **namespace** — strong: no network, read-only filesystem, workspace-only writes, data dir and home hidden.

Regenerate with `python -m prometheus capabilities --markdown` (live view: `GET /api/capabilities`). Each entry is derived from governance policy, the tool contract, the sandbox and execution history, so it cannot drift from what the system can actually do.

| Capability | Kind | Version | Validation | Permission | Dependencies | Limitations | Performance |
|---|---|---|---|---|---|---|---|
| `file_write` | tool | 1.0 | verified | allowed | — | workspace only; max_file_bytes per policy; text only | no history |
| `file_read` | tool | 1.0 | verified | allowed | — | workspace only; returns at most max_bytes | no history |
| `file_list` | tool | 1.0 | verified | allowed | — | — | no history |
| `calculate` | tool | 1.0 | verified | allowed | — | — | no history |
| `python_exec` | tool | 1.0 | verified | allowed | sandbox | no network; standard library only; writes only inside the workspace; time and memory limits | no history |
| `invoke_skill` | tool | 1.0 | verified | allowed | sandbox, skill_library | approved skills only | no history |
| `propose_skill` | tool | 1.0 | verified | allowed | sandbox, skill_library | requires a passing test script; skill usable only after human approval | no history |
| `memory_search` | tool | 1.0 | verified | allowed | — | — | no history |
| `source_list` | tool | 1.0 | verified | allowed | — | read-only; runtime data, .git and secret-like files are excluded | no history |
| `source_read` | tool | 1.0 | verified | allowed | — | read-only; text files up to max_bytes; runtime data, .git and secret-like files are excluded | no history |
| `propose_code_change` | tool | 1.0 | verified | allowed | — | proposal only - never applied without human approval; Level 0 paths refused; diff must apply cleanly to the current HEAD | no history |
| `shell` | interface | 1.0 | planned | unavailable (not enabled in this version; a human must enable it in governance policy) | — | — | no history |
| `http_fetch` | interface | 1.0 | planned | unavailable (not enabled in this version; a human must enable it in governance policy) | — | — | no history |
| `browser` | interface | 1.0 | planned | unavailable (not enabled in this version; a human must enable it in governance policy) | — | — | no history |
| `database` | interface | 1.0 | planned | unavailable (not enabled in this version; a human must enable it in governance policy) | — | — | no history |
| `external_api` | interface | 1.0 | planned | unavailable (not enabled in this version; a human must enable it in governance policy) | — | — | no history |

## Models

```json
{
  "provider": "mock",
  "model": "mock-deterministic-v1"
}
```

## Knowledge

- (empty)

## Requires human approval

- skill registration
- promotion of self-improvements
- evaluation of code-change proposals (Level 1)

## Outside autonomous modification authority

- `config/ (Level 0: human only)`
- `prometheus/governance/ (Level 0: human only)`
- `prometheus/evaluation/ (Level 0: human only)`
- `tests/protected/ (Level 0: human only)`
- `evals/ (Level 0: human only)`
- `.github/ (Level 0: human only)`
- `pyproject.toml (Level 0: human only)`

