"""Give records saved before migration 0003 a title and a meaning vector.

Safe to run more than once: it only fills what is empty and changes no text, status or date.

    python infrastructure/scripts/backfill_records.py --dry-run
    python infrastructure/scripts/backfill_records.py
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sqlalchemy import or_, select  # noqa: E402

from backend.database.models import MemoryEvent, Project  # noqa: E402
from backend.database.session import system_session  # noqa: E402
from backend.modules.ingestion.service import ensure_default_embedding_model  # noqa: E402
from backend.modules.memory.records import parse_record  # noqa: E402
from backend.providers.embeddings.service import get_embedding_provider  # noqa: E402

BATCH = 64


async def main(dry_run: bool) -> None:
    provider = get_embedding_provider()
    async with system_session(bypass_rls=True) as session:
        model = await ensure_default_embedding_model(session)
        model_id = model.id
    print(f"Embedding model: {provider.provider_name} / {provider.model_name}")
    missing = or_(
        MemoryEvent.title.is_(None),
        MemoryEvent.title == "",
        MemoryEvent.embedding.is_(None),
        MemoryEvent.embedding_model_id.is_distinct_from(model_id),
    )
    last, titled, embedded = None, 0, 0
    while True:
        async with system_session(bypass_rls=True) as session:
            stmt = (
                select(MemoryEvent)
                .join(Project, Project.id == MemoryEvent.project_id)
                .where(missing, MemoryEvent.operation != "stale_report", Project.deleted_at.is_(None))
                .order_by(MemoryEvent.id)
                .limit(BATCH)
            )
            rows = list(await session.scalars(stmt.where(MemoryEvent.id > last) if last else stmt))
            if not rows:
                break
            last = rows[-1].id
            titles = [r.title or parse_record(r.content, r.memory_type, None).title[:300] for r in rows]
            titled += sum(not r.title for r in rows)
            stale = [
                (r, t) for r, t in zip(rows, titles, strict=True) if r.embedding_model_id != model_id
            ]
            embedded += len(stale)
            if dry_run:
                continue
            for row, title in zip(rows, titles, strict=True):
                row.title = title
            if stale:
                vectors = await provider.embed_texts([f"{t}\n{r.content}"[:8000] for r, t in stale])
                for (row, _), vector in zip(stale, vectors, strict=True):
                    row.embedding, row.embedding_model_id = vector, model_id
        print(f"  {titled} titles, {embedded} vectors so far")
    print(f"{'Would fill' if dry_run else 'Filled'} {titled} titles and {embedded} vectors.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    asyncio.run(main(parser.parse_args().dry_run))
