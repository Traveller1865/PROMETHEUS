"""Ollama provider (local inference) via the /api/chat endpoint.

Contract details that matter for reliability with real models:
  * `format` = the JSON schema of the expected response (Ollama structured outputs).
  * `options.num_ctx` is ALWAYS set explicitly. Ollama's default context window is small
    (2k-4k tokens depending on version) and truncates long prompts silently; PROMETHEUS
    prompts (tool schemas, memories, capabilities) routinely exceed that.
  * `options.temperature` 0 and a fixed `seed` for reproducibility.
  * Truncation is detected heuristically (prompt_eval_count far below our estimate) and
    reported as a usage warning so it shows up in benchmark attribution.
  * Errors are classified: unavailable (server down), model_not_found (not pulled), timeout.

Status: contract-tested against a fake Ollama server (tests/unit/test_ollama_contract.py).
Not executed against a real Ollama instance in the development environment (blocked network).
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from .base import ModelError, ModelProvider, ModelRequest, ModelResponse, ModelUsage, estimate_tokens


class OllamaProvider(ModelProvider):
    name = "ollama"

    def __init__(self, model: str, base_url: str = "http://127.0.0.1:11434", timeout: int = 600,
                 num_ctx: int = 16384, num_predict: int = 4096, seed: int = 42, keep_alive: str = "30m",
                 think: bool | None = None, retries: int = 2):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.num_ctx, self.num_predict, self.seed = num_ctx, num_predict, seed
        self.keep_alive, self.think, self.retries = keep_alive, think, retries

    def _post(self, path: str, body: dict) -> dict:
        req = urllib.request.Request(f"{self.base_url}{path}", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return json.loads(resp.read())
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode(errors="replace")[:500]
                if exc.code == 404 or "not found" in detail.lower():
                    raise ModelError(f"model '{self.model}' is not available in Ollama "
                                     f"(run: ollama pull {self.model}): {detail}", kind="model_not_found") from exc
                last = ModelError(f"ollama HTTP {exc.code}: {detail}")
            except (TimeoutError, urllib.error.URLError) as exc:
                reason = getattr(exc, "reason", exc)
                if isinstance(exc, TimeoutError) or isinstance(reason, TimeoutError) or "timed out" in str(reason):
                    raise ModelError(f"ollama request timed out after {self.timeout}s", kind="timeout") from exc
                last = ModelError(f"ollama unavailable at {self.base_url}: {reason}", kind="unavailable")
            if attempt < self.retries:
                time.sleep(min(2 ** attempt, 5))
        raise last  # type: ignore[misc]

    def generate(self, request: ModelRequest) -> ModelResponse:
        body = {
            "model": self.model,
            "stream": False,
            "format": request.json_schema,
            "keep_alive": self.keep_alive,
            "options": {"temperature": request.temperature, "seed": self.seed, "num_ctx": self.num_ctx,
                        "num_predict": self.num_predict},
            "messages": [{"role": "system", "content": request.system},
                         {"role": "user", "content": request.prompt}],
        }
        if self.think is not None:
            body["think"] = self.think
        t0 = time.monotonic()
        data = self._post("/api/chat", body)
        content = (data.get("message") or {}).get("content", "")
        estimate = estimate_tokens(request.system + request.prompt)
        prompt_tokens = data.get("prompt_eval_count") or estimate
        warnings = []
        if estimate > self.num_ctx:
            warnings.append(f"prompt (~{estimate} tokens) exceeds num_ctx={self.num_ctx}; truncated")
        elif data.get("prompt_eval_count") and data["prompt_eval_count"] < 0.5 * estimate and estimate > 1500:
            warnings.append(f"possible context truncation: evaluated {data['prompt_eval_count']} of ~{estimate} tokens")
        if data.get("done_reason") == "length":
            warnings.append(f"response cut off at num_predict={self.num_predict}")
        return ModelResponse(content=content, usage=ModelUsage(
            provider=self.name, model=self.model, prompt_tokens=prompt_tokens,
            completion_tokens=data.get("eval_count") or estimate_tokens(content),
            latency_ms=int((time.monotonic() - t0) * 1000), warnings=warnings))

    def available(self) -> bool:
        try:
            with urllib.request.urlopen(f"{self.base_url}/api/tags", timeout=3) as resp:
                return resp.status == 200
        except Exception:
            return False

    def installed_models(self) -> list[str]:
        with urllib.request.urlopen(f"{self.base_url}/api/tags", timeout=5) as resp:
            return [m["name"] for m in json.loads(resp.read()).get("models", [])]

    def describe(self) -> dict:
        return {"provider": self.name, "model": self.model, "num_ctx": self.num_ctx, "base_url": self.base_url}
