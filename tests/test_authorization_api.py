
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.database.connection import engine, get_db
from backend.app.main import app
from backend.app.models.agent import Agent
from backend.app.services.policy_engine import (
    Decision,
    PolicyRule,
    PolicySet,
)
from backend.app.services.policy_repository import create_policy


@pytest.fixture
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


@pytest.fixture
def active_policy(db_session):
    policy = PolicySet(
        name="test-policy",
        default_decision=Decision.DENY,
        rules=[
            PolicyRule(
                action_type="read_email",
                decision=Decision.ALLOW,
            ),
            PolicyRule(
                action_type="send_email",
                decision=Decision.REQUIRE_APPROVAL,
            ),
        ],
    )

    create_policy(db_session, policy)
    db_session.flush()
    return policy


def test_read_email_returns_allow(
    client,
    registered_agent,
    active_policy,
):
    response = client.post(
        "/authorization/evaluate/test-policy",
        json={
            "agent_id": str(registered_agent.id),
            "action_type": "read_email",
            "target_resource": "inbox",
        },
    )

    assert response.status_code == 200
    assert response.json()["decision"] == "allow"


def test_send_email_requires_approval(
    client,
    registered_agent,
    active_policy,
):
    response = client.post(
        "/authorization/evaluate/test-policy",
        json={
            "agent_id": str(registered_agent.id),
            "action_type": "send_email",
            "target_resource": "recipient@example.com",
        },
    )

    assert response.status_code == 200
    assert response.json()["decision"] == "require_approval"


def test_unknown_agent_is_denied(client, active_policy):
    response = client.post(
        "/authorization/evaluate/test-policy",
        json={
            "agent_id": str(uuid.uuid4()),
            "action_type": "read_email",
            "target_resource": "inbox",
        },
    )

    assert response.status_code == 200
    assert response.json()["decision"] == "deny"


def test_missing_policy_is_denied(client, registered_agent):
    response = client.post(
        "/authorization/evaluate/nonexistent-policy",
        json={
            "agent_id": str(registered_agent.id),
            "action_type": "read_email",
            "target_resource": "inbox",
        },
    )

    assert response.status_code == 200
    assert response.json()["decision"] == "deny"


def test_unknown_action_is_denied(
    client,
    registered_agent,
    active_policy,
):
    response = client.post(
        "/authorization/evaluate/test-policy",
        json={
            "agent_id": str(registered_agent.id),
            "action_type": "transfer_money",
            "target_resource": "bank-account",
        },
    )

    assert response.status_code == 200
    assert response.json()["decision"] == "deny"
