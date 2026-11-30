"""Persist per-symbol chart drawings and settings."""

import sqlalchemy as sa

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chart_layouts",
        sa.Column("symbol", sa.String(100), primary_key=True),
        sa.Column("layout", sa.JSON, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("chart_layouts")
