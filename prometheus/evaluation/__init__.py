"""Evaluation engine: deterministic checks, metrics and the benchmark harness."""

from .checks import run_check, run_checks
from .metrics import system_metrics

__all__ = ["run_check", "run_checks", "system_metrics"]
