"""harden approval and execution integrity"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "b4d1514349fc"
down_revision: Union[str, Sequence[str], None] = "d3a2ce366e70"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "approvals",
        sa.Column("payload_hash", sa.String(64), nullable=False),
    )
    op.add_column(
        "approvals",
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "executions",
        sa.Column("payload_hash", sa.String(64), nullable=False),
    )
    op.add_column(
        "executions",
        sa.Column("idempotency_key", sa.String(128), nullable=False),
    )

    op.create_unique_constraint(
        "executions_idempotency_key_key",
        "executions",
        ["idempotency_key"],
    )
    op.create_unique_constraint(
        "executions_action_request_id_key",
        "executions",
        ["action_request_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "executions_action_request_id_key",
        "executions",
        type_="unique",
    )
    op.drop_constraint(
        "executions_idempotency_key_key",
        "executions",
        type_="unique",
    )

    op.drop_column("executions", "idempotency_key")
    op.drop_column("executions", "payload_hash")
    op.drop_column("approvals", "consumed_at")
    op.drop_column("approvals", "payload_hash")
