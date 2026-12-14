
import pytest

from backend.app.providers.base import (
    ProviderAdapter,
    ProviderActionRequest,
    ProviderActionResult,
    ProviderOutcome,
)
from backend.app.providers.registry import (
    ProviderAlreadyRegisteredError,
    ProviderNotFoundError,
    ProviderRegistry,
)


class DummyProvider(ProviderAdapter):
    @property
    def provider_name(self) -> str:
        return "dummy"

    def execute(
        self, request: ProviderActionRequest
    ) -> ProviderActionResult:
        return ProviderActionResult(
            outcome=ProviderOutcome.SUCCEEDED,
            definitive=True,
        )

    def reconcile(
        self, request: ProviderActionRequest
    ) -> ProviderActionResult:
        return ProviderActionResult(
            outcome=ProviderOutcome.UNKNOWN,
            definitive=False,
        )


def test_register_and_get_provider():
    registry = ProviderRegistry()
    provider = DummyProvider()

    registry.register(provider)

    assert registry.get("dummy") is provider
    assert registry.has("dummy")


def test_duplicate_provider_registration_is_rejected():
    registry = ProviderRegistry()

    registry.register(DummyProvider())

    with pytest.raises(ProviderAlreadyRegisteredError):
        registry.register(DummyProvider())


def test_unknown_provider_raises_error():
    registry = ProviderRegistry()

    with pytest.raises(ProviderNotFoundError):
        registry.get("missing")


def test_has_returns_false_for_unknown_provider():
    registry = ProviderRegistry()

    assert registry.has("missing") is False


def test_provider_name_must_be_lowercase():
    registry = ProviderRegistry()

    class InvalidNameProvider(DummyProvider):
        @property
        def provider_name(self) -> str:
            return "Dummy"

    with pytest.raises(ValueError):
        registry.register(InvalidNameProvider())


def test_provider_name_cannot_be_empty():
    registry = ProviderRegistry()

    class EmptyNameProvider(DummyProvider):
        @property
        def provider_name(self) -> str:
            return " "

    with pytest.raises(ValueError):
        registry.register(EmptyNameProvider())

