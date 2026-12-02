
import pytest

from sqlalchemy.orm import Session

from backend.app.database.connection import engine
from backend.app.services.policy_engine import (
    Decision,
    PolicyRule,
    PolicySet,
)
from backend.app.services.policy_repository import (
    create_policy,
    deactivate_policy,
    get_active_policy,
)


@pytest.fixture
def db_session():
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection)

    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


def make_policy() -> PolicySet:
    return PolicySet(
        name="repository-test-policy",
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


def test_create_and_load_policy(db_session):
    policy = make_policy()

    create_policy(db_session, policy)
    db_session.flush()

    loaded = get_active_policy(
        db_session,
        "repository-test-policy",
    )

    assert loaded is not None
    assert loaded.name == policy.name
    assert loaded.default_decision == Decision.DENY
    assert len(loaded.rules) == 2


def test_new_policy_deactivates_previous_version(db_session):
    first = create_policy(db_session, make_policy())
    db_session.flush()

    second = create_policy(db_session, make_policy())
    db_session.flush()

    assert first.is_active is False
    assert second.is_active is True

    loaded = get_active_policy(
        db_session,
        "repository-test-policy",
    )

    assert loaded is not None
    assert len(loaded.rules) == 2


def test_missing_policy_returns_none(db_session):
    result = get_active_policy(
        db_session,
        "nonexistent-policy",
    )

    assert result is None


def test_deactivate_policy(db_session):
    record = create_policy(db_session, make_policy())
    db_session.flush()

    result = deactivate_policy(db_session, record.id)

    assert result is True
    assert get_active_policy(
        db_session,
        "repository-test-policy",
    ) is None


def test_deactivate_nonexistent_policy(db_session):
    import uuid

    result = deactivate_policy(db_session, uuid.uuid4())

    assert result is False
