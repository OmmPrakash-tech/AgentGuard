import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from backend.app.models.action_request import ActionRequest
from backend.app.models.approval import Approval
from backend.app.models.audit_event import AuditEvent
from backend.app.models.execution import Execution
from backend.app.schemas.authorization import AuthorizationRequest
from backend.app.services.action_submission_service import calculate_payload_hash
from backend.app.services.execution_service import (
    ExecutionConflictError,
    reserve_execution,
)


def create_approved_action(db_session, registered_agent):
    request = AuthorizationRequest(
        agent_id=registered_agent.id,
        action_type="send_email",
        target_resource="recipient@example.com",
        payload={
            "recipient": "recipient@example.com",
            "subject": "Execution test",
        },
    )

    payload_hash = calculate_payload_hash(request)

    action = ActionRequest(
        agent_id=registered_agent.id,
        action_type=request.action_type,
        target_resource=request.target_resource,
        payload=request.payload,
        payload_hash=payload_hash,
        status="approved",
    )

    db_session.add(action)
    db_session.flush()

    approval = Approval(
        action_request_id=action.id,
        payload_hash=payload_hash,
        status="approved",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
    )

    db_session.add(approval)
    db_session.flush()

    return approval, action


def test_execution_reservation_consumes_approval(
    db_session,
    registered_agent,
):
    approval, action = create_approved_action(
        db_session,
        registered_agent,
    )

    result = reserve_execution(
        db_session,
        approval.id,
        "execution-key-001",
        "dummy",
    )

    db_session.flush()

    assert result["status"] == "pending"
    assert result["reused"] is False

    assert approval.consumed_at is not None
    assert action.status == "execution_pending"

    execution = db_session.get(
        Execution,
        result["execution_id"],
    )

    assert execution is not None
    assert execution.action_request_id == action.id
    assert execution.payload_hash == approval.payload_hash
    assert execution.idempotency_key == "execution-key-001"
    assert execution.provider_name == "dummy"

    events = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.action_request_id == action.id
        )
    ).all()

    assert any(
        event.event_type == "execution_reserved"
        for event in events
    )


def test_same_idempotency_key_returns_existing_execution(
    db_session,
    registered_agent,
):
    approval, action = create_approved_action(
        db_session,
        registered_agent,
    )

    first_result = reserve_execution(
        db_session,
        approval.id,
        "execution-key-002",
        "dummy",
    )

    second_result = reserve_execution(
        db_session,
        approval.id,
        "execution-key-002",
        "other-provider",
    )

    assert first_result["execution_id"] == second_result["execution_id"]
    assert first_result["reused"] is False
    assert second_result["reused"] is True

    execution = db_session.get(
        Execution,
        second_result["execution_id"],
    )
    assert execution is not None
    assert execution.provider_name == "dummy"

    executions = db_session.scalars(
        select(Execution).where(
            Execution.action_request_id == action.id
        )
    ).all()

    assert len(executions) == 1


def test_different_idempotency_key_cannot_reserve_same_action(
    db_session,
    registered_agent,
):
    approval, action = create_approved_action(
        db_session,
        registered_agent,
    )

    reserve_execution(
        db_session,
        approval.id,
        "execution-key-003",
        "dummy",
    )

    with pytest.raises(ExecutionConflictError):
        reserve_execution(
            db_session,
            approval.id,
            "different-execution-key",
            "dummy",
        )

    assert action.status == "execution_pending"


def test_expired_approval_cannot_be_reserved(
    db_session,
    registered_agent,
):
    approval, action = create_approved_action(
        db_session,
        registered_agent,
    )

    approval.expires_at = (
        datetime.now(timezone.utc) - timedelta(minutes=1)
    )

    db_session.flush()

    result = reserve_execution(
        db_session,
        approval.id,
        "execution-key-004",
        "dummy",
    )

    assert result["status"] == "expired"
    assert approval.status == "expired"
    assert action.status == "expired"
    assert approval.consumed_at is None

    db_session.commit()

    assert db_session.scalar(
        select(Execution).where(
            Execution.action_request_id == action.id
        )
    ) is None


def test_modified_payload_invalidates_execution_authorization(
    db_session,
    registered_agent,
):
    approval, action = create_approved_action(
        db_session,
        registered_agent,
    )

    action.payload = {
        "recipient": "attacker@example.com",
        "subject": "Modified message",
    }

    db_session.flush()

    result = reserve_execution(
        db_session,
        approval.id,
        "execution-key-005",
        "dummy",
    )

    assert result["status"] == "invalidated"
    assert approval.status == "invalidated"
    assert action.status == "denied"
    assert approval.consumed_at is None

    db_session.commit()

    assert db_session.scalar(
        select(Execution).where(
            Execution.action_request_id == action.id
        )
    ) is None


def test_database_rollback_restores_unconsumed_approval(
    db_session,
    registered_agent,
):
    approval, action = create_approved_action(
        db_session,
        registered_agent,
    )

    approval_id = approval.id
    action_id = action.id

    # Preserve the original test records outside the next savepoint.
    db_session.commit()

    reserve_execution(
        db_session,
        approval_id,
        "execution-key-006",
        "dummy",
    )

    # Simulate a failed execution-reservation transaction.
    db_session.rollback()
    db_session.expire_all()

    refreshed_approval = db_session.get(
        Approval,
        approval_id,
    )

    refreshed_action = db_session.get(
        ActionRequest,
        action_id,
    )

    assert refreshed_approval.status == "approved"
    assert refreshed_approval.consumed_at is None
    assert refreshed_action.status == "approved"

    assert db_session.scalar(
        select(Execution).where(
            Execution.action_request_id == action_id
        )
    ) is None