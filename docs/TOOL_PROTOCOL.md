# Tool Protocol

## Contract
```python
class Tool:
    name: str
    description: str
    Args: type[pydantic.BaseModel]   # argument schema (shown to the planner as JSON schema)
    idempotent: bool                 # safe to re-run if a crash interrupted it
    def run(self, args, ctx: ToolContext) -> ToolResult   # ToolResult(ok, output, error, artifacts[])
```
`ToolContext` exposes only: objective/task ids, the objective workspace, the sandbox, read access to memory,
the skill library, the approvals queue (to *request*), and `max_file_bytes`. It never exposes the Governor's
mutating methods, the policy, or the database.

## Execution pipeline (`ToolExecutor.execute`)
1. **Authorize** — `Governor.authorize_tool`: emergency stop, disabled interface, policy-enabled, objective-authorized,
   per-call approval requirement. Denial → `tool.denied` audit entry, no execution row.
2. **Validate arguments** against `Args`.
3. **Write-ahead record** in `tool_executions` (`status=running`, attempt number).
4. **Run** with all exceptions captured (a tool bug never crashes the lifecycle).
5. **Record** result, duration and artifacts (path, sha256, size) in one transaction; `tool.executed` audit entry.

## Built-in tools (V0.1)

| Tool | Status | Idempotent | Notes |
|---|---|---|---|
| `file_write(path, content)` | enabled | yes | workspace-confined, size-limited; records artifact |
| `file_read(path, max_bytes)` | enabled | yes | output labelled `untrusted_external` |
| `file_list(path)` | enabled | yes | |
| `calculate(expression)` | enabled | yes | AST whitelist evaluator; no names/attributes/calls outside math whitelist |
| `python_exec(script, args, timeout)` | enabled | yes* | runs a workspace script in the sandbox; ok ⇔ exit 0 |
| `invoke_skill(name, args)` | enabled | yes* | approved skills only; runs in sandbox; updates usage stats |
| `propose_skill(name, description, code_path, test_path, usage, capabilities, limitations)` | enabled | **no** | re-runs tests in sandbox as evidence; creates a human approval request |
| `memory_search(query, kinds, limit)` | enabled | yes | read-only |
| `shell`, `http_fetch`, `browser`, `database`, `external_api` | **planned** (contract only) | — | denied by policy `disabled_interfaces` |

\* idempotent with respect to the workspace when the script is deterministic; recovery re-runs these only if
interrupted mid-execution.

## Sandbox backends
* **namespace** (default, verified): `unshare -rnm`; workspace bind-mounted at `/mnt/ws` (rw); project root and `/`
  remounted read-only; PROMETHEUS home, home directories and `/tmp` hidden with tmpfs; no network namespace
  interfaces; scrubbed environment; rlimits on address space, CPU, file size, open files; wall-clock timeout with
  process-group kill; processes registered with the Governor for emergency kill.
* **docker** (implemented, unverified): `--network none --read-only --cap-drop ALL --pids-limit 64 --user 65534`.
* **subprocess** (weak): only with `allow_unisolated_execution = true`; never auto-selected otherwise.

## Adding a tool
1. Implement `Tool` with a precise `Args` schema and honest `idempotent` flag.
2. Register it in `builtin_tools()`.
3. A human adds it to `[tools].enabled` in `config/governance.toml` and re-seals. Until then it is denied.
4. Add unit tests for confinement, failure modes and audit records.
External-content tools must label their outputs `untrusted_external`.


## V0.2 additions

| Tool | Effect | Limits |
|---|---|---|
| `source_list(path="prometheus", pattern="*.py")` | lists project files | read-only; `.git`, `var/`, caches and secret-like names excluded |
| `source_read(path, max_bytes=40000)` | reads one project file | same exclusions; confined to the project root |
| `propose_code_change(title, rationale, diff_path)` | records a code proposal from a diff in the workspace | never applies; Level 0 paths refused; evaluation and promotion are operator actions |

Every tool now declares `version`, `dependencies`, `limitations` and `validation` (verified/planned). These feed
the capability registry and the planner's self-model.
