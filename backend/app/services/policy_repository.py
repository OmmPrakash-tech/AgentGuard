
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.authorization_policy import AuthorizationPolicy
from backend.app.services.policy_engine import PolicySet


class PolicyConfigurationError(Exception):
    """Raised when stored policy configuration is ambiguous or invalid."""


def create_policy(
    db: Session,
    policy: PolicySet,
    description: str | None = None,
) -> AuthorizationPolicy:
    """
    Save a policy and make it the active version for its name.

    The caller is responsible for committing or rolling back the transaction.
    """

    # Deactivate previous active versions with the same name.
    existing = db.scalars(
        select(AuthorizationPolicy).where(
            AuthorizationPolicy.name == policy.name,
            AuthorizationPolicy.is_active.is_(True),
        )
    ).all()

    for item in existing:
        item.is_active = False

    record = AuthorizationPolicy(
        name=policy.name,
        description=description,
        rules={
            "default_decision": policy.default_decision.value,
            "rules": [
                rule.model_dump(mode="json")
                for rule in policy.rules
            ],
        },
        is_active=True,
    )

    db.add(record)
    db.flush()

    return record


def get_active_policy(
    db: Session,
    name: str,
) -> PolicySet | None:
    """Load and validate the active policy with the given name."""

    records = db.scalars(
        select(AuthorizationPolicy).where(
            AuthorizationPolicy.name == name,
            AuthorizationPolicy.is_active.is_(True),
        )
    ).all()

    if not records:
        return None

    if len(records) != 1:
        raise PolicyConfigurationError(
            f"Multiple active policies found for: {name}"
        )

    record = records[0]

    try:
        return PolicySet.model_validate({
            "name": record.name,
            **record.rules,
        })
    except Exception as exc:
        raise PolicyConfigurationError(
            f"Stored policy '{name}' is invalid"
        ) from exc


def deactivate_policy(
    db: Session,
    policy_id: uuid.UUID,
) -> bool:
    """Deactivate a policy by its database ID."""

    record = db.get(AuthorizationPolicy, policy_id)

    if record is None:
        return False

    record.is_active = False
    db.flush()

    return True
