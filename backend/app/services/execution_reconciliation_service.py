
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.action_request import ActionRequest
from backend.app.models.audit_event import AuditEvent
from backend.app.models.execution import Execution
from backend.app.models.execution_status import ExecutionStatus


class ReconciliationError(Exception):
    pass


class ProviderOutcome(str, Enum):
    SUCCEEDED = "succeeded"
    NOT_EXECUTED = "not_executed"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ProviderReconciliationResult:
    outcome: ProviderOutcome
    idempotency_key: str
    payload_hash: str
    definitive: bool
    safe_to_retry: bool = False
    provider_reference: str | None = None
    result_summary: str | None = None
    evidence_summary: str | None = None


def reconcile_unknown_execution(
    db: Session,
    execution_id: UUID,
    provider_result: ProviderReconciliationResult,
    retry_delay_seconds: int = 60,
) -> Execution:
    """
    Reconcile an execution whose external outcome is uncertain.

    SUCCEEDED:
        Mark execution as succeeded.

    NOT_EXECUTED:
        Retry only when the provider definitively confirms
        non-execution and explicitly confirms safe retry.

    UNKNOWN:
        Keep execution unresolved.

    The caller must commit the transaction.
    """

    if retry_delay_seconds < 0:
        raise ReconciliationError(
            "Retry delay cannot be negative"
        )

    execution = db.scalar(
        select(Execution)
        .where(Execution.id == execution_id)
        .with_for_update()
    )

    if execution is None:
        raise ReconciliationError("Execution not found")

    if execution.status != ExecutionStatus.UNKNOWN_OUTCOME.value:
        raise ReconciliationError(
            "Only unknown_outcome executions can be reconciled"
        )

    if (
        provider_result.idempotency_key
        != execution.idempotency_key
    ):
        raise ReconciliationError(
            "Provider idempotency key does not match execution"
        )

    if provider_result.payload_hash != execution.payload_hash:
        raise ReconciliationError(
            "Provider payload hash does not match execution"
        )

    try:
        outcome = ProviderOutcome(provider_result.outcome)
    except (ValueError, TypeError):
        raise ReconciliationError("Invalid provider outcome")

    action = db.scalar(
        select(ActionRequest)
        .where(ActionRequest.id == execution.action_request_id)
        .with_for_update()
    )

    if action is None:
        raise ReconciliationError(
            "Associated action request not found"
        )

    now = datetime.now(timezone.utc)

    if not provider_result.definitive:
        outcome = ProviderOutcome.UNKNOWN

    if outcome == ProviderOutcome.SUCCEEDED:
        execution.status = ExecutionStatus.SUCCEEDED.value
        execution.result_summary = (
            provider_result.result_summary
            or "Provider confirmed successful execution."
        )
        execution.provider_reference = (
            provider_result.provider_reference
            or execution.provider_reference
        )
        execution.completed_at = now
        execution.failure_type = None
        execution.error_message = None
        execution.next_retry_at = None

        event_type = "execution_reconciled_succeeded"

    elif outcome == ProviderOutcome.NOT_EXECUTED:
        if not provider_result.safe_to_retry:
            outcome = ProviderOutcome.UNKNOWN
        else:
            execution.status = ExecutionStatus.RETRY_WAIT.value
            execution.result_summary = None
            execution.failure_type = None
            execution.error_message = None
            execution.completed_at = None
            execution.next_retry_at = (
                now + timedelta(seconds=retry_delay_seconds)
            )

            event_type = "execution_reconciled_not_executed"

    if outcome == ProviderOutcome.UNKNOWN:
        execution.status = ExecutionStatus.UNKNOWN_OUTCOME.value
        execution.failure_type = "uncertain"
        execution.error_message = (
            "Provider could not establish a safe execution outcome."
        )
        execution.next_retry_at = None

        if provider_result.provider_reference:
            execution.provider_reference = (
                provider_result.provider_reference
            )

        event_type = "execution_reconciliation_unresolved"

    execution.claimed_by = None
    execution.claimed_at = None
    execution.lease_expires_at = None

    db.add(
        AuditEvent(
            action_request_id=execution.action_request_id,
            event_type=event_type,
            details={
                "execution_id": str(execution.id),
                "outcome": outcome.value,
                "provider_reference": (
                    provider_result.provider_reference
                ),
                "idempotency_key": execution.idempotency_key,
                "payload_hash": execution.payload_hash,
                "definitive": provider_result.definitive,
                "safe_to_retry": provider_result.safe_to_retry,
                "evidence_summary": (
                    provider_result.evidence_summary
                ),
            },
        )
    )

    db.flush()

    return execution
