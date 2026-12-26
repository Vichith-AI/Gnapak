import asyncio
from uuid import UUID

import dramatiq

from apps.workers.broker import broker  # noqa: F401
from backend.core.logging import get_logger
from backend.database.session import reset_engine, tenant_session
from backend.modules.ingestion.service import process_document_version
from backend.modules.knowledge.service import consolidate_project_memory

logger = get_logger(__name__)


async def _run_document_ingestion(workspace_id: UUID, version_id: UUID, job_id: UUID) -> None:
    reset_engine()
    try:
        async with tenant_session(workspace_id) as session:
            await process_document_version(
                session,
                workspace_id=workspace_id,
                document_version_id=version_id,
                job_id=job_id,
            )
    finally:
        reset_engine()


@dramatiq.actor(queue_name="ingestion", max_retries=3)
def process_document_actor(workspace_id: str, document_version_id: str, job_id: str) -> None:
    """Dramatiq actor processing a queued document version end-to-end."""
    logger.info(
        "Starting document ingestion actor",
        workspace_id=workspace_id,
        document_version_id=document_version_id,
        job_id=job_id,
    )
    asyncio.run(
        _run_document_ingestion(
            UUID(workspace_id),
            UUID(document_version_id),
            UUID(job_id),
        )
    )


def enqueue_document_ingestion(workspace_id: UUID, document_version_id: UUID, job_id: UUID) -> None:
    """Enqueue document processing into the Redis-backed Dramatiq ingestion queue."""
    process_document_actor.send(str(workspace_id), str(document_version_id), str(job_id))


async def _run_project_consolidation(workspace_id: UUID, project_id: UUID) -> dict:
    reset_engine()
    try:
        async with tenant_session(workspace_id) as session:
            return await consolidate_project_memory(
                session,
                workspace_id=workspace_id,
                project_id=project_id,
            )
    finally:
        reset_engine()


@dramatiq.actor(queue_name="consolidation", max_retries=2)
def consolidate_project_actor(workspace_id: str, project_id: str) -> None:
    """Dramatiq actor consolidating episodic/semantic memory and rebuilding snapshot."""
    asyncio.run(_run_project_consolidation(UUID(workspace_id), UUID(project_id)))
