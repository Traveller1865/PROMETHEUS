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
  * Cancellation: the request has a hard client timeout, never longer than the objective's remaining wall budget,
    and is aborted on emergency stop, operator pause/cancel or critical memory pressure. Closing the connection
    makes llama-server abandon the generation (measured in the P-000 benchmark, see docs/results).
  * Authentication: the API key is read from a private file. Only its path is configuration; the key itself is
    never put in routing, describe(), transcripts, errors or prompts.
  * No truncation: the rendered prompt is counted by the server first, and a request that does not fit the context
    together with its output allowance is refused (kind="context_overflow").
  * Provenance: every request/response pair (or request/error pair) is written to
    `<transcript_dir>/<id>.json` with the model identity the server reported.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import os
import socket
import stat
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from .base import ModelError, ModelProvider, ModelRequest, ModelResponse, ModelUsage, estimate_tokens
from .resources import ResourceGuard, ResourceLimits

ABORT_POLL_S = 1.0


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
                 transcript_dir: str | Path | None = None, api_key_file: str | Path | None = None,
                 resource_limits: dict | None = None, guard: ResourceGuard | None = None,
                 check_context: bool = False):
        url = urlparse(base_url)
        if url.scheme != "http" or not _is_loopback(url.hostname):
            raise ValueError(f"llamacpp provider is localhost-only; refusing base_url {base_url!r}")
        self.model = model                  # label, e.g. "P-000"; the server-reported file is recorded too
        self.base_url = base_url.rstrip("/")
        self._host, self._port = url.hostname, url.port or 80
        self.timeout, self.max_tokens, self.seed, self.think = timeout, max_tokens, seed, think
        self.transcripts = Path(transcript_dir) if transcript_dir else default_transcript_dir()
        self.api_key_file = Path(api_key_file).expanduser() if api_key_file else None
        # resource_limits={} uses the default limits; None (the default) means no guard.
        self.guard = guard or (ResourceGuard(ResourceLimits(**resource_limits)) if resource_limits is not None else None)
        self.check_context = check_context
        self._seq = 0

    # ------------------------------------------------------------------ http
    def _auth(self) -> dict:
        if self.api_key_file is None:
            return {}
        try:
            mode = self.api_key_file.stat().st_mode
            key = self.api_key_file.read_text().strip()
        except OSError as exc:
            raise ModelError(f"API key file not readable: {self.api_key_file}", kind="unauthorized") from exc
        if mode & (stat.S_IRWXG | stat.S_IRWXO):
            raise ModelError(f"API key file must be private (chmod 600): {self.api_key_file}", kind="unauthorized")
        return {"Authorization": f"Bearer {key}"}

    def _request(self, path: str, body: dict | None = None, timeout: float | None = None,
                 abort: Callable[[], str | None] | None = None) -> dict:
        timeout = timeout or self.timeout
        headers = {"Content-Type": "application/json", **self._auth()}
        conn = http.client.HTTPConnection(self._host, self._port, timeout=timeout)
        done, aborted = threading.Event(), []

        def close() -> None:
            try:
                conn.sock.shutdown(socket.SHUT_RDWR)
            except (OSError, AttributeError):
                pass

        def watch() -> None:
            end = time.monotonic() + timeout     # a hard limit: the socket timeout alone is per read
            while not done.wait(ABORT_POLL_S):
                reason = abort() if abort else None
                if not reason and time.monotonic() > end:
                    reason = "timeout"
                if reason:
                    aborted.append(reason)
                    close()
                    return

        watcher = threading.Thread(target=watch, daemon=True)
        try:
            conn.connect()
            watcher.start()
            conn.request("POST" if body is not None else "GET", path,
                         json.dumps(body).encode() if body is not None else None, headers)
            resp = conn.getresponse()
            raw = resp.read()
            if aborted:
                raise OSError("aborted")
            if resp.status == 401:
                raise ModelError("llama-server rejected the API key (HTTP 401)", kind="unauthorized")
            if resp.status >= 400:
                raise ModelError(f"llama-server HTTP {resp.status}: {raw.decode(errors='replace')[:500]}")
            return json.loads(raw)
        except (OSError, http.client.HTTPException) as exc:
            if isinstance(exc, TimeoutError) or aborted == ["timeout"]:
                raise ModelError(f"llama-server request timed out after {timeout:.0f}s; "
                                 f"connection closed (generation abandoned)", kind="timeout") from exc
            if aborted:
                kind = "resource_limited" if aborted[0].startswith("critical:") else "cancelled"
                raise ModelError(f"inference aborted: {aborted[0]}", kind=kind) from exc
            raise ModelError(f"llama-server unavailable at {self.base_url}: {exc}", kind="unavailable") from exc
        except ValueError as exc:
            raise ModelError(f"llama-server returned non-JSON: {exc}") from exc
        finally:
            done.set()
            conn.close()

    # ------------------------------------------------------------- preflight
    def _preflight(self, body: dict, max_tokens: int) -> dict:
        """Count the prompt exactly as the server will see it (chat template included). Never truncates."""
        rendered = self._request("/apply-template", {k: body[k] for k in ("messages", "chat_template_kwargs")},
                                 timeout=30)["prompt"]
        n = len(self._request("/tokenize", {"content": rendered, "add_special": True}, timeout=30)["tokens"])
        n_ctx = self._request("/props", timeout=10)["default_generation_settings"]["n_ctx"]
        if n + max_tokens > n_ctx:
            raise ModelError(f"request needs {n} prompt + {max_tokens} output tokens but the context is {n_ctx}; "
                             f"nothing was truncated or sent", kind="context_overflow")
        return {"prompt_tokens": n, "max_tokens": max_tokens, "n_ctx": n_ctx}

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
        max_tokens = min(self.max_tokens, request.max_tokens or self.max_tokens)
        body = {
            "messages": [{"role": "system", "content": request.system},
                         {"role": "user", "content": request.prompt}],
            "temperature": request.temperature,
            "seed": self.seed,
            "max_tokens": max_tokens,
            "stream": False,
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": request.purpose, "schema": request.json_schema,
                                                "strict": True}},
            "chat_template_kwargs": {"enable_thinking": bool(self.think)},
        }
        if request.stop:
            body["stop"] = request.stop
        record = {"id": rid, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  "provider": self.name, "label": self.model, "base_url": self.base_url,
                  "purpose": request.purpose, "system": request.system, "prompt": request.prompt,
                  "json_schema": request.json_schema, "temperature": request.temperature,
                  "seed": self.seed, "max_tokens": max_tokens, "think": self.think}
        t0 = time.monotonic()
        try:
            if request.deadline_s is not None and request.deadline_s <= 0:
                raise ModelError("no wall-clock budget left for this request", kind="timeout")
            if self.guard:
                problem, waited, smp = self.guard.wait_until_ok(request.abort_check)
                record["resources"] = {**smp.as_dict(), "deferred_s": waited}
                if problem:
                    raise ModelError(f"inference deferred: {problem}", kind="resource_limited")
            if self.check_context:
                record["preflight"] = self._preflight(body, max_tokens)
            left = self.timeout if request.deadline_s is None else \
                min(self.timeout, request.deadline_s - (time.monotonic() - t0))
            if left <= 0:
                raise ModelError("wall-clock budget used up while deferred", kind="timeout")

            def abort() -> str | None:
                return (request.abort_check() if request.abort_check else None) or \
                    (self.guard.critical() if self.guard else None)
            data = self._request("/v1/chat/completions", body, timeout=left, abort=abort)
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
            warnings.append(f"response cut off at max_tokens={max_tokens}")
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
                "max_tokens": self.max_tokens, "transcript_dir": str(self.transcripts),
                "authenticated": self.api_key_file is not None, "resource_guard": self.guard is not None}
