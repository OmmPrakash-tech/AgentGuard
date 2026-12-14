
import hashlib
import hmac
import json
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.action_request import ActionRequest
from backend.app.models.execution import Execution
from backend.app.models.execution_status import FailureType, ExecutionStatus
from backend.app.providers.base import (
    ProviderActionRequest,
    ProviderAdapter,
    ProviderOutcome,
)
from backend.app.providers.registry import (
    ProviderNotFoundError,
    ProviderRegistry,
)
from backend.app.services.execution_completion_service import (
    complete_execution,
)
from backend.app.services.execution_failure_service import (
    fail_execution,
)


class ProviderExecutionError(Exception):
    pass


class ProviderPayloadIntegrityError(ProviderExecutionError):
    pass


class ProviderExecutionService:
    def __init__(
        self,
        registry: ProviderRegistry,
    ) -> None:
        self.registry = registry

    @staticmethod
    def _calculate_payload_hash(action: ActionRequest) -> str:
        canonical_action = {
            "agent_id": str(action.agent_id),
            "action_type": action.action_type,
            "target_resource": action.target_resource,
            "payload": action.payload,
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

    def execute_claimed(
        self,
        db: Session,
        execution_id: UUID,
        worker_id: str,
    ) -> Execution:
        """
        Execute one previously claimed execution.

        The caller must commit the resulting database changes.
        The provider call occurs outside the database transaction.
        """

        if not worker_id or not worker_id.strip():
            raise ProviderExecutionError("Worker ID cannot be empty")

        # Read and validate the claimed execution.
        execution = db.scalar(
            select(Execution)
            .where(Execution.id == execution_id)
            .with_for_update()
        )

        if execution is None:
            raise ProviderExecutionError("Execution not found")

        if execution.status != ExecutionStatus.RUNNING.value:
            raise ProviderExecutionError(
                "Execution is not in running state"
            )

        if execution.claimed_by != worker_id:
            raise ProviderExecutionError(
                "Worker does not own this execution"
            )

        now = datetime.now(timezone.utc)
        if (
            execution.lease_expires_at is None
            or execution.lease_expires_at <= now
        ):
            raise ProviderExecutionError(
                "Worker lease has expired"
            )

        action = db.scalar(
            select(ActionRequest)
            .where(
                ActionRequest.id == execution.action_request_id
            )
            .with_for_update()
        )

        if action is None:
            raise ProviderExecutionError(
                "Associated action request not found"
            )

        current_hash = self._calculate_payload_hash(action)

        if (
            not hmac.compare_digest(
                current_hash, action.payload_hash
            )
            or not hmac.compare_digest(
                current_hash, execution.payload_hash
            )
        ):
            raise ProviderPayloadIntegrityError(
                "Action payload integrity verification failed"
            )

        provider_name = execution.provider_name
        if not provider_name:
            raise ProviderExecutionError(
                "Execution has no persisted provider identity"
            )

        try:
            adapter: ProviderAdapter = self.registry.get(
                provider_name
            )
        except ProviderNotFoundError as exc:
            raise ProviderExecutionError(
                f"Persisted provider '{provider_name}' is unavailable"
            ) from exc

        request = ProviderActionRequest(
            execution_id=execution.id,
            action_request_id=action.id,
            action_type=action.action_type,
            target_resource=action.target_resource,
            payload=dict(action.payload),
            payload_hash=execution.payload_hash,
            idempotency_key=execution.idempotency_key,
        )

        claim_generation = execution.attempt_count

        # Release database locks before external network activity.
        db.commit()

        try:
            result = adapter.execute(request)
        except Exception as exc:
            # The provider may have performed the action before
            # the exception occurred. Never blindly retry here.
            db.rollback()

            failed_execution = fail_execution(
                db=db,
                execution_id=execution_id,
                worker_id=worker_id,
                expected_attempt_count=claim_generation,
                failure_type=FailureType.UNCERTAIN,
                error_message=(
                    f"Provider execution raised an exception: "
                    f"{type(exc).__name__}"
                ),
            )

            return failed_execution

        if result.outcome == ProviderOutcome.SUCCEEDED:
            if not result.definitive:
                return fail_execution(
                    db=db,
                    execution_id=execution_id,
                    worker_id=worker_id,
                    expected_attempt_count=claim_generation,
                    failure_type=FailureType.UNCERTAIN,
                    error_message=(
                        "Provider returned a non-definitive success."
                    ),
                )

            return complete_execution(
                db=db,
                execution_id=execution_id,
                worker_id=worker_id,
                expected_attempt_count=claim_generation,
                result_summary=result.result_summary,
                provider_reference=result.provider_reference,
            )

        if result.outcome == ProviderOutcome.NOT_EXECUTED:
            if result.definitive and result.safe_to_retry:
                return fail_execution(
                    db=db,
                    execution_id=execution_id,
                    worker_id=worker_id,
                    expected_attempt_count=claim_generation,
                    failure_type=FailureType.RETRYABLE,
                    error_message=(
                        result.error_message
                        or "Provider confirmed action was not executed."
                    ),
                )

            return fail_execution(
                db=db,
                execution_id=execution_id,
                worker_id=worker_id,
                expected_attempt_count=claim_generation,
                failure_type=FailureType.UNCERTAIN,
                error_message=(
                    result.error_message
                    or "Provider could not confirm safe non-execution."
                ),
            )

        return fail_execution(
            db=db,
            execution_id=execution_id,
            worker_id=worker_id,
            expected_attempt_count=claim_generation,
            failure_type=FailureType.UNCERTAIN,
            error_message=(
                result.error_message
                or "Provider returned an unknown outcome."
            ),
        )
