"""Long-running tasks, and password-change tracking for session invalidation.

Revision ID: 0002_tasks
Revises: 0001_initial_schema
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002_tasks"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def _ref(name: str, table: str) -> sa.Column:
    return sa.Column(
        name, postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{table}.id", ondelete="CASCADE"), nullable=False
    )


def _timestamp(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.add_column("users", sa.Column("password_changed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "agent_tasks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _ref("workspace_id", "workspaces"),
        _ref("project_id", "projects"),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("goal", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("steps", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("created_by", sa.String(255), nullable=False),
        _timestamp("created_at"),
        _timestamp("updated_at"),
    )
    op.create_table(
        "task_entries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _ref("workspace_id", "workspaces"),
        _ref("project_id", "projects"),
        _ref("task_id", "agent_tasks"),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("author", sa.String(255), nullable=False),
        _timestamp("created_at"),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )
    for table in ("agent_tasks", "task_entries"):
        for column in ("workspace_id", "project_id"):
            op.create_index(f"ix_{table}_{column}", table, [column])
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO gnapak_app;")
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
        condition = (
            "current_setting('app.rls_bypass', true) = 'on' OR "
            "workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid"
        )
        op.execute(
            f"CREATE POLICY tenant_isolation_{table} ON {table} "
            f"USING ({condition}) WITH CHECK ({condition});"
        )
    op.create_index("ix_task_entries_task_id", "task_entries", ["task_id"])


def downgrade() -> None:
    op.drop_table("task_entries")
    op.drop_table("agent_tasks")
    op.drop_column("users", "password_changed_at")
