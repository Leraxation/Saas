"""Users, sessions, throttling, settings, and the restricted application role.

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

CREATE_APP_ROLE = """
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'secops_app') THEN
    CREATE ROLE secops_app NOLOGIN;
  END IF;
END $$
"""


def upgrade() -> None:
    timestamp = sa.DateTime(timezone=True)
    op.create_table(
        "users",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False),
        sa.Column("password_hash", sa.String(255)),
        sa.Column("setup_token_hash", sa.String(64), unique=True),
        sa.Column("setup_expires_at", timestamp),
        sa.Column("mfa_secret_encrypted", sa.String(255)),
        sa.Column("mfa_enabled", sa.Boolean, nullable=False),
        sa.Column("mfa_last_step", sa.Integer),
        sa.Column("created_at", timestamp, nullable=False),
    )
    op.create_table(
        "sessions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("stage", sa.String(20), nullable=False),
        sa.Column("created_at", timestamp, nullable=False),
        sa.Column("last_seen_at", timestamp, nullable=False),
    )
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"])
    op.create_table(
        "throttle_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("occurred_at", timestamp, nullable=False),
    )
    op.create_index("ix_throttle_events_key", "throttle_events", ["key"])
    op.create_index("ix_throttle_events_occurred_at", "throttle_events", ["occurred_at"])
    settings = op.create_table(
        "system_settings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("lockout_threshold", sa.Integer, nullable=False),
        sa.Column("lockout_window_minutes", sa.Integer, nullable=False),
        sa.Column("retention_days", sa.Integer, nullable=False),
        sa.CheckConstraint("id = 1", name="ck_system_settings_single_row"),
    )
    defaults = {"lockout_threshold": 5, "lockout_window_minutes": 15, "retention_days": 30}
    op.bulk_insert(settings, [{"id": 1, **defaults}])
    if op.get_bind().dialect.name == "postgresql":
        op.execute(CREATE_APP_ROLE)
        op.execute("GRANT SELECT, INSERT, UPDATE ON users TO secops_app")
        op.execute(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON sessions, throttle_events TO secops_app"
        )
        op.execute("GRANT SELECT, UPDATE ON system_settings TO secops_app")
        op.execute("GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO secops_app")


def downgrade() -> None:
    for table in ("system_settings", "throttle_events", "sessions", "users"):
        op.drop_table(table)
