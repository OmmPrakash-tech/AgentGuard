
from datetime import datetime, timedelta, timezone
import uuid

import pytest

from backend.app.models.execution import Execution
from backend.app.models.execution_status import (
    ExecutionStatus,
    FailureType,
)
from backend.app.services.execution_recovery_service import (
    ExecutionRecoveryError,
    recover_expired_executions,
)


def create_execution(
    db_session,
    registered_agent,
    lease_expires_at,
    status=ExecutionStatus.RUNNING.value,
):
    from backend.app.models.action_request import ActionRequest

    action = ActionRequest(
        agent_id=registered_agent.id,
        action_type="send_email",
        target_resource="recipient@example.com",
        payload={"subject": "Recovery test"},
        payload_hash="b" * 64,
        status="approved",
    )

    db_session.add(action)
    db_session.flush()

    execution = Execution(
        action_request_id=action.id,
        payload_hash="b" * 64,
        idempotency_key=str(uuid.uuid4()),
        status=status,
        attempt_count=1,
        claimed_by="worker-1" if status == ExecutionStatus.RUNNING.value else None,
        claimed_at=datetime.now(timezone.utc) if status == ExecutionStatus.RUNNING.value else None,
        lease_expires_at=lease_expires_at,
    )

    db_session.add(execution)
    db_session.flush()

    return execution


def test_expired_lease_moves_execution_to_unknown_outcome(
    db_session, registered_agent
):
    expired_at = datetime.now(timezone.utc) - timedelta(minutes=2)

    execution = create_execution(
        db_session, registered_agent, expired_at
    )

    recovered = recover_expired_executions(db_session)

    assert len(recovered) == 1
    assert recovered[0].id == execution.id
    assert execution.status == ExecutionStatus.UNKNOWN_OUTCOME.value
    assert execution.failure_type == FailureType.UNCERTAIN.value
    assert execution.completed_at is not None
    assert execution.claimed_by is None
    assert execution.claimed_at is None
    assert execution.lease_expires_at is None
    assert execution.next_retry_at is None


def test_unexpired_lease_is_not_recovered(
    db_session, registered_agent
):
    future_expiry = datetime.now(timezone.utc) + timedelta(minutes=5)

    execution = create_execution(
        db_session, registered_agent, future_expiry
    )

    recovered = recover_expired_executions(db_session)

    assert recovered == []
    assert execution.status == ExecutionStatus.RUNNING.value
    assert execution.claimed_by == "worker-1"


def test_non_running_execution_is_not_recovered(
    db_session, registered_agent
):
    execution = create_execution(
        db_session,
        registered_agent,
        datetime.now(timezone.utc) - timedelta(minutes=2),
        status=ExecutionStatus.PENDING.value,
    )

    recovered = recover_expired_executions(db_session)

    assert recovered == []
    assert execution.status == ExecutionStatus.PENDING.value


def test_recovery_limit_is_respected(
    db_session, registered_agent
):
    expired_at = datetime.now(timezone.utc) - timedelta(minutes=2)

    first = create_execution(db_session, registered_agent, expired_at)
    second = create_execution(db_session, registered_agent, expired_at)

    recovered = recover_expired_executions(db_session, limit=1)

    assert len(recovered) == 1
    assert recovered[0].id == first.id
    assert second.status == ExecutionStatus.RUNNING.value


def test_invalid_recovery_limit_is_rejected(db_session):
    with pytest.raises(ExecutionRecoveryError):
        recover_expired_executions(db_session, limit=0)
