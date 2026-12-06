# Local Installation and First Activation

This guide puts PROMETHEUS on **your** computer with a local model. Setup detects the actual machine. Nothing
measured on the development container is assumed to apply to it.

## 1. Requirements

* Python 3.11 or newer, and Git (Git is needed only for proposals and experiments).
* [Ollama](https://ollama.com/download) for local models. Setup does not install it for you.
* Isolation for executable tools (see `SANDBOX_GUARANTEES.md`):
  * Linux or **WSL2**: built in (user namespaces);
  * macOS / native Windows: Docker Desktop.
  * Without isolation, executable tools are **disabled**. Planning, writing documents and data files, memory and
    reading files still work.

## 2. Install

```bash
git clone https://github.com/Traveller1865/PROMETHEUS.git
cd PROMETHEUS
bash scripts/setup.sh                 # Linux, macOS, WSL2
# native Windows (PowerShell):  powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```

`setup.sh` asks before it creates `.venv` and installs three Python packages. It verifies the integrity seal, then
runs `python -m prometheus setup`, which:

1. **detects** OS and version, CPU (architecture, cores, SIMD), RAM, GPU and VRAM (NVIDIA via `nvidia-smi`, AMD via
   sysfs, Apple unified memory), free disk, Python, Git, namespace/Docker isolation, and Ollama (version, models,
   digests, quantization);
2. **recommends** a first configuration (one model for every role) and an alternative routed configuration, from
   your memory budget. This is a starting point, **not** a performance claim;
3. **asks** before each action: pulling the Docker sandbox image, downloading a model through Ollama (size shown),
   saving the model choice;
4. **measures** one real request to the chosen model (load time, prompt and output tokens/s, valid JSON reply);
5. saves a report to `var/setup/setup_report_<time>.json`.

Answer "no" to anything and nothing changes. `python -m prometheus setup --no-prompt` only detects and
recommends. `--model NAME` overrides the recommendation.

Setup never uses `sudo`, never installs Ollama or Docker, and never changes kernel or OS security settings. When
one of those is needed, it prints the instruction for you to run.

## 3. Start

```bash
bash scripts/start.sh        # Windows: scripts\start.ps1
```

This starts Mission Control on `http://127.0.0.1:8765` and opens your browser. Paste the printed operator token
into **System Settings → Operator token**. Logs go to `var/logs/server.log`, which is rotated at
`[storage].max_log_mb`.

**Continuity:** objectives keep running when the browser is closed. They stop when the server process stops
(Ctrl-C or shutdown). On the next start, interrupted work is recovered: tool executions that were in flight are
reconciled, and interrupted evaluations are marked and their scratch space released. To keep the server running
after you log out, run it under your OS's user service manager (systemd `--user`, launchd, or Task Scheduler).
Setup does not configure this for you.

## 4. First intelligence session (Directive 003A §5)

With the server running:

```bash
.venv/bin/python -m prometheus first-session
```

This submits the developmental objective to Mission Control, where you can watch it live. When the session
ends, the command:
* saves the **complete execution history** (objective, plan versions, tasks, every tool execution, every model
  call, artifacts, audit trail, experience record), the produced files, and the environment (hardware, model
  name/digest/quantization, sandbox) to `var/sessions/first_session_<time>/`;
* grades the result **independently** (`evals/sessions/first_session.json`). The graders check claims against the
  live capability registry, require evidence from successful inspection actions, and require three capabilities
  and a learning plan. Quality is left to human review.

Then run the cognitive curriculum. It runs in its own throw-away PROMETHEUS home, so the server can stay up, and
it uses the model saved by `setup`:
`.venv/bin/python -m prometheus curriculum --out var/results/curriculum_run1.json`. Repeat it three times per
configuration, then once more with `--routing` for the alternative configuration (`MODEL_EVALUATION.md`).

## 5. What to send back

The `var/setup/` report, the `var/sessions/first_session_*/` folder and the curriculum results. Results are only
reported as real-model results when they come from these files.
