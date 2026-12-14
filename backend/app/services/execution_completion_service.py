
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.execution import Execution
from backend.app.models.execution_status import ExecutionStatus


class ExecutionCompletionError(Exception):
    pass


def complete_execution(
    db: Session,
    execution_id: UUID,
    worker_id: str,
    result_summary: str | None = None,
    provider_reference: str | None = None,
    *,
    expected_attempt_count: int,
) -> Execution:
    """
    Mark a running execution as successfully completed.

    Only the worker currently owning the execution may complete it.
    The caller must commit the transaction.
    """

    if not worker_id or not worker_id.strip():
        raise ExecutionCompletionError("Worker ID cannot be empty")

    execution = db.scalar(
        select(Execution)
        .where(Execution.id == execution_id)
        .with_for_update()
    )

    if execution is None:
        raise ExecutionCompletionError("Execution not found")

    if execution.status != ExecutionStatus.RUNNING.value:
        raise ExecutionCompletionError(
            "Only running executions can be completed"
        )

    if execution.claimed_by != worker_id:
        raise ExecutionCompletionError(
            "Worker does not own this execution"
        )

    now = datetime.now(timezone.utc)

    if execution.attempt_count != expected_attempt_count:
        raise ExecutionCompletionError(
            "Worker claim is stale"
        )

    if (
        execution.lease_expires_at is None
        or execution.lease_expires_at <= now
    ):
        raise ExecutionCompletionError(
            "Worker lease has expired"
        )

    execution.status = ExecutionStatus.SUCCEEDED.value
    execution.result_summary = result_summary
    execution.provider_reference = provider_reference
    execution.completed_at = now

    execution.claimed_by = None
    execution.claimed_at = None
    execution.lease_expires_at = None
    execution.next_retry_at = None
    execution.failure_type = None
    execution.error_message = None

    db.flush()

    return execution
