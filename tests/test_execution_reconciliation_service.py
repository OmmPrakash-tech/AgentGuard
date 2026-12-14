
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from backend.app.models.action_request import ActionRequest
from backend.app.models.audit_event import AuditEvent
from backend.app.models.execution import Execution
from backend.app.models.execution_status import ExecutionStatus

from backend.app.services.execution_reconciliation_service import (
    ProviderOutcome,
    ProviderReconciliationResult,
    ReconciliationError,
    reconcile_unknown_execution,
)


def create_unknown_execution(db_session, registered_agent):
    action = ActionRequest(
        agent_id=registered_agent.id,
        action_type="send_email",
        target_resource="test@example.com",
        payload={"subject": "Reconciliation test"},
        payload_hash="a" * 64,
        status="execution_pending",
    )

    db_session.add(action)
    db_session.flush()

    execution = Execution(
        action_request_id=action.id,
        payload_hash="a" * 64,
        idempotency_key=f"test-{uuid.uuid4()}",
        status=ExecutionStatus.UNKNOWN_OUTCOME.value,
        failure_type="uncertain",
        error_message="Worker lease expired",
    )

    db_session.add(execution)
    db_session.flush()

    return execution


def provider_result(execution, outcome, **kwargs):
    values = {
        "outcome": outcome,
        "idempotency_key": execution.idempotency_key,
        "payload_hash": execution.payload_hash,
        "definitive": True,
    }

    values.update(kwargs)

    return ProviderReconciliationResult(**values)


def test_provider_confirms_success(
    db_session, registered_agent
):
    execution = create_unknown_execution(
        db_session, registered_agent
    )

    result = provider_result(
        execution,
        ProviderOutcome.SUCCEEDED,
        provider_reference="gmail-message-123",
        result_summary="Email sent",
    )

    reconciled = reconcile_unknown_execution(
        db_session, execution.id, result
    )

    assert reconciled.status == "succeeded"
    assert reconciled.provider_reference == "gmail-message-123"
    assert reconciled.result_summary == "Email sent"
    assert reconciled.completed_at is not None


def test_confirmed_non_execution_schedules_retry(
    db_session, registered_agent
):
    execution = create_unknown_execution(
        db_session, registered_agent
    )

    result = provider_result(
        execution,
        ProviderOutcome.NOT_EXECUTED,
        safe_to_retry=True,
    )

    reconciled = reconcile_unknown_execution(
        db_session,
        execution.id,
        result,
        retry_delay_seconds=120,
    )

    assert reconciled.status == "retry_wait"
    assert reconciled.next_retry_at is not None
    assert reconciled.next_retry_at > datetime.now(timezone.utc)


def test_non_execution_without_retry_permission_stays_unknown(
    db_session, registered_agent
):
    execution = create_unknown_execution(
        db_session, registered_agent
    )

    result = provider_result(
        execution,
        ProviderOutcome.NOT_EXECUTED,
        safe_to_retry=False,
    )

    reconciled = reconcile_unknown_execution(
        db_session, execution.id, result
    )

    assert reconciled.status == "unknown_outcome"
    assert reconciled.next_retry_at is None


def test_indefinite_provider_result_stays_unknown(
    db_session, registered_agent
):
    execution = create_unknown_execution(
        db_session, registered_agent
    )

    result = provider_result(
        execution,
        ProviderOutcome.SUCCEEDED,
        definitive=False,
    )

    reconciled = reconcile_unknown_execution(
        db_session, execution.id, result
    )

    assert reconciled.status == "unknown_outcome"


def test_unknown_provider_result_stays_unknown(
    db_session, registered_agent
):
    execution = create_unknown_execution(
        db_session, registered_agent
    )

    result = provider_result(
        execution,
        ProviderOutcome.UNKNOWN,
    )

    reconciled = reconcile_unknown_execution(
        db_session, execution.id, result
    )

    assert reconciled.status == "unknown_outcome"


def test_wrong_idempotency_key_is_rejected(
    db_session, registered_agent
):
    execution = create_unknown_execution(
        db_session, registered_agent
    )

    result = provider_result(
        execution,
        ProviderOutcome.SUCCEEDED,
        idempotency_key="wrong-key",
    )

    with pytest.raises(ReconciliationError):
        reconcile_unknown_execution(
            db_session, execution.id, result
        )


def test_wrong_payload_hash_is_rejected(
    db_session, registered_agent
):
    execution = create_unknown_execution(
        db_session, registered_agent
    )

    result = provider_result(
        execution,
        ProviderOutcome.SUCCEEDED,
        payload_hash="b" * 64,
    )

    with pytest.raises(ReconciliationError):
        reconcile_unknown_execution(
            db_session, execution.id, result
        )


def test_non_unknown_execution_is_rejected(
    db_session, registered_agent
):
    execution = create_unknown_execution(
        db_session, registered_agent
    )

    execution.status = ExecutionStatus.PENDING.value
    db_session.flush()

    result = provider_result(
        execution,
        ProviderOutcome.SUCCEEDED,
    )

    with pytest.raises(ReconciliationError):
        reconcile_unknown_execution(
            db_session, execution.id, result
        )


def test_reconciliation_creates_audit_event(
    db_session, registered_agent
):
    execution = create_unknown_execution(
        db_session, registered_agent
    )

    result = provider_result(
        execution,
        ProviderOutcome.SUCCEEDED,
        provider_reference="provider-456",
        evidence_summary="Provider verified message delivery",
    )

    reconcile_unknown_execution(
        db_session, execution.id, result
    )

    event = db_session.query(AuditEvent).filter_by(
        action_request_id=execution.action_request_id,
        event_type="execution_reconciled_succeeded",
    ).one()

    assert event.details["execution_id"] == str(execution.id)
    assert event.details["provider_reference"] == "provider-456"
