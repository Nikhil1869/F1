"""One durable draft per account."""

from alembic import op
import sqlalchemy as sa

revision = "0002_fantasy"
down_revision = "0001_accounts"


def upgrade():
    op.create_table(
        "fantasy_team",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("user.id"), primary_key=True),
        sa.Column("drivers", sa.JSON(), nullable=False),
        sa.Column("budget_mode", sa.Boolean(), nullable=False),
    )


def downgrade():
    op.drop_table("fantasy_team")
