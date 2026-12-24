"""Журнал рекомендаций существующих партий без реконструкции прошлых решений."""

import sqlalchemy as sa
from alembic import op

revision = "v2_advice_history"
down_revision = "v2_demand_signals"


def upgrade():
    op.create_table(
        "advice_changes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("store_id", sa.Integer, sa.ForeignKey("shops.id"), nullable=False),
        sa.Column(
            "batch_id",
            sa.Integer,
            sa.ForeignKey("batches.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("at", sa.DateTime, nullable=False),
        sa.Column("payload", sa.JSON, nullable=False),
    )
    op.create_index("ix_advice_changes_store_id", "advice_changes", ["store_id"])
    op.create_index(
        "ix_advice_latest", "advice_changes", ["store_id", "batch_id", "id"]
    )


def downgrade():
    raise RuntimeError(
        "Откат удалит историю рекомендаций. Восстановите резервную копию."
    )
