"""Long-running work that outlives a single agent session."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Computed, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from backend.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utcnow


def _tenant_column(table: str) -> Mapped[uuid.UUID]:
    return mapped_column(
        PG_UUID(as_uuid=True), ForeignKey(f"{table}.id", ondelete="CASCADE"), nullable=False, index=True
    )


class AgentTask(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "agent_tasks"

    workspace_id: Mapped[uuid.UUID] = _tenant_column("workspaces")
    project_id: Mapped[uuid.UUID] = _tenant_column("projects")
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    goal: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    created_by: Mapped[str] = mapped_column(String(255), nullable=False)
    scope: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    # {"files": [...], "branches": [...], "commits": [...], "links": [...]}
    refs: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    # Who touched it last, so two agents do not work on the same thing unknowingly
    worker_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    worker_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    worker_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    search_tsv: Mapped[Any] = mapped_column(
        TSVECTOR,
        Computed(
            "setweight(to_tsvector('english', title), 'A') || "
            "setweight(to_tsvector('english', goal || ' ' || scope), 'B')",
            persisted=True,
        ),
        nullable=True,
        deferred=True,
    )


class TaskEntry(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "task_entries"

    workspace_id: Mapped[uuid.UUID] = _tenant_column("workspaces")
    project_id: Mapped[uuid.UUID] = _tenant_column("projects")
    task_id: Mapped[uuid.UUID] = _tenant_column("agent_tasks")
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    author: Mapped[str] = mapped_column(String(255), nullable=False)
    author_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    search_tsv: Mapped[Any] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english', content)", persisted=True),
        nullable=True,
        deferred=True,
    )
