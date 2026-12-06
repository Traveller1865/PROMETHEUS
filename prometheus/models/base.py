"""Model-provider abstraction. No business logic depends on a specific provider.

A provider turns a ModelRequest into raw JSON text. The cognitive engine - not the
provider - validates that text against the requested Pydantic schema.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel


class ModelRequest(BaseModel):
    purpose: str                 # understand | plan | critique | reflect_failure | lessons | propose_improvement
    system: str
    prompt: str
    context: dict[str, Any] = {}  # structured facts also rendered into the prompt
    json_schema: dict[str, Any]
    temperature: float = 0.0


class ModelUsage(BaseModel):
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    warnings: list[str] = []   # e.g. suspected context truncation


class ModelResponse(BaseModel):
    content: str
    usage: ModelUsage


class ModelError(Exception):
    """Provider failure. `kind` distinguishes environment problems from model behaviour."""

    def __init__(self, message: str, kind: str = "provider_error"):
        super().__init__(message)
        self.kind = kind  # unavailable | model_not_found | timeout | provider_error


class ModelProvider(ABC):
    name: str = "abstract"
    model: str = ""

    @abstractmethod
    def generate(self, request: ModelRequest) -> ModelResponse: ...

    def describe(self) -> dict:
        return {"provider": self.name, "model": self.model}


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)
