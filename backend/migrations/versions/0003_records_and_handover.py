"""Whole-record search (text and meaning), and task handover fields.

Only adds columns and indexes. No stored text is changed. Records saved earlier are found by
their words straight away; run infrastructure/scripts/backfill_records.py to add search by
meaning and short titles to them.

Revision ID: 0003_records_and_handover
Revises: 0002_tasks
"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision = "0003_records_and_handover"
down_revision = "0002_tasks"
branch_labels = None
depends_on = None

SEARCH_TEXT = {
    "memory_events": (
        "setweight(to_tsvector('english', coalesce(title, left(split_part(content, E'\\n', 1), 200))), 'A')"
        " || setweight(to_tsvector('english', content), 'B')"
    ),
    "facts": "to_tsvector('english', topic || ' ' || statement)",
    "decisions": (
        "setweight(to_tsvector('english', title), 'A') || "
        "setweight(to_tsvector('english', summary || ' ' || rationale), 'B')"
    ),
    "episodes": "to_tsvector('english', title || ' ' || goal || ' ' || summary)",
    "agent_tasks": (
        "setweight(to_tsvector('english', title), 'A') || "
        "setweight(to_tsvector('english', goal || ' ' || scope), 'B')"
    ),
    "task_entries": "to_tsvector('english', content)",
}


def _uuid(name: str, table: str) -> sa.Column:
    return sa.Column(
        name, postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{table}.id", ondelete="SET NULL"), nullable=True
    )


def upgrade() -> None:
    op.add_column("memory_events", sa.Column("title", sa.String(300), nullable=True))
    op.add_column("memory_events", _uuid("task_id", "agent_tasks"))
    op.add_column("memory_events", _uuid("embedding_model_id", "embedding_models"))
    op.add_column("memory_events", sa.Column("embedding", Vector(1024), nullable=True))
    op.create_index("ix_memory_events_task_id", "memory_events", ["task_id"])

    op.add_column("agent_tasks", sa.Column("scope", sa.Text(), nullable=False, server_default=""))
    op.add_column(
        "agent_tasks",
        sa.Column("refs", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.add_column("agent_tasks", sa.Column("worker_id", sa.String(255), nullable=True))
    op.add_column("agent_tasks", sa.Column("worker_name", sa.String(120), nullable=True))
    op.add_column("agent_tasks", sa.Column("worker_seen_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("task_entries", sa.Column("author_name", sa.String(120), nullable=True))

    for table, expression in SEARCH_TEXT.items():
        op.add_column(
            table,
            sa.Column("search_tsv", postgresql.TSVECTOR(), sa.Computed(expression, persisted=True), nullable=True),
        )
        op.create_index(f"ix_{table}_search_tsv", table, ["search_tsv"], postgresql_using="gin")
    op.execute(
        "CREATE INDEX ix_memory_events_embedding_hnsw ON memory_events USING hnsw (embedding vector_cosine_ops);"
    )
    # Facts are looked up by the record they came from on every search
    op.execute("CREATE INDEX ix_facts_memory_event ON facts ((metadata ->> 'memory_event_id'));")
    op.execute("CREATE INDEX ix_decisions_memory_event ON decisions ((metadata ->> 'memory_event_id'));")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_facts_memory_event;")
    op.execute("DROP INDEX IF EXISTS ix_decisions_memory_event;")
    for table in SEARCH_TEXT:
        op.drop_column(table, "search_tsv")
    op.drop_column("task_entries", "author_name")
    for column in ("worker_seen_at", "worker_name", "worker_id", "refs", "scope"):
        op.drop_column("agent_tasks", column)
    for column in ("embedding", "embedding_model_id", "task_id", "title"):
        op.drop_column("memory_events", column)
