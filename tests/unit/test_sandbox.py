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
