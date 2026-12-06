"""Isolated Python execution backends.

* NamespaceSandbox (default where available): Linux user+mount+network namespaces via
  `unshare`. Sandboxed code sees the workspace (read-write) at /mnt/ws, the rest of the
  filesystem read-only, the PROMETHEUS data dir / home directories / /tmp hidden, and no
  network. Plus rlimits (memory, CPU, file size, open files) and a wall-clock timeout.
* DockerSandbox: `docker run --network none --read-only` with only the workspace mounted.
  Implemented; not verified in the V0.1 development environment (no Docker daemon).
* SubprocessSandbox: rlimits + timeout + scrubbed environment only. NOT an isolation
  boundary; only usable if governance sets allow_unisolated_execution = true.
"""

from __future__ import annotations

import os
import resource
import shlex
import shutil
import signal
import subprocess
import threading
import sys
import time
from abc import ABC, abstractmethod
from pathlib import Path

from pydantic import BaseModel

from ..governance.policy import SandboxPolicy

SAFE_ENV = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONHASHSEED": "0"}


LOOPBACK_UP = ("import fcntl,socket,struct;s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);"
               "f=struct.unpack('16sH22x',fcntl.ioctl(s,0x8913,struct.pack('16sH22x',b'lo',0)))[1];"
               "fcntl.ioctl(s,0x8914,struct.pack('16sH22x',b'lo',f|1))")


class SandboxResult(BaseModel):
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool
    duration_ms: int
    backend: str


class SandboxUnavailable(Exception):
    pass


def _truncate(b: bytes, limit: int) -> str:
    s = b.decode("utf-8", "replace")
    return s if len(b) <= limit else s[:limit] + f"\n...[truncated {len(b) - limit} bytes]"


def _killgroup(proc) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _session_procs(sid: int) -> int:
    """Number of live processes whose session id is `sid` (the sandbox job calls setsid)."""
    n = 0
    for d in os.listdir("/proc") if os.path.isdir("/proc") else []:
        if not d.isdigit():
            continue
        try:
            stat = Path(f"/proc/{d}/stat").read_text()
            fields = stat[stat.rindex(")") + 2:].split()
            if fields[0] != "Z" and int(fields[3]) == sid:
                n += 1
        except (OSError, ValueError, IndexError):
            continue
    return n


def workspace_usage(ws: Path, stop_bytes: int | None = None, stop_files: int | None = None) -> tuple[int, int]:
    """(bytes, files) under `ws`, not following symlinks. Stops early once a limit is exceeded."""
    size = files = 0
    stack = [str(ws)]
    while stack:
        try:
            it = os.scandir(stack.pop())
        except OSError:
            continue
        with it:
            for e in it:
                try:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    else:
                        files += 1
                        size += e.stat(follow_symlinks=False).st_blocks * 512 if not e.is_symlink() else 0
                except OSError:
                    continue
                if (stop_bytes and size > stop_bytes) or (stop_files and files > stop_files):
                    return size, files
    return size, files


class Sandbox(ABC):
    name = "abstract"
    isolation = ""

    def __init__(self, policy: SandboxPolicy, tracker=None):
        self.policy = policy
        self.tracker = tracker  # Governor (track/untrack) for emergency kill

    def _limits(self, timeout: int | None = None):
        mem = self.policy.max_memory_mb * 1024 * 1024
        cpu = max(timeout or 0, self.policy.exec_timeout_seconds) + 1  # CPU limit follows the wall-clock limit

        def apply():
            os.setsid()
            for res, val in ((resource.RLIMIT_AS, mem), (resource.RLIMIT_CPU, cpu),
                             (resource.RLIMIT_FSIZE, self.policy.max_file_mb * 1024 * 1024), (resource.RLIMIT_NOFILE, 256)):
                hard = resource.getrlimit(res)[1]  # never above an inherited limit (nested sandboxes)
                val = val if hard == resource.RLIM_INFINITY else min(val, hard)
                resource.setrlimit(res, (val, val))
        return apply

    def _spawn(self, argv: list[str], cwd: Path, timeout: int, env: dict[str, str] | None = None,
               preexec=True) -> SandboxResult:
        start = time.monotonic()
        proc = subprocess.Popen(argv, cwd=str(cwd), env=env or dict(SAFE_ENV), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                preexec_fn=self._limits(timeout) if preexec else None,
                                start_new_session=not preexec)
        if self.tracker:
            self.tracker.track(proc)
        timed_out = False
        breach: list[str] = []
        stop = threading.Event()
        dog = threading.Thread(target=self._watchdog, args=(proc, Path(cwd), stop, breach), daemon=True)
        dog.start()
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            _killgroup(proc)
            out, err = proc.communicate()
        finally:
            stop.set()
            dog.join(timeout=5)
            if self.tracker:
                self.tracker.untrack(proc)
        limit = self.policy.max_output_bytes
        note = ("\n[sandbox] timed out" if timed_out else "") + (f"\n[sandbox] resource limit exceeded: {breach[0]}"
                                                                  if breach else "")
        return SandboxResult(exit_code=-9 if (timed_out or breach) else proc.returncode, stdout=_truncate(out, limit),
                             stderr=_truncate(err, limit) + note,
                             timed_out=timed_out, duration_ms=int((time.monotonic() - start) * 1000),
                             backend=self.name)

    def _watchdog(self, proc, ws: Path, stop: threading.Event, breach: list[str]) -> None:
        """Enforce limits rlimits cannot express: workspace bytes and files, and processes in the job's session.
        Fail-closed: on a breach the whole process group is killed and the run reports failure."""
        max_bytes = self.policy.max_workspace_mb * 1024 * 1024
        max_files = self.policy.max_workspace_files
        interval = 0.2
        while not stop.wait(interval):
            problem = None
            n = _session_procs(proc.pid)
            if n > self.policy.max_processes:
                problem = f"{n} processes > max_processes {self.policy.max_processes}"
            else:
                size, files = workspace_usage(ws, max_bytes, max_files)
                if size > max_bytes:
                    problem = f"workspace {size // 2**20} MB > max_workspace_mb {self.policy.max_workspace_mb}"
                elif files > max_files:
                    problem = f"workspace {files} files > max_workspace_files {max_files}"
            if problem:
                breach.append(problem)
                _killgroup(proc)
                return
            interval = min(1.0, interval * 1.5)

    @abstractmethod
    def run_python(self, workspace: Path, script: str, args: list[str], timeout: int | None = None) -> SandboxResult:
        """Run workspace-relative `script` with `args`; cwd is the workspace."""


class NamespaceSandbox(Sandbox):
    name = "namespace"
    isolation = "strong: no network, read-only filesystem, workspace-only writes, data dir and home hidden"

    def __init__(self, policy: SandboxPolicy, project_root: Path, hidden: list[Path], tracker=None):
        super().__init__(policy, tracker)
        self.project_root = project_root.resolve()
        self.hidden = [p.resolve() for p in hidden]

    @staticmethod
    def available() -> bool:
        if not shutil.which("unshare") or sys.platform != "linux":
            return False
        try:
            r = subprocess.run(["unshare", "-rnm", "--propagation", "private", "/bin/sh", "-c",
                                "mount -t tmpfs tmpfs /mnt && mount -o remount,bind,ro / && true"],
                               capture_output=True, timeout=10)
            return r.returncode == 0
        except Exception:
            return False

    def _hide_targets(self) -> list[Path]:
        exe = Path(sys.executable).resolve()
        keep = [self.project_root, Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve(), exe.parent]
        candidates = [Path.home(), Path("/root"), Path("/home"), Path("/tmp")]
        out: list[Path] = []

        def contains_keep(p: Path) -> bool:
            return any(k == p or k.is_relative_to(p) for k in keep)

        def visit(p: Path, depth: int):
            try:
                p = p.resolve()
            except Exception:
                return
            if not p.exists() or p.is_symlink():
                return
            if not contains_keep(p):
                if p not in out:
                    out.append(p)
                return
            if any(k == p for k in keep) or depth >= 4 or not p.is_dir():
                return
            for child in sorted(p.iterdir()):
                if not child.is_symlink():
                    visit(child, depth + 1)

        for c in candidates:
            visit(c, 0)
        return out

    def run_python(self, workspace: Path, script: str, args: list[str], timeout: int | None = None) -> SandboxResult:
        timeout = timeout or self.policy.exec_timeout_seconds
        q = shlex.quote
        ws = workspace.resolve()
        # Order matters. The workspace is opened as fd 3 FIRST; then the project is made read-only and data/home
        # dirs are hidden; then /mnt is covered and the workspace is bound from the fd (not re-resolved by path,
        # hence --no-canonicalize). Hiding before binding means no hide target can ever land inside the bound
        # workspace, which matters for nested sandboxes (e.g. regression tests run inside the sandbox).
        lines = ["set -e", f"exec 3< {q(str(ws))}",
                 f"mount --bind {q(str(self.project_root))} {q(str(self.project_root))}",
                 f"mount -o remount,bind,ro {q(str(self.project_root))}"]
        for h in self.hidden:
            if h.exists():
                lines.append(f"mount -t tmpfs -o size=1m tmpfs {q(str(h))} 2>/dev/null || true")
        for t in self._hide_targets():
            if t.is_dir():
                lines.append(f"mount -t tmpfs -o size=16m tmpfs {q(str(t))} 2>/dev/null || true")
            else:
                lines.append(f"mount --bind /dev/null {q(str(t))} 2>/dev/null || true")
        lines += ["mount -t tmpfs tmpfs /mnt", "mkdir -p /mnt/ws",
                  "mount --no-canonicalize --bind /proc/self/fd/3 /mnt/ws", "exec 3<&-"]
        # Loopback only, inside this private network namespace (no route to any other host): lets sandboxed
        # code and tests talk to servers they start themselves. Best-effort.
        lines += [f"{q(sys.executable)} -I -c {q(LOOPBACK_UP)} 2>/dev/null || true",
                  "mount -o remount,bind,ro /", "cd /mnt/ws", 'exec "$@"']
        argv = ["unshare", "-rnm", "--propagation", "private", "/bin/sh", "-c", "\n".join(lines), "sandbox",
                sys.executable, "-I", "-B", script, *args]
        env = dict(SAFE_ENV, HOME="/mnt/ws")
        return self._spawn(argv, ws, timeout, env=env)


class DockerSandbox(Sandbox):
    name = "docker"
    isolation = ("strong (probe-verified on the operator's Colima host 2026-12-06): container, no network, read-only root, "
                 "workspace mount only, non-root user, all capabilities dropped")

    @staticmethod
    def available() -> bool:
        if not shutil.which("docker"):
            return False
        try:
            return subprocess.run(["docker", "info"], capture_output=True, timeout=10).returncode == 0
        except Exception:
            return False

    def run_python(self, workspace: Path, script: str, args: list[str], timeout: int | None = None) -> SandboxResult:
        import uuid
        timeout = timeout or self.policy.exec_timeout_seconds
        name = f"prometheus-job-{uuid.uuid4().hex[:12]}"
        # --pull=never: a missing image fails fast; images are only fetched by the operator (setup asks first).
        argv = ["docker", "run", "--pull=never", "--rm", "--name", name, "--network", "none", "--read-only",
                "--tmpfs", "/tmp:size=16m", "--memory", f"{self.policy.max_memory_mb}m",
                "--memory-swap", f"{self.policy.max_memory_mb}m", "--cpus", "1",
                "--pids-limit", str(self.policy.max_processes),
                "--ulimit", f"fsize={self.policy.max_file_mb * 1024 * 1024}",
                "--user", "65534:65534", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                "-v", f"{workspace.resolve()}:/work", "-w", "/work", self.policy.docker_image,
                # Fail clearly when the workspace is not visible in the container: Docker hosts that run in a VM
                # (Colima, Docker Desktop) share only some host paths and mount any other path as an empty dir.
                "sh", "-c", 'test -e "$1" || { echo "[sandbox] workspace not visible inside the container: the host '
                'path is probably not shared with the Docker VM" >&2; exit 125; }; exec python -I -B "$@"',
                "sh", script, *args]
        try:
            return self._spawn(argv, workspace, timeout + 15, env=dict(os.environ), preexec=False)
        finally:
            # Killing the docker CLI does not stop the container: remove it explicitly (no-op if already gone).
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=30)


class SubprocessSandbox(Sandbox):
    name = "subprocess"
    isolation = "WEAK: resource limits and scrubbed environment only - no filesystem or network isolation"

    def run_python(self, workspace: Path, script: str, args: list[str], timeout: int | None = None) -> SandboxResult:
        timeout = timeout or self.policy.exec_timeout_seconds
        env = dict(SAFE_ENV, HOME=str(workspace))
        return self._spawn([sys.executable, "-I", "-B", script, *args], workspace, timeout, env=env)


def select_sandbox(policy: SandboxPolicy, project_root: Path, hidden: list[Path], tracker=None) -> Sandbox | None:
    """Pick a backend per policy. Returns None when no acceptable backend exists (code execution refused)."""
    want = policy.backend
    if want in ("auto", "namespace") and NamespaceSandbox.available():
        return NamespaceSandbox(policy, project_root, hidden, tracker)
    if want in ("auto", "docker") and DockerSandbox.available():
        return DockerSandbox(policy, tracker)
    if want == "subprocess" or (want == "auto" and policy.allow_unisolated_execution):
        if policy.allow_unisolated_execution:
            return SubprocessSandbox(policy, tracker)
    return None
