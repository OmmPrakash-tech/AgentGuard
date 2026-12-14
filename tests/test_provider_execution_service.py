
import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from backend.app.models.execution_status import (
    ExecutionStatus,
    FailureType,
)
from backend.app.services.execution_completion_service import (
    complete_execution,
    ExecutionCompletionError,
)
from backend.app.services.execution_failure_service import (
    fail_execution,
    ExecutionFailureError,
)
from backend.app.services.execution_recovery_service import (
    recover_expired_executions,
)
from backend.app.models.action_request import ActionRequest
from backend.app.models.execution import Execution
from backend.app.providers.base import (
    ProviderAdapter,
    ProviderActionRequest,
    ProviderActionResult,
    ProviderOutcome,
)
from backend.app.providers.registry import ProviderRegistry
from backend.app.services.execution_worker_service import (
    claim_next_execution,
)
from backend.app.services.provider_execution_service import (
    ProviderExecutionError,
    ProviderExecutionService,
)


class DummyProvider(ProviderAdapter):
    def __init__(self, result=None, should_raise=False, on_execute=None):
        self.result = result
        self.should_raise = should_raise
        self.on_execute = on_execute
        self.received_request = None

    @property
    def provider_name(self):
        return "dummy"

    def execute(self, request: ProviderActionRequest):
        self.received_request = request
        if self.on_execute:
            self.on_execute()
        if self.should_raise:
            raise TimeoutError("Provider timed out")

        return self.result

    def reconcile(self, request: ProviderActionRequest):
        return ProviderActionResult(
            outcome=ProviderOutcome.UNKNOWN,
            definitive=False,
        )


def calculate_hash(agent_id, action_type, target_resource, payload):
    canonical_action = {
        "agent_id": str(agent_id),
        "action_type": action_type,
        "target_resource": target_resource,
        "payload": payload,
    }

    canonical_json = json.dumps(
        canonical_action,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )

    return hashlib.sha256(
        canonical_json.encode("utf-8")
    ).hexdigest()


def create_claimed_execution(db_session, registered_agent):
    payload = {
        "recipient": "recipient@example.com",
        "subject": "AgentGuard provider test",
    }

    action_hash = calculate_hash(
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
        payload_hash=action_hash,
        status="execution_pending",
    )

    db_session.add(action)
    db_session.flush()

    execution = Execution(
        action_request_id=action.id,
        payload_hash=action_hash,
        idempotency_key=f"provider-test-{uuid.uuid4()}",
        provider_name="dummy",
        status=ExecutionStatus.PENDING.value,
    )

    db_session.add(execution)
    db_session.flush()

    claimed = claim_next_execution(
        db=db_session,
        worker_id="provider-worker",
        lease_seconds=60,
    )

    assert claimed is not None
    assert claimed.id == execution.id

    return action, execution


def create_service(provider):
    registry = ProviderRegistry()
    registry.register(provider)

    return ProviderExecutionService(registry=registry)


def test_successful_provider_execution(
    db_session,
    registered_agent,
):
    provider = DummyProvider(
        result=ProviderActionResult(
            outcome=ProviderOutcome.SUCCEEDED,
            definitive=True,
            provider_reference="message-123",
            result_summary="Email sent successfully",
        )
    )

    service = create_service(provider)

    action, execution = create_claimed_execution(
        db_session,
        registered_agent,
    )

    result = service.execute_claimed(
        db_session,
        execution.id,
        "provider-worker",
    )

    db_session.commit()

    assert result.status == ExecutionStatus.SUCCEEDED.value
    assert result.provider_reference == "message-123"
    assert result.result_summary == "Email sent successfully"
    assert result.claimed_by is None

    assert provider.received_request is not None
    assert provider.received_request.payload_hash == execution.payload_hash
    assert provider.received_request.idempotency_key == execution.idempotency_key


def test_definitive_non_execution_allows_retry(
    db_session,
    registered_agent,
):
    provider = DummyProvider(
        result=ProviderActionResult(
            outcome=ProviderOutcome.NOT_EXECUTED,
            definitive=True,
            safe_to_retry=True,
            error_message="Provider rejected request before execution",
        )
    )

    service = create_service(provider)

    action, execution = create_claimed_execution(
        db_session,
        registered_agent,
    )

    result = service.execute_claimed(
        db_session,
        execution.id,
        "provider-worker",
    )

    db_session.commit()

    assert result.status == ExecutionStatus.RETRY_WAIT.value
    assert result.next_retry_at is not None
    assert result.claimed_by is None


def test_unknown_provider_outcome_is_not_retried(
    db_session,
    registered_agent,
):
    provider = DummyProvider(
        result=ProviderActionResult(
            outcome=ProviderOutcome.UNKNOWN,
            definitive=False,
        )
    )

    service = create_service(provider)

    action, execution = create_claimed_execution(
        db_session,
        registered_agent,
    )

    result = service.execute_claimed(
        db_session,
        execution.id,
        "provider-worker",
    )

    db_session.commit()

    assert result.status == ExecutionStatus.UNKNOWN_OUTCOME.value
    assert result.failure_type == "uncertain"
    assert result.next_retry_at is None


def test_provider_exception_creates_unknown_outcome(
    db_session,
    registered_agent,
):
    provider = DummyProvider(should_raise=True)
    service = create_service(provider)

    action, execution = create_claimed_execution(
        db_session,
        registered_agent,
    )

    result = service.execute_claimed(
        db_session,
        execution.id,
        "provider-worker",
    )

    db_session.commit()

    assert result.status == ExecutionStatus.UNKNOWN_OUTCOME.value
    assert result.failure_type == "uncertain"


def test_wrong_worker_cannot_execute_claimed_execution(
    db_session,
    registered_agent,
):
    provider = DummyProvider(
        result=ProviderActionResult(
            outcome=ProviderOutcome.SUCCEEDED,
            definitive=True,
        )
    )

    service = create_service(provider)

    action, execution = create_claimed_execution(
        db_session,
        registered_agent,
    )

    with pytest.raises(ProviderExecutionError):
        service.execute_claimed(
            db_session,
            execution.id,
            "unauthorized-worker",
        )

    assert provider.received_request is None


def test_payload_tampering_prevents_provider_execution(
    db_session,
    registered_agent,
):
    provider = DummyProvider(
        result=ProviderActionResult(
            outcome=ProviderOutcome.SUCCEEDED,
            definitive=True,
        )
    )

    service = create_service(provider)

    action, execution = create_claimed_execution(
        db_session,
        registered_agent,
    )

    action.payload["subject"] = "Tampered subject"
    db_session.flush()

    with pytest.raises(Exception) as exc_info:
        service.execute_claimed(
            db_session,
            execution.id,
            "provider-worker",
        )

    assert "integrity" in str(exc_info.value).lower()
    assert provider.received_request is None


def test_expired_lease_cannot_complete_execution(
    db_session,
    registered_agent,
):
    _, execution = create_claimed_execution(
        db_session, registered_agent
    )
    execution.lease_expires_at = (
        datetime.now(timezone.utc) - timedelta(seconds=1)
    )
    db_session.flush()

    with pytest.raises(ExecutionCompletionError):
        complete_execution(
            db=db_session,
            execution_id=execution.id,
            worker_id="provider-worker",
            expected_attempt_count=1,
        )
    db_session.rollback()


def test_stale_claim_generation_cannot_report_failure(
    db_session,
    registered_agent,
):
    _, execution = create_claimed_execution(
        db_session, registered_agent
    )
    execution.attempt_count = 2
    db_session.flush()

    with pytest.raises(ExecutionFailureError, match="stale"):
        fail_execution(
            db=db_session,
            execution_id=execution.id,
            worker_id="provider-worker",
            failure_type=FailureType.UNCERTAIN,
            error_message="Late worker failure",
            expected_attempt_count=1,
        )
    db_session.rollback()


def test_late_provider_success_cannot_overwrite_recovered_execution(
    db_session,
    registered_agent,
):
    def expire_and_recover():
        current = db_session.get(Execution, execution.id)
        current.lease_expires_at = (
            datetime.now(timezone.utc) - timedelta(seconds=1)
        )
        db_session.flush()
        recovered = recover_expired_executions(db_session)
        assert len(recovered) == 1
        db_session.commit()

    provider = DummyProvider(
        result=ProviderActionResult(
            outcome=ProviderOutcome.SUCCEEDED,
            definitive=True,
            provider_reference="late-message",
            result_summary="Late provider success",
        ),
        on_execute=expire_and_recover,
    )
    service = create_service(provider)

    _, execution = create_claimed_execution(
        db_session, registered_agent
    )

    with pytest.raises(
        ExecutionCompletionError,
        match="Only running executions",
    ):
        service.execute_claimed(
            db_session,
            execution.id,
            "provider-worker",
        )

    db_session.refresh(execution)
    assert execution.status == ExecutionStatus.UNKNOWN_OUTCOME.value
