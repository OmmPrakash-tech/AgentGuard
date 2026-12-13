
import uuid

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier

import pytest
from sqlalchemy import delete

from backend.app.database.connection import SessionLocal
from backend.app.models.agent import Agent
from backend.app.models.action_request import ActionRequest
from backend.app.models.execution import Execution
from backend.app.models.execution_status import ExecutionStatus
from backend.app.services.execution_worker_service import (
    ExecutionClaimError,
    claim_next_execution,
)


def create_execution(
    db_session,
    registered_agent,
    status=ExecutionStatus.PENDING.value,
    next_retry_at=None,
    attempt_count=0,
):
    action = ActionRequest(
        agent_id=registered_agent.id,
        action_type="send_email",
        target_resource="recipient@example.com",
        payload={
            "recipient": "recipient@example.com",
            "subject": "Worker test",
        },
        payload_hash="a" * 64,
        status="execution_pending",
    )

    db_session.add(action)
    db_session.flush()

    execution = Execution(
        action_request_id=action.id,
        payload_hash="a" * 64,
        idempotency_key=f"worker-test-{uuid.uuid4()}",
        status=status,
        next_retry_at=next_retry_at,
        attempt_count=attempt_count,
    )

    db_session.add(execution)
    db_session.flush()

    return execution


def test_pending_execution_can_be_claimed(
    db_session,
    registered_agent,
):
    execution = create_execution(
        db_session,
        registered_agent,
    )

    claimed = claim_next_execution(
        db=db_session,
        worker_id="worker-01",
        lease_seconds=60,
    )

    assert claimed is not None
    assert claimed.id == execution.id
    assert claimed.status == ExecutionStatus.RUNNING.value
    assert claimed.claimed_by == "worker-01"
    assert claimed.attempt_count == 1
    assert claimed.claimed_at is not None
    assert claimed.lease_expires_at is not None

    assert claimed.lease_expires_at > claimed.claimed_at
    assert claimed.next_retry_at is None


def test_claim_returns_none_when_no_execution_exists(
    db_session,
):
    claimed = claim_next_execution(
        db=db_session,
        worker_id="worker-01",
    )

    assert claimed is None


def test_worker_does_not_claim_future_retry(
    db_session,
    registered_agent,
):
    execution = create_execution(
        db_session,
        registered_agent,
        status=ExecutionStatus.RETRY_WAIT.value,
        next_retry_at=datetime.now(timezone.utc)
        + timedelta(minutes=5),
    )

    claimed = claim_next_execution(
        db=db_session,
        worker_id="worker-01",
    )

    assert claimed is None
    assert execution.status == ExecutionStatus.RETRY_WAIT.value


def test_worker_claims_eligible_retry(
    db_session,
    registered_agent,
):
    execution = create_execution(
        db_session,
        registered_agent,
        status=ExecutionStatus.RETRY_WAIT.value,
        next_retry_at=datetime.now(timezone.utc)
        - timedelta(minutes=1),
        attempt_count=1,
    )

    claimed = claim_next_execution(
        db=db_session,
        worker_id="worker-02",
    )

    assert claimed is not None
    assert claimed.id == execution.id
    assert claimed.status == ExecutionStatus.RUNNING.value
    assert claimed.claimed_by == "worker-02"
    assert claimed.attempt_count == 2
    assert claimed.next_retry_at is None


def test_worker_rejects_empty_worker_id(db_session):
    with pytest.raises(ExecutionClaimError):
        claim_next_execution(
            db=db_session,
            worker_id="",
        )


def test_worker_rejects_invalid_lease_duration(db_session):
    with pytest.raises(ExecutionClaimError):
        claim_next_execution(
            db=db_session,
            worker_id="worker-01",
            lease_seconds=0,
        )


# --------------------------------------------------
# Concurrent worker claiming tests
# --------------------------------------------------

def create_committed_execution():
    with SessionLocal() as db:
        agent = Agent(
            name=f"Worker Concurrency Agent {uuid.uuid4()}",
            is_active=True,
        )

        db.add(agent)
        db.flush()

        action = ActionRequest(
            agent_id=agent.id,
            action_type="send_email",
            target_resource="recipient@example.com",
            payload={
                "recipient": "recipient@example.com",
                "subject": "Concurrency worker test",
            },
            payload_hash="b" * 64,
            status="execution_pending",
        )

        db.add(action)
        db.flush()

        execution = Execution(
            action_request_id=action.id,
            payload_hash="b" * 64,
            idempotency_key=f"worker-concurrency-{uuid.uuid4()}",
            status=ExecutionStatus.PENDING.value,
        )

        db.add(execution)
        db.flush()

        agent_id = agent.id
        action_id = action.id
        execution_id = execution.id

        db.commit()

        return agent_id, action_id, execution_id


def cleanup_committed_execution(
    agent_id,
    action_id,
    execution_id,
):
    with SessionLocal() as db:
        db.execute(
            delete(Execution).where(
                Execution.id == execution_id
            )
        )

        db.execute(
            delete(ActionRequest).where(
                ActionRequest.id == action_id
            )
        )

        db.execute(
            delete(Agent).where(
                Agent.id == agent_id
            )
        )

        db.commit()


def attempt_worker_claim(worker_id, barrier):
    with SessionLocal() as db:
        barrier.wait(timeout=10)

        try:
            execution = claim_next_execution(
                db=db,
                worker_id=worker_id,
                lease_seconds=60,
            )

            execution_id = (
                execution.id if execution is not None else None
            )

            db.commit()

            return execution_id

        except Exception:
            db.rollback()
            raise


def test_two_workers_cannot_claim_same_execution():
    agent_id, action_id, execution_id = (
        create_committed_execution()
    )

    try:
        barrier = Barrier(2)

        with ThreadPoolExecutor(max_workers=2) as executor:
            future_a = executor.submit(
                attempt_worker_claim,
                "worker-A",
                barrier,
            )

            future_b = executor.submit(
                attempt_worker_claim,
                "worker-B",
                barrier,
            )

            results = [
                future_a.result(timeout=20),
                future_b.result(timeout=20),
            ]

        successful_claims = [
            result for result in results
            if result is not None
        ]

        assert len(successful_claims) == 1
        assert successful_claims[0] == execution_id

        with SessionLocal() as db:
            execution = db.get(Execution, execution_id)

            assert execution.status == ExecutionStatus.RUNNING.value
            assert execution.attempt_count == 1
            assert execution.claimed_by in {
                "worker-A",
                "worker-B",
            }

    finally:
        cleanup_committed_execution(
            agent_id,
            action_id,
            execution_id,
        )
