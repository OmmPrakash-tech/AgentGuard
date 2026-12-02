
import uuid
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
from backend.app.services.policy_engine import (
    Decision,
    PolicyRule,
    PolicySet,
)
from backend.app.services.policy_repository import create_policy


POLICY_NAME = "approval-workflow-test-policy"

APPROVER_HEADERS = {
    "X-AgentGuard-Approver-Key": "test-approver-secret"
}


@pytest.fixture
def approval_client(db_session, monkeypatch):
    monkeypatch.setattr(
        settings,
        "approver_api_key",
        "test-approver-secret",
    )
    monkeypatch.setattr(
        settings,
        "approver_identity",
        "test-human",
    )

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


@pytest.fixture
def approval_policy(db_session):
    policy = PolicySet(
        name=POLICY_NAME,
        default_decision=Decision.DENY,
        rules=[
            PolicyRule(
                action_type="send_email",
                decision=Decision.REQUIRE_APPROVAL,
            )
        ],
    )

    create_policy(db_session, policy)
    db_session.flush()

    return policy


def create_pending_approval(
    approval_client,
    registered_agent,
):
    response = approval_client.post(
        f"/authorization/requests/{POLICY_NAME}",
        json={
            "agent_id": str(registered_agent.id),
            "action_type": "send_email",
            "target_resource": "recipient@example.com",
            "payload": {
                "recipient": "recipient@example.com",
                "subject": "Test email",
            },
        },
    )

    assert response.status_code == 200

    return response.json()


def test_approval_can_be_retrieved(
    approval_client,
    registered_agent,
    approval_policy,
):
    result = create_pending_approval(
        approval_client,
        registered_agent,
    )

    response = approval_client.get(
    f"/authorization/approvals/{result['approval_id']}",
    headers=APPROVER_HEADERS,
)

    assert response.status_code == 200
    assert response.json()["status"] == "pending"
    assert response.json()["action_type"] == "send_email"
    assert response.json()["payload_hash"] == result["payload_hash"]


def test_approval_succeeds_and_records_audit(
    approval_client,
    registered_agent,
    approval_policy,
    db_session,
):
    result = create_pending_approval(
        approval_client,
        registered_agent,
    )

    response = approval_client.post(
        f"/authorization/approvals/{result['approval_id']}/approve",
        headers=APPROVER_HEADERS,
    )

    assert response.status_code == 200
    assert response.json()["status"] == "approved"
    assert response.json()["approved_by"] == "test-human"

    approval = db_session.get(
        Approval,
        uuid.UUID(result["approval_id"]),
    )
    action = db_session.get(
        ActionRequest,
        uuid.UUID(result["action_request_id"]),
    )

    assert approval.status == "approved"
    assert approval.approved_at is not None
    assert approval.consumed_at is None
    assert action.status == "approved"

    events = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.action_request_id == action.id
        )
    ).all()

    assert any(
        event.event_type == "approval_approved"
        for event in events
    )


def test_approval_can_be_rejected(
    approval_client,
    registered_agent,
    approval_policy,
    db_session,
):
    result = create_pending_approval(
        approval_client,
        registered_agent,
    )

    response = approval_client.post(
        f"/authorization/approvals/{result['approval_id']}/reject",
        headers=APPROVER_HEADERS,
    )

    assert response.status_code == 200
    assert response.json()["status"] == "rejected"

    approval = db_session.get(
        Approval,
        uuid.UUID(result["approval_id"]),
    )
    action = db_session.get(
        ActionRequest,
        uuid.UUID(result["action_request_id"]),
    )

    assert approval.status == "rejected"
    assert action.status == "rejected"

    events = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.action_request_id == action.id
        )
    ).all()

    assert any(
        event.event_type == "approval_rejected"
        for event in events
    )


def test_duplicate_approval_is_rejected(
    approval_client,
    registered_agent,
    approval_policy,
):
    result = create_pending_approval(
        approval_client,
        registered_agent,
    )

    url = (
        f"/authorization/approvals/"
        f"{result['approval_id']}/approve"
    )

    first_response = approval_client.post(
        url,
        headers=APPROVER_HEADERS,
    )

    second_response = approval_client.post(
        url,
        headers=APPROVER_HEADERS,
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 409


def test_expired_approval_cannot_be_approved(
    approval_client,
    registered_agent,
    approval_policy,
    db_session,
):
    result = create_pending_approval(
        approval_client,
        registered_agent,
    )

    approval = db_session.get(
        Approval,
        uuid.UUID(result["approval_id"]),
    )

    approval.expires_at = (
        datetime.now(timezone.utc) - timedelta(minutes=1)
    )
    db_session.flush()

    response = approval_client.post(
        f"/authorization/approvals/{result['approval_id']}/approve",
        headers=APPROVER_HEADERS,
    )

    assert response.status_code == 409

    assert approval.status == "expired"

    action = db_session.get(
        ActionRequest,
        uuid.UUID(result["action_request_id"]),
    )

    assert action.status == "expired"


def test_modified_payload_invalidates_approval(
    approval_client,
    registered_agent,
    approval_policy,
    db_session,
):
    result = create_pending_approval(
        approval_client,
        registered_agent,
    )

    action = db_session.get(
        ActionRequest,
        uuid.UUID(result["action_request_id"]),
    )

    action.payload = {
        "recipient": "attacker@example.com",
        "subject": "Modified email",
    }
    db_session.flush()

    response = approval_client.post(
        f"/authorization/approvals/{result['approval_id']}/approve",
        headers=APPROVER_HEADERS,
    )

    assert response.status_code == 409

    approval = db_session.get(
        Approval,
        uuid.UUID(result["approval_id"]),
    )

    assert approval.status == "invalidated"
    assert action.status == "denied"


def test_approval_rejects_missing_credentials(
    approval_client,
    registered_agent,
    approval_policy,
):
    result = create_pending_approval(
        approval_client,
        registered_agent,
    )

    response = approval_client.post(
        f"/authorization/approvals/{result['approval_id']}/approve",
    )

    assert response.status_code == 401


def test_approval_rejects_invalid_credentials(
    approval_client,
    registered_agent,
    approval_policy,
):
    result = create_pending_approval(
        approval_client,
        registered_agent,
    )

    response = approval_client.post(
        f"/authorization/approvals/{result['approval_id']}/approve",
        headers={
            "X-AgentGuard-Approver-Key": "wrong-secret",
        },
    )

    assert response.status_code == 401


def test_approval_retrieval_rejects_missing_credentials(
    approval_client,
    registered_agent,
    approval_policy,
):
    result = create_pending_approval(
        approval_client,
        registered_agent,
    )

    response = approval_client.get(
        f"/authorization/approvals/{result['approval_id']}",
    )

    assert response.status_code == 401


def test_approval_retrieval_rejects_invalid_credentials(
    approval_client,
    registered_agent,
    approval_policy,
):
    result = create_pending_approval(
        approval_client,
        registered_agent,
    )

    response = approval_client.get(
        f"/authorization/approvals/{result['approval_id']}",
        headers={
            "X-AgentGuard-Approver-Key": "wrong-secret",
        },
    )

    assert response.status_code == 401