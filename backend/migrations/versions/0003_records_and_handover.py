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

    # Row security hides an index from any operator Postgres does not know to be safe, and text
    # match is one of them: every search read every record of every customer. Text match reports
    # nothing about the rows it reads, so it is declared safe. This needs a superuser; without one,
    # search stays correct but slow. The index starts with the project, so customers do not slow
    # each other down.
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gin;")
    op.execute(
        """
        DO $$ BEGIN
            ALTER FUNCTION pg_catalog.ts_match_vq(tsvector, tsquery) LEAKPROOF;
        EXCEPTION WHEN insufficient_privilege THEN
            RAISE WARNING 'Run as a superuser: ALTER FUNCTION pg_catalog.ts_match_vq(tsvector, tsquery) LEAKPROOF';
        END $$;
        """
    )
    for table, expression in SEARCH_TEXT.items():
        op.add_column(
            table,
            sa.Column("search_tsv", postgresql.TSVECTOR(), sa.Computed(expression, persisted=True), nullable=True),
        )
    op.drop_index("ix_chunks_search_tsv", table_name="chunks")
    for table in (*SEARCH_TEXT, "chunks"):
        op.create_index(f"ix_{table}_project_words", table, ["project_id", "search_tsv"], postgresql_using="gin")
    op.execute(
        "CREATE INDEX ix_memory_events_embedding_hnsw ON memory_events USING hnsw (embedding vector_cosine_ops);"
    )
    # Facts are looked up by the record they came from on every search
    for table in ("facts", "decisions"):
        op.add_column(
            table,
            sa.Column(
                "memory_event_id", postgresql.UUID(as_uuid=True),
                sa.Computed("(metadata ->> 'memory_event_id')::uuid", persisted=True), nullable=True,
            ),
        )
        op.create_index(f"ix_{table}_memory_event", table, ["memory_event_id"])
    # Large projects: a sample by id, the newest first, and "is this text already saved?"
    op.create_index("ix_memory_events_project_operation", "memory_events", ["project_id", "operation"])
    # 0001 already creates ix_memory_events_project_id on project_id alone.
    op.create_index("ix_memory_events_project_record", "memory_events", ["project_id", "id"])
    op.create_index("ix_memory_events_project_created", "memory_events", ["project_id", "created_at"])
    op.execute("CREATE INDEX ix_memory_events_same_text ON memory_events (project_id, md5(content));")
    op.create_index("ix_chunks_project_record", "chunks", ["project_id", "id"])
    op.create_index("ix_knowledge_evidence_record", "knowledge_evidence", ["knowledge_id", "stance"])


def downgrade() -> None:
    op.drop_index("ix_knowledge_evidence_record", table_name="knowledge_evidence")
    op.drop_index("ix_chunks_project_record", table_name="chunks")
    for name in ("same_text", "project_created", "project_record", "project_operation"):
        op.drop_index(f"ix_memory_events_{name}", table_name="memory_events")
    op.drop_index("ix_chunks_project_words", table_name="chunks")
    op.create_index("ix_chunks_search_tsv", "chunks", ["search_tsv"], postgresql_using="gin")
    op.drop_column("facts", "memory_event_id")
    op.drop_column("decisions", "memory_event_id")
    for table in SEARCH_TEXT:
        op.drop_column(table, "search_tsv")
    op.drop_column("task_entries", "author_name")
    for column in ("worker_seen_at", "worker_name", "worker_id", "refs", "scope"):
        op.drop_column("agent_tasks", column)
    for column in ("embedding", "embedding_model_id", "task_id", "title"):
        op.drop_column("memory_events", column)
