
import hashlib
import json
import uuid

import pytest

from backend.app.models.action_request import ActionRequest
from backend.app.models.execution import Execution
from backend.app.models.execution_status import ExecutionStatus
from backend.app.providers.base import (
    ProviderAdapter,
    ProviderActionRequest,
    ProviderActionResult,
    ProviderOutcome,
)
from backend.app.providers.registry import ProviderRegistry
from backend.app.services.provider_reconciliation_service import (
    ProviderReconciliationError,
    ProviderReconciliationService,
)


class DummyReconciliationProvider(ProviderAdapter):
    def __init__(self, result=None, should_raise=False):
        self.result = result
        self.should_raise = should_raise
        self.received_request = None

    @property
    def provider_name(self):
        return "dummy"

    def execute(self, request: ProviderActionRequest):
        raise NotImplementedError

    def reconcile(self, request: ProviderActionRequest):
        self.received_request = request

        if self.should_raise:
            raise TimeoutError("Reconciliation timed out")

        return self.result


def calculate_hash(agent_id, action_type, target_resource, payload):
    canonical = {
        "agent_id": str(agent_id),
        "action_type": action_type,
        "target_resource": target_resource,
        "payload": payload,
    }

    encoded = json.dumps(
        canonical,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )

    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def create_unknown_execution(db_session, registered_agent):
    payload = {
        "recipient": "recipient@example.com",
        "subject": "Reconciliation test",
    }

    payload_hash = calculate_hash(
        registered_agent.id,
        "send_email",
        "recipient@example.com",
        payload,
    )

    action = ActionRequest(
        agent_id=registered_agent.id,
        action_type="send_email",
        target_resource="recipient@example.com",
        payload=payload,
        payload_hash=payload_hash,
        status="execution_pending",
    )

    db_session.add(action)
    db_session.flush()

    execution = Execution(
        action_request_id=action.id,
        payload_hash=payload_hash,
        idempotency_key=f"reconcile-{uuid.uuid4()}",
        provider_name="dummy",
        status=ExecutionStatus.UNKNOWN_OUTCOME.value,
    )

    db_session.add(execution)
    db_session.flush()

    return action, execution


def create_service(provider):
    registry = ProviderRegistry()
    registry.register(provider)

    return ProviderReconciliationService(registry=registry)


def test_reconcile_provider_confirmed_success(
    db_session,
    registered_agent,
):
    provider = DummyReconciliationProvider(
        result=ProviderActionResult(
            outcome=ProviderOutcome.SUCCEEDED,
            definitive=True,
            provider_reference="message-456",
            result_summary="Email confirmed sent",
        )
    )

    service = create_service(provider)
    action, execution = create_unknown_execution(
        db_session, registered_agent
    )

    result = service.reconcile(db_session, execution.id)
    db_session.commit()

    assert result.status == ExecutionStatus.SUCCEEDED.value
    assert result.provider_reference == "message-456"
    assert provider.received_request is not None


def test_reconcile_definitive_non_execution_allows_retry(
    db_session,
    registered_agent,
):
    provider = DummyReconciliationProvider(
        result=ProviderActionResult(
            outcome=ProviderOutcome.NOT_EXECUTED,
            definitive=True,
            safe_to_retry=True,
            evidence_summary="Provider confirmed no message exists",
        )
    )

    service = create_service(provider)
    action, execution = create_unknown_execution(
        db_session, registered_agent
    )

    result = service.reconcile(db_session, execution.id)
    db_session.commit()

    assert result.status == ExecutionStatus.RETRY_WAIT.value
    assert result.next_retry_at is not None


def test_reconcile_unknown_keeps_execution_unresolved(
    db_session,
    registered_agent,
):
    provider = DummyReconciliationProvider(
        result=ProviderActionResult(
            outcome=ProviderOutcome.UNKNOWN,
            definitive=False,
        )
    )

    service = create_service(provider)
    action, execution = create_unknown_execution(
        db_session, registered_agent
    )

    result = service.reconcile(db_session, execution.id)
    db_session.commit()

    assert result.status == ExecutionStatus.UNKNOWN_OUTCOME.value
    assert result.failure_type == "uncertain"


def test_reconciliation_exception_keeps_execution_unknown(
    db_session,
    registered_agent,
):
    provider = DummyReconciliationProvider(should_raise=True)
    service = create_service(provider)

    action, execution = create_unknown_execution(
        db_session, registered_agent
    )

    result = service.reconcile(db_session, execution.id)
    db_session.commit()

    assert result.status == ExecutionStatus.UNKNOWN_OUTCOME.value
    assert result.failure_type == "uncertain"


def test_payload_tampering_prevents_reconciliation(
    db_session,
    registered_agent,
):
    provider = DummyReconciliationProvider(
        result=ProviderActionResult(
            outcome=ProviderOutcome.SUCCEEDED,
            definitive=True,
        )
    )

    service = create_service(provider)
    action, execution = create_unknown_execution(
        db_session, registered_agent
    )

    action.payload["subject"] = "Tampered"
    db_session.flush()

    with pytest.raises(ProviderReconciliationError):
        service.reconcile(db_session, execution.id)

    assert provider.received_request is None


def test_running_execution_cannot_be_reconciled(
    db_session,
    registered_agent,
):
    provider = DummyReconciliationProvider()
    service = create_service(provider)

    action, execution = create_unknown_execution(
        db_session, registered_agent
    )
    execution.status = ExecutionStatus.RUNNING.value
    db_session.flush()

    with pytest.raises(ProviderReconciliationError):
        service.reconcile(db_session, execution.id)

    assert provider.received_request is None

