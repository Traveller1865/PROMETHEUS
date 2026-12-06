"""Directive 006 §2: advertised capabilities must match operational availability."""

from types import SimpleNamespace

from prometheus.capabilities import build_registry, self_model
from prometheus.runtime import build_runtime


def _rt(settings):
    return build_runtime(settings)


def test_failed_live_check_withdraws_sandbox_tools(settings):
    rt = _rt(settings)
    rt.sandbox = rt.sandbox or SimpleNamespace(name="fake", isolation="fake")
    rt.sandbox_check = lambda max_age=600: {"operational": False, "detail": "No such image", "checked_at": "t"}
    reg = build_registry(rt)
    py = next(c for c in reg["capabilities"] if c["name"] == "python_exec")
    assert py["readiness"]["dependencies_present"] is True
    assert py["readiness"]["operational"] is False
    assert py["permission"].startswith("refused")
    model = self_model(rt)
    assert "python_exec" not in [t["tool"] for t in model["available_tools"]]
    assert any(u["capability"] == "python_exec" and "No such image" in u["status"]
               for u in model["unavailable_capabilities"])
    # tools without a sandbox dependency are unaffected
    assert "file_write" in [t["tool"] for t in model["available_tools"]]


def test_passing_live_check_offers_sandbox_tools(settings):
    rt = _rt(settings)
    rt.sandbox = rt.sandbox or SimpleNamespace(name="fake", isolation="fake")
    rt.sandbox_check = lambda max_age=600: {"operational": True, "detail": "ok", "checked_at": "t"}
    reg = build_registry(rt)
    py = next(c for c in reg["capabilities"] if c["name"] == "python_exec")
    assert py["readiness"] == {"defined": True, "permitted": True, "dependencies_present": True,
                               "operational": True, "demonstrated": False}
    assert "python_exec" in [t["tool"] for t in self_model(rt)["available_tools"]]


def test_no_probe_reports_unknown(settings):
    rt = _rt(settings)
    if rt.sandbox is None:
        return
    py = next(c for c in build_registry(rt, probe=False)["capabilities"] if c["name"] == "python_exec")
    assert py["readiness"]["operational"] is None
