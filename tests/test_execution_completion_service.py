
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from backend.app.models.execution import Execution
from backend.app.models.execution_status import ExecutionStatus
from backend.app.services.execution_completion_service import (
    ExecutionCompletionError,
    complete_execution,
)


def create_running_execution(db_session, registered_agent):
    from backend.app.models.action_request import ActionRequest

    action = ActionRequest(
        agent_id=registered_agent.id,
        action_type="send_email",
        target_resource="recipient@example.com",
        payload={"subject": "Completion test"},
        payload_hash="a" * 64,
        status="approved",
    )

    db_session.add(action)
    db_session.flush()

    execution = Execution(
        action_request_id=action.id,
        payload_hash="a" * 64,
        idempotency_key=str(uuid.uuid4()),
        status=ExecutionStatus.RUNNING.value,
        attempt_count=1,
        claimed_by="worker-1",
        lease_expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )

    db_session.add(execution)
    db_session.flush()

    return execution


def test_running_execution_can_be_completed(
    db_session, registered_agent
):
    execution = create_running_execution(
        db_session, registered_agent
    )

    completed = complete_execution(
        db=db_session,
        execution_id=execution.id,
        worker_id="worker-1",
        result_summary="Email sent successfully",
        provider_reference="provider-123",
        expected_attempt_count=1,
    )

    assert completed.status == ExecutionStatus.SUCCEEDED.value
    assert completed.result_summary == "Email sent successfully"
    assert completed.provider_reference == "provider-123"
    assert completed.completed_at is not None
    assert completed.claimed_by is None
    assert completed.claimed_at is None
    assert completed.lease_expires_at is None


def test_wrong_worker_cannot_complete_execution(
    db_session, registered_agent
):
    execution = create_running_execution(
        db_session, registered_agent
    )

    with pytest.raises(ExecutionCompletionError):
        complete_execution(
            db=db_session,
            execution_id=execution.id,
            worker_id="worker-2",
            expected_attempt_count=1,
        )


def test_non_running_execution_cannot_be_completed(
    db_session, registered_agent
):
    execution = create_running_execution(
        db_session, registered_agent
    )

    execution.status = ExecutionStatus.PENDING.value
    db_session.flush()

    with pytest.raises(ExecutionCompletionError):
        complete_execution(
            db=db_session,
            execution_id=execution.id,
            worker_id="worker-1",
            expected_attempt_count=1,
        )


def test_missing_execution_cannot_be_completed(db_session):
    with pytest.raises(ExecutionCompletionError):
        complete_execution(
            db=db_session,
            execution_id=uuid.uuid4(),
            worker_id="worker-1",
            expected_attempt_count=1,
        )


def test_empty_worker_id_is_rejected(
    db_session, registered_agent
):
    execution = create_running_execution(
        db_session, registered_agent
    )

    with pytest.raises(ExecutionCompletionError):
        complete_execution(
            db=db_session,
            execution_id=execution.id,
            worker_id=" ",
            expected_attempt_count=1,
        )
