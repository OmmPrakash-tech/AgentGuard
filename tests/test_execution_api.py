from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.core.config import settings
from backend.app.database.connection import get_db
from backend.app.main import app
from backend.app.models.action_request import ActionRequest
from backend.app.models.approval import Approval
from backend.app.models.audit_event import AuditEvent
from backend.app.models.execution import Execution
from backend.app.schemas.authorization import AuthorizationRequest
from backend.app.services.action_submission_service import calculate_payload_hash


EXECUTION_HEADERS = {
    "X-AgentGuard-Execution-Key": "test-execution-secret",
}


@pytest.fixture
def execution_client(db_session, monkeypatch):
    monkeypatch.setattr(
        settings,
        "execution_api_key",
        "test-execution-secret",
    )

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


def create_approved_action(db_session, registered_agent):
    request = AuthorizationRequest(
        agent_id=registered_agent.id,
        action_type="send_email",
        target_resource="recipient@example.com",
        payload={
            "recipient": "recipient@example.com",
            "subject": "Execution API test",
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


def execute_request(
    client,
    approval_id,
    idempotency_key="execution-api-key-001",
    headers=None,
):
    request_headers = {
        **EXECUTION_HEADERS,
        "Idempotency-Key": idempotency_key,
    }

    if headers:
        request_headers.update(headers)

    return client.post(
        f"/authorization/approvals/{approval_id}/execute",
        headers=request_headers,
    )


def test_execution_rejects_missing_credentials(
    execution_client,
    registered_agent,
    db_session,
):
    approval, _ = create_approved_action(
        db_session,
        registered_agent,
    )

    response = execution_client.post(
    f"/authorization/approvals/{approval.id}/execute",
    headers={
        "Idempotency-Key": "missing-credentials-key",
    },
)

    assert response.status_code == 401


def test_execution_rejects_invalid_credentials(
    execution_client,
    registered_agent,
    db_session,
):
    approval, _ = create_approved_action(
        db_session,
        registered_agent,
    )

    response = execute_request(
        execution_client,
        approval.id,
        headers={
            "X-AgentGuard-Execution-Key": "wrong-secret",
        },
    )

    assert response.status_code == 401


def test_execution_reservation_succeeds(
    execution_client,
    registered_agent,
    db_session,
):
    approval, action = create_approved_action(
        db_session,
        registered_agent,
    )

    response = execute_request(
        execution_client,
        approval.id,
    )

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "pending"
    assert data["reused"] is False
    assert data["payload_hash"] == approval.payload_hash

    db_session.refresh(approval)
    db_session.refresh(action)

    assert approval.consumed_at is not None
    assert action.status == "execution_pending"

    execution = db_session.get(
        Execution,
        data["execution_id"],
    )

    assert execution is not None
    assert execution.action_request_id == action.id

    events = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.action_request_id == action.id
        )
    ).all()

    reservation_events = [
        event for event in events
        if event.event_type == "execution_reserved"
    ]

    assert len(reservation_events) == 1
    assert (
        reservation_events[0].details["requested_by"]
        == "trusted-execution-service"
    )


def test_same_idempotency_key_returns_existing_execution(
    execution_client,
    registered_agent,
    db_session,
):
    approval, action = create_approved_action(
        db_session,
        registered_agent,
    )

    first_response = execute_request(
        execution_client,
        approval.id,
        "retry-key-001",
    )

    second_response = execute_request(
        execution_client,
        approval.id,
        "retry-key-001",
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 200

    first_data = first_response.json()
    second_data = second_response.json()

    assert first_data["execution_id"] == second_data["execution_id"]
    assert first_data["reused"] is False
    assert second_data["reused"] is True

    executions = db_session.scalars(
        select(Execution).where(
            Execution.action_request_id == action.id
        )
    ).all()

    assert len(executions) == 1


def test_different_idempotency_key_returns_conflict(
    execution_client,
    registered_agent,
    db_session,
):
    approval, action = create_approved_action(
        db_session,
        registered_agent,
    )

    first_response = execute_request(
        execution_client,
        approval.id,
        "first-key",
    )

    second_response = execute_request(
        execution_client,
        approval.id,
        "second-key",
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 409

    db_session.refresh(action)

    assert action.status == "execution_pending"

    executions = db_session.scalars(
        select(Execution).where(
            Execution.action_request_id == action.id
        )
    ).all()

    assert len(executions) == 1


def test_expired_approval_cannot_be_executed(
    execution_client,
    registered_agent,
    db_session,
):
    approval, action = create_approved_action(
        db_session,
        registered_agent,
    )

    approval.expires_at = (
        datetime.now(timezone.utc) - timedelta(minutes=1)
    )

    db_session.flush()

    response = execute_request(
        execution_client,
        approval.id,
        "expired-key",
    )

    assert response.status_code == 409

    db_session.refresh(approval)
    db_session.refresh(action)

    assert approval.status == "expired"
    assert action.status == "expired"

    execution = db_session.scalar(
        select(Execution).where(
            Execution.action_request_id == action.id
        )
    )

    assert execution is None