
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Any, Mapping
from uuid import UUID


class ProviderOutcome(str, Enum):
    SUCCEEDED = "succeeded"
    NOT_EXECUTED = "not_executed"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ProviderActionRequest:
    """
    Immutable request context passed to an external provider.

    The provider must execute only the action represented by
    this already-authorized request.
    """

    execution_id: UUID
    action_request_id: UUID
    action_type: str
    target_resource: str
    payload: Mapping[str, Any]
    payload_hash: str
    idempotency_key: str


@dataclass(frozen=True)
class ProviderActionResult:
    """
    Normalized outcome returned by a provider adapter.
    """

    outcome: ProviderOutcome
    definitive: bool
    safe_to_retry: bool = False
    provider_reference: str | None = None
    result_summary: str | None = None
    error_message: str | None = None
    evidence_summary: str | None = None

    def __post_init__(self) -> None:
        if self.safe_to_retry and (
            self.outcome != ProviderOutcome.NOT_EXECUTED
            or not self.definitive
        ):
            raise ValueError(
                "Retry is allowed only after definitive "
                "confirmation that the action was not executed."
            )

        if self.outcome == ProviderOutcome.SUCCEEDED and not self.definitive:
            raise ValueError(
                "A non-definitive provider result cannot "
                "be classified as succeeded."
            )


class ProviderAdapter(ABC):
    """
    Common contract for all external service integrations.
    """

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Unique provider identifier."""
        raise NotImplementedError

    @abstractmethod
    def execute(
        self,
        request: ProviderActionRequest,
    ) -> ProviderActionResult:
        """
        Execute an authorized external action.

        Implementations must preserve the supplied payload
        and idempotency context.
        """
        raise NotImplementedError

    @abstractmethod
    def reconcile(
        self,
        request: ProviderActionRequest,
    ) -> ProviderActionResult:
        """
        Investigate an execution whose external outcome
        is uncertain.

        Return UNKNOWN when the provider cannot establish
        a definitive outcome.
        """
        raise NotImplementedError
