
import hashlib
import hmac
import json
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.action_request import ActionRequest
from backend.app.models.execution import Execution
from backend.app.models.execution_status import ExecutionStatus
from backend.app.providers.base import (
    ProviderActionRequest,
    ProviderOutcome as AdapterOutcome,
)
from backend.app.providers.registry import (
    ProviderNotFoundError,
    ProviderRegistry,
)
from backend.app.services.execution_reconciliation_service import (
    ProviderOutcome as ReconciliationOutcome,
    ProviderReconciliationResult,
    reconcile_unknown_execution,
)


class ProviderReconciliationError(Exception):
    pass


class ProviderReconciliationService:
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

    def reconcile(
        self,
        db: Session,
        execution_id: UUID,
    ) -> Execution:
        execution = db.scalar(
            select(Execution)
            .where(Execution.id == execution_id)
            .with_for_update()
        )

        if execution is None:
            raise ProviderReconciliationError("Execution not found")

        if execution.status != ExecutionStatus.UNKNOWN_OUTCOME.value:
            raise ProviderReconciliationError(
                "Only unknown_outcome executions can be reconciled"
            )

        action = db.scalar(
            select(ActionRequest)
            .where(
                ActionRequest.id == execution.action_request_id
            )
            .with_for_update()
        )

        if action is None:
            raise ProviderReconciliationError(
                "Associated action request not found"
            )

        current_hash = self._calculate_payload_hash(action)

        if (
            not hmac.compare_digest(current_hash, action.payload_hash)
            or not hmac.compare_digest(
                current_hash, execution.payload_hash
            )
        ):
            raise ProviderReconciliationError(
                "Action payload integrity verification failed"
            )

        provider_name = execution.provider_name
        if not provider_name:
            raise ProviderReconciliationError(
                "Execution has no persisted provider identity"
            )

        try:
            adapter = self.registry.get(provider_name)
        except ProviderNotFoundError as exc:
            raise ProviderReconciliationError(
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

        # Release database locks before calling the provider.
        db.commit()

        try:
            provider_result = adapter.reconcile(request)

            outcome = AdapterOutcome(provider_result.outcome)

            reconciliation_result = ProviderReconciliationResult(
                outcome=ReconciliationOutcome(outcome.value),
                idempotency_key=execution.idempotency_key,
                payload_hash=execution.payload_hash,
                definitive=provider_result.definitive,
                safe_to_retry=provider_result.safe_to_retry,
                provider_reference=provider_result.provider_reference,
                result_summary=provider_result.result_summary,
                evidence_summary=provider_result.evidence_summary,
            )

        except Exception as exc:
            # A failed reconciliation query is not proof of non-execution.
            reconciliation_result = ProviderReconciliationResult(
                outcome=ReconciliationOutcome.UNKNOWN,
                idempotency_key=execution.idempotency_key,
                payload_hash=execution.payload_hash,
                definitive=False,
                evidence_summary=(
                    f"Provider reconciliation raised "
                    f"{type(exc).__name__}."
                ),
            )

        return reconcile_unknown_execution(
            db=db,
            execution_id=execution_id,
            provider_result=reconciliation_result,
        )
