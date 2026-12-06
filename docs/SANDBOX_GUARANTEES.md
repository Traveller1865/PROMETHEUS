# Sandbox Backends — guarantees and limitations

`execution/sandbox.py` selects a backend at startup (`[sandbox].backend`, default `auto`): namespace, then
Docker. If neither works, **code execution is refused**. The unisolated `subprocess` backend is only used if a
human sets `allow_unisolated_execution = true`, which is `false` and checked by a protected test. Without a
sandbox, PROMETHEUS keeps its non-executable capabilities: understanding, planning, writing documents and data
files, memory, and reading files.

## Two kinds of resource enforcement

| Kind | Mechanism | Guarantee | Limitation |
|---|---|---|---|
| **Hard OS limit** | `setrlimit` (address space, CPU seconds, file size, open files); Docker/cgroup `--memory`, `--pids-limit`, `--ulimit fsize` | enforced by the kernel at the moment of the violating call; cannot be outrun | rlimits are per process (children each get their own), and there is no rlimit for "total bytes in a directory" |
| **Watchdog** | host thread polling every 0.2–1 s: workspace bytes and file count, number of processes in the job's session | kills the whole process group and reports `resource limit exceeded` | **a polling limit is not a quota**: between polls a job can overshoot. Example: at 1 GB/s, up to about 1 GB in one interval. The single-file limit bounds each file, but many fast files can overshoot. A process that calls `setsid()` again is no longer counted or group-killed (see below) |

## Per backend

| Property | Namespace (Linux, `unshare -rnm`) | Docker | subprocess (refused by default) |
|---|---|---|---|
| Verified in CI / here | yes (full test suite) | contract test with a fake CLI only; **not yet run on a real Docker host** | — |
| Network | none (private loopback only) | `--network none` | **host network** |
| Filesystem | `/` read-only; project read-only; home, `/tmp`, data dir hidden; only the workspace is writable | read-only root, workspace bind mount, 16 MB `/tmp` | **full user access** |
| Privileges | unprivileged user namespace (root mapped to the invoking user) | uid 65534, `--cap-drop ALL`, `no-new-privileges` | invoking user |
| Memory | `RLIMIT_AS` per process (hard) | cgroup `--memory` and `--memory-swap` for the whole container (hard) | `RLIMIT_AS` |
| CPU | `RLIMIT_CPU` per process (hard) + wall-clock timeout | `--cpus 1` + wall-clock timeout | same as namespace |
| Processes | watchdog on session (soft) | `--pids-limit` (hard) | watchdog |
| Single file size | `RLIMIT_FSIZE` (hard) | `--ulimit fsize` (hard) | `RLIMIT_FSIZE` |
| Workspace total size / files | watchdog (soft) | watchdog on the host-side bind mount (soft) | watchdog |
| Termination | `killpg` on timeout, breach or emergency stop | `docker rm -f <name>` after the client exits | `killpg` |
| Escape surface | Linux kernel user-namespace bugs | Docker daemon / kernel; on macOS and Windows a VM boundary as well | none (no isolation) |

Known namespace limitation: a job that calls `setsid()` leaves the session used for counting and for `killpg`. It
still has no network and no writable path outside its workspace, and it remains bound by its rlimits. Moving to a
PID namespace (`unshare -p --fork`) or cgroups would close this gap. That work is in the backlog.

## Platform summary for local installation

| Host | Expected backend | Code execution |
|---|---|---|
| Linux with unprivileged user namespaces | namespace | enabled |
| Linux without them (some hardened distros), Docker installed | Docker | enabled after the image is pulled (operator approval) |
| macOS | Docker Desktop if installed and running | otherwise **disabled** |
| Windows | WSL2 (Linux, namespace) is recommended; Docker Desktop otherwise | native Windows without Docker: **disabled** |

`python -m prometheus setup` reports which applies on the actual machine.
