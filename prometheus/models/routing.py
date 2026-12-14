"""Per-role model routing: different models for different cognitive responsibilities.

Routing spec (JSON, stored in system_state 'model_routing' or passed explicitly):

    {"default": {"provider": "ollama", "model": "qwen2.5:7b", "num_ctx": 16384},
     "roles": {"plan":            {"provider": "ollama", "model": "qwen2.5-coder:7b"},
               "reflect_failure": {"provider": "ollama", "model": "qwen2.5-coder:7b"},
               "critique":        {"provider": "ollama", "model": "qwen2.5:3b"}}}

Roles are the cognitive purposes: understand, plan, critique, reflect_failure, lessons,
propose_improvement. Unlisted roles use "default". Every model call records the provider
and model that actually served it.
"""

from __future__ import annotations

from typing import Any

from .base import ModelProvider, ModelRequest, ModelResponse

ROLES = ("understand", "plan", "critique", "reflect_failure", "lessons", "propose_improvement")


def provider_from_spec(spec: dict[str, Any], defaults: dict[str, Any] | None = None) -> ModelProvider:
    from .llamacpp import LlamaCppProvider
    from .mock import MockProvider
    from .ollama import OllamaProvider
    from .supervised import SupervisedProvider
    spec = {**(defaults or {}), **spec}
    kind = spec.get("provider", "mock")
    if kind == "mock":
        return MockProvider()
    if kind == "ollama":
        if not spec.get("model"):
            raise ValueError("ollama provider requires a model name")
        opts = {k: spec[k] for k in ("num_ctx", "num_predict", "seed", "keep_alive", "think", "timeout")
                if k in spec}
        return OllamaProvider(spec["model"], spec.get("base_url", "http://127.0.0.1:11434"), **opts)
    if kind == "llamacpp":
        if not spec.get("model"):
            raise ValueError("llamacpp provider requires a model label (e.g. P-000)")
        opts = {k: spec[k] for k in ("base_url", "timeout", "max_tokens", "seed", "think", "transcript_dir",
                                  "api_key_file", "resource_limits", "check_context")
                if k in spec}
        return LlamaCppProvider(spec["model"], **opts)
    if kind == "supervised":
        opts = {k: spec[k] for k in ("bridge_dir", "timeout", "isolation") if k in spec}
        return SupervisedProvider(spec.get("model", "unassigned-responder"), **opts)
    raise ValueError(f"unknown model provider '{kind}'")


def validate_routing(routing: dict[str, Any]) -> dict[str, Any]:
    if "default" not in routing:
        raise ValueError("routing requires a 'default' entry")
    unknown = set(routing.get("roles", {})) - set(ROLES)
    if unknown:
        raise ValueError(f"unknown roles: {sorted(unknown)}; valid: {ROLES}")
    provider_from_spec(routing["default"])
    for spec in routing.get("roles", {}).values():
        provider_from_spec(spec, routing["default"] if spec.get("provider") == routing["default"].get("provider") else None)
    return routing


class RoutedProvider(ModelProvider):
    name = "routed"

    def __init__(self, routing: dict[str, Any]):
        self.routing = validate_routing(routing)
        self._default = provider_from_spec(routing["default"])
        self._roles: dict[str, ModelProvider] = {}
        for role, spec in routing.get("roles", {}).items():
            base = routing["default"] if spec.get("provider", routing["default"].get("provider")) == \
                routing["default"].get("provider") else {}
            self._roles[role] = provider_from_spec(spec, base)
        self.model = self._default.model

    def for_role(self, role: str) -> ModelProvider:
        return self._roles.get(role, self._default)

    def generate(self, request: ModelRequest) -> ModelResponse:
        return self.for_role(request.purpose).generate(request)

    def describe(self) -> dict:
        return {"provider": self._default.name, "model": self._default.model, "routing": self.routing,
                "roles": {r: self.for_role(r).describe() for r in ROLES}}
