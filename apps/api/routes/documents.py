from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select

from apps.api.deps import get_current_principal, get_request_id, resolve_workspace_id
from apps.api.schemas import ApiEnvelope, ResponseMeta
from apps.workers.tasks import enqueue_document_ingestion
from backend.core.config import get_settings
from backend.core.exceptions import NotFoundError, ValidationError
from backend.database.models import Chunk, Document, DocumentVersion, IngestionJob
from backend.database.session import tenant_session
from backend.modules.ingestion.service import (
    MAX_UPLOAD_BYTES,
    create_document_from_bytes,
    create_presigned_document_upload,
    queue_reprocess_document,
    retire_document_knowledge,
)
from backend.modules.security.service import AuthPrincipal, authorize_project_in_session, authorize_workspace
from backend.modules.snapshots.service import invalidate_snapshot
from backend.providers.storage.service import get_storage_provider

router = APIRouter(prefix="/v1/documents", tags=["documents"])


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    workspace_id: UUID
    project_id: UUID
    title: str
    filename: str
    mime_type: str
    current_version_id: UUID | None
    status: str
    metadata_: dict[str, Any] = Field(alias="metadata_", serialization_alias="metadata")
    created_at: datetime
    updated_at: datetime


class DocumentVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    document_id: UUID
    version_number: int
    content_checksum: str
    size_bytes: int
    page_count: int | None
    summary: str | None
    parse_status: str
    created_at: datetime


class IngestionJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    document_id: UUID
    document_version_id: UUID
    status: str
    stage: str
    progress_pct: int
    error_message: str | None
    stats: dict[str, Any]
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


class UploadAcceptedOut(BaseModel):
    document: DocumentOut
    version: DocumentVersionOut
    job: IngestionJobOut
    deduplicated: bool = False


class PresignRequest(BaseModel):
    project_id: UUID
    filename: str = Field(min_length=1, max_length=512)
    mime_type: str = "application/octet-stream"
    size_bytes: int = Field(ge=0)
    title: str | None = None


class ChunkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    document_id: UUID
    document_version_id: UUID
    parent_chunk_id: UUID | None
    chunk_level: str
    chunk_index: int
    content: str
    token_count: int
    heading_path: list[str]
    page_number: int | None
    start_offset: int | None
    end_offset: int | None
    created_at: datetime


@router.get("", response_model=ApiEnvelope[list[DocumentOut]])
async def list_documents(
    project_id: UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[list[DocumentOut]]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    async with tenant_session(workspace_id) as session:
        stmt = select(Document).where(
            Document.workspace_id == workspace_id,
            Document.deleted_at.is_(None),
        )
        effective_project = project_id or (principal.project_id if principal.kind == "api_key" else None)
        if effective_project is not None:
            await authorize_project_in_session(session, principal, workspace_id, effective_project)
            stmt = stmt.where(Document.project_id == effective_project)
        if status_filter:
            stmt = stmt.where(Document.status == status_filter)
        stmt = stmt.order_by(Document.updated_at.desc())
        docs = (await session.scalars(stmt)).all()
        items = [DocumentOut.model_validate(d) for d in docs]
    return ApiEnvelope(data=items, meta=ResponseMeta(request_id=request_id, total=len(items)))


@router.post("/upload", response_model=ApiEnvelope[UploadAcceptedOut], status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    project_id: UUID = Form(...),
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    document_id: UUID | None = Form(default=None),
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[UploadAcceptedOut]:
    await authorize_workspace(principal, workspace_id, min_role="member", required_scope="write")
    content = await file.read()
    async with tenant_session(workspace_id) as session:
        doc, ver, job, deduplicated = await create_document_from_bytes(
            session,
            workspace_id=workspace_id,
            project_id=project_id,
            principal=principal,
            filename=file.filename or "upload.txt",
            content=content,
            mime_type=file.content_type or "application/octet-stream",
            title=title,
            document_id=document_id,
        )
        out = UploadAcceptedOut(
            document=DocumentOut.model_validate(doc),
            version=DocumentVersionOut.model_validate(ver),
            job=IngestionJobOut.model_validate(job),
            deduplicated=deduplicated,
        )
    if not deduplicated:
        enqueue_document_ingestion(workspace_id, ver.id, job.id)
    return ApiEnvelope(data=out, meta=ResponseMeta(request_id=request_id))


@router.post("/presign", response_model=ApiEnvelope[dict[str, Any]], status_code=status.HTTP_201_CREATED)
async def presign_upload(
    payload: PresignRequest,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict[str, Any]]:
    await authorize_workspace(principal, workspace_id, min_role="member", required_scope="write")
    async with tenant_session(workspace_id) as session:
        res = await create_presigned_document_upload(
            session,
            workspace_id=workspace_id,
            project_id=payload.project_id,
            principal=principal,
            filename=payload.filename,
            mime_type=payload.mime_type,
            size_bytes=payload.size_bytes,
            title=payload.title,
        )
    return ApiEnvelope(data=res, meta=ResponseMeta(request_id=request_id))


@router.put("/local-upload/{storage_key:path}", response_model=ApiEnvelope[dict[str, Any]])
async def local_presigned_put(
    storage_key: str,
    request: Request,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict[str, Any]]:
    settings = get_settings()
    if settings.storage_backend != "local":
        raise ValidationError("Local upload endpoint is only enabled for local storage backend")
    await authorize_workspace(principal, workspace_id, min_role="member", required_scope="write")
    async with tenant_session(workspace_id) as session:
        version = await session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.workspace_id == workspace_id,
                DocumentVersion.storage_key == storage_key,
            )
        )
        if version is None:
            raise NotFoundError("Upload target not found")
        await authorize_project_in_session(
            session, principal, workspace_id, version.project_id, required_scope="write"
        )
        if version.parse_status != "awaiting_upload":
            raise ValidationError("This upload slot has already been used")
    body = await request.body()
    if len(body) > MAX_UPLOAD_BYTES:
        raise ValidationError(f"File size exceeds limit of {MAX_UPLOAD_BYTES} bytes")
    storage = get_storage_provider()
    storage.put_bytes(storage_key, body)
    return ApiEnvelope(
        data={"storage_key": storage_key, "size_bytes": len(body)},
        meta=ResponseMeta(request_id=request_id),
    )


@router.get("/local-download/{storage_key:path}")
async def local_download(
    storage_key: str,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
) -> Response:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    async with tenant_session(workspace_id) as session:
        row = (
            await session.execute(
                select(DocumentVersion, Document)
                .join(Document, Document.id == DocumentVersion.document_id)
                .where(
                    DocumentVersion.workspace_id == workspace_id,
                    DocumentVersion.storage_key == storage_key,
                    Document.deleted_at.is_(None),
                )
            )
        ).first()
        if row is None:
            raise NotFoundError("Stored object not found")
        await authorize_project_in_session(session, principal, workspace_id, row[1].project_id)
    return Response(
        content=get_storage_provider().get_bytes(storage_key),
        media_type="application/octet-stream",
    )


@router.post("/{document_id}/process", response_model=ApiEnvelope[IngestionJobOut], status_code=status.HTTP_202_ACCEPTED)
async def trigger_process_document(
    document_id: UUID,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[IngestionJobOut]:
    await authorize_workspace(principal, workspace_id, min_role="member", required_scope="write")
    async with tenant_session(workspace_id) as session:
        job = await queue_reprocess_document(
            session,
            workspace_id=workspace_id,
            document_id=document_id,
            principal=principal,
        )
        out = IngestionJobOut.model_validate(job)
    enqueue_document_ingestion(workspace_id, job.document_version_id, job.id)
    return ApiEnvelope(data=out, meta=ResponseMeta(request_id=request_id))


@router.get("/{document_id}/status", response_model=ApiEnvelope[IngestionJobOut])
async def get_document_status(
    document_id: UUID,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[IngestionJobOut]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    async with tenant_session(workspace_id) as session:
        doc = await session.scalar(
            select(Document).where(Document.id == document_id, Document.deleted_at.is_(None))
        )
        if doc is None:
            raise NotFoundError("Document not found")
        await authorize_project_in_session(session, principal, workspace_id, doc.project_id)
        job = await session.scalar(
            select(IngestionJob)
            .where(IngestionJob.document_id == document_id)
            .order_by(IngestionJob.created_at.desc())
            .limit(1)
        )
        if job is None:
            raise NotFoundError("No ingestion job found for document")
        out = IngestionJobOut.model_validate(job)
    return ApiEnvelope(data=out, meta=ResponseMeta(request_id=request_id))


@router.get("/{document_id}", response_model=ApiEnvelope[dict[str, Any]])
async def get_document_detail(
    document_id: UUID,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict[str, Any]]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    async with tenant_session(workspace_id) as session:
        doc = await session.scalar(
            select(Document).where(Document.id == document_id, Document.deleted_at.is_(None))
        )
        if doc is None:
            raise NotFoundError("Document not found")
        await authorize_project_in_session(session, principal, workspace_id, doc.project_id)
        versions = (
            await session.scalars(
                select(DocumentVersion)
                .where(DocumentVersion.document_id == doc.id)
                .order_by(DocumentVersion.version_number.desc())
            )
        ).all()
        payload = {
            "document": DocumentOut.model_validate(doc).model_dump(by_alias=True),
            "versions": [DocumentVersionOut.model_validate(v).model_dump() for v in versions],
        }
    return ApiEnvelope(data=payload, meta=ResponseMeta(request_id=request_id))


@router.get("/{document_id}/chunks", response_model=ApiEnvelope[list[ChunkOut]])
async def get_document_chunks(
    document_id: UUID,
    level: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[list[ChunkOut]]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    async with tenant_session(workspace_id) as session:
        doc = await session.scalar(
            select(Document).where(Document.id == document_id, Document.deleted_at.is_(None))
        )
        if doc is None or doc.current_version_id is None:
            raise NotFoundError("Document not found")
        await authorize_project_in_session(session, principal, workspace_id, doc.project_id)
        stmt = select(Chunk).where(Chunk.document_version_id == doc.current_version_id)
        if level:
            stmt = stmt.where(Chunk.chunk_level == level)
        stmt = stmt.order_by(Chunk.chunk_index.asc()).limit(limit).offset(offset)
        chunks = (await session.scalars(stmt)).all()
        items = [ChunkOut.model_validate(c) for c in chunks]
    return ApiEnvelope(
        data=items,
        meta=ResponseMeta(request_id=request_id, total=len(items), limit=limit, offset=offset),
    )


@router.get("/{document_id}/content", response_model=ApiEnvelope[dict[str, Any]])
async def get_document_content(
    document_id: UUID,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict[str, Any]]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    async with tenant_session(workspace_id) as session:
        doc = await session.scalar(
            select(Document).where(Document.id == document_id, Document.deleted_at.is_(None))
        )
        if doc is None or doc.current_version_id is None:
            raise NotFoundError("Document not found")
        await authorize_project_in_session(session, principal, workspace_id, doc.project_id)
        ver = await session.scalar(select(DocumentVersion).where(DocumentVersion.id == doc.current_version_id))
        if ver is None:
            raise NotFoundError("Document version not found")

    storage = get_storage_provider()
    raw_bytes = storage.get_bytes(ver.storage_key)
    is_text = doc.filename.lower().endswith(
        (".md", ".markdown", ".txt", ".json", ".csv", ".html", ".py", ".js", ".ts", ".tsx", ".sql", ".yaml", ".yml")
    )
    text_preview = raw_bytes.decode("utf-8", errors="replace") if is_text else (ver.summary or "")
    return ApiEnvelope(
        data={
            "document_id": str(doc.id),
            "version_id": str(ver.id),
            "filename": doc.filename,
            "mime_type": doc.mime_type,
            "summary": ver.summary,
            "content": text_preview,
        },
        meta=ResponseMeta(request_id=request_id),
    )


@router.delete("/{document_id}", response_model=ApiEnvelope[dict[str, str]])
async def delete_document(
    document_id: UUID,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict[str, str]]:
    await authorize_workspace(principal, workspace_id, min_role="admin", required_scope="admin")
    async with tenant_session(workspace_id) as session:
        doc = await session.scalar(
            select(Document).where(Document.id == document_id, Document.deleted_at.is_(None))
        )
        if doc is None:
            raise NotFoundError("Document not found")
        await authorize_project_in_session(session, principal, workspace_id, doc.project_id)
        await session.execute(delete(Chunk).where(Chunk.document_id == doc.id))
        doc.deleted_at = datetime.now(UTC)
        doc.status = "deleted"
        await retire_document_knowledge(session, doc.id, status="retracted")
        await invalidate_snapshot(session, doc.project_id)
    return ApiEnvelope(
        data={"id": str(document_id), "status": "deleted"},
        meta=ResponseMeta(request_id=request_id),
    )
