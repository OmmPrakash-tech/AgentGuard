import uuid

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier

from sqlalchemy import delete, func, select

from backend.app.database.connection import SessionLocal
from backend.app.models.agent import Agent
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


def create_committed_approved_action():
    with SessionLocal() as db:
        agent = Agent(
            name=f"Concurrency Test Agent {uuid.uuid4()}",
            is_active=True,
        )

        db.add(agent)
        db.flush()

        request = AuthorizationRequest(
            agent_id=agent.id,
            action_type="send_email",
            target_resource="recipient@example.com",
            payload={
                "recipient": "recipient@example.com",
                "subject": "Concurrency test",
            },
        )

        payload_hash = calculate_payload_hash(request)

        action = ActionRequest(
            agent_id=agent.id,
            action_type=request.action_type,
            target_resource=request.target_resource,
            payload=request.payload,
            payload_hash=payload_hash,
            status="approved",
        )

        db.add(action)
        db.flush()

        approval = Approval(
            action_request_id=action.id,
            payload_hash=payload_hash,
            status="approved",
            expires_at=datetime.now(timezone.utc)
            + timedelta(minutes=15),
        )

        db.add(approval)
        db.flush()

        agent_id = agent.id
        action_id = action.id
        approval_id = approval.id

        db.commit()

        return agent_id, action_id, approval_id


def cleanup_test_records(agent_id, action_id, approval_id):
    with SessionLocal() as db:
        db.execute(
            delete(AuditEvent).where(
                AuditEvent.action_request_id == action_id
            )
        )

        db.execute(
            delete(Execution).where(
                Execution.action_request_id == action_id
            )
        )

        db.execute(
            delete(Approval).where(
                Approval.id == approval_id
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


def attempt_reservation(approval_id, idempotency_key, barrier):
    with SessionLocal() as db:
        # Release both requests at approximately the same time.
        barrier.wait(timeout=10)

        try:
            result = reserve_execution(
                db=db,
                approval_id=approval_id,
                idempotency_key=idempotency_key,
                provider_name="dummy",
            )

            db.commit()

            return {
                "outcome": "reserved",
                "result": result,
            }

        except ExecutionConflictError:
            db.rollback()

            return {
                "outcome": "conflict",
                "result": None,
            }

        except Exception:
            db.rollback()
            raise


def run_concurrent_reservations(approval_id, keys):
    barrier = Barrier(2)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(
                attempt_reservation,
                approval_id,
                key,
                barrier,
            )
            for key in keys
        ]

        return [
            future.result(timeout=20)
            for future in futures
        ]


def test_concurrent_same_key_creates_one_execution():
    agent_id, action_id, approval_id = (
        create_committed_approved_action()
    )

    try:
        outcomes = run_concurrent_reservations(
            approval_id,
            ["concurrent-same-key", "concurrent-same-key"],
        )

        assert all(
            outcome["outcome"] == "reserved"
            for outcome in outcomes
        )

        execution_ids = {
            outcome["result"]["execution_id"]
            for outcome in outcomes
        }

        assert len(execution_ids) == 1

        reused_values = sorted(
            outcome["result"]["reused"]
            for outcome in outcomes
        )

        assert reused_values == [False, True]

        with SessionLocal() as db:
            execution_count = db.scalar(
                select(func.count())
                .select_from(Execution)
                .where(
                    Execution.action_request_id == action_id
                )
            )

            approval = db.get(Approval, approval_id)

            assert execution_count == 1
            assert approval.consumed_at is not None

    finally:
        cleanup_test_records(
            agent_id,
            action_id,
            approval_id,
        )


def test_concurrent_different_keys_allow_only_one_reservation():
    agent_id, action_id, approval_id = (
        create_committed_approved_action()
    )

    try:
        outcomes = run_concurrent_reservations(
            approval_id,
            ["concurrent-key-A", "concurrent-key-B"],
        )

        reserved = [
            outcome for outcome in outcomes
            if outcome["outcome"] == "reserved"
        ]

        conflicts = [
            outcome for outcome in outcomes
            if outcome["outcome"] == "conflict"
        ]

        assert len(reserved) == 1
        assert len(conflicts) == 1

        with SessionLocal() as db:
            execution_count = db.scalar(
                select(func.count())
                .select_from(Execution)
                .where(
                    Execution.action_request_id == action_id
                )
            )

            assert execution_count == 1

    finally:
        cleanup_test_records(
            agent_id,
            action_id,
            approval_id,
        )