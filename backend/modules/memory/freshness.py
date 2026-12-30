"""A record that names a file is worth a second look once that file changes."""

import re
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.models import Document, DocumentVersion, MemoryEvent

_PATH = re.compile(r"(?<![\w/\\.-])(?:[\w.-]+[/\\])*[\w-]+(?:\.[\w-]+)*\.(?:py|tsx?|jsx?|go|rs|java|rb|php|cs|c|cpp|h|sql|sh|ya?ml|toml|json|md)\b")


def paths_in(text: str) -> set[str]:
    return {m.replace("\\", "/").lower() for m in _PATH.findall(text)}


def _names(file: str, mention: str) -> bool:
    return file == mention or file.endswith("/" + mention) or ("/" in file and mention.endswith("/" + file))


async def changed_files(session: AsyncSession, events: list[MemoryEvent]) -> dict[UUID, str]:
    """For each record: the named files that got a new version after it was last checked."""
    mentions = {e.id: found for e in events if (found := paths_in(e.content))}
    if not mentions:
        return {}
    rows = (
        await session.execute(
            select(Document.filename, DocumentVersion.created_at)
            .join(DocumentVersion, DocumentVersion.document_id == Document.id)
            .where(
                Document.project_id.in_({e.project_id for e in events}), Document.deleted_at.is_(None),
                DocumentVersion.version_number > 1,
            )
            .order_by(DocumentVersion.created_at.desc())
            .limit(2000)
        )
    ).all()
    latest: dict[str, datetime] = {}
    for filename, at in rows:
        latest.setdefault(filename.lower(), at)

    out: dict[UUID, str] = {}
    for event in events:
        checked = (event.metadata_ or {}).get("checked_at")
        since = datetime.fromisoformat(checked) if checked else event.created_at
        hit = sorted(
            file for file, at in latest.items()
            if at > since and any(_names(file, m) for m in mentions.get(event.id, ()))
        )
        if hit:
            out[event.id] = f"{', '.join(hit[:3])} changed after this was last checked."
    return out
