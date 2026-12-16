"""Create account and saved replay tables. Existing SQLite development files stay separate."""

from alembic import op
import sqlalchemy as sa

revision = "0001_accounts"
down_revision = None


def upgrade():
    op.create_table(
        "user",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("username", sa.String(80), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(256), nullable=False),
    )
    op.create_table(
        "saved_replay",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("event_name", sa.String(120), nullable=False),
        sa.Column("label", sa.String(200)),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.CheckConstraint("year BETWEEN 1950 AND 2100", name="ck_replay_year"),
    )
    op.create_index(
        "ix_replays_owner_created", "saved_replay", ["user_id", "created_at"]
    )


def downgrade():
    # Destructive. Only for empty scratch databases.
    for query in ("SELECT 1 FROM saved_replay LIMIT 1", 'SELECT 1 FROM "user" LIMIT 1'):
        if op.get_bind().execute(sa.text(query)).first():
            raise RuntimeError(
                "Refusing to drop account data. Restore a verified backup instead."
            )
    op.drop_table("saved_replay")
    op.drop_table("user")
