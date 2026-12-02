
from enum import StrEnum
from pydantic import BaseModel, ConfigDict, Field


class Decision(StrEnum):
    ALLOW = "allow"
    REQUIRE_APPROVAL = "require_approval"
    DENY = "deny"


class PolicyRule(BaseModel):
    """A deterministic rule for a specific agent action."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action_type: str = Field(min_length=1, max_length=100)
    decision: Decision
    enabled: bool = True


class PolicySet(BaseModel):
    """Collection of rules evaluated by the policy engine."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    rules: list[PolicyRule]
    default_decision: Decision = Decision.DENY


class ActionContext(BaseModel):
    """Normalized action information received from an agent."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    agent_id: str
    action_type: str
    target_resource: str


class PolicyResult(BaseModel):
    decision: Decision
    matched_rule: str | None = None
    reason: str


# More restrictive decisions take precedence if multiple rules match.
DECISION_PRIORITY = {
    Decision.ALLOW: 1,
    Decision.REQUIRE_APPROVAL: 2,
    Decision.DENY: 3,
}


def evaluate_policy(
    action: ActionContext,
    policy: PolicySet,
) -> PolicyResult:
    """
    Evaluate an action using deterministic rules.

    Unknown actions are denied by default.
    No LLM or external service participates in this decision.
    """

    matching_rules = [
        rule
        for rule in policy.rules
        if rule.enabled and rule.action_type == action.action_type
    ]

    if not matching_rules:
        return PolicyResult(
            decision=policy.default_decision,
            reason=f"No matching rule for action: {action.action_type}",
        )

    selected_rule = max(
        matching_rules,
        key=lambda rule: DECISION_PRIORITY[rule.decision],
    )

    return PolicyResult(
        decision=selected_rule.decision,
        matched_rule=selected_rule.action_type,
        reason=f"Matched policy rule: {selected_rule.action_type}",
    )
