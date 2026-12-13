
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.execution import Execution
from backend.app.models.execution_status import (
    ExecutionStatus,
    FailureType,
)


class ExecutionRecoveryError(Exception):
    pass


def recover_expired_executions(
    db: Session,
    limit: int = 100,
) -> list[Execution]:
    """
    Move executions with expired worker leases to unknown_outcome.

    Expired leases are treated as uncertain because the external
    action may have completed before the worker stopped responding.

    The caller must commit the transaction.
    """

    if limit <= 0:
        raise ExecutionRecoveryError(
            "Recovery limit must be positive"
        )

    now = datetime.now(timezone.utc)

    expired_executions = db.scalars(
        select(Execution)
        .where(
            Execution.status == ExecutionStatus.RUNNING.value,
            Execution.lease_expires_at.is_not(None),
            Execution.lease_expires_at <= now,
        )
        .order_by(Execution.lease_expires_at.asc())
        .with_for_update(skip_locked=True)
        .limit(limit)
    ).all()

    for execution in expired_executions:
        execution.status = ExecutionStatus.UNKNOWN_OUTCOME.value
        execution.failure_type = FailureType.UNCERTAIN.value
        execution.error_message = (
            "Worker lease expired. External action outcome "
            "requires reconciliation."
        )

        execution.claimed_by = None
        execution.claimed_at = None
        execution.lease_expires_at = None
        execution.next_retry_at = None
        execution.completed_at = now

    db.flush()

    return expired_executions
