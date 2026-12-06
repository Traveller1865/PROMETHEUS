"""Guided local activation: `python -m prometheus setup`.

Detects the ACTUAL host (OS, CPU, RAM, GPU/VRAM, disk, Python, Git, isolation, Ollama). Recommends a model for
this hardware, and, only with the operator's explicit approval at each step, pulls models and saves the model
configuration. It never installs software, never changes OS security settings, and never downloads anything
without a yes/no confirmation. Every measurement in the report comes from this machine. Nothing is estimated
unless it is labelled as an estimate.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from .models.hardware import CATALOG, assess, recommend

MIN_PYTHON = (3, 11)


def _run(cmd: list[str], timeout: int = 10) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except Exception:
        return ""


# ------------------------------------------------------------------ detection
def os_info() -> dict:
    system = platform.system()
    info = {"system": system, "release": platform.release(), "version": platform.version(), "pretty": None,
            "wsl": False}
    if system == "Linux":
        try:
            for line in Path("/etc/os-release").read_text().splitlines():
                if line.startswith("PRETTY_NAME="):
                    info["pretty"] = line.split("=", 1)[1].strip('"')
        except OSError:
            pass
        try:
            info["wsl"] = "microsoft" in Path("/proc/version").read_text().lower()
        except OSError:
            pass
    elif system == "Darwin":
        info["pretty"] = f"macOS {platform.mac_ver()[0]}"
    elif system == "Windows":
        info["pretty"] = f"Windows {platform.release()} (build {platform.version()})"
    return info


def _windows_ram_gb() -> float | None:
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
        st = MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))  # type: ignore[attr-defined]
        return round(st.ullTotalPhys / 2**30, 1)
    except Exception:
        return None


def hardware() -> dict:
    hw = assess()
    if hw["os"] == "Windows":
        hw["ram_gb"] = hw["ram_gb"] or _windows_ram_gb()
        hw["cpu_model"] = hw["cpu_model"] or platform.processor() or None
        if not hw["gpus"]:
            out = _run(["powershell", "-NoProfile", "-Command",
                        "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name"], 20)
            hw["gpus"] = [{"name": n.strip(), "vram_gb": None, "note": "VRAM not reported by Windows for this GPU"}
                          for n in out.splitlines() if n.strip()]
    if hw["os"] == "Linux":
        # AMD (amdgpu) exposes VRAM in sysfs; replaces the unparsed ROCm entry when present.
        amd = []
        for f in sorted(Path("/sys/class/drm").glob("card*/device/mem_info_vram_total")):
            try:
                amd.append({"name": "AMD GPU (amdgpu)", "vram_gb": round(int(f.read_text()) / 2**30, 1)})
            except (OSError, ValueError):
                pass
        if amd:
            hw["gpus"] = [g for g in hw["gpus"] if "ROCm detected" not in g["name"]] + amd
    if hw["machine"] in ("arm64", "aarch64") and not hw["simd"]:
        hw["simd"] = ["neon"]
    return hw


def disk_info(path: Path) -> dict:
    path.mkdir(parents=True, exist_ok=True)
    u = shutil.disk_usage(path)
    return {"path": str(path), "free_gb": round(u.free / 2**30, 1), "total_gb": round(u.total / 2**30, 1)}


def tools_info() -> dict:
    git = shutil.which("git")
    return {"python": {"version": platform.python_version(), "executable": sys.executable,
                       "ok": sys.version_info[:2] >= MIN_PYTHON},
            "git": {"path": git, "version": _run(["git", "--version"]) if git else None}}


def isolation_info(project_root: Path, home: Path) -> dict:
    from .execution.sandbox import DockerSandbox, NamespaceSandbox
    from .governance import load_policy
    pol = load_policy(Path(project_root, "config", "governance.toml")).sandbox  # read-only
    ns = NamespaceSandbox.available()
    docker_cli = bool(shutil.which("docker"))
    docker_ok = DockerSandbox.available() if docker_cli else False
    image = None
    if docker_ok:
        image = bool(_run(["docker", "image", "inspect", "--format", "{{.Id}}", pol.docker_image], 20))
    backend = "namespace" if ns and pol.backend in ("auto", "namespace") else \
        "docker" if docker_ok and pol.backend in ("auto", "docker") else None
    return {"namespace": ns, "docker_cli": docker_cli, "docker_daemon": docker_ok, "docker_image": pol.docker_image,
            "docker_image_present": image, "backend": backend,
            "code_execution": "enabled" if backend and (backend != "docker" or image) else "DISABLED",
            "unisolated_allowed": pol.allow_unisolated_execution}


def ollama_info(url: str) -> dict:
    binary = shutil.which("ollama")
    info = {"binary": binary, "url": url, "running": False, "version": None, "models": []}
    try:
        with urllib.request.urlopen(f"{url}/api/version", timeout=3) as r:
            info["version"] = json.loads(r.read()).get("version")
        with urllib.request.urlopen(f"{url}/api/tags", timeout=5) as r:
            for m in json.loads(r.read()).get("models", []):
                d = m.get("details", {})
                info["models"].append({"name": m["name"], "digest": m.get("digest"), "size_gb":
                                       round(m.get("size", 0) / 2**30, 2), "quantization": d.get("quantization_level"),
                                       "parameter_size": d.get("parameter_size"), "family": d.get("family")})
        info["running"] = True
    except (urllib.error.URLError, OSError, ValueError):
        pass
    return info


def detect(project_root: Path, home: Path, ollama_url: str) -> dict:
    hw = hardware()
    return {"detected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "os": os_info(),
            "hardware": hw, "disk": disk_info(home), "tools": tools_info(),
            "isolation": isolation_info(project_root, home), "ollama": ollama_info(ollama_url)}


# ------------------------------------------------------------- recommendation
def plan_models(report: dict, override: str | None = None) -> dict:
    """Primary = ONE model for every role (simplest first configuration). Alternative = the role-routed
    configuration from the hardware assessment, for the second curriculum configuration."""
    rec = recommend(report["hardware"])
    catalog = {m["name"]: m for m in json.loads(CATALOG.read_text())["models"]}
    routing = rec["recommended_routing"]
    primary_model = override or (routing["roles"]["plan"]["model"] if routing else None)
    weak_fallback = False
    if not primary_model and rec["fitting_models"]:
        # Nothing plan-capable fits: use the largest model that does fit, and say so.
        primary_model = max(rec["fitting_models"], key=lambda n: catalog[n]["params_b"])
        weak_fallback = True
    primary = None
    if primary_model:
        spec = {"provider": "ollama", "model": primary_model, "num_ctx": 16384}
        if primary_model.startswith("qwen3"):
            spec["think"] = False
        primary = {"default": spec}
    needed = sorted({s["model"] for s in ([primary["default"]] if primary else [])})
    installed = {m["name"] for m in report["ollama"]["models"]}
    missing = [m for m in needed if m not in installed and f"{m}:latest" not in installed]
    download_gb = round(sum(catalog.get(m, {}).get("size_gb", 0) for m in missing), 1)
    notes = list(rec["notes"])
    if download_gb and report["disk"]["free_gb"] < download_gb + 5:
        notes.append(f"Not enough free disk: {report['disk']['free_gb']} GB free, about {download_gb} GB needed "
                     "plus 5 GB headroom.")
    if weak_fallback:
        notes.append(f"No model suited to planning fits this memory budget; {primary_model} is the largest that "
                     "fits. Expect weak multi-step planning: this is itself a finding to record.")
    if override and override not in catalog:
        notes.append(f"{override} is not in the catalog: fit for this hardware was not assessed.")
    return {"primary_routing": primary, "alternative_routing": routing, "fitting_models": rec["fitting_models"],
            "memory_budget_gb": rec["memory_budget_gb"], "budget_source": rec["budget_source"],
            "missing_models": missing, "download_gb_catalog_estimate": download_gb, "notes": notes,
            "status": rec["status"]}


# ------------------------------------------------------------ approved actions
def ollama_pull(url: str, model: str, out=print) -> bool:
    req = urllib.request.Request(f"{url}/api/pull", data=json.dumps({"model": model, "stream": True}).encode(),
                                 headers={"Content-Type": "application/json"})
    last = 0.0
    try:
        with urllib.request.urlopen(req, timeout=3600) as r:
            for line in r:
                ev = json.loads(line or b"{}")
                if ev.get("error"):
                    out(f"  pull failed: {ev['error']}")
                    return False
                if ev.get("total") and time.monotonic() - last > 2:
                    last = time.monotonic()
                    out(f"  {model}: {ev.get('status')} {100 * ev.get('completed', 0) / ev['total']:.0f}%")
                if ev.get("status") == "success":
                    out(f"  {model}: downloaded")
                    return True
    except (urllib.error.URLError, OSError, ValueError) as exc:
        out(f"  pull failed: {exc}")
    return False


def speed_test(url: str, model: str, num_ctx: int = 16384) -> dict:
    """One real request to the model. All figures are Ollama's own timings from this machine."""
    body = {"model": model, "stream": False, "format": "json",
            "messages": [{"role": "user", "content": 'Reply with exactly this JSON: {"ok": true, "word": "ready"}'}],
            "options": {"num_ctx": num_ctx, "num_predict": 64, "temperature": 0, "seed": 1}}
    req = urllib.request.Request(f"{url}/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            d = json.loads(r.read())
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return {"model": model, "ok": False, "error": str(exc)[:300]}
    wall = time.monotonic() - t0
    content = (d.get("message") or {}).get("content", "")
    try:
        valid = json.loads(content).get("ok") is True
    except (ValueError, AttributeError):
        valid = False
    ns = 1e9
    return {"model": model, "ok": True, "valid_json_reply": valid, "wall_s": round(wall, 2),
            "load_s": round(d.get("load_duration", 0) / ns, 2),
            "prompt_tokens": d.get("prompt_eval_count"), "output_tokens": d.get("eval_count"),
            "prompt_tokens_per_s": round(d["prompt_eval_count"] / (d["prompt_eval_duration"] / ns), 1)
            if d.get("prompt_eval_duration") else None,
            "output_tokens_per_s": round(d["eval_count"] / (d["eval_duration"] / ns), 1)
            if d.get("eval_duration") else None, "num_ctx": num_ctx}


def ollama_install_hint(os_name: str, wsl: bool) -> str:
    if os_name == "Darwin":
        return "Install the Ollama app from https://ollama.com/download (or: brew install ollama), then open it."
    if os_name == "Windows":
        return "Install Ollama for Windows from https://ollama.com/download, then start it from the Start menu."
    return ("Install with the official script (review it first): curl -fsSL https://ollama.com/install.sh | sh  "
            + ("- under WSL2 you may instead run Ollama for Windows and use http://localhost:11434." if wsl else ""))


def isolation_hint(report: dict) -> str | None:
    iso, os_name = report["isolation"], report["os"]["system"]
    if iso["code_execution"] == "enabled":
        return None
    if iso["docker_daemon"] and not iso["docker_image_present"]:
        return f"Docker works but the image {iso['docker_image']} is not present (setup can pull it with approval)."
    if os_name == "Linux":
        return ("Unprivileged user namespaces are unavailable (check: sysctl kernel.unprivileged_userns_clone, "
                "or AppArmor restrictions). Alternatively install Docker. Changing kernel settings is your decision; "
                "setup will not do it.")
    if os_name == "Windows":
        return "Recommended: run PROMETHEUS inside WSL2 (Ubuntu), which provides namespace isolation. Or install Docker Desktop."
    return "Install and start Docker Desktop to enable isolated code execution."


# ------------------------------------------------------------------- the flow
def run_setup(settings, *, ask=None, out=print, model_override: str | None = None,
              ollama_url: str | None = None) -> dict:
    """Interactive flow. `ask(question) -> bool` gives the operator's answer. When it is None, nothing is
    changed (detection and recommendation only)."""
    url = (ollama_url or settings.ollama_url).rstrip("/")
    ask = ask or (lambda q: False)
    report = detect(settings.project_root, settings.home, url)
    actions: list[str] = []

    o, hw, iso, ol = report["os"], report["hardware"], report["isolation"], report["ollama"]
    out("== Host (detected on this machine)")
    out(f"  OS: {o['pretty'] or o['system']} ({o['system']} {o['release']}){' under WSL2' if o['wsl'] else ''}")
    out(f"  CPU: {hw['cpu_model'] or 'unknown'} [{hw['machine']}], {hw['cpu_count']} logical cores, "
        f"SIMD: {', '.join(hw['simd']) or 'none detected'}")
    out(f"  RAM: {hw['ram_gb'] or 'unknown'} GB")
    for g in hw["gpus"] or [{"name": "none detected", "vram_gb": None}]:
        out(f"  GPU: {g['name']}" + (f"  VRAM: {g['vram_gb']} GB" if g["vram_gb"] is not None else ""))
    out(f"  Disk free at {report['disk']['path']}: {report['disk']['free_gb']} GB")
    t = report["tools"]
    out(f"  Python {t['python']['version']} ({'ok' if t['python']['ok'] else 'TOO OLD: need 3.11+'}); "
        f"Git: {t['git']['version'] or 'NOT FOUND'}")
    out("== Isolation")
    out(f"  namespace: {iso['namespace']}  docker: cli={iso['docker_cli']} daemon={iso['docker_daemon']}")
    out(f"  -> backend: {iso['backend'] or 'none'}; code execution {iso['code_execution']}")
    hint = isolation_hint(report)
    if iso["docker_daemon"] and iso["docker_image_present"] is False and iso["backend"] == "docker":
        if ask(f"Pull the sandbox image {iso['docker_image']} with Docker (about 50 MB)?"):
            ok = subprocess.run(["docker", "pull", iso["docker_image"]]).returncode == 0
            actions.append(f"docker pull {iso['docker_image']}: {'ok' if ok else 'FAILED'}")
            report["isolation"] = iso = isolation_info(settings.project_root, settings.home)
            hint = isolation_hint(report)
    if hint:
        out(f"  NOTE: {hint}")
    if iso["code_execution"] != "enabled":
        out("  Executable tools are withheld. Planning, writing documents and data, memory and reading files still work.")

    out("== Ollama")
    if not ol["running"]:
        out(f"  Not reachable at {url}." + (" The binary is installed: start it with `ollama serve` or open the app."
                                             if ol["binary"] else ""))
        if not ol["binary"]:
            out("  " + ollama_install_hint(o["system"], o["wsl"]))
        out("  Setup does not install software. Re-run `python -m prometheus setup` once Ollama is running.")
    else:
        out(f"  running, version {ol['version']}; installed models: "
            f"{', '.join(m['name'] for m in ol['models']) or 'none'}")

    plan = plan_models(report, model_override)
    report["recommendation"] = plan
    out("== Recommendation (from memory budget; NOT a measured performance claim)")
    out(f"  budget: {plan['memory_budget_gb']} GB of {plan['budget_source']}")
    if plan["primary_routing"]:
        out(f"  first configuration: {plan['primary_routing']['default']['model']} for every role")
    if plan["alternative_routing"]:
        alt = plan["alternative_routing"]
        out(f"  alternative configuration: default {alt['default']['model']}, plan "
            f"{alt['roles']['plan']['model']}")
    for n in plan["notes"]:
        out(f"  note: {n}")

    tests = []
    if ol["running"] and plan["primary_routing"]:
        for m in plan["missing_models"]:
            if ask(f"Download model {m} (about {plan['download_gb_catalog_estimate']} GB, catalog estimate) "
                   "through Ollama?"):
                ok = ollama_pull(url, m, out)
                actions.append(f"ollama pull {m}: {'ok' if ok else 'FAILED'}")
        report["ollama"] = ol = ollama_info(url)
        model = plan["primary_routing"]["default"]["model"]
        if any(x["name"] in (model, f"{model}:latest") for x in ol["models"]):
            out(f"== Connectivity and speed test: {model} (one real request)")
            tests.append(speed_test(url, model))
            r = tests[-1]
            out(f"  {'OK' if r.get('ok') else 'FAILED'}: " + (
                f"{r['output_tokens_per_s']} output tokens/s, {r['prompt_tokens_per_s']} prompt tokens/s, "
                f"load {r['load_s']} s, valid JSON reply: {r['valid_json_reply']}" if r.get("ok") else r["error"]))
            if r.get("ok") and ask(f"Use {model} for PROMETHEUS (saved in the database, audited)?"):
                from .runtime import build_runtime
                rt = build_runtime(settings)
                routing = json.loads(json.dumps(plan["primary_routing"]))
                routing["default"]["base_url"] = url
                rt.set_routing(routing, actor="operator-setup")
                rt.db.close()
                actions.append(f"model routing saved: {model}")
        else:
            out(f"  {model} is not installed; nothing configured.")
    report["speed_tests"], report["actions"] = tests, actions
    ready = bool(ol["running"] and any(a.startswith("model routing saved") for a in actions))
    report["ready"] = ready
    path = settings.home / "setup" / f"setup_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2))
    out(f"== Report saved: {path}")
    out("== Next: " + ("start PROMETHEUS with scripts/start.sh (Windows: scripts\\start.ps1), then run "
                       "`python -m prometheus first-session`." if ready else
                       "resolve the items above and run setup again (nothing else was changed)."))
    return report


def console_ask(question: str) -> bool:
    try:
        return input(f"?? {question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False
