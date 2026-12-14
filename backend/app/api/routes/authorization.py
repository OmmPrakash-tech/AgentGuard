
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Header
from sqlalchemy import select
from sqlalchemy.orm import Session


from backend.app.core.config import settings
from backend.app.core.security import get_authenticated_approver
from backend.app.database.connection import get_db
from backend.app.models.action_request import ActionRequest
from backend.app.models.approval import Approval
from backend.app.schemas.authorization import (
    ActionSubmissionResponse,
    ApprovalDecisionResponse,
    AuthorizationRequest,
    AuthorizationResponse,
)
from backend.app.services.action_submission_service import submit_action
from backend.app.services.approval_service import (
    ApprovalNotFoundError,
    ApprovalStateError,
    approve_action,
    reject_action,
)
from backend.app.services.authorization_service import evaluate_authorization

from sqlalchemy.exc import IntegrityError

from backend.app.core.security import get_authenticated_executor

from backend.app.schemas.authorization import (
    ExecutionReservationResponse,
)

from backend.app.services.execution_service import (
    ExecutionConflictError,
    ExecutionNotFoundError,
    ExecutionStateError,
    reserve_execution,
)


router = APIRouter(
    prefix="/authorization",
    tags=["Authorization"],
)


@router.post(
    "/evaluate/{policy_name}",
    response_model=AuthorizationResponse,
)
def evaluate_action(
    policy_name: str,
    request: AuthorizationRequest,
    db: Session = Depends(get_db),
):
    result = evaluate_authorization(
        db=db,
        request=request,
        policy_name=policy_name,
    )

    return AuthorizationResponse(
        decision=result.decision,
        matched_rule=result.matched_rule,
        reason=result.reason,
    )


@router.post(
    "/requests/{policy_name}",
    response_model=ActionSubmissionResponse,
)
def create_action_request(
    policy_name: str,
    request: AuthorizationRequest,
    db: Session = Depends(get_db),
):
    result = submit_action(
        db=db,
        request=request,
        policy_name=policy_name,
    )

    db.commit()
    return result


@router.get("/approvals/{approval_id}")
def get_approval(
    approval_id: UUID,
    approver_id: str = Depends(get_authenticated_approver),
    db: Session = Depends(get_db),
):
    approval = db.scalar(
        select(Approval).where(Approval.id == approval_id)
    )

    if approval is None:
        raise HTTPException(
            status_code=404,
            detail="Approval not found",
        )

    action = db.get(ActionRequest, approval.action_request_id)

    if action is None:
        raise HTTPException(
            status_code=404,
            detail="Associated action request not found",
        )

    return {
        "approval_id": approval.id,
        "action_request_id": action.id,
        "status": approval.status,
        "action_type": action.action_type,
        "target_resource": action.target_resource,
        "payload": action.payload,
        "payload_hash": approval.payload_hash,
        "expires_at": approval.expires_at,
        "created_at": approval.created_at,
    }


@router.post(
    "/approvals/{approval_id}/approve",
    response_model=ApprovalDecisionResponse,
)
def approve_approval(
    approval_id: UUID,
    approver_id: str = Depends(get_authenticated_approver),
    db: Session = Depends(get_db),
):
    try:
        result = approve_action(
            db=db,
            approval_id=approval_id,
            approver_id=approver_id,
        )
        db.commit()

    except ApprovalNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    except ApprovalStateError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    if result["status"] in {"expired", "invalidated"}:
        raise HTTPException(
            status_code=409,
            detail=result["reason"],
        )

    return result


@router.post(
    "/approvals/{approval_id}/reject",
    response_model=ApprovalDecisionResponse,
)
def reject_approval(
    approval_id: UUID,
    approver_id: str = Depends(get_authenticated_approver),
    db: Session = Depends(get_db),
):
    try:
        result = reject_action(
            db=db,
            approval_id=approval_id,
            approver_id=approver_id,
        )
        db.commit()

    except ApprovalNotFoundError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    except ApprovalStateError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    if result["status"] in {"expired", "invalidated"}:
        raise HTTPException(
            status_code=409,
            detail=result["reason"],
        )

    return result


@router.post(
    "/approvals/{approval_id}/execute",
    response_model=ExecutionReservationResponse,
)
def create_execution_reservation(
    approval_id: UUID,
    idempotency_key: str = Header(
        ...,
        alias="Idempotency-Key",
        min_length=1,
        max_length=128,
    ),
    executor_id: str = Depends(get_authenticated_executor),
    db: Session = Depends(get_db),
):
    try:
        action = db.scalar(
            select(ActionRequest)
            .join(
                Approval,
                ActionRequest.id == Approval.action_request_id,
            )
            .where(Approval.id == approval_id)
        )
        if action is None:
            raise ExecutionNotFoundError("Approval not found")

        provider_name = settings.provider_by_action_type.get(
            action.action_type
        )

        result = reserve_execution(
            db=db,
            approval_id=approval_id,
            idempotency_key=idempotency_key,
            provider_name=provider_name,
            executor_id=executor_id,
        )

        # Commit reservation, approval consumption and audit together.
        db.commit()

    except ExecutionNotFoundError as exc:
        db.rollback()
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    except (
        ExecutionStateError,
        ExecutionConflictError,
    ) as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc

    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Execution reservation conflicts with an existing record",
        ) from exc

    # These state changes are committed before returning the conflict.
    if result["status"] in {"expired", "invalidated"}:
        raise HTTPException(
            status_code=409,
            detail=result["reason"],
        )

    return result