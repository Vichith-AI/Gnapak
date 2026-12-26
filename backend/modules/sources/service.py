"""Open anything Gnapak returned an id for, in full: a record, a file, a passage or a task."""

import asyncio
import re
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.exceptions import NotFoundError, ValidationError
from backend.database.models import (
    AgentTask,
    Chunk,
    Decision,
    Document,
    DocumentVersion,
    Episode,
    Fact,
    KnowledgeEvidence,
    MemoryEvent,
)
from backend.modules.ingestion.chunker import count_tokens
from backend.modules.ingestion.parsers import parse_document
from backend.modules.memory.records import parse_record
from backend.modules.memory.refs import find_by_ref
from backend.modules.security.service import AuthPrincipal, authorize_project_in_session
from backend.modules.tasks import service as tasks
from backend.providers.storage.service import get_storage_provider

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$", re.MULTILINE)


def cut(text: str, max_tokens: int, offset: int = 0) -> tuple[str, int | None]:
    """(text that fits, where to continue). Cuts at a line break when there is one near."""
    part = text[offset : offset + max_tokens * 4]
    while part and count_tokens(part) > max_tokens:
        part = part[: int(len(part) * 0.85)]
    end = offset + len(part)
    if end >= len(text):
        return part, None
    line = part.rfind("\n")
    if line > len(part) * 0.6:
        part = part[: line + 1]
    return part, offset + len(part)


def section_of(text: str, name: str) -> str:
    """The part under one heading, down to the next heading of the same level."""
    headings = list(_HEADING.finditer(text))
    wanted = name.strip().lstrip("#").strip().lower()
    match = next((h for h in headings if h[2].lower() == wanted), None) or next(
        (h for h in headings if wanted in h[2].lower()), None
    )
    if match is None:
        titles = "; ".join(h[2] for h in headings[:25]) or "none"
        raise NotFoundError(f"No section called '{name}'. Sections in this file: {titles}")
    end = next((h.start() for h in headings if h.start() > match.start() and len(h[1]) <= len(match[1])), len(text))
    return text[match.start() : end].strip()


async def document_text(session: AsyncSession, doc: Document) -> str:
    if doc.current_version_id is None:
        raise NotFoundError("This file has not been read yet. Try again in a minute.")
    version = await session.get(DocumentVersion, doc.current_version_id)
    if version is None:
        raise NotFoundError("This file's content is missing")
    raw = await asyncio.to_thread(get_storage_provider().get_bytes, version.storage_key)
    if doc.filename.lower().endswith((".pdf", ".docx")):
        return (await asyncio.to_thread(parse_document, raw, doc.filename)).raw_text
    return raw.decode("utf-8", errors="replace")


async def open_source(
    session: AsyncSession, *, workspace_id: UUID, principal: AuthPrincipal, ref: str,
    section: str | None = None, max_tokens: int = 4000, offset: int = 0,
) -> dict[str, Any]:
    if offset < 0:
        raise ValidationError("offset cannot be negative")
    row = await find_by_ref(
        session, workspace_id, ref, (MemoryEvent, Document, Decision, Fact, AgentTask, Episode, Chunk)
    )
    if row is None or getattr(row, "deleted_at", None) is not None:
        raise NotFoundError(f"Nothing has the id '{ref}'. Use an id that search_context returned.")
    await authorize_project_in_session(session, principal, workspace_id, row.project_id, required_scope="read")

    if isinstance(row, AgentTask):
        return {
            "type": "task",
            **await tasks.resume_task(
                session, workspace_id=workspace_id, principal=principal, task_id=row.id, max_tokens=max_tokens
            ),
        }
    out: dict[str, Any] = {"id": str(row.id)}
    if isinstance(row, Document | Chunk):
        doc = row if isinstance(row, Document) else await session.get(Document, row.document_id)
        if doc is None or doc.deleted_at is not None:
            raise NotFoundError("The file this came from was deleted")
        text = await document_text(session, doc)
        out |= {"type": "file", "id": str(doc.id), "filename": doc.filename, "title": doc.title}
        if isinstance(row, Chunk) and not section and not offset:
            text = row.content
            out["type"] = "file passage"
        if section:
            text = section_of(text, section)
    elif isinstance(row, MemoryEvent):
        parsed = parse_record(row.content, row.memory_type, row.title)
        text = row.content
        out |= {
            "type": "decision" if parsed.is_decision else row.memory_type,
            "title": parsed.title,
            "status": row.validation_status,
            "saved_by": (row.metadata_ or {}).get("agent_name"),
            "saved_at": row.created_at.isoformat(timespec="minutes"),
        }
        if row.task_id:
            out["task_id"] = str(row.task_id)
        if replaced := (row.metadata_ or {}).get("superseded_by"):
            out["replaced_by"] = replaced
        changed = (
            await session.scalars(
                select(Fact).where(
                    Fact.metadata_["memory_event_id"].astext == str(row.id),
                    Fact.status.in_(["superseded", "rejected", "retracted"]),
                )
            )
        ).all()
        if changed and row.validation_status not in {"superseded", "rejected"}:
            out["no_longer_true"] = [f.statement[:300] for f in changed[:10]]
    elif isinstance(row, Episode):
        text = "\n".join(x for x in (row.goal, row.summary, *[f"Unfinished: {t}" for t in row.unfinished_tasks]) if x)
        out |= {"type": "session", "title": row.title, "agent": row.agent_name}
    else:
        text = row.statement if isinstance(row, Fact) else "\n".join(x for x in (row.summary, row.rationale) if x)
        out |= {"type": "fact" if isinstance(row, Fact) else "decision", "status": row.status}
        if isinstance(row, Decision):
            out["title"] = row.title
        origin = (
            await session.execute(
                select(Chunk.content, Document.id, Document.filename)
                .join(KnowledgeEvidence, KnowledgeEvidence.chunk_id == Chunk.id)
                .join(Document, Document.id == Chunk.document_id)
                .where(KnowledgeEvidence.knowledge_id == row.id, Document.deleted_at.is_(None))
                .limit(1)
            )
        ).first()
        if origin:
            out |= {"file": origin.filename, "file_id": str(origin.id), "passage": cut(origin.content, max_tokens // 2)[0]}
    out["content"], more = cut(text, max_tokens, offset)
    if more is not None:
        out["continue_with_offset"] = more
    return out
