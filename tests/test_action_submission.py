
import uuid

from sqlalchemy import select

from backend.app.models.action_request import ActionRequest
from backend.app.models.approval import Approval
from backend.app.schemas.authorization import AuthorizationRequest
from backend.app.services.action_submission_service import (
    calculate_payload_hash,
    submit_action,
)
from backend.app.services.policy_engine import (
    Decision,
    PolicyRule,
    PolicySet,
)
from backend.app.services.policy_repository import create_policy


def make_request(agent_id, action_type, payload=None):
    return AuthorizationRequest(
        agent_id=agent_id,
        action_type=action_type,
        target_resource="test-resource",
        payload=payload or {},
    )


def test_payload_hash_changes_when_payload_changes():
    agent_id = uuid.uuid4()

    first = make_request(
        agent_id,
        "send_email",
        {"recipient": "a@example.com"},
    )

    second = make_request(
        agent_id,
        "send_email",
        {"recipient": "b@example.com"},
    )

    assert calculate_payload_hash(first) != calculate_payload_hash(second)


def test_identical_actions_produce_identical_hashes():
    agent_id = uuid.uuid4()

    first = make_request(
        agent_id,
        "send_email",
        {"subject": "Hello", "recipient": "a@example.com"},
    )

    second = make_request(
        agent_id,
        "send_email",
        {"recipient": "a@example.com", "subject": "Hello"},
    )

    assert calculate_payload_hash(first) == calculate_payload_hash(second)


def test_send_email_creates_approval(db_session, registered_agent):
    policy = PolicySet(
        name="submission-test-policy",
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

    request = make_request(
        registered_agent.id,
        "send_email",
        {"recipient": "a@example.com", "subject": "Test"},
    )

    result = submit_action(
        db_session,
        request,
        "submission-test-policy",
    )

    action = db_session.get(ActionRequest, result["action_request_id"])
    approval = db_session.get(Approval, result["approval_id"])

    assert result["decision"] == Decision.REQUIRE_APPROVAL
    assert action.status == "pending_approval"
    assert approval.status == "pending"
    assert approval.payload_hash == action.payload_hash


def test_read_email_does_not_create_approval(db_session, registered_agent):
    policy = PolicySet(
        name="submission-allow-policy",
        rules=[
            PolicyRule(
                action_type="read_email",
                decision=Decision.ALLOW,
            )
        ],
    )
    create_policy(db_session, policy)
    db_session.flush()

    request = make_request(registered_agent.id, "read_email")

    result = submit_action(
        db_session,
        request,
        "submission-allow-policy",
    )

    assert result["decision"] == Decision.ALLOW
    assert result["status"] == "authorized"
    assert result["approval_id"] is None

    approvals = db_session.scalars(
        select(Approval).where(
            Approval.action_request_id == result["action_request_id"]
        )
    ).all()

    assert len(approvals) == 0


def test_unknown_action_is_persisted_as_denied(db_session, registered_agent):
    policy = PolicySet(
        name="submission-deny-policy",
        default_decision=Decision.DENY,
        rules=[],
    )
    create_policy(db_session, policy)
    db_session.flush()

    request = make_request(registered_agent.id, "transfer_money")

    result = submit_action(
        db_session,
        request,
        "submission-deny-policy",
    )

    action = db_session.get(ActionRequest, result["action_request_id"])

    assert result["decision"] == Decision.DENY
    assert action.status == "denied"
    assert result["approval_id"] is None
