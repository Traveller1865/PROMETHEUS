"""Model-provider abstraction."""

from .base import ModelError, ModelProvider, ModelRequest, ModelResponse, ModelUsage
from .mock import MockProvider
from .ollama import OllamaProvider


def make_provider(name: str, *, ollama_model: str = "llama3.1:8b",
                  ollama_url: str = "http://127.0.0.1:11434") -> ModelProvider:
    if name == "mock":
        return MockProvider()
    if name == "ollama":
        return OllamaProvider(ollama_model, ollama_url)
    raise ValueError(f"unknown model provider '{name}'")


__all__ = ["ModelError", "ModelProvider", "ModelRequest", "ModelResponse", "ModelUsage", "MockProvider",
           "OllamaProvider", "make_provider"]
