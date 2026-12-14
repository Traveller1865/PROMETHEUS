"""Guided local activation (Directive 003A §4): detection, recommendation, and approval-gated actions."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from prometheus.activation import plan_models, run_setup
from prometheus.config import Settings
from prometheus.runtime import build_runtime


class FakeOllama(BaseHTTPRequestHandler):
    installed: list = []
    pulls: list = []

    def log_message(self, *a):
        pass

    def _json(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/version":
            return self._json({"version": "0.0-fake"})
        if self.path == "/api/tags":
            return self._json({"models": [{"name": m, "digest": "sha256:abc", "size": 2**30,
                                           "details": {"quantization_level": "Q4_K_M", "parameter_size": "8B"}}
                                          for m in self.installed]})
        self.send_error(404)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/pull":
            type(self).pulls.append(body["model"])
            type(self).installed.append(body["model"])
            lines = [{"status": "pulling", "total": 10, "completed": 5}, {"status": "success"}]
            data = b"".join(json.dumps(x).encode() + b"\n" for x in lines)
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            return self.wfile.write(data)
        if self.path == "/api/chat":
            return self._json({"message": {"content": '{"ok": true, "word": "ready"}'}, "eval_count": 20,
                               "eval_duration": 2 * 10**9, "prompt_eval_count": 40,
                               "prompt_eval_duration": 10**9, "load_duration": 5 * 10**8})
        self.send_error(404)


@pytest.fixture
def fake_ollama():
    FakeOllama.installed, FakeOllama.pulls = [], []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def _settings(tmp_path):
    return Settings(home=tmp_path / "home", check_integrity=False)


def test_no_approval_means_no_changes(tmp_path, fake_ollama):
    s = _settings(tmp_path)
    asked = []
    rep = run_setup(s, ask=lambda q: asked.append(q) or False, out=lambda *_: None, model_override="qwen2.5:3b",
                    ollama_url=fake_ollama)
    assert FakeOllama.pulls == [] and rep["actions"] == [] and not rep["ready"]
    assert any("Download model qwen2.5:3b" in q for q in asked)
    assert rep["os"]["system"] and rep["hardware"]["cpu_count"] and rep["disk"]["free_gb"] > 0
    assert (s.home / "setup").is_dir() and list((s.home / "setup").glob("setup_report_*.json"))


def test_approved_flow_pulls_measures_and_saves_routing(tmp_path, fake_ollama):
    s = _settings(tmp_path)
    rep = run_setup(s, ask=lambda q: True, out=lambda *_: None, model_override="qwen2.5:3b", ollama_url=fake_ollama)
    assert FakeOllama.pulls == ["qwen2.5:3b"]
    t = rep["speed_tests"][0]
    assert t["ok"] and t["valid_json_reply"] and t["output_tokens_per_s"] == 10.0 and t["prompt_tokens_per_s"] == 40
    assert rep["ready"]
    assert rep["ollama"]["models"][0]["quantization"] == "Q4_K_M"  # recorded for the evaluation record
    rt = build_runtime(s)
    assert rt.routing()["default"]["model"] == "qwen2.5:3b"
    assert rt.audit.entries(event_prefix="settings.model_changed")
    rt.db.close()


def test_unreachable_ollama_changes_nothing(tmp_path):
    s = _settings(tmp_path)
    # Decline only the Docker image download: answering yes would really pull it on hosts with Docker.
    rep = run_setup(s, ask=lambda q: "docker" not in q.lower(), out=lambda *_: None, ollama_url="http://127.0.0.1:9")
    assert not rep["ollama"]["running"] and rep["speed_tests"] == [] and rep["actions"] == [] and not rep["ready"]


def test_recommendation_uses_actual_hardware_and_checks_disk():
    small = {"hardware": {"os": "Linux", "machine": "x86_64", "cpu_count": 4, "simd": ["avx2"], "ram_gb": 8,
                          "gpus": [], "unified_memory": False}, "disk": {"free_gb": 3},
             "ollama": {"models": []}}
    plan = plan_models(small)
    assert plan["primary_routing"]["default"]["model"] in plan["fitting_models"]
    assert any("Not enough free disk" in n for n in plan["notes"])
    gpu = {**small, "hardware": {**small["hardware"], "gpus": [{"name": "RTX", "vram_gb": 24}]},
           "disk": {"free_gb": 500}}
    big = plan_models(gpu)["primary_routing"]["default"]["model"]
    assert big != plan["primary_routing"]["default"]["model"]
