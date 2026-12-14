import hashlib
import hmac
import json
import uuid

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.action_request import ActionRequest
from backend.app.models.approval import Approval
from backend.app.models.audit_event import AuditEvent
from backend.app.models.execution import Execution


class ExecutionNotFoundError(Exception):
    pass


class ExecutionStateError(Exception):
    pass


class ExecutionConflictError(Exception):
    pass


def _get_locked_records(
    db: Session,
    approval_id: UUID,
) -> tuple[Approval, ActionRequest]:

    approval = db.scalar(
        select(Approval)
        .where(Approval.id == approval_id)
        .with_for_update()
    )

    if approval is None:
        raise ExecutionNotFoundError("Approval not found")

    action = db.scalar(
        select(ActionRequest)
        .where(ActionRequest.id == approval.action_request_id)
        .with_for_update()
    )

    if action is None:
        raise ExecutionNotFoundError(
            "Associated action request not found"
        )

    return approval, action


def _calculate_action_hash(action: ActionRequest) -> str:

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


def _record_audit(
    db: Session,
    action_request_id: UUID,
    event_type: str,
    details: dict,
) -> None:

    db.add(
        AuditEvent(
            action_request_id=action_request_id,
            event_type=event_type,
            details=details,
        )
    )


def _build_execution_result(
    execution: Execution,
    reused: bool,
) -> dict:

    return {
        "execution_id": execution.id,
        "action_request_id": execution.action_request_id,
        "status": execution.status,
        "payload_hash": execution.payload_hash,
        "idempotency_key": execution.idempotency_key,
        "reused": reused,
        "reason": (
            "Existing execution reservation returned."
            if reused
            else "Execution authorization reserved successfully."
        ),
    }

def reserve_execution(
    db: Session,
    approval_id: UUID,
    idempotency_key: str,
    provider_name: str | None = None,
    executor_id: str = "trusted-execution-service",
) -> dict:
    """
    Atomically consume an approved authorization and create
    exactly one execution reservation.

    This function does not execute the external action.

    The caller must commit the transaction after this function
    returns successfully.
    """

    if (
        not idempotency_key
        or not idempotency_key.strip()
        or len(idempotency_key) > 128
    ):
        raise ExecutionStateError("Invalid idempotency key")

    approval, action = _get_locked_records(
        db,
        approval_id,
    )

    # Return an existing reservation for an identical retry.
    existing_execution = db.scalar(
        select(Execution).where(
            Execution.action_request_id == action.id
        )
    )

    if existing_execution is not None:
        if hmac.compare_digest(
            existing_execution.idempotency_key,
            idempotency_key,
        ):
            return _build_execution_result(
                existing_execution,
                reused=True,
            )

        raise ExecutionConflictError(
            "This action already has an execution reservation"
        )

    if (
        not provider_name
        or provider_name != provider_name.strip()
        or provider_name != provider_name.lower()
        or len(provider_name) > 100
    ):
        raise ExecutionStateError("Invalid provider name")

    # Fail closed if the approval was consumed without a record.
    if approval.consumed_at is not None:
        raise ExecutionStateError(
            "Approval has already been consumed"
        )

    if approval.status != "approved":
        raise ExecutionStateError(
            f"Approval is not approved: {approval.status}"
        )

    if action.status != "approved":
        raise ExecutionStateError(
            f"Action is not approved: {action.status}"
        )

    now = datetime.now(timezone.utc)

    expires_at = approval.expires_at

    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(
            tzinfo=timezone.utc
        )

    # Validate approval expiry.
    if now >= expires_at:
        approval.status = "expired"
        action.status = "expired"

        _record_audit(
            db,
            action.id,
            "approval_expired_before_execution",
            {
                "approval_id": str(approval.id),
                "payload_hash": approval.payload_hash,
                "requested_by": executor_id,
            },
        )

        db.flush()

        return {
            "execution_id": None,
            "action_request_id": action.id,
            "status": "expired",
            "payload_hash": approval.payload_hash,
            "idempotency_key": idempotency_key,
            "reused": False,
            "reason": "Approval expired before execution reservation",
        }

    # Verify that the action still matches the approved payload.
    current_hash = _calculate_action_hash(action)

    if (
        not hmac.compare_digest(
            current_hash,
            action.payload_hash,
        )
        or not hmac.compare_digest(
            current_hash,
            approval.payload_hash,
        )
    ):
        approval.status = "invalidated"
        action.status = "denied"

        _record_audit(
            db,
            action.id,
            "execution_integrity_failed",
            {
                "approval_id": str(approval.id),
                "reason": "Action payload hash mismatch",
                "requested_by": executor_id,
                
            },
        )

        db.flush()

        return {
            "execution_id": None,
            "action_request_id": action.id,
            "status": "invalidated",
            "payload_hash": approval.payload_hash,
            "idempotency_key": idempotency_key,
            "reused": False,
            "reason": "Action payload integrity verification failed",
        }

    # Prevent reuse of an idempotency key across different actions.
    existing_key = db.scalar(
        select(Execution).where(
            Execution.idempotency_key == idempotency_key
        )
    )

    if existing_key is not None:
        raise ExecutionConflictError(
            "Idempotency key has already been used"
        )

    execution = Execution(
        id=uuid.uuid4(),
        action_request_id=action.id,
        payload_hash=current_hash,
        idempotency_key=idempotency_key,
        provider_name=provider_name,
        status="pending",
    )

    db.add(execution)

    # Consume approval and reserve execution in one transaction.
    approval.consumed_at = now
    action.status = "execution_pending"

    _record_audit(
        db,
        action.id,
        "execution_reserved",
        {
            "approval_id": str(approval.id),
            "execution_id": str(execution.id),
            "payload_hash": current_hash,
            "requested_by": executor_id,
        },
    )

    db.flush()

    return _build_execution_result(
        execution,
        reused=False,
    )