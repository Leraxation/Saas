"""Assets, findings, and incidents.

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

TABLES = ("incident_findings", "incident_comments", "incidents", "findings", "asset_tags", "assets")
GRANT = """
GRANT SELECT, INSERT, UPDATE, DELETE
ON assets, asset_tags, findings, incidents, incident_comments, incident_findings TO secops_app
"""


def _dates() -> tuple[sa.Column, sa.Column]:
    timestamp = sa.DateTime(timezone=True)
    return (
        sa.Column("created_at", timestamp, nullable=False),
        sa.Column("updated_at", timestamp, nullable=False),
    )


def upgrade() -> None:
    op.create_table(
        "assets",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("owner", sa.String(200), nullable=False),
        sa.Column("criticality", sa.String(20), nullable=False),
        sa.Column("environment", sa.String(20), nullable=False),
        *_dates(),
    )
    op.create_index("ix_assets_name", "assets", ["name"])
    op.create_table(
        "asset_tags",
        sa.Column("asset_id", sa.Integer, sa.ForeignKey("assets.id"), primary_key=True),
        sa.Column("name", sa.String(50), primary_key=True),
    )
    op.create_index("ix_asset_tags_name", "asset_tags", ["name"])
    op.create_table(
        "findings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("asset_id", sa.Integer, sa.ForeignKey("assets.id"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("severity", sa.Float, nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("evidence_notes", sa.Text, nullable=False),
        *_dates(),
        sa.CheckConstraint("severity >= 0 AND severity <= 10", name="ck_findings_severity"),
    )
    op.create_index("ix_findings_asset_id", "findings", ["asset_id"])
    op.create_index("ix_findings_status", "findings", ["status"])
    op.create_table(
        "incidents",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        *_dates(),
    )
    op.create_index("ix_incidents_status", "incidents", ["status"])
    op.create_table(
        "incident_comments",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("incident_id", sa.Integer, sa.ForeignKey("incidents.id"), nullable=False),
        sa.Column("author_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_incident_comments_incident_id", "incident_comments", ["incident_id"])
    op.create_table(
        "incident_findings",
        sa.Column("incident_id", sa.Integer, sa.ForeignKey("incidents.id"), primary_key=True),
        sa.Column("finding_id", sa.Integer, sa.ForeignKey("findings.id"), primary_key=True),
    )
    op.create_index("ix_incident_findings_finding_id", "incident_findings", ["finding_id"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute(GRANT)
        op.execute("GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO secops_app")


def downgrade() -> None:
    for table in TABLES:
        op.drop_table(table)
