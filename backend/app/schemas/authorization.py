
import uuid

from pydantic import BaseModel, ConfigDict, Field

from backend.app.services.policy_engine import Decision

from datetime import datetime


class AuthorizationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: uuid.UUID
    action_type: str = Field(min_length=1, max_length=100)
    target_resource: str = Field(min_length=1, max_length=500)
    payload: dict = Field(default_factory=dict)


class AuthorizationResponse(BaseModel):
    decision: Decision
    matched_rule: str | None = None
    reason: str


class ActionSubmissionResponse(BaseModel):
    action_request_id: uuid.UUID
    approval_id: uuid.UUID | None = None
    decision: Decision
    status: str
    payload_hash: str
    reason: str



class ApprovalDecisionResponse(BaseModel):
    approval_id: uuid.UUID
    action_request_id: uuid.UUID
    status: str
    approved_by: str | None = None
    approved_at: datetime | None = None
    reason: str


class ExecutionReservationResponse(BaseModel):
    execution_id: uuid.UUID | None = None
    action_request_id: uuid.UUID
    status: str
    payload_hash: str
    idempotency_key: str
    reused: bool
    reason: str