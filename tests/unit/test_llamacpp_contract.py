"""llama.cpp provider contract: localhost-only, schema sent, transcripts, error kinds, no fallback."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from prometheus.models import ModelError, ModelRequest, provider_from_spec
from prometheus.models.llamacpp import LlamaCppProvider


def _req():
    return ModelRequest(purpose="understand", system="sys", prompt="do x",
                        json_schema={"type": "object", "properties": {"a": {"type": "integer"}}})


class _Fake:
    def __init__(self, reply=None, delay=0.0, status=200):
        self.reply, self.delay, self.status, self.bodies = reply, delay, status, []

    def __enter__(self):
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                fake.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                time.sleep(fake.delay)
                out = json.dumps(fake.reply).encode()
                try:
                    self.send_response(fake.status)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(out)
                except (BrokenPipeError, ConnectionResetError):
                    pass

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
