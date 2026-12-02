
import hashlib
import hmac
import json
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.action_request import ActionRequest
from backend.app.models.approval import Approval
from backend.app.models.audit_event import AuditEvent


class ApprovalNotFoundError(Exception):
    pass


class ApprovalStateError(Exception):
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
        raise ApprovalNotFoundError("Approval not found")

    action = db.scalar(
        select(ActionRequest)
        .where(ActionRequest.id == approval.action_request_id)
        .with_for_update()
    )

    if action is None:
        raise ApprovalNotFoundError("Associated action request not found")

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


def _validate_pending_approval(
    db: Session,
    approval: Approval,
    action: ActionRequest,
) -> dict | None:

    if approval.status != "pending":
        raise ApprovalStateError(
            f"Approval cannot be processed from status: {approval.status}"
        )

    now = datetime.now(timezone.utc)
    expires_at = approval.expires_at

    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if now >= expires_at:
        approval.status = "expired"
        action.status = "expired"

        _record_audit(
            db,
            action.id,
            "approval_expired",
            {
                "approval_id": str(approval.id),
                "payload_hash": approval.payload_hash,
            },
        )

        db.flush()

        return {
            "approval_id": approval.id,
            "action_request_id": action.id,
            "status": "expired",
            "reason": "Approval has expired",
        }

    current_hash = _calculate_action_hash(action)

    if not hmac.compare_digest(
        current_hash,
        action.payload_hash,
    ) or not hmac.compare_digest(
        current_hash,
        approval.payload_hash,
    ):
        approval.status = "invalidated"
        action.status = "denied"

        _record_audit(
            db,
            action.id,
            "approval_integrity_failed",
            {
                "approval_id": str(approval.id),
                "reason": "Action payload hash mismatch",
            },
        )

        db.flush()

        return {
            "approval_id": approval.id,
            "action_request_id": action.id,
            "status": "invalidated",
            "reason": "Action payload integrity verification failed",
        }

    return None


def approve_action(
    db: Session,
    approval_id: UUID,
    approver_id: str,
) -> dict:

    approval, action = _get_locked_records(db, approval_id)

    validation_result = _validate_pending_approval(
        db,
        approval,
        action,
    )

    if validation_result is not None:
        return validation_result

    now = datetime.now(timezone.utc)

    approval.status = "approved"
    approval.approved_by = approver_id
    approval.approved_at = now

    action.status = "approved"

    _record_audit(
        db,
        action.id,
        "approval_approved",
        {
            "approval_id": str(approval.id),
            "approved_by": approver_id,
            "payload_hash": approval.payload_hash,
        },
    )

    db.flush()

    return {
        "approval_id": approval.id,
        "action_request_id": action.id,
        "status": "approved",
        "approved_by": approver_id,
        "approved_at": now,
        "reason": "Action approved. Execution has not occurred.",
    }


def reject_action(
    db: Session,
    approval_id: UUID,
    approver_id: str,
) -> dict:

    approval, action = _get_locked_records(db, approval_id)

    validation_result = _validate_pending_approval(
        db,
        approval,
        action,
    )

    if validation_result is not None:
        return validation_result

    now = datetime.now(timezone.utc)

    approval.status = "rejected"
    approval.approved_by = approver_id
    approval.approved_at = now

    action.status = "rejected"

    _record_audit(
        db,
        action.id,
        "approval_rejected",
        {
            "approval_id": str(approval.id),
            "rejected_by": approver_id,
            "payload_hash": approval.payload_hash,
        },
    )

    db.flush()

    return {
        "approval_id": approval.id,
        "action_request_id": action.id,
        "status": "rejected",
        "approved_by": approver_id,
        "approved_at": now,
        "reason": "Action rejected. Execution is prohibited.",
    }
