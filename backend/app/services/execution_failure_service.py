
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.execution import Execution
from backend.app.models.execution_status import (
    ExecutionStatus,
    FailureType,
)


class ExecutionFailureError(Exception):
    pass


def fail_execution(
    db: Session,
    execution_id: UUID,
    worker_id: str,
    failure_type: FailureType,
    error_message: str,
    retry_delay_seconds: int = 60,
    *,
    expected_attempt_count: int,
) -> Execution:
    """
    Record an execution failure.

    RETRYABLE -> retry_wait
    PERMANENT -> failed
    UNCERTAIN -> unknown_outcome

    The caller must commit the transaction.
    """

    if not worker_id or not worker_id.strip():
        raise ExecutionFailureError("Worker ID cannot be empty")

    if not error_message or not error_message.strip():
        raise ExecutionFailureError("Error message cannot be empty")

    if retry_delay_seconds < 0:
        raise ExecutionFailureError(
            "Retry delay cannot be negative"
        )

    try:
        failure_type = FailureType(failure_type)
    except (ValueError, TypeError):
        raise ExecutionFailureError("Invalid failure type")

    execution = db.scalar(
        select(Execution)
        .where(Execution.id == execution_id)
        .with_for_update()
    )

    if execution is None:
        raise ExecutionFailureError("Execution not found")

    if execution.status != ExecutionStatus.RUNNING.value:
        raise ExecutionFailureError(
            "Only running executions can be failed"
        )

    if execution.claimed_by != worker_id:
        raise ExecutionFailureError(
            "Worker does not own this execution"
        )

    now = datetime.now(timezone.utc)

    if execution.attempt_count != expected_attempt_count:
        raise ExecutionFailureError(
            "Worker claim is stale"
        )

    if (
        execution.lease_expires_at is None
        or execution.lease_expires_at <= now
    ):
        raise ExecutionFailureError(
            "Worker lease has expired"
        )

    execution.failure_type = failure_type.value
    execution.error_message = error_message
    execution.result_summary = None

    execution.claimed_by = None
    execution.claimed_at = None
    execution.lease_expires_at = None

    if failure_type == FailureType.RETRYABLE:
        execution.status = ExecutionStatus.RETRY_WAIT.value
        execution.next_retry_at = (
            now + timedelta(seconds=retry_delay_seconds)
        )
        execution.completed_at = None

    elif failure_type == FailureType.PERMANENT:
        execution.status = ExecutionStatus.FAILED.value
        execution.next_retry_at = None
        execution.completed_at = now

    else:
        execution.status = ExecutionStatus.UNKNOWN_OUTCOME.value
        execution.next_retry_at = None
        execution.completed_at = now

    db.flush()

    return execution
