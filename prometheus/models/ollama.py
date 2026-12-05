"""Ollama provider (local inference). Uses /api/chat with a JSON-schema `format`.

Status: implemented; exercised only by an opt-in test (no Ollama in the V0.1 CI environment).
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from .base import ModelError, ModelProvider, ModelRequest, ModelResponse, ModelUsage, estimate_tokens


class OllamaProvider(ModelProvider):
    name = "ollama"

    def __init__(self, model: str, base_url: str = "http://127.0.0.1:11434", timeout: int = 300):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def generate(self, request: ModelRequest) -> ModelResponse:
        body = {
            "model": self.model,
            "stream": False,
            "format": request.json_schema,
            "options": {"temperature": request.temperature},
            "messages": [{"role": "system", "content": request.system},
                         {"role": "user", "content": request.prompt}],
        }
        req = urllib.request.Request(f"{self.base_url}/api/chat", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        t0 = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read())
        except (urllib.error.URLError, TimeoutError) as exc:
            raise ModelError(f"ollama request failed: {exc}") from exc
        content = data.get("message", {}).get("content", "")
        return ModelResponse(content=content, usage=ModelUsage(
            provider=self.name, model=self.model,
            prompt_tokens=data.get("prompt_eval_count") or estimate_tokens(request.system + request.prompt),
            completion_tokens=data.get("eval_count") or estimate_tokens(content),
            latency_ms=int((time.monotonic() - t0) * 1000)))

    def available(self) -> bool:
        try:
            with urllib.request.urlopen(f"{self.base_url}/api/tags", timeout=3) as resp:
                return resp.status == 200
        except Exception:
            return False
