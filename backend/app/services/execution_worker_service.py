
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.execution import Execution
from backend.app.models.execution_status import ExecutionStatus


class ExecutionClaimError(Exception):
    pass


def claim_next_execution(
    db: Session,
    worker_id: str,
    lease_seconds: int = 60,
) -> Execution | None:
    """
    Atomically claim one eligible execution.

    Returns the claimed execution or None if no work is available.

    The caller must commit the transaction after a successful claim.
    """

    if not worker_id or not worker_id.strip():
        raise ExecutionClaimError("Worker ID cannot be empty")

    if len(worker_id) > 128:
        raise ExecutionClaimError("Worker ID is too long")

    if lease_seconds <= 0:
        raise ExecutionClaimError("Lease duration must be positive")

    now = datetime.now(timezone.utc)
    lease_expires_at = now + timedelta(seconds=lease_seconds)

    eligible_execution = db.scalar(
        select(Execution)
        .where(
            Execution.status.in_(
                [
                    ExecutionStatus.PENDING.value,
                    ExecutionStatus.RETRY_WAIT.value,
                ]
            ),
            (
                (Execution.next_retry_at.is_(None))
                | (Execution.next_retry_at <= now)
            ),
        )
        .order_by(Execution.created_at.asc())
        .with_for_update(skip_locked=True)
        .limit(1)
    )

    if eligible_execution is None:
        return None

    eligible_execution.status = ExecutionStatus.RUNNING.value
    eligible_execution.claimed_by = worker_id
    eligible_execution.claimed_at = now
    eligible_execution.lease_expires_at = lease_expires_at
    eligible_execution.attempt_count += 1
    eligible_execution.next_retry_at = None

    db.flush()

    return eligible_execution
