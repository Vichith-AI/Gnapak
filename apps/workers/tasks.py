import asyncio
from datetime import UTC, datetime
from uuid import UUID

import dramatiq
from sqlalchemy import select

from apps.workers.broker import broker  # noqa: F401
from backend.core.exceptions import GnapakError
from backend.core.logging import get_logger
from backend.database.models import Document, DocumentVersion, IngestionJob
from backend.database.session import dispose_engine, tenant_session
from backend.modules.ingestion.service import process_document_version

logger = get_logger(__name__)


async def _set_job_state(
    workspace_id: UUID, job_id: UUID, *, status: str, error: str | None = None
) -> None:
    """Commit a job state on its own so it is visible while (or after) processing."""
    async with tenant_session(workspace_id) as session:
        job = await session.scalar(select(IngestionJob).where(IngestionJob.id == job_id))
        if job is None:
            return
        job.status = status
        job.stage = "processing" if status == "running" else status
        job.error_message = error
        if status == "failed":
            job.completed_at = datetime.now(UTC)
            version = await session.get(DocumentVersion, job.document_version_id)
            document = await session.get(Document, job.document_id)
            if version is not None:
                version.parse_status = "failed"
            if document is not None and document.deleted_at is None:
                document.status = "failed"


async def _run_document_ingestion(workspace_id: UUID, version_id: UUID, job_id: UUID) -> None:
    await _set_job_state(workspace_id, job_id, status="running")
    try:
        async with tenant_session(workspace_id) as session:
            await process_document_version(
                session,
                workspace_id=workspace_id,
                document_version_id=version_id,
                job_id=job_id,
            )
    except Exception as exc:
        logger.exception("Document ingestion failed", document_version_id=str(version_id))
        await _set_job_state(workspace_id, job_id, status="failed", error=str(exc)[:2000])
        raise


async def _run_and_dispose(workspace_id: UUID, version_id: UUID, job_id: UUID) -> None:
    # Each actor call has its own event loop, so it must not leave pooled connections behind
    try:
        await _run_document_ingestion(workspace_id, version_id, job_id)
    except GnapakError:
        return  # permanent (bad input); already recorded, retrying cannot help
    finally:
        await dispose_engine()


@dramatiq.actor(queue_name="ingestion", max_retries=3)
def process_document_actor(workspace_id: str, document_version_id: str, job_id: str) -> None:
    """Dramatiq actor processing a queued document version end-to-end."""
    logger.info(
        "Starting document ingestion actor",
        workspace_id=workspace_id,
        document_version_id=document_version_id,
        job_id=job_id,
    )
    asyncio.run(_run_and_dispose(UUID(workspace_id), UUID(document_version_id), UUID(job_id)))


def enqueue_document_ingestion(workspace_id: UUID, document_version_id: UUID, job_id: UUID) -> None:
    """Enqueue document processing into the Redis-backed Dramatiq ingestion queue."""
    process_document_actor.send(str(workspace_id), str(document_version_id), str(job_id))
