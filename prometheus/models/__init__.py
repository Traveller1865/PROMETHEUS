"""Model-provider abstraction."""

from .base import ModelError, ModelProvider, ModelRequest, ModelResponse, ModelUsage
from .llamacpp import LlamaCppProvider
from .mock import MockProvider
from .ollama import OllamaProvider
from .supervised import SupervisedProvider
from .routing import ROLES, RoutedProvider, provider_from_spec, validate_routing


def make_provider(name: str, *, ollama_model: str = "llama3.1:8b",
                  ollama_url: str = "http://127.0.0.1:11434") -> ModelProvider:
    if name == "mock":
        return MockProvider()
    if name == "ollama":
        return OllamaProvider(ollama_model, ollama_url)
    if name == "supervised":
        return SupervisedProvider()
    raise ValueError(f"unknown model provider '{name}'")


def make_from_routing(routing: dict) -> ModelProvider:
    """A single-model routing collapses to that provider; otherwise a RoutedProvider."""
    if not routing.get("roles"):
        return provider_from_spec(routing["default"])
    return RoutedProvider(routing)


__all__ = ["ROLES", "RoutedProvider", "make_from_routing", "provider_from_spec", "validate_routing",
           "ModelError", "ModelProvider", "ModelRequest", "ModelResponse", "ModelUsage", "MockProvider", "LlamaCppProvider",
           "OllamaProvider", "SupervisedProvider", "make_provider"]
