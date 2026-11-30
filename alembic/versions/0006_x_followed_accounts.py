"""Persist followed X accounts and public post IDs."""

import sqlalchemy as sa

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "x_accounts",
        sa.Column("handle", sa.String(15), primary_key=True),
        sa.Column("followed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("user_id", sa.String(20)),
        sa.Column("since_id", sa.String(20)),
        sa.Column("page_cursor", sa.Text()),
        sa.Column("newest_id", sa.String(20)),
        sa.Column("checked_at", sa.DateTime(timezone=True)),
        sa.Column("error", sa.String(40)),
    )
    op.create_table(
        "x_posts",
        sa.Column("id", sa.String(20), primary_key=True),
        sa.Column(
            "handle", sa.String(15), sa.ForeignKey("x_accounts.handle"), nullable=False
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_x_posts_published_at", "x_posts", ["published_at"])


def downgrade() -> None:
    op.drop_table("x_posts")
    op.drop_table("x_accounts")
