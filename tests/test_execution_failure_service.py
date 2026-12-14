import uuid
from datetime import datetime, timedelta, timezone

import pytest

from backend.app.models.execution import Execution
from backend.app.models.execution_status import (
    ExecutionStatus,
    FailureType,
)
from backend.app.services.execution_failure_service import (
    ExecutionFailureError,
    fail_execution,
)


def create_running_execution(db_session, registered_agent):
    from backend.app.models.action_request import ActionRequest

    action = ActionRequest(
        agent_id=registered_agent.id,
        action_type="send_email",
        target_resource="recipient@example.com",
        payload={"subject": "Failure test"},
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


def test_retryable_failure_schedules_retry(
    db_session, registered_agent
):
    execution = create_running_execution(
        db_session, registered_agent
    )
    before_failure = datetime.now(timezone.utc)

    failed = fail_execution(
        db=db_session,
        execution_id=execution.id,
        worker_id="worker-1",
        failure_type=FailureType.RETRYABLE,
        error_message="Temporary provider error",
        retry_delay_seconds=60,
        expected_attempt_count=1,
    )

    assert failed.status == ExecutionStatus.RETRY_WAIT.value
    assert failed.failure_type == FailureType.RETRYABLE.value
    assert failed.error_message == "Temporary provider error"
    assert failed.next_retry_at >= before_failure + timedelta(
        seconds=60
    )
    assert failed.completed_at is None
    assert failed.claimed_by is None
    assert failed.claimed_at is None
    assert failed.lease_expires_at is None


def test_permanent_failure_marks_execution_failed(
    db_session, registered_agent
):
    execution = create_running_execution(
        db_session, registered_agent
    )

    failed = fail_execution(
        db=db_session,
        execution_id=execution.id,
        worker_id="worker-1",
        failure_type=FailureType.PERMANENT,
        error_message="Invalid recipient",
        expected_attempt_count=1,
    )

    assert failed.status == ExecutionStatus.FAILED.value
    assert failed.failure_type == FailureType.PERMANENT.value
    assert failed.error_message == "Invalid recipient"
    assert failed.next_retry_at is None
    assert failed.completed_at is not None


def test_uncertain_failure_marks_unknown_outcome(
    db_session, registered_agent
):
    execution = create_running_execution(
        db_session, registered_agent
    )

    failed = fail_execution(
        db=db_session,
        execution_id=execution.id,
        worker_id="worker-1",
        failure_type=FailureType.UNCERTAIN,
        error_message="Provider response was lost",
        expected_attempt_count=1,
    )

    assert failed.status == ExecutionStatus.UNKNOWN_OUTCOME.value
    assert failed.failure_type == FailureType.UNCERTAIN.value
    assert failed.error_message == "Provider response was lost"
    assert failed.next_retry_at is None
    assert failed.completed_at is not None


def test_wrong_worker_cannot_report_failure(
    db_session, registered_agent
):
    execution = create_running_execution(
        db_session, registered_agent
    )

    with pytest.raises(ExecutionFailureError):
        fail_execution(
            db=db_session,
            execution_id=execution.id,
            worker_id="worker-2",
            failure_type=FailureType.PERMANENT,
            error_message="Worker does not own execution",
            expected_attempt_count=1,
        )


def test_non_running_execution_cannot_be_failed(
    db_session, registered_agent
):
    execution = create_running_execution(
        db_session, registered_agent
    )
    execution.status = ExecutionStatus.PENDING.value
    db_session.flush()

    with pytest.raises(ExecutionFailureError):
        fail_execution(
            db=db_session,
            execution_id=execution.id,
            worker_id="worker-1",
            failure_type=FailureType.PERMANENT,
            error_message="Execution is no longer running",
            expected_attempt_count=1,
        )


def test_empty_error_message_is_rejected(
    db_session, registered_agent
):
    execution = create_running_execution(
        db_session, registered_agent
    )

    with pytest.raises(ExecutionFailureError):
        fail_execution(
            db=db_session,
            execution_id=execution.id,
            worker_id="worker-1",
            failure_type=FailureType.PERMANENT,
            error_message=" ",
            expected_attempt_count=1,
        )