"""Поддержка наблюдений по товарам и защита от повторной записи продажи."""

import sqlalchemy as sa
from alembic import op

revision = "v2_demand_signals"
down_revision = "p3_shops"


def upgrade():
    op.create_table(
        "demand_signals",
        sa.Column(
            "product_id",
            sa.Integer,
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("store_id", sa.Integer, sa.ForeignKey("shops.id"), nullable=False),
        sa.Column("gtin", sa.String, nullable=False),
        sa.Column("category", sa.String, nullable=False),
        sa.Column("source", sa.String, nullable=False),
        sa.Column("payload", sa.JSON, nullable=False),
    )
    op.create_index("ix_demand_signals_store_id", "demand_signals", ["store_id"])
    op.add_column("movements", sa.Column("event_id", sa.String, nullable=True))
    op.create_index(
        "ux_movements_event", "movements", ["store_id", "event_id"], unique=True
    )


def downgrade():
    raise RuntimeError(
        "Откат удалит наблюдения и защиту от повторных продаж. Восстановите резервную копию."
    )
