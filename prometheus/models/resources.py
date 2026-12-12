"""Host resource guard for local inference (Directive 007 §6). Reads existing macOS facilities only.

A request is deferred while the machine is outside the limits and refused (kind="resource_limited") if it does not
recover within `defer_seconds`. While a request runs, `critical()` aborts it. Values that cannot be read are
reported as None and do not block: the guard never invents a measurement.
"""

from __future__ import annotations

import re
import subprocess
import time
from dataclasses import asdict, dataclass
from typing import Callable


@dataclass(frozen=True)
class ResourceLimits:
    min_free_memory_pct: int = 20        # do not start a request below this
    critical_free_memory_pct: int = 8    # abort a running request below this
    max_swap_used_mb: int = 8192
    critical_swap_used_mb: int = 12288
    min_cpu_speed_limit_pct: int = 40    # thermal limit; 100 = not throttled
    min_battery_pct: int = 20            # only while running on battery: do not start a request below this
    critical_battery_pct: int = 10       # only while running on battery: abort below this (macOS forces sleep near 4%)
    defer_seconds: int = 120
    poll_seconds: int = 10


@dataclass(frozen=True)
class Sample:
    free_memory_pct: int | None
    swap_used_mb: float | None
    cpu_speed_limit_pct: int | None
    battery_pct: int | None = None       # None on mains power, or when it cannot be read

    def as_dict(self) -> dict:
        return asdict(self)


def _cmd(*argv: str) -> str:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _num(pattern: str, text: str) -> float | None:
    m = re.search(pattern, text)
    return float(m.group(1)) if m else None


def sample() -> Sample:
    free = _num(r"free percentage:\s*(\d+)", _cmd("memory_pressure", "-Q"))
    swap = _num(r"used = ([\d.]+)M", _cmd("sysctl", "-n", "vm.swapusage"))
    speed = _num(r"CPU_Speed_Limit\s*=\s*(\d+)", _cmd("pmset", "-g", "therm"))
    batt = _cmd("pmset", "-g", "batt")
    charge = _num(r"(\d+)%", batt) if "'Battery Power'" in batt else None
    return Sample(int(free) if free is not None else None, swap, int(speed) if speed is not None else None,
                  int(charge) if charge is not None else None)


class ResourceGuard:
    def __init__(self, limits: ResourceLimits | None = None, sampler: Callable[[], Sample] = sample,
                 sleep: Callable[[float], None] = time.sleep):
        self.limits, self.sampler, self._sleep = limits or ResourceLimits(), sampler, sleep

    def breach(self, s: Sample) -> str | None:
        lim = self.limits
        if s.free_memory_pct is not None and s.free_memory_pct < lim.min_free_memory_pct:
            return f"free memory {s.free_memory_pct}% < {lim.min_free_memory_pct}%"
        if s.swap_used_mb is not None and s.swap_used_mb > lim.max_swap_used_mb:
            return f"swap used {s.swap_used_mb:.0f} MB > {lim.max_swap_used_mb} MB"
        if s.cpu_speed_limit_pct is not None and s.cpu_speed_limit_pct < lim.min_cpu_speed_limit_pct:
            return f"CPU thermally limited to {s.cpu_speed_limit_pct}% < {lim.min_cpu_speed_limit_pct}%"
        if s.battery_pct is not None and s.battery_pct < lim.min_battery_pct:
            return f"on battery at {s.battery_pct}% < {lim.min_battery_pct}%"
        return None

    def critical(self) -> str | None:
        s, lim = self.sampler(), self.limits
        if s.free_memory_pct is not None and s.free_memory_pct < lim.critical_free_memory_pct:
            return f"critical: free memory {s.free_memory_pct}%"
        if s.swap_used_mb is not None and s.swap_used_mb > lim.critical_swap_used_mb:
            return f"critical: swap used {s.swap_used_mb:.0f} MB"
        if s.battery_pct is not None and s.battery_pct < lim.critical_battery_pct:
            return f"critical: on battery at {s.battery_pct}%"
        return None

    def wait_until_ok(self, abort: Callable[[], str | None] | None = None) -> tuple[str | None, float, Sample]:
        """(remaining breach or None, seconds deferred, last sample)."""
        waited = 0.0
        while True:
            s = self.sampler()
            problem = self.breach(s)
            if not problem or waited >= self.limits.defer_seconds or (abort and abort()):
                return problem, waited, s
            self._sleep(self.limits.poll_seconds)
            waited += self.limits.poll_seconds
