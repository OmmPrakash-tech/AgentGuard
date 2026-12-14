
from backend.app.providers.base import ProviderAdapter


class ProviderRegistryError(Exception):
    """Base exception for provider registry errors."""


class ProviderAlreadyRegisteredError(ProviderRegistryError):
    """Raised when a provider name is already registered."""


class ProviderNotFoundError(ProviderRegistryError):
    """Raised when a requested provider is not registered."""


class ProviderRegistry:
    """Stores and resolves provider adapters by their provider name."""

    def __init__(self) -> None:
        self._providers: dict[str, ProviderAdapter] = {}

    def register(self, adapter: ProviderAdapter) -> None:
        name = adapter.provider_name

        if not isinstance(name, str) or not name.strip():
            raise ValueError("Provider name must be a non-empty string.")

        if name != name.strip() or name != name.lower():
            raise ValueError(
                "Provider name must be lowercase with no surrounding whitespace."
            )

        if name in self._providers:
            raise ProviderAlreadyRegisteredError(
                f"Provider '{name}' is already registered."
            )

        self._providers[name] = adapter

    def get(self, provider_name: str) -> ProviderAdapter:
        adapter = self._providers.get(provider_name)

        if adapter is None:
            raise ProviderNotFoundError(
                f"Provider '{provider_name}' is not registered."
            )

        return adapter

    def has(self, provider_name: str) -> bool:
        return provider_name in self._providers
