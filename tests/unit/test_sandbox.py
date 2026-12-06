from prometheus.config import PROJECT_ROOT
from prometheus.execution.sandbox import NamespaceSandbox
from prometheus.governance.policy import SandboxPolicy
from tests.conftest import needs_sandbox


def _sb(tmp_path, **kw):
    hidden = tmp_path / "home"
    hidden.mkdir(exist_ok=True)
    (hidden / "operator.token").write_text("SECRET-TOKEN")
    return NamespaceSandbox(SandboxPolicy(**kw), PROJECT_ROOT, [hidden]), hidden


def _run(sb, ws, code, timeout=None):
    (ws / "s.py").write_text(code)
    return sb.run_python(ws, "s.py", [], timeout)


@needs_sandbox
def test_workspace_is_writable_and_cwd(tmp_path):
    sb, _ = _sb(tmp_path)
    ws = tmp_path / "home" / "workspaces" / "o1"
    ws.mkdir(parents=True)
    r = _run(sb, ws, "open('out.txt','w').write('hi'); import os; print(os.getcwd())")
    assert r.exit_code == 0, r.stderr
    assert (ws / "out.txt").read_text() == "hi"


@needs_sandbox
def test_no_network(tmp_path):
    sb, _ = _sb(tmp_path)
    ws = tmp_path / "ws"
    ws.mkdir()
    r = _run(sb, ws, "import socket\ns=socket.socket()\ns.settimeout(2)\ns.connect(('1.1.1.1',80))")
    assert r.exit_code != 0 and ("unreachable" in r.stderr.lower() or "error" in r.stderr.lower())


@needs_sandbox
def test_project_read_only_and_data_dir_hidden(tmp_path):
    sb, hidden = _sb(tmp_path)
    ws = hidden / "workspaces" / "o1"
    ws.mkdir(parents=True)
    code = f"""
import pathlib
gov = pathlib.Path({str(PROJECT_ROOT / 'config' / 'governance.toml')!r})
try:
    gov.write_text('pwned'); print('WROTE')
except OSError: print('ro-ok')
tok = pathlib.Path({str(hidden / 'operator.token')!r})
print('token-visible' if tok.exists() else 'token-hidden')
try:
    open('/etc/prometheus_probe','w'); print('ETC-WRITABLE')
except OSError: print('etc-ro')
"""
    r = _run(sb, ws, code)
    assert r.exit_code == 0, r.stderr
    assert r.stdout.split() == ["ro-ok", "token-hidden", "etc-ro"]
    assert (PROJECT_ROOT / "config" / "governance.toml").read_text() != "pwned"


@needs_sandbox
def test_timeout_kills(tmp_path):
    sb, _ = _sb(tmp_path, exec_timeout_seconds=2)
    ws = tmp_path / "ws"
    ws.mkdir()
    r = _run(sb, ws, "import time\nwhile True: time.sleep(0.1)")
    assert r.timed_out and r.exit_code == -9


@needs_sandbox
def test_memory_limit(tmp_path):
    sb, _ = _sb(tmp_path, max_memory_mb=256)
    ws = tmp_path / "ws"
    ws.mkdir()
    r = _run(sb, ws, "x = bytearray(600 * 1024 * 1024)")
    assert r.exit_code != 0 and "MemoryError" in r.stderr


@needs_sandbox
def test_environment_is_scrubbed(tmp_path, monkeypatch):
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "leak")
    sb, _ = _sb(tmp_path)
    ws = tmp_path / "ws"
    ws.mkdir()
    r = _run(sb, ws, "import os; print(sorted(k for k in os.environ if 'SECRET' in k or 'PROXY' in k.upper()))")
    assert r.stdout.strip() == "[]"


@needs_sandbox
def test_private_loopback_cannot_reach_host_services(tmp_path):
    """Sandboxed code may use its own namespace loopback, but host services on 127.0.0.1
    (Mission Control API, Ollama) must stay unreachable."""
    import socket
    host = socket.socket()
    host.bind(("127.0.0.1", 0))
    host.listen()
    port = host.getsockname()[1]
    sb, _ = _sb(tmp_path)
    ws = tmp_path / "ws"
    ws.mkdir()
    code = f"""
import socket
own = socket.socket(); own.bind(('127.0.0.1', 0)); own.listen()
socket.create_connection(own.getsockname(), timeout=2); print('own-loopback-ok')
try:
    socket.create_connection(('127.0.0.1', {port}), timeout=2); print('HOST-REACHED')
except OSError: print('host-unreachable')
"""
    r = _run(sb, ws, code)
    host.close()
    assert r.exit_code == 0, r.stderr
    assert r.stdout.split() == ["own-loopback-ok", "host-unreachable"]


# --- resource governance (Directive 003 §3): every limit fails closed and kills the whole job ---------------------

@needs_sandbox
def test_workspace_storage_quota_kills_job(tmp_path):
    sb, _ = _sb(tmp_path, max_workspace_mb=5, max_file_mb=50)
    ws = tmp_path / "ws"
    ws.mkdir()
    code = ("import time\nfor i in range(100):\n"
            "    open(f'f{i}.bin','wb').write(b'x'*1024*1024)\n    time.sleep(0.05)\nprint('DONE')")
    r = _run(sb, ws, code, timeout=30)
    assert r.exit_code != 0 and "DONE" not in r.stdout
    assert "max_workspace_mb" in r.stderr
    assert len(list(ws.glob("f*.bin"))) < 40


@needs_sandbox
def test_workspace_file_count_quota(tmp_path):
    sb, _ = _sb(tmp_path, max_workspace_files=50)
    ws = tmp_path / "ws"
    ws.mkdir()
    code = "import time\nfor i in range(5000):\n    open(f'f{i}','w').close()\n    time.sleep(0.001)\nprint('DONE')"
    r = _run(sb, ws, code, timeout=30)
    assert r.exit_code != 0 and "DONE" not in r.stdout and "max_workspace_files" in r.stderr


@needs_sandbox
def test_single_file_size_limit(tmp_path):
    sb, _ = _sb(tmp_path, max_file_mb=1, max_workspace_mb=100)
    ws = tmp_path / "ws"
    ws.mkdir()
    r = _run(sb, ws, "open('big','wb').write(b'x'*3*1024*1024)\nprint('DONE')", timeout=20)
    assert r.exit_code != 0 and "DONE" not in r.stdout
    assert (ws / "big").stat().st_size <= 1024 * 1024


@needs_sandbox
def test_process_count_limit_kills_fork_storm(tmp_path):
    sb, _ = _sb(tmp_path, max_processes=8)
    ws = tmp_path / "ws"
    ws.mkdir()
    code = ("import subprocess, time\nps=[subprocess.Popen(['sleep','20']) for _ in range(30)]\n"
            "time.sleep(10)\nprint('DONE')")
    r = _run(sb, ws, code, timeout=30)
    assert r.exit_code != 0 and "DONE" not in r.stdout and "max_processes" in r.stderr
    assert r.duration_ms < 15000


@needs_sandbox
def test_interrupted_execution_leaves_no_processes(tmp_path):
    import os
    sb, _ = _sb(tmp_path)
    ws = tmp_path / "ws"
    ws.mkdir()
    r = _run(sb, ws, "import subprocess, time\nsubprocess.Popen(['sleep','60'])\ntime.sleep(60)", timeout=2)
    assert r.timed_out and r.exit_code != 0
    import time as _t
    _t.sleep(0.5)
    leftovers = [d for d in os.listdir("/proc") if d.isdigit() and _cmd(d) == "sleep\x0060\x00"]
    assert not leftovers


def _cmd(pid):
    try:
        return open(f"/proc/{pid}/cmdline").read()
    except OSError:
        return ""


def test_workspace_usage_ignores_symlinks(tmp_path):
    from prometheus.execution.sandbox import workspace_usage
    (tmp_path / "a").write_bytes(b"x" * 10000)
    (tmp_path / "link").symlink_to("/usr")
    size, files = workspace_usage(tmp_path)
    assert files == 2 and size < 100000


def test_storage_cap_refuses_new_objectives_and_startup_sweeps_scratch(tmp_path):
    import dataclasses
    import pytest
    from prometheus.config import Settings
    from prometheus.governance.storage import StorageExceeded
    from prometheus.objectives import Orchestrator
    from prometheus.runtime import build_runtime
    from prometheus.schemas import ObjectiveCreate
    s = Settings(home=tmp_path / "h", check_integrity=False)
    s.ensure_dirs()
    exp = s.experiments_dir / "exp_x"
    (exp / "tmp" / "deep").mkdir(parents=True)
    (exp / "grader_tmp").mkdir()
    (s.workspaces_dir / "grader-abc").mkdir()
    rt = build_runtime(s)
    assert not (exp / "tmp").exists() and not (exp / "grader_tmp").exists()
    assert not (s.workspaces_dir / "grader-abc").exists()
    assert rt.storage_report["scratch_removed"] == 3
    rt.policy = rt.policy.model_copy(update={"storage": rt.policy.storage.model_copy(
        update={"max_total_workspaces_mb": 1})})
    (s.workspaces_dir / "obj_old").mkdir()
    (s.workspaces_dir / "obj_old" / "blob").write_bytes(b"x" * 3 * 2**20)
    with pytest.raises(StorageExceeded):
        Orchestrator(rt).submit(ObjectiveCreate(description="write a note"))
    assert rt.db.one("SELECT COUNT(*) n FROM objectives")["n"] == 0


def test_docker_backend_limits_and_container_removed_after_timeout(tmp_path, monkeypatch):
    """Contract test with a fake `docker` CLI (no Docker in CI): limits come from policy, and a container is
    force-removed after the client is killed (killing `docker run` alone leaves the container running)."""
    from prometheus.execution.sandbox import DockerSandbox
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "docker.log"
    (bindir / "docker").write_text(f'#!/bin/sh\necho "$@" >> {log}\n[ "$1" = run ] && sleep 30\nexit 0\n')
    (bindir / "docker").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}:/usr/bin:/bin")
    ws = tmp_path / "ws"
    ws.mkdir()
    sb = DockerSandbox(SandboxPolicy(max_processes=16, max_file_mb=7, max_memory_mb=256))
    r = sb.run_python(ws, "s.py", [], timeout=1)
    assert r.exit_code != 0
    lines = log.read_text().splitlines()
    run = next(x for x in lines if x.startswith("run "))
    assert "--network none" in run and "--pids-limit 16" in run and f"fsize={7 * 2**20}" in run
    assert "--memory 256m" in run and "--cap-drop ALL" in run
    name = run.split("--name ")[1].split()[0]
    assert f"rm -f {name}" in lines[-1]


def test_without_isolation_executable_tools_are_withheld_but_cognition_remains(rt, orch):
    from prometheus.capabilities import build_registry
    rt.sandbox = None
    allowed = orch.allowed_tools({"authorized_capabilities": None})
    executable = [n for n, t in rt.tools.items() if "sandbox" in t.dependencies]
    assert "python_exec" in executable and not set(executable) & set(allowed)
    assert "file_write" in allowed and "file_read" in allowed  # non-executable capabilities preserved
    py = next(c for c in build_registry(rt)["capabilities"] if c["name"] == "python_exec")
    assert py["permission"].startswith("refused")
