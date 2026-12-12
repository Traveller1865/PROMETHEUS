"""llama.cpp provider: local inference through a native `llama-server` on this machine.

Contract:
  * Localhost only. A base_url whose host is not a loopback address is refused at construction,
    so this provider can never become a route to an external model API.
  * Structured output: the response JSON schema is sent as `response_format` (llama.cpp turns it
    into a grammar). The cognitive engine still validates the text against the Pydantic schema;
    the grammar is a help, not the authority.
  * Thinking is OFF by default (`think=False` -> chat_template_kwargs.enable_thinking=false).
  * No fallback. If the server is down, slow or answers badly, a ModelError is raised and the
    objective escalates; nothing silently routes to another provider.
  * Cancellation: the request has a hard client timeout. Closing the connection makes llama-server
    abandon the generation (measured in the P-000 benchmark, see docs/results).
  * Provenance: every request/response pair (or request/error pair) is written to
    `<transcript_dir>/<id>.json` with the model identity the server reported.
"""

from __future__ import annotations

import ipaddress
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from .base import ModelError, ModelProvider, ModelRequest, ModelResponse, ModelUsage, estimate_tokens


def _is_loopback(host: str | None) -> bool:
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def default_transcript_dir() -> Path:
    from ..config import Settings
    return Settings().home / "transcripts"


class LlamaCppProvider(ModelProvider):
    name = "llamacpp"

    def __init__(self, model: str, base_url: str = "http://127.0.0.1:8080", timeout: int = 900,
                 max_tokens: int = 4096, seed: int = 42, think: bool = False,
                 transcript_dir: str | Path | None = None):
        host = urlparse(base_url).hostname
        if not _is_loopback(host):
            raise ValueError(f"llamacpp provider is localhost-only; refusing base_url {base_url!r}")
        self.model = model                  # label, e.g. "P-000"; the server-reported file is recorded too
        self.base_url = base_url.rstrip("/")
        self.timeout, self.max_tokens, self.seed, self.think = timeout, max_tokens, seed, think
        self.transcripts = Path(transcript_dir) if transcript_dir else default_transcript_dir()
        self._seq = 0

    # ------------------------------------------------------------------ http
    def _request(self, path: str, body: dict | None = None, timeout: float | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"{self.base_url}{path}", data=data,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:500]
            raise ModelError(f"llama-server HTTP {exc.code}: {detail}") from exc
        except (TimeoutError, urllib.error.URLError) as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(exc, TimeoutError) or isinstance(reason, TimeoutError) or "timed out" in str(reason):
                raise ModelError(f"llama-server request timed out after {timeout or self.timeout}s; "
                                 f"connection closed (generation abandoned)", kind="timeout") from exc
            raise ModelError(f"llama-server unavailable at {self.base_url}: {reason}", kind="unavailable") from exc
        except ValueError as exc:
            raise ModelError(f"llama-server returned non-JSON: {exc}") from exc

    def served_model(self) -> str | None:
        try:
            data = self._request("/v1/models", timeout=5)
            return (data.get("data") or [{}])[0].get("id")
        except ModelError:
            return None

    def available(self) -> bool:
        try:
            return self._request("/health", timeout=3).get("status") == "ok"
        except ModelError:
            return False

    # ------------------------------------------------------------ transcripts
    def _new_id(self, purpose: str) -> str:
        self._seq += 1
        return f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}_{os.getpid()}_{self._seq:03d}_{purpose}"

    def _write_transcript(self, rid: str, record: dict) -> None:
        self.transcripts.mkdir(parents=True, exist_ok=True)
        path = self.transcripts / f"{rid}.json"
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(record, indent=1))
        os.replace(tmp, path)

    # -------------------------------------------------------------- generate
    def generate(self, request: ModelRequest) -> ModelResponse:
        rid = self._new_id(request.purpose)
        body = {
            "messages": [{"role": "system", "content": request.system},
                         {"role": "user", "content": request.prompt}],
            "temperature": request.temperature,
            "seed": self.seed,
            "max_tokens": self.max_tokens,
            "stream": False,
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": request.purpose, "schema": request.json_schema,
                                                "strict": True}},
            "chat_template_kwargs": {"enable_thinking": bool(self.think)},
        }
        record = {"id": rid, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  "provider": self.name, "label": self.model, "base_url": self.base_url,
                  "purpose": request.purpose, "system": request.system, "prompt": request.prompt,
                  "json_schema": request.json_schema, "temperature": request.temperature,
                  "seed": self.seed, "max_tokens": self.max_tokens, "think": self.think}
        t0 = time.monotonic()
        try:
            data = self._request("/v1/chat/completions", body)
        except ModelError as exc:
            record.update(error={"kind": exc.kind, "message": str(exc)},
                          latency_ms=int((time.monotonic() - t0) * 1000))
            self._write_transcript(rid, record)
            raise
        latency = int((time.monotonic() - t0) * 1000)
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        content = msg.get("content") or ""
        usage = data.get("usage") or {}
        served = data.get("model")
        warnings = []
        if choice.get("finish_reason") == "length":
            warnings.append(f"response cut off at max_tokens={self.max_tokens}")
        if msg.get("reasoning_content"):
            warnings.append(f"model produced {len(msg['reasoning_content'])} chars of reasoning")
        record.update(response={"content": content, "reasoning_content": msg.get("reasoning_content"),
                                "finish_reason": choice.get("finish_reason"), "served_model": served,
                                "usage": usage, "timings": data.get("timings")},
                      latency_ms=latency, transcript_warnings=warnings)
        self._write_transcript(rid, record)
        return ModelResponse(content=content, usage=ModelUsage(
            provider=self.name, model=f"{self.model} ({served})" if served else self.model,
            prompt_tokens=usage.get("prompt_tokens") or estimate_tokens(request.system + request.prompt),
            completion_tokens=usage.get("completion_tokens") or estimate_tokens(content),
            latency_ms=latency, warnings=warnings + [f"transcript {rid}"]))

    def describe(self) -> dict:
        return {"provider": self.name, "model": self.model, "base_url": self.base_url, "think": self.think,
                "max_tokens": self.max_tokens, "transcript_dir": str(self.transcripts)}
