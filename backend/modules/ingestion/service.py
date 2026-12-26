import hashlib
import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.exceptions import NotFoundError, ValidationError
from backend.core.logging import get_logger
from backend.database.models import (
    Chunk,
    ContextSnapshot,
    Decision,
    Document,
    DocumentVersion,
    EmbeddingModel,
    Entity,
    Fact,
    IngestionJob,
    KnowledgeEvidence,
    Relationship,
    Source,
    UsageRecord,
)
from backend.modules.ingestion.chunker import ChunkDraft, build_hierarchical_chunks
from backend.modules.ingestion.parsers import parse_document
from backend.modules.security.service import AuthPrincipal, authorize_project_in_session, record_audit_log
from backend.providers.embeddings.service import get_embedding_provider
from backend.providers.extraction.service import get_extraction_provider
from backend.providers.storage.service import get_storage_provider

logger = get_logger(__name__)

ALLOWED_EXTENSIONS = {
    ".pdf",
    ".md",
    ".markdown",
    ".mdx",
    ".txt",
    ".docx",
    ".json",
    ".csv",
    ".html",
    ".htm",
    ".py",
    ".js",
    ".jsx",
    ".mjs",
    ".ts",
    ".tsx",
    ".yaml",
    ".yml",
    ".sql",
}
MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB


def _validate_file_inputs(filename: str, size_bytes: int) -> str:
    clean_name = filename.replace("\\", "/").split("/")[-1].strip()
    if not clean_name:
        raise ValidationError("Filename cannot be empty")
    if size_bytes > MAX_UPLOAD_BYTES:
        raise ValidationError(f"File size exceeds limit of {MAX_UPLOAD_BYTES} bytes")
    dot_idx = clean_name.rfind(".")
    ext = clean_name[dot_idx:].lower() if dot_idx != -1 else ""
    if ext and ext not in ALLOWED_EXTENSIONS:
        raise ValidationError(f"Unsupported file extension '{ext}'")
    return clean_name


async def ensure_default_embedding_model(session: AsyncSession) -> EmbeddingModel:
    provider = get_embedding_provider()
    existing = await session.scalar(
        select(EmbeddingModel).where(
            EmbeddingModel.provider == provider.provider_name,
            EmbeddingModel.model_name == provider.model_name,
        )
    )
    if existing is not None:
        return existing
    model = EmbeddingModel(
        provider=provider.provider_name,
        model_name=provider.model_name,
        version="1.0",
        dimension=provider.dimension,
        preprocessing_config={"normalize_l2": True},
        is_default=True,
    )
    session.add(model)
    await session.flush()
    return model


async def create_document_from_bytes(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
    filename: str,
    content: bytes,
    mime_type: str = "application/octet-stream",
    title: str | None = None,
    document_id: UUID | None = None,
    metadata: dict[str, Any] | None = None,
) -> tuple[Document, DocumentVersion, IngestionJob, bool]:
    """Store uploaded file bytes, create immutable version & queued ingestion job.

    Returns (document, version, job, deduplicated).
    """
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="write")
    clean_name = _validate_file_inputs(filename, len(content))
    checksum = hashlib.sha256(content).hexdigest()

    if document_id is not None:
        doc = await session.scalar(
            select(Document).where(
                Document.id == document_id,
                Document.project_id == project_id,
                Document.deleted_at.is_(None),
            )
        )
        if doc is None:
            raise NotFoundError("Target document not found")
    else:
        # Check if same filename already exists in project -> create new version
        doc = await session.scalar(
            select(Document).where(
                Document.project_id == project_id,
                Document.filename == clean_name,
                Document.deleted_at.is_(None),
            )
        )

    if doc is not None and doc.current_version_id is not None:
        cur_ver = await session.scalar(
            select(DocumentVersion).where(DocumentVersion.id == doc.current_version_id)
        )
        if cur_ver is not None and cur_ver.content_checksum == checksum and cur_ver.parse_status == "completed":
            # Incremental skip: exact same content already indexed
            existing_job = await session.scalar(
                select(IngestionJob)
                .where(IngestionJob.document_version_id == cur_ver.id)
                .order_by(IngestionJob.created_at.desc())
                .limit(1)
            )
            if existing_job is not None:
                return doc, cur_ver, existing_job, True

    if doc is None:
        source = Source(
            workspace_id=workspace_id,
            project_id=project_id,
            name=clean_name,
            source_type="upload",
            metadata_=metadata or {},
        )
        session.add(source)
        await session.flush()

        doc = Document(
            workspace_id=workspace_id,
            project_id=project_id,
            source_id=source.id,
            title=(title or clean_name).strip(),
            filename=clean_name,
            mime_type=mime_type,
            status="queued",
            metadata_=metadata or {},
        )
        session.add(doc)
        await session.flush()

    max_ver = await session.scalar(
        select(func.coalesce(func.max(DocumentVersion.version_number), 0)).where(
            DocumentVersion.document_id == doc.id
        )
    )
    next_ver_num = int(max_ver or 0) + 1
    storage_key = f"workspaces/{workspace_id}/projects/{project_id}/documents/{doc.id}/v{next_ver_num}/{clean_name}"

    storage = get_storage_provider()
    storage.put_bytes(storage_key, content, content_type=mime_type)

    version = DocumentVersion(
        workspace_id=workspace_id,
        project_id=project_id,
        document_id=doc.id,
        version_number=next_ver_num,
        content_checksum=checksum,
        storage_key=storage_key,
        size_bytes=len(content),
        parse_status="queued",
        metadata_=metadata or {},
    )
    session.add(version)
    await session.flush()

    doc.current_version_id = version.id
    doc.status = "queued"
    doc.updated_at = datetime.now(UTC)

    job = IngestionJob(
        workspace_id=workspace_id,
        project_id=project_id,
        document_id=doc.id,
        document_version_id=version.id,
        status="queued",
        stage="queued",
        progress_pct=0,
    )
    session.add(job)
    await session.flush()

    await record_audit_log(
        session,
        principal=principal,
        action="document.upload",
        resource_type="document",
        resource_id=str(doc.id),
        workspace_id=workspace_id,
        project_id=project_id,
        details={"version": next_ver_num, "checksum": checksum, "filename": clean_name},
    )
    return doc, version, job, False


async def create_presigned_document_upload(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
    filename: str,
    mime_type: str = "application/octet-stream",
    size_bytes: int = 0,
    title: str | None = None,
) -> dict[str, Any]:
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="write")
    clean_name = _validate_file_inputs(filename, size_bytes)

    doc = Document(
        workspace_id=workspace_id,
        project_id=project_id,
        title=(title or clean_name).strip(),
        filename=clean_name,
        mime_type=mime_type,
        status="awaiting_upload",
    )
    session.add(doc)
    await session.flush()

    storage_key = f"workspaces/{workspace_id}/projects/{project_id}/documents/{doc.id}/v1/{clean_name}"
    version = DocumentVersion(
        workspace_id=workspace_id,
        project_id=project_id,
        document_id=doc.id,
        version_number=1,
        content_checksum="pending",
        storage_key=storage_key,
        size_bytes=size_bytes,
        parse_status="awaiting_upload",
    )
    session.add(version)
    await session.flush()

    doc.current_version_id = version.id
    storage = get_storage_provider()
    presigned = storage.create_presigned_upload_url(storage_key, content_type=mime_type)
    return {
        "document_id": str(doc.id),
        "version_id": str(version.id),
        "upload": presigned,
    }


async def queue_reprocess_document(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    document_id: UUID,
    principal: AuthPrincipal,
) -> IngestionJob:
    doc = await session.scalar(
        select(Document).where(
            Document.id == document_id,
            Document.workspace_id == workspace_id,
            Document.deleted_at.is_(None),
        )
    )
    if doc is None or doc.current_version_id is None:
        raise NotFoundError("Document not found")
    await authorize_project_in_session(session, principal, workspace_id, doc.project_id, required_scope="write")

    version = await session.scalar(select(DocumentVersion).where(DocumentVersion.id == doc.current_version_id))
    if version is None:
        raise NotFoundError("Document version not found")

    # Compute checksum if uploaded via presigned URL
    if version.content_checksum == "pending":
        data = get_storage_provider().get_bytes(version.storage_key)
        version.content_checksum = hashlib.sha256(data).hexdigest()
        version.size_bytes = len(data)

    doc.status = "queued"
    version.parse_status = "queued"
    job = IngestionJob(
        workspace_id=workspace_id,
        project_id=doc.project_id,
        document_id=doc.id,
        document_version_id=version.id,
        status="queued",
        stage="queued",
        progress_pct=0,
    )
    session.add(job)
    await session.flush()
    return job


async def _upsert_entity(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    name: str,
    entity_type: str,
    summary: str = "",
) -> Entity:
    norm = name.strip().lower()
    existing = await session.scalar(
        select(Entity).where(
            Entity.project_id == project_id,
            Entity.normalized_name == norm,
        )
    )
    if existing is not None:
        if summary and not existing.summary:
            existing.summary = summary
        return existing
    entity = Entity(
        workspace_id=workspace_id,
        project_id=project_id,
        entity_type=entity_type,
        canonical_name=name.strip(),
        normalized_name=norm,
        aliases=[],
        summary=summary,
        status="proposed",
        confidence=0.75,
    )
    session.add(entity)
    await session.flush()
    return entity


async def process_document_version(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    document_version_id: UUID,
    job_id: UUID,
) -> IngestionJob:
    """Execute full asynchronous ingestion pipeline for a document version."""
    job = await session.scalar(select(IngestionJob).where(IngestionJob.id == job_id))
    version = await session.scalar(select(DocumentVersion).where(DocumentVersion.id == document_version_id))
    if job is None or version is None:
        raise NotFoundError("Ingestion job or document version not found")
    doc = await session.scalar(select(Document).where(Document.id == version.document_id))
    if doc is None:
        raise NotFoundError("Document not found")

    try:
        job.started_at = datetime.now(UTC)
        job.status = "running"
        job.stage = "parsing"
        job.progress_pct = 15
        doc.status = "processing"
        version.parse_status = "parsing"
        await session.flush()

        storage = get_storage_provider()
        raw_bytes = storage.get_bytes(version.storage_key)
        parsed = parse_document(raw_bytes, doc.filename, doc.mime_type)
        version.page_count = parsed.page_count
        if parsed.title and doc.title == doc.filename:
            doc.title = parsed.title

        extractor = get_extraction_provider()
        summary_text = await extractor.summarize(parsed.raw_text, max_sentences=3)
        version.summary = summary_text

        # Save processed normalized blocks separately in storage
        processed_key = f"{version.storage_key}.processed.json"
        processed_payload = {
            "title": parsed.title,
            "page_count": parsed.page_count,
            "summary": summary_text,
            "blocks": [
                {
                    "block_type": b.block_type,
                    "heading_path": b.heading_path,
                    "page_number": b.page_number,
                    "content": b.content,
                }
                for b in parsed.blocks
            ],
        }
        storage.put_bytes(
            processed_key,
            json.dumps(processed_payload).encode("utf-8"),
            content_type="application/json",
        )
        version.processed_storage_key = processed_key

        # Stage: Chunking
        job.stage = "chunking"
        job.progress_pct = 35
        await session.flush()

        drafts: list[ChunkDraft] = build_hierarchical_chunks(parsed, summary_text=summary_text)

        # Selective embedding reuse from prior version if chunk checksum matches
        prior_embeddings: dict[str, list[float]] = {}
        prior_rows = await session.execute(
            select(Chunk.content_checksum, Chunk.embedding).where(
                Chunk.document_id == doc.id,
                Chunk.embedding.is_not(None),
            )
        )
        for csum, emb in prior_rows.all():
            if emb is not None and csum not in prior_embeddings:
                prior_embeddings[csum] = list(emb)

        # Stage: Embedding
        job.stage = "embedding"
        job.progress_pct = 55
        await session.flush()

        emb_model = await ensure_default_embedding_model(session)
        emb_provider = get_embedding_provider()

        to_embed_indices: list[int] = []
        to_embed_texts: list[str] = []
        resolved_vectors: dict[int, list[float]] = {}

        for i, d in enumerate(drafts):
            if d.content_checksum in prior_embeddings:
                resolved_vectors[i] = prior_embeddings[d.content_checksum]
            else:
                to_embed_indices.append(i)
                to_embed_texts.append(d.content)

        if to_embed_texts:
            batch_size = 32
            for start in range(0, len(to_embed_texts), batch_size):
                batch_texts = to_embed_texts[start : start + batch_size]
                batch_vecs = await emb_provider.embed_texts(batch_texts)
                for offset, vec in enumerate(batch_vecs):
                    idx = to_embed_indices[start + offset]
                    resolved_vectors[idx] = vec

        # Replace chunks for this version cleanly if reprocessed
        await session.execute(delete(Chunk).where(Chunk.document_version_id == version.id))

        temp_to_uuid: dict[int, UUID] = {}
        persisted_chunks: list[Chunk] = []
        for i, d in enumerate(drafts):
            parent_uuid = temp_to_uuid.get(d.parent_temp_id) if d.parent_temp_id is not None else None
            chunk = Chunk(
                workspace_id=workspace_id,
                project_id=doc.project_id,
                document_id=doc.id,
                document_version_id=version.id,
                parent_chunk_id=parent_uuid,
                chunk_level=d.chunk_level,
                chunk_index=d.chunk_index,
                content=d.content,
                content_checksum=d.content_checksum,
                token_count=d.token_count,
                heading_path=d.heading_path,
                page_number=d.page_number,
                start_offset=d.start_offset,
                end_offset=d.end_offset,
                embedding_model_id=emb_model.id,
                embedding=resolved_vectors.get(i),
                metadata_=d.metadata,
            )
            session.add(chunk)
            await session.flush()
            temp_to_uuid[d.temp_id] = chunk.id
            persisted_chunks.append(chunk)

        # Stage: Knowledge Extraction (child/code_symbol/table chunks)
        job.stage = "extracting"
        job.progress_pct = 80
        await session.flush()

        extracted_facts = 0
        extracted_decisions = 0
        extracted_entities = 0
        extracted_relations = 0

        extractable = [c for c in persisted_chunks if c.chunk_level in {"child", "code_symbol", "table"}]
        for chunk in extractable[:20]:
            hint = " > ".join(chunk.heading_path) if chunk.heading_path else doc.title
            bundle = await extractor.extract_knowledge(chunk.content, context_hint=hint)

            entity_lookup: dict[str, Entity] = {}
            for ent in bundle.entities:
                ent_row = await _upsert_entity(
                    session,
                    workspace_id=workspace_id,
                    project_id=doc.project_id,
                    name=ent.name,
                    entity_type=ent.entity_type,
                    summary=ent.summary,
                )
                entity_lookup[ent.name.lower()] = ent_row
                extracted_entities += 1

            for f in bundle.facts:
                subj = entity_lookup.get((f.subject_entity or "").lower())
                fact_row = Fact(
                    workspace_id=workspace_id,
                    project_id=doc.project_id,
                    subject_entity_id=subj.id if subj else None,
                    topic=f.topic,
                    statement=f.statement,
                    fact_type=f.fact_type,
                    status="proposed",
                    confidence=f.confidence,
                    metadata_={"document_id": str(doc.id), "version_id": str(version.id)},
                )
                session.add(fact_row)
                await session.flush()
                session.add(
                    KnowledgeEvidence(
                        workspace_id=workspace_id,
                        project_id=doc.project_id,
                        knowledge_type="fact",
                        knowledge_id=fact_row.id,
                        chunk_id=chunk.id,
                        evidence_type="document_excerpt",
                        stance="supporting",
                        excerpt=f.excerpt or chunk.content[:300],
                        confidence=f.confidence,
                    )
                )
                extracted_facts += 1

            for dec in bundle.decisions:
                dec_row = Decision(
                    workspace_id=workspace_id,
                    project_id=doc.project_id,
                    title=dec.title,
                    topic=dec.topic,
                    summary=dec.summary,
                    rationale=dec.rationale,
                    alternatives=dec.alternatives,
                    consequences=dec.consequences,
                    status="proposed",
                    metadata_={"document_id": str(doc.id), "version_id": str(version.id)},
                )
                session.add(dec_row)
                await session.flush()
                session.add(
                    KnowledgeEvidence(
                        workspace_id=workspace_id,
                        project_id=doc.project_id,
                        knowledge_type="decision",
                        knowledge_id=dec_row.id,
                        chunk_id=chunk.id,
                        evidence_type="document_excerpt",
                        stance="supporting",
                        excerpt=dec.excerpt or chunk.content[:300],
                        confidence=0.8,
                    )
                )
                extracted_decisions += 1

            for rel in bundle.relationships:
                src_ent = entity_lookup.get(rel.source_entity.lower()) or await _upsert_entity(
                    session,
                    workspace_id=workspace_id,
                    project_id=doc.project_id,
                    name=rel.source_entity,
                    entity_type="component",
                )
                tgt_ent = entity_lookup.get(rel.target_entity.lower()) or await _upsert_entity(
                    session,
                    workspace_id=workspace_id,
                    project_id=doc.project_id,
                    name=rel.target_entity,
                    entity_type="component",
                )
                rel_row = Relationship(
                    workspace_id=workspace_id,
                    project_id=doc.project_id,
                    source_entity_id=src_ent.id,
                    target_entity_id=tgt_ent.id,
                    relation_type=rel.relation_type,
                    description=rel.description,
                    confidence=rel.confidence,
                    status="proposed",
                )
                session.add(rel_row)
                await session.flush()
                session.add(
                    KnowledgeEvidence(
                        workspace_id=workspace_id,
                        project_id=doc.project_id,
                        knowledge_type="relationship",
                        knowledge_id=rel_row.id,
                        chunk_id=chunk.id,
                        evidence_type="document_excerpt",
                        stance="supporting",
                        excerpt=rel.description or chunk.content[:300],
                        confidence=rel.confidence,
                    )
                )
                extracted_relations += 1

        # Stage: Finalize & invalidate cached snapshots
        job.stage = "indexing"
        job.progress_pct = 95
        await session.execute(
            update(ContextSnapshot)
            .where(ContextSnapshot.project_id == doc.project_id, ContextSnapshot.invalidated_at.is_(None))
            .values(invalidated_at=datetime.now(UTC))
        )

        total_tokens = sum(c.token_count for c in persisted_chunks)
        session.add(
            UsageRecord(
                workspace_id=workspace_id,
                project_id=doc.project_id,
                metric_type="ingestion_tokens",
                quantity=float(total_tokens),
                unit="tokens",
                estimated_cost_usd=0.0,
                metadata_={"chunks": len(persisted_chunks), "reused_embeddings": len(drafts) - len(to_embed_texts)},
            )
        )

        version.parse_status = "completed"
        doc.status = "indexed"
        doc.updated_at = datetime.now(UTC)
        job.status = "completed"
        job.stage = "completed"
        job.progress_pct = 100
        job.completed_at = datetime.now(UTC)
        job.stats = {
            "chunks_total": len(persisted_chunks),
            "reused_embeddings": len(drafts) - len(to_embed_texts),
            "new_embeddings": len(to_embed_texts),
            "total_tokens": total_tokens,
            "extracted_entities": extracted_entities,
            "extracted_facts": extracted_facts,
            "extracted_decisions": extracted_decisions,
            "extracted_relationships": extracted_relations,
        }
        await session.flush()
        return job

    except Exception as exc:
        logger.exception("Document ingestion failed", document_version_id=str(document_version_id), error=str(exc))
        version.parse_status = "failed"
        doc.status = "failed"
        job.status = "failed"
        job.stage = "failed"
        job.error_message = str(exc)[:2000]
        job.completed_at = datetime.now(UTC)
        await session.flush()
        return job
