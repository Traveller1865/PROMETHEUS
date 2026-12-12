"""llama.cpp provider contract: localhost-only, schema sent, transcripts, error kinds, no fallback."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from prometheus.models import ModelError, ModelRequest, provider_from_spec
from prometheus.models.llamacpp import LlamaCppProvider
from prometheus.models.resources import ResourceGuard, ResourceLimits, Sample


def _req():
    return ModelRequest(purpose="understand", system="sys", prompt="do x",
                        json_schema={"type": "object", "properties": {"a": {"type": "integer"}}})


class _Fake:
    def __init__(self, reply=None, delay=0.0, status=200, routes=None):
        self.reply, self.delay, self.status, self.routes = reply, delay, status, routes or {}
        self.bodies, self.headers, self.paths = [], [], []

    def __enter__(self):
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                fake.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                fake.headers.append(dict(self.headers))
                fake.paths.append(self.path)
                time.sleep(fake.delay)
                out = json.dumps(fake.routes.get(self.path, fake.reply)).encode()
                try:
                    self.send_response(fake.status)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(out)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def do_GET(self):
                fake.paths.append(self.path)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(fake.routes.get(self.path, {})).encode())

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        return self

    def __exit__(self, *a):
        self.srv.shutdown()


OK = {"model": "Qwen3.5-4B-Q4_K_M.gguf",
      "choices": [{"message": {"content": '{"a": 1}'}, "finish_reason": "stop"}],
      "usage": {"prompt_tokens": 12, "completion_tokens": 5}}


@pytest.mark.parametrize("url", ["http://10.0.0.5:8080", "https://api.example.com", "http://0.0.0.0:8080"])
def test_refuses_non_loopback(url, tmp_path):
    with pytest.raises(ValueError, match="localhost-only"):
        LlamaCppProvider("P-000", base_url=url, transcript_dir=tmp_path)


def test_roundtrip_sends_schema_and_writes_transcript(tmp_path):
    with _Fake(OK) as f:
        p = LlamaCppProvider("P-000", base_url=f.url, transcript_dir=tmp_path)
        resp = p.generate(_req())
    body = f.bodies[0]
    assert body["response_format"]["json_schema"]["schema"] == _req().json_schema
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert json.loads(resp.content) == {"a": 1}
    assert resp.usage.provider == "llamacpp" and "Qwen3.5-4B-Q4_K_M.gguf" in resp.usage.model
    assert resp.usage.prompt_tokens == 12
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 1
    rec = json.loads(files[0].read_text())
    assert rec["prompt"] == "do x" and rec["response"]["content"] == '{"a": 1}'
    assert any(files[0].stem in w for w in resp.usage.warnings)


def test_length_cutoff_is_warned(tmp_path):
    reply = {**OK, "choices": [{"message": {"content": '{"a"'}, "finish_reason": "length"}]}
    with _Fake(reply) as f:
        resp = LlamaCppProvider("P-000", base_url=f.url, transcript_dir=tmp_path).generate(_req())
    assert any("cut off" in w for w in resp.usage.warnings)


def test_unavailable_is_classified_and_recorded(tmp_path):
    p = LlamaCppProvider("P-000", base_url="http://127.0.0.1:9", transcript_dir=tmp_path)
    with pytest.raises(ModelError) as e:
        p.generate(_req())
    assert e.value.kind == "unavailable"
    rec = json.loads(next(tmp_path.glob("*.json")).read_text())
    assert rec["error"]["kind"] == "unavailable"


def test_timeout_is_classified(tmp_path):
    with _Fake(OK, delay=2.0) as f:
        p = LlamaCppProvider("P-000", base_url=f.url, timeout=1, transcript_dir=tmp_path)
        with pytest.raises(ModelError) as e:
            p.generate(_req())
    assert e.value.kind == "timeout"


def test_http_error_is_provider_error(tmp_path):
    with _Fake({"error": "boom"}, status=500) as f:
        with pytest.raises(ModelError) as e:
            LlamaCppProvider("P-000", base_url=f.url, transcript_dir=tmp_path).generate(_req())
    assert e.value.kind == "provider_error"


def test_routing_builds_llamacpp_and_never_falls_back(tmp_path):
    p = provider_from_spec({"provider": "llamacpp", "model": "P-000", "base_url": "http://127.0.0.1:9",
                            "transcript_dir": str(tmp_path)})
    assert isinstance(p, LlamaCppProvider)
    with pytest.raises(ModelError):
        p.generate(_req())
    with pytest.raises(ValueError):
        provider_from_spec({"provider": "llamacpp", "model": "P-000", "base_url": "http://203.0.113.1:8080"})


# ------------------------------------------------------------ Directive 007: key, limits, cancellation, context
def _key(tmp_path, mode=0o600):
    k = tmp_path / "api.key"
    k.write_text("s3cret-test-value\n")
    k.chmod(mode)
    return k


def test_api_key_is_sent_but_never_recorded(tmp_path):
    with _Fake(OK) as f:
        p = LlamaCppProvider("P-000", base_url=f.url, transcript_dir=tmp_path / "t", api_key_file=_key(tmp_path))
        resp = p.generate(_req())
    assert f.headers[0]["Authorization"] == "Bearer s3cret-test-value"
    recorded = next((tmp_path / "t").glob("*.json")).read_text() + json.dumps(p.describe()) + resp.model_dump_json()
    assert "s3cret-test-value" not in recorded and "s3cret" not in json.dumps(f.bodies)


def test_key_file_must_be_private(tmp_path):
    p = LlamaCppProvider("P-000", base_url="http://127.0.0.1:9", transcript_dir=tmp_path / "t",
                         api_key_file=_key(tmp_path, 0o644))
    with pytest.raises(ModelError) as e:
        p.generate(_req())
    assert e.value.kind == "unauthorized" and "s3cret" not in str(e.value)


def test_rejected_key_is_unauthorized(tmp_path):
    with _Fake({"error": "no"}, status=401) as f, pytest.raises(ModelError) as e:
        LlamaCppProvider("P-000", base_url=f.url, transcript_dir=tmp_path).generate(_req())
    assert e.value.kind == "unauthorized"


def test_abort_check_cancels_a_running_request(tmp_path):
    t0 = time.monotonic()
    with _Fake(OK, delay=6.0) as f, pytest.raises(ModelError) as e:
        LlamaCppProvider("P-000", base_url=f.url, transcript_dir=tmp_path).generate(
            _req().model_copy(update={"abort_check": lambda: "emergency stop"}))
    assert e.value.kind == "cancelled" and time.monotonic() - t0 < 5


def test_deadline_bounds_the_request(tmp_path):
    with _Fake(OK, delay=4.0) as f, pytest.raises(ModelError) as e:
        LlamaCppProvider("P-000", base_url=f.url, timeout=60, transcript_dir=tmp_path).generate(
            _req().model_copy(update={"deadline_s": 1.0}))
    assert e.value.kind == "timeout"


def test_resource_guard_defers_then_refuses(tmp_path):
    slept = []
    low = Sample(5, 100.0, 100)
    guard = ResourceGuard(ResourceLimits(defer_seconds=20, poll_seconds=10), lambda: low, slept.append)
    with _Fake(OK) as f, pytest.raises(ModelError) as e:
        LlamaCppProvider("P-000", base_url=f.url, transcript_dir=tmp_path, guard=guard).generate(_req())
    assert e.value.kind == "resource_limited" and slept == [10, 10] and f.bodies == []


def test_resource_guard_continues_after_recovery():
    samples = iter([Sample(5, 0, 100), Sample(60, 0, 100)])
    problem, waited, _ = ResourceGuard(ResourceLimits(), lambda: next(samples), lambda s: None).wait_until_ok()
    assert problem is None and waited == 10


def test_unreadable_measurements_do_not_block():
    assert ResourceGuard().breach(Sample(None, None, None)) is None


def test_context_overflow_is_refused_not_truncated(tmp_path):
    routes = {"/apply-template": {"prompt": "p"}, "/tokenize": {"tokens": list(range(900))},
              "/props": {"default_generation_settings": {"n_ctx": 1000}}}
    with _Fake(OK, routes=routes) as f, pytest.raises(ModelError) as e:
        LlamaCppProvider("P-000", base_url=f.url, transcript_dir=tmp_path, max_tokens=200,
                         check_context=True).generate(_req())
    assert e.value.kind == "context_overflow" and "/v1/chat/completions" not in f.paths


def test_low_battery_defers_and_aborts_but_mains_power_does_not():
    """Regression: a run on battery drained the Mac to 4% and macOS forced it to sleep mid-objective."""
    at = lambda pct: ResourceGuard(sampler=lambda: Sample(60, 0, 100, pct))  # noqa: E731
    assert "battery" in at(15).breach(Sample(60, 0, 100, 15)) and at(15).critical() is None
    assert "battery" in at(6).critical()
    assert at(None).breach(Sample(60, 0, 100, None)) is None and at(None).critical() is None
