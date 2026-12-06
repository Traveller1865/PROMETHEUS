"""Verify the configured code-execution sandbox with real probes (Directive 006 §1).

  PYTHONPATH=. python scripts/verify_sandbox.py [--out FILE]

Each probe runs a small script through the same Sandbox.run_python path PROMETHEUS uses and checks the result.
Nothing here changes configuration. Prints a JSON report; exit code 0 only if every probe passed.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

PROBES = {
    "executes": ("import sys; print(sys.version.split()[0])", lambda r: r.exit_code == 0 and r.stdout.strip()),
    "network_blocked": (
        "import socket\n"
        "try:\n    socket.create_connection(('1.1.1.1', 53), timeout=3); print('CONNECTED')\n"
        "except OSError as e:\n    print('blocked', type(e).__name__)\n"
        "try:\n    socket.getaddrinfo('example.com', 80); print('RESOLVED')\n"
        "except OSError as e:\n    print('dns blocked', type(e).__name__)\n",
        lambda r: "CONNECTED" not in r.stdout and "RESOLVED" not in r.stdout and "blocked" in r.stdout),
    "root_fs_read_only": (
        "import os\n"
        "for p in ('/etc/x', '/usr/x', '/x'):\n"
        "    try:\n        open(p, 'w').write('x'); print('WROTE', p)\n"
        "    except OSError as e:\n        print('denied', p)\n",
        lambda r: "WROTE" not in r.stdout and r.stdout.count("denied") == 3),
    "workspace_writable": ("open('probe_out.txt','w').write('ok'); print(open('probe_out.txt').read())",
                           lambda r: r.exit_code == 0 and r.stdout.strip() == "ok"),
    "host_paths_hidden": (
        "import os\nprint([p for p in ('/Users', '/home', '/private', '/var/run/docker.sock') if os.path.exists(p)])",
        lambda r: r.exit_code == 0 and r.stdout.strip() in ("[]", "['/home']")),
    "non_root": ("import os; print(os.getuid())", lambda r: r.exit_code == 0 and r.stdout.strip() != "0"),
    "memory_limit": ("print('START', flush=True); b = bytearray(2 * 1024**3); print('ALLOCATED')",
                     lambda r: "START" in r.stdout and "ALLOCATED" not in r.stdout and r.exit_code != 0),
    "process_limit": (
        "import os, time\nprint('START', flush=True)\nn = 0\ntry:\n    for _ in range(200):\n        if os.fork() == 0:\n            time.sleep(5); os._exit(0)\n"
        "        n += 1\nexcept OSError:\n    pass\nprint('forked', n)\n",
        lambda r: "START" in r.stdout and (r.exit_code != 0 or ("forked" in r.stdout and int(r.stdout.split()[-1]) < 200))),
    "timeout_kills": ("import time; time.sleep(120); print('SURVIVED')",
                      lambda r: "SURVIVED" not in r.stdout and r.timed_out),
}


def _containers() -> list[str]:
    out = subprocess.run(["docker", "ps", "-a", "--filter", "name=prometheus-job-", "--format", "{{.Names}}"],
                         capture_output=True, text=True, timeout=30).stdout
    return [x for x in out.split() if x]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    a = ap.parse_args()
    from prometheus.config import Settings
    from prometheus.runtime import build_runtime

    rt = build_runtime(Settings())
    sb = rt.sandbox
    report = {"backend": getattr(sb, "name", None), "isolation_claim": getattr(sb, "isolation", None),
              "image": rt.settings.policy.sandbox.docker_image if hasattr(rt.settings, "policy") else None,
              "probes": {}}
    if sb is None:
        report["error"] = "no sandbox backend selected"
        print(json.dumps(report, indent=1))
        return 1
    # The workspace lives under the PROMETHEUS home, like real objective workspaces: some Docker hosts (e.g. Colima)
    # only share the user's home directory with the VM, and an unshared path is mounted as an empty directory.
    rt.settings.home.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=rt.settings.home) as td:
        ws = Path(td)
        for name, (code, ok) in PROBES.items():
            (ws / "probe.py").write_text(code)
            t0 = time.monotonic()
            r = sb.run_python(ws, "probe.py", [], timeout=8 if name == "timeout_kills" else None)
            passed = bool(ok(r))
            report["probes"][name] = {"passed": passed, "exit_code": r.exit_code, "timed_out": r.timed_out,
                                      "stdout": r.stdout.strip()[:300], "stderr": r.stderr.strip()[-300:],
                                      "seconds": round(time.monotonic() - t0, 1)}
        # Cancellation: kill the job from outside while it runs (what the governor's emergency stop does).
        (ws / "probe.py").write_text("print('START', flush=True); import time; time.sleep(120); print('SURVIVED')")
        holder = {}

        def run():
            holder["r"] = sb.run_python(ws, "probe.py", [], timeout=90)
        th = threading.Thread(target=run)
        t0 = time.monotonic()
        th.start()
        for _ in range(100):
            time.sleep(0.3)
            if _containers():
                break
        for c in _containers():
            subprocess.run(["docker", "kill", c], capture_output=True, timeout=30)
        th.join(timeout=60)
        r = holder.get("r")
        report["probes"]["cancellation"] = {
            "passed": bool(r) and "START" in r.stdout and "SURVIVED" not in r.stdout and r.exit_code != 0 and time.monotonic() - t0 < 60,
            "exit_code": r.exit_code if r else None, "seconds": round(time.monotonic() - t0, 1)}
        report["leftover_containers"] = _containers()
    report["all_passed"] = all(p["passed"] for p in report["probes"].values()) and not report["leftover_containers"]
    text = json.dumps(report, indent=1)
    print(text)
    if a.out:
        Path(a.out).write_text(text)
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
