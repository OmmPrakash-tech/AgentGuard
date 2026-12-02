
from sqlalchemy.orm import Session

from backend.app.models.agent import Agent
from backend.app.schemas.authorization import AuthorizationRequest
from backend.app.services.policy_engine import (
    ActionContext,
    Decision,
    PolicyResult,
    evaluate_policy,
)
from backend.app.services.policy_repository import (
    PolicyConfigurationError,
    get_active_policy,
)


def evaluate_authorization(
    db: Session,
    request: AuthorizationRequest,
    policy_name: str,
) -> PolicyResult:
    """Verify the agent and evaluate its action against an active policy."""

    agent = db.get(Agent, request.agent_id)

    if agent is None or not agent.is_active:
        return PolicyResult(
            decision=Decision.DENY,
            reason="Agent is not registered or is inactive",
        )

    try:
        policy = get_active_policy(db, policy_name)
    except PolicyConfigurationError:
        return PolicyResult(
            decision=Decision.DENY,
            reason="Policy configuration is invalid",
        )

    if policy is None:
        return PolicyResult(
            decision=Decision.DENY,
            reason="No active policy found",
        )

    action = ActionContext(
        agent_id=str(request.agent_id),
        action_type=request.action_type,
        target_resource=request.target_resource,
    )

    return evaluate_policy(action, policy)


# Keep the decision engine as the single authorization authority.
from backend.app.services.policy_engine import evaluate_policy
