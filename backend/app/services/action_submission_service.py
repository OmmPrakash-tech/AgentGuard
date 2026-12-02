
import hashlib
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from backend.app.models.action_request import ActionRequest
from backend.app.models.approval import Approval
from backend.app.models.audit_event import AuditEvent
from backend.app.schemas.authorization import AuthorizationRequest
from backend.app.services.authorization_service import evaluate_authorization
from backend.app.services.policy_engine import Decision


def calculate_payload_hash(request: AuthorizationRequest) -> str:
    """Create a stable SHA-256 hash of the complete action."""

    canonical_action = {
        "agent_id": str(request.agent_id),
        "action_type": request.action_type,
        "target_resource": request.target_resource,
        "payload": request.payload,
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


def submit_action(
    db: Session,
    request: AuthorizationRequest,
    policy_name: str,
) -> dict:
    """Evaluate and persist an action without executing it."""

    result = evaluate_authorization(
        db=db,
        request=request,
        policy_name=policy_name,
    )

    payload_hash = calculate_payload_hash(request)

    if result.decision == Decision.ALLOW:
        status = "authorized"
    elif result.decision == Decision.REQUIRE_APPROVAL:
        status = "pending_approval"
    else:
        status = "denied"

    action_request = ActionRequest(
        agent_id=request.agent_id,
        action_type=request.action_type,
        target_resource=request.target_resource,
        payload=request.payload,
        payload_hash=payload_hash,
        status=status,
    )

    db.add(action_request)
    db.flush()

    approval = None

    if result.decision == Decision.REQUIRE_APPROVAL:
        approval = Approval(
            action_request_id=action_request.id,
            payload_hash=payload_hash,
            status="pending",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        )
        db.add(approval)

    db.add(
        AuditEvent(
            action_request_id=action_request.id,
            event_type="action_evaluated",
            details={
                "agent_id": str(request.agent_id),
                "action_type": request.action_type,
                "decision": result.decision.value,
                "payload_hash": payload_hash,
            },
        )
    )

    db.flush()

    return {
        "action_request_id": action_request.id,
        "approval_id": approval.id if approval else None,
        "decision": result.decision,
        "status": status,
        "payload_hash": payload_hash,
        "reason": result.reason,
    }
