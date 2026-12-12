#!/usr/bin/env python3
"""Start, stop and check the local P-000 inference server (Directive 007 §4).

  python scripts/p000_server.py start | stop | status | verify | probe

* Binds 127.0.0.1 only. Every inference endpoint needs a random API key.
* The key lives in ~/prometheus-runtime/run/api.key (mode 600, outside the repository). It is passed to the server
  and the provider as a FILE PATH, so it never appears in process arguments, routing, transcripts or prompts.
* Cross-origin browser requests are limited to the server's own origin, and the built-in web UI is off.
* The model's SHA-256 is checked against the manifest before every start. A mismatch refuses to start.
* Never downloads anything (--offline) and never runs unattended: it is started and stopped explicitly.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

RUNTIME = Path(os.environ.get("PROMETHEUS_RUNTIME_DIR", Path.home() / "prometheus-runtime"))
RUN = RUNTIME / "run"
KEY, PID, LOG = RUN / "api.key", RUN / "server.pid", RUN / "server.log"
MODEL_DIR = RUNTIME / "models" / "P-000"
BIN = RUNTIME / "llama.cpp" / "llama-b13083" / "llama-server"
HOST, PORT = "127.0.0.1", 8080
URL = f"http://{HOST}:{PORT}"
# -t 4: measured best. -c 8192: covers every recorded request. -cram: the default (8 GiB) is unsafe on 16 GB.
FLAGS = ["-t", "4", "-c", "8192", "-np", "1", "-cram", "512", "-cms", "256", "-ctxcp", "8", "--offline", "--no-ui",
         "--no-slots", "--cors-origins", "localhost", "--no-cors-credentials", "--reasoning-format", "deepseek",
         "--alias", "P-000"]


def ensure_key() -> Path:
    RUN.mkdir(parents=True, exist_ok=True)
    RUN.chmod(0o700)
    if not KEY.exists():
        fd = os.open(KEY, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(32) + "\n")
    KEY.chmod(0o600)
    return KEY


def verify() -> dict:
    m = json.loads((MODEL_DIR / "manifest.json").read_text())
    h = hashlib.sha256()
    with open(MODEL_DIR / m["file"], "rb") as f:
        while chunk := f.read(1 << 22):
            h.update(chunk)
    return {"ok": h.hexdigest() == m["sha256"], "expected": m["sha256"], "actual": h.hexdigest(),
            "path": str(MODEL_DIR / m["file"])}


def call(path: str, body: dict | None = None, key: str | None = None, headers: dict | None = None,
         method: str | None = None) -> tuple[int, dict, str]:
    h = {"Content-Type": "application/json", **(headers or {})}
    if key:
        h["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(URL + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in e.headers.items()}, e.read().decode(errors="replace")
    except OSError as e:
        return 0, {}, str(e)


def pid() -> int | None:
    try:
        p = int(PID.read_text())
        name = subprocess.run(["ps", "-p", str(p), "-o", "comm="], capture_output=True, text=True).stdout
        return p if "llama-server" in name else None
    except (OSError, ValueError):
        return None


def start() -> int:
    if pid():
        print("already running")
        return 0
    if call("/health")[0]:
        print(f"refusing to start: another process already answers on {URL}", file=sys.stderr)
        return 1
    v = verify()
    if not v["ok"]:
        print(f"refusing to start: model checksum mismatch {v}", file=sys.stderr)
        return 1
    key = ensure_key()
    log = os.open(LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    t0 = time.monotonic()
    proc = subprocess.Popen([str(BIN), "-m", v["path"], "--host", HOST, "--port", str(PORT), "--api-key-file", str(key),
                             *FLAGS], stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True)
    PID.write_text(str(proc.pid))
    while time.monotonic() - t0 < 180:
        if proc.poll() is not None:
            print(f"server exited with {proc.returncode}; see {LOG}", file=sys.stderr)
            return 1
        if call("/health")[0] == 200:
            print(f"P-000 ready on {URL} in {time.monotonic() - t0:.1f}s (checksum verified)")
            return 0
        time.sleep(0.5)
    stop()
    print("server did not become ready; stopped", file=sys.stderr)
    return 1


def stop() -> int:
    p = pid()
    if p:
        os.kill(p, signal.SIGTERM)
        for _ in range(40):
            if not pid():
                break
            time.sleep(0.25)
        else:
            os.kill(p, signal.SIGKILL)
    PID.unlink(missing_ok=True)
    print("stopped" if p else "not running")
    return 0


def probe() -> int:
    """Access-control checks against the running server. Prints PASS/FAIL; never prints the key."""
    key = KEY.read_text().strip()
    p = pid()
    body = {"messages": [{"role": "user", "content": "Say ok"}], "max_tokens": 2,
            "chat_template_kwargs": {"enable_thinking": False}}
    evil = {"Origin": "https://evil.example"}
    pre = call("/v1/chat/completions", headers={**evil, "Access-Control-Request-Method": "POST",
                                                "Access-Control-Request-Headers": "authorization,content-type"},
               method="OPTIONS")
    listen = subprocess.run(["lsof", "-nP", "-a", "-p", str(p), "-iTCP", "-sTCP:LISTEN"], capture_output=True,
                            text=True).stdout.splitlines()[1:]
    args = subprocess.run(["ps", "-ww", "-p", str(p), "-o", "args="], capture_output=True, text=True).stdout
    allow = pre[1].get("access-control-allow-origin", "")
    checks = {
        "no key -> 401": call("/v1/chat/completions", body)[0] == 401,
        "wrong key -> 401": call("/v1/chat/completions", body, key="wrong")[0] == 401,
        "browser 'simple' POST from another origin, no key -> refused":
            call("/v1/chat/completions", body, headers={**evil, "Content-Type": "text/plain"})[0] in (401, 403),
        "another origin with the correct key -> 403":
            call("/v1/chat/completions", body, key=key, headers=evil)[0] == 403,
        "native /completion without key -> 401": call("/completion", {"prompt": "x", "n_predict": 1})[0] == 401,
        "/tokenize without key -> 401": call("/tokenize", {"content": "x"})[0] == 401,
        "other origin is not allowed by CORS": allow not in ("*", "https://evil.example"),
        "correct key -> 200": call("/v1/chat/completions", body, key=key)[0] == 200,
        "listens on 127.0.0.1 only": bool(listen) and all(f"{HOST}:{PORT}" in x for x in listen),
        "key not in process arguments": key not in args,
        "key not in server log": key not in LOG.read_text(errors="replace"),
        "key file is private (600)": (KEY.stat().st_mode & 0o777) == 0o600,
    }
    for name, ok in checks.items():
        print("PASS" if ok else "FAIL", name)
    return 0 if all(checks.values()) else 1


def status() -> int:
    print(json.dumps({"running": bool(pid()), "pid": pid(), "health": call("/health")[0], "url": URL}))
    return 0


if __name__ == "__main__":
    cmds = {"start": start, "stop": stop, "status": status, "probe": probe,
            "verify": lambda: (lambda v: (print(json.dumps(v)), 0 if v["ok"] else 1)[1])(verify())}
    if len(sys.argv) != 2 or sys.argv[1] not in cmds:
        sys.exit(__doc__)
    sys.exit(cmds[sys.argv[1]]())
