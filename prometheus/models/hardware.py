"""Hardware assessment and model recommendations for local inference.

Recommendations are *starting points* derived from memory budgets and the catalog;
they must be confirmed with the cognitive curriculum on the operator's machine.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
from pathlib import Path

CATALOG = Path(__file__).with_name("catalog.json")


def _run(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return ""


def assess() -> dict:
    info: dict = {"os": platform.system(), "machine": platform.machine(), "cpu_count": os.cpu_count(),
                  "cpu_model": None, "simd": [], "ram_gb": None, "gpus": [], "unified_memory": False}
    if info["os"] == "Linux":
        try:
            text = Path("/proc/cpuinfo").read_text()
            for line in text.splitlines():
                if line.startswith("model name") and not info["cpu_model"]:
                    info["cpu_model"] = line.split(":", 1)[1].strip()
                if line.startswith("flags"):
                    flags = set(line.split(":", 1)[1].split())
                    info["simd"] = sorted(flags & {"avx", "avx2", "avx512f", "fma", "f16c", "avx_vnni"})
                    break
        except OSError:
            pass
        try:
            info["ram_gb"] = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1)
        except (ValueError, OSError):
            pass
    elif info["os"] == "Darwin":
        info["cpu_model"] = _run(["sysctl", "-n", "machdep.cpu.brand_string"]).strip() or None
        mem = _run(["sysctl", "-n", "hw.memsize"]).strip()
        info["ram_gb"] = round(int(mem) / 2**30, 1) if mem.isdigit() else None
        if info["machine"] == "arm64":
            info["unified_memory"] = True
            info["gpus"].append({"name": "Apple Silicon GPU (unified memory)", "vram_gb": info["ram_gb"]})
    if shutil.which("nvidia-smi"):
        out = _run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"])
        for line in out.strip().splitlines():
            name, mem = [x.strip() for x in line.rsplit(",", 1)]
            info["gpus"].append({"name": name, "vram_gb": round(float(mem) / 1024, 1)})
    if shutil.which("rocm-smi"):
        info["gpus"].append({"name": "AMD GPU (ROCm detected; VRAM not parsed)", "vram_gb": None})
    return info


def recommend(info: dict) -> dict:
    catalog = json.loads(CATALOG.read_text())["models"]
    vram = max((g.get("vram_gb") or 0) for g in info["gpus"]) if info["gpus"] else 0
    ram = info.get("ram_gb") or 0
    if info.get("unified_memory"):
        budget, where = ram * 0.65, "unified memory (GPU-accelerated)"
    elif vram >= 6:
        budget, where = vram - 1.5, "GPU VRAM"
    else:
        budget, where = ram * 0.5, "system RAM (CPU-only inference)"
    fits = [m for m in catalog if m["size_gb"] * 1.25 <= budget]  # weights + KV cache headroom

    def best(role: str, prefer: tuple[str, ...] = ()) -> str | None:
        cands = [m for m in fits if role in m["suited_roles"]]
        if not cands:
            return None
        cands.sort(key=lambda m: (m["params_b"], any(m["name"].startswith(p) for p in prefer)))
        return cands[-1]["name"]

    cpu_only = where.startswith("system RAM")
    planner = best("plan", ("qwen2.5-coder", "qwen3"))
    fast = None
    small = [m for m in fits if m["tier"] == "small" and "understand" in m["suited_roles"]]
    if small:
        fast = sorted(small, key=lambda m: m["params_b"])[-1]["name"]
    routing = None
    if planner:
        default = best("understand") or planner
        roles = {"plan": {"model": planner}, "reflect_failure": {"model": planner},
                 "propose_improvement": {"model": planner}}
        if cpu_only and fast:
            roles.update({"understand": {"model": fast}, "lessons": {"model": fast}, "critique": {"model": fast}})
            default = fast
        routing = {"default": {"provider": "ollama", "model": default, "num_ctx": 16384},
                   "roles": {k: {"provider": "ollama", **v} for k, v in roles.items()}}
        for spec in [routing["default"], *routing["roles"].values()]:
            if spec["model"].startswith("qwen3"):
                spec["think"] = False  # thinking mode is very slow on CPU and not needed for JSON phases
    notes = []
    if cpu_only:
        notes.append("CPU-only: expect roughly 3-10 tokens/s for 7-8B Q4 models and 10-25 tokens/s for 3-4B "
                     "(estimate; depends on cores and memory bandwidth). A curriculum run may take 30-90 minutes.")
        notes.append("Consider disabling plan_critique (Level 2 workflow) to save one model call per objective.")
    if not info.get("simd") and info["os"] == "Linux":
        notes.append("No AVX2 detected: llama.cpp-based inference will be very slow.")
    if not fits:
        notes.append("Insufficient memory for any catalog model; use the mock provider or a remote machine.")
    return {"memory_budget_gb": round(budget, 1), "budget_source": where,
            "fitting_models": [m["name"] for m in fits], "recommended_routing": routing, "notes": notes,
            "status": "recommendation only - not benchmarked; run the curriculum to confirm"}
