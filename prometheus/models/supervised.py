"""Supervised relay provider: a reasoning engine that answers through files.

STATUS: EXPERIMENTAL (Directive 004B). Provider-neutral by design.

PROMETHEUS writes each cognitive request (system prompt, prompt, response JSON schema) to
`<bridge>/requests/<id>.json` and blocks until a responder writes `<bridge>/responses/<id>.json`.
Anything that can read and write files can be the responder: a person, a local model runner, or
an AI assistant working in the same environment. Nothing here imports, calls or authenticates
with any vendor; no network access is used.

Attribution: the responder names itself in every response ("responder"), and that name is
what gets recorded as the model in model_calls, so the audit trail says who did the reasoning.
The responder only answers the request it was given. Planning, tool execution, memory,
evaluation and learning stay inside PROMETHEUS.

Answer with:  python -m prometheus bridge pending | show <id> | answer <id> <file> --responder NAME
Request/response pairs are archived in `<bridge>/archive/` as evidence.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from .base import ModelError, ModelProvider, ModelRequest, ModelResponse, ModelUsage, estimate_tokens


def default_bridge_dir() -> Path:
    from ..config import Settings
    return Settings().home / "bridge"


def _atomic_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    os.replace(tmp, path)


class SupervisedProvider(ModelProvider):
    name = "supervised"

    def __init__(self, model: str = "unassigned-responder", bridge_dir: str | Path | None = None,
                 timeout: int = 1800, poll_seconds: float = 0.5, isolation: str = "stateful"):
        if isolation not in ("stateful", "stateless"):
            raise ValueError("isolation must be 'stateful' or 'stateless'")
        self.model = model                      # label used until a responder names itself
        self.isolation = isolation              # declared responder condition (see docs/SUPERVISED_REASONING.md)
        self.bridge = Path(bridge_dir) if bridge_dir else default_bridge_dir()
        self.timeout, self.poll = timeout, poll_seconds
        self._seq = 0

    def _new_id(self, purpose: str) -> str:
        self._seq += 1
        return f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}_{os.getpid()}_{self._seq:03d}_{purpose}"

    def generate(self, request: ModelRequest) -> ModelResponse:
        rid = self._new_id(request.purpose)
        req_path, resp_path = self.bridge / "requests" / f"{rid}.json", self.bridge / "responses" / f"{rid}.json"
        record = {"id": rid, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  "purpose": request.purpose, "system": request.system, "prompt": request.prompt,
                  "json_schema": request.json_schema, "temperature": request.temperature,
                  "isolation": self.isolation}
        _atomic_write(req_path, record)
        t0 = time.monotonic()
        while not resp_path.is_file():
            if time.monotonic() - t0 > self.timeout:
                self._archive(rid, req_path, None)
                raise ModelError(f"no supervised response for {rid} within {self.timeout}s", kind="timeout")
            time.sleep(self.poll)
        try:
            resp = json.loads(resp_path.read_text())
        except (OSError, ValueError) as exc:
            raise ModelError(f"unreadable supervised response {rid}: {exc}") from exc
        self._archive(rid, req_path, resp_path)
        content = resp.get("content", "")
        if not isinstance(content, str):
            content = json.dumps(content)
        responder = str(resp.get("responder") or self.model)
        return ModelResponse(content=content, usage=ModelUsage(
            provider=self.name, model=responder,
            prompt_tokens=estimate_tokens(request.system + request.prompt),
            completion_tokens=estimate_tokens(content), latency_ms=int((time.monotonic() - t0) * 1000),
            warnings=["supervised relay: latency includes responder wait time"]))

    def _archive(self, rid: str, req_path: Path, resp_path: Path | None) -> None:
        arch = self.bridge / "archive"
        arch.mkdir(parents=True, exist_ok=True)
        os.replace(req_path, arch / f"{rid}.request.json")
        if resp_path is not None:
            os.replace(resp_path, arch / f"{rid}.response.json")

    def describe(self) -> dict:
        return {"provider": self.name, "model": self.model, "isolation": self.isolation,
                "bridge_dir": str(self.bridge)}


# ------------------------------------------------------------------ responder side
def pending(bridge: Path) -> list[dict]:
    d = bridge / "requests"
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("*.json")):
        try:
            r = json.loads(p.read_text())
        except ValueError:
            continue
        out.append({"id": r["id"], "purpose": r["purpose"], "created_at": r["created_at"]})
    return out


def show(bridge: Path, rid: str) -> dict:
    return json.loads((bridge / "requests" / f"{rid}.json").read_text())


def answer(bridge: Path, rid: str, content: str, responder: str) -> None:
    if not (bridge / "requests" / f"{rid}.json").is_file():
        raise FileNotFoundError(f"no pending request {rid}")
    json.loads(content)  # must at least be JSON; the cognitive engine validates the schema
    if not responder.strip():
        raise ValueError("responder must name itself")
    _atomic_write(bridge / "responses" / f"{rid}.json",
                  {"id": rid, "responder": responder, "content": content,
                   "answered_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
