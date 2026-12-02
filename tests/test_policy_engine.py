
from backend.app.services.policy_engine import (
    ActionContext,
    Decision,
    PolicyRule,
    PolicySet,
    evaluate_policy,
)


def make_action(action_type: str) -> ActionContext:
    return ActionContext(
        agent_id="test-agent",
        action_type=action_type,
        target_resource="test-resource",
    )


def make_policy() -> PolicySet:
    return PolicySet(
        name="default-policy",
        rules=[
            PolicyRule(action_type="read_email", decision=Decision.ALLOW),
            PolicyRule(action_type="list_files", decision=Decision.ALLOW),
            PolicyRule(action_type="draft_email", decision=Decision.ALLOW),
            PolicyRule(
                action_type="send_email",
                decision=Decision.REQUIRE_APPROVAL,
            ),
            PolicyRule(
                action_type="delete_file",
                decision=Decision.REQUIRE_APPROVAL,
            ),
            PolicyRule(
                action_type="sign_contract",
                decision=Decision.REQUIRE_APPROVAL,
            ),
        ],
    )


def test_read_email_is_allowed():
    result = evaluate_policy(make_action("read_email"), make_policy())
    assert result.decision == Decision.ALLOW


def test_send_email_requires_approval():
    result = evaluate_policy(make_action("send_email"), make_policy())
    assert result.decision == Decision.REQUIRE_APPROVAL


def test_sign_contract_requires_approval():
    result = evaluate_policy(make_action("sign_contract"), make_policy())
    assert result.decision == Decision.REQUIRE_APPROVAL


def test_unknown_action_is_denied():
    result = evaluate_policy(make_action("transfer_money"), make_policy())
    assert result.decision == Decision.DENY


def test_disabled_rule_is_ignored():
    policy = PolicySet(
        name="test",
        rules=[
            PolicyRule(
                action_type="read_email",
                decision=Decision.ALLOW,
                enabled=False,
            )
        ],
    )

    result = evaluate_policy(make_action("read_email"), policy)
    assert result.decision == Decision.DENY


def test_deny_takes_precedence_over_allow():
    policy = PolicySet(
        name="conflict-test",
        rules=[
            PolicyRule(action_type="read_email", decision=Decision.ALLOW),
            PolicyRule(action_type="read_email", decision=Decision.DENY),
        ],
    )

    result = evaluate_policy(make_action("read_email"), policy)
    assert result.decision == Decision.DENY


def test_approval_takes_precedence_over_allow():
    policy = PolicySet(
        name="conflict-test",
        rules=[
            PolicyRule(action_type="send_email", decision=Decision.ALLOW),
            PolicyRule(
                action_type="send_email",
                decision=Decision.REQUIRE_APPROVAL,
            ),
        ],
    )

    result = evaluate_policy(make_action("send_email"), policy)
    assert result.decision == Decision.REQUIRE_APPROVAL
