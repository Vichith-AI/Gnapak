from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from apps.api.deps import get_current_principal, get_request_id, resolve_workspace_id
from apps.api.schemas import ApiEnvelope, ResponseMeta
from backend.database.models import Decision, Entity, Episode, Fact, KnowledgeEvidence, MemoryEvent, Relationship
from backend.database.session import tenant_session
from backend.modules.knowledge.service import consolidate_project_memory
from backend.modules.memory.service import (
    get_session_history,
    get_working_memory,
    record_memory,
    report_stale_context,
    set_working_memory,
    update_or_supersede_memory,
)
from backend.modules.security.service import AuthPrincipal, authorize_project_in_session, authorize_workspace

router = APIRouter(prefix="/v1/memory", tags=["memory"])


class RecordMemoryRequest(BaseModel):
    project_id: UUID
    session_id: str | None = None
    memory_type: str = Field(default="semantic", pattern="^(episodic|semantic|procedural|decision|issue|task)$")
    title: str | None = Field(default=None, max_length=300)
    task_id: UUID | None = None
    content: str = Field(min_length=1, max_length=32000)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    submitted_by: str | None = None
    auto_approve: bool = False


class UpdateMemoryRequest(BaseModel):
    operation: str = Field(pattern="^(approve|verify|reject|supersede|retract)$")
    replacement_content: str | None = None
    title: str | None = Field(default=None, max_length=300)
    reason: str = ""
    evidence: list[dict[str, Any]] = Field(default_factory=list)


class ReportStaleRequest(BaseModel):
    issue_type: str = Field(default="outdated", max_length=64)
    explanation: str = Field(min_length=3, max_length=4000)
    supporting_evidence: list[dict[str, Any]] = Field(default_factory=list)


class WorkingMemoryRequest(BaseModel):
    project_id: UUID
    task_key: str = Field(min_length=1, max_length=128)
    data: dict[str, Any]
    ttl_seconds: int = Field(default=3600, ge=30, le=86400)


@router.get("", response_model=ApiEnvelope[dict[str, Any]])
async def list_memory_records(
    project_id: UUID = Query(...),
    status_filter: str | None = Query(default=None, alias="status"),
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict[str, Any]]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    async with tenant_session(workspace_id) as session:
        await authorize_project_in_session(session, principal, workspace_id, project_id)

        f_stmt = select(Fact).where(Fact.project_id == project_id)
        d_stmt = select(Decision).where(Decision.project_id == project_id)
        e_stmt = select(MemoryEvent).where(MemoryEvent.project_id == project_id)
        if status_filter:
            f_stmt = f_stmt.where(Fact.status == status_filter)
            d_stmt = d_stmt.where(Decision.status == status_filter)
            e_stmt = e_stmt.where(MemoryEvent.validation_status == status_filter)

        facts = (await session.scalars(f_stmt.order_by(Fact.transaction_at.desc()).limit(100))).all()
        decisions = (await session.scalars(d_stmt.order_by(Decision.transaction_at.desc()).limit(50))).all()
        events = (await session.scalars(e_stmt.order_by(MemoryEvent.created_at.desc()).limit(100))).all()
        entities = (
            await session.scalars(
                select(Entity).where(Entity.project_id == project_id).order_by(Entity.updated_at.desc()).limit(100)
            )
        ).all()
        episodes = (
            await session.scalars(
                select(Episode).where(Episode.project_id == project_id).order_by(Episode.started_at.desc()).limit(30)
            )
        ).all()
        rels = (
            await session.scalars(
                select(Relationship).where(Relationship.project_id == project_id).limit(100)
            )
        ).all()

        # Map evidence counts/excerpts
        all_ids = [f.id for f in facts] + [d.id for d in decisions]
        ev_map: dict[str, list[dict[str, Any]]] = {}
        if all_ids:
            evs = (
                await session.scalars(
                    select(KnowledgeEvidence).where(KnowledgeEvidence.knowledge_id.in_(all_ids))
                )
            ).all()
            for ev in evs:
                ev_map.setdefault(str(ev.knowledge_id), []).append(
                    {
                        "id": str(ev.id),
                        "chunk_id": str(ev.chunk_id) if ev.chunk_id else None,
                        "memory_event_id": str(ev.memory_event_id) if ev.memory_event_id else None,
                        "stance": ev.stance,
                        "excerpt": ev.excerpt,
                    }
                )

        payload = {
            "facts": [
                {
                    "id": str(f.id),
                    "topic": f.topic,
                    "statement": f.statement,
                    "fact_type": f.fact_type,
                    "status": f.status,
                    "confidence": f.confidence,
                    "valid_from": f.valid_from.isoformat(),
                    "valid_to": f.valid_to.isoformat() if f.valid_to else None,
                    "superseded_by_id": str(f.superseded_by_id) if f.superseded_by_id else None,
                    "evidence": ev_map.get(str(f.id), []),
                }
                for f in facts
            ],
            "decisions": [
                {
                    "id": str(d.id),
                    "title": d.title,
                    "topic": d.topic,
                    "summary": d.summary,
                    "rationale": d.rationale,
                    "status": d.status,
                    "valid_from": d.valid_from.isoformat(),
                    "valid_to": d.valid_to.isoformat() if d.valid_to else None,
                    "superseded_by_id": str(d.superseded_by_id) if d.superseded_by_id else None,
                    "evidence": ev_map.get(str(d.id), []),
                }
                for d in decisions
            ],
            "memory_events": [
                {
                    "id": str(ev.id),
                    "memory_type": ev.memory_type,
                    "operation": ev.operation,
                    "content": ev.content,
                    "validation_status": ev.validation_status,
                    "submitted_by": ev.submitted_by,
                    "created_at": ev.created_at.isoformat(),
                }
                for ev in events
            ],
            "entities": [
                {
                    "id": str(e.id),
                    "canonical_name": e.canonical_name,
                    "entity_type": e.entity_type,
                    "status": e.status,
                    "confidence": e.confidence,
                }
                for e in entities
            ],
            "episodes": [
                {
                    "id": str(ep.id),
                    "session_key": ep.session_key,
                    "agent_name": ep.agent_name,
                    "title": ep.title,
                    "summary": ep.summary,
                    "status": ep.status,
                    "unfinished_tasks": ep.unfinished_tasks,
                    "started_at": ep.started_at.isoformat(),
                }
                for ep in episodes
            ],
            "relationships_count": len(rels),
        }
    return ApiEnvelope(data=payload, meta=ResponseMeta(request_id=request_id))


@router.post("", response_model=ApiEnvelope[dict[str, Any]], status_code=status.HTTP_201_CREATED)
async def post_memory(
    payload: RecordMemoryRequest,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict[str, Any]]:
    await authorize_workspace(principal, workspace_id, min_role="member", required_scope="write")
    async with tenant_session(workspace_id) as session:
        res = await record_memory(
            session,
            workspace_id=workspace_id,
            project_id=payload.project_id,
            principal=principal,
            memory_type=payload.memory_type,
            content=payload.content,
            title=payload.title,
            task_id=payload.task_id,
            session_id=payload.session_id,
            evidence=payload.evidence,
            metadata=payload.metadata,
            idempotency_key=idempotency_key,
            submitted_by=payload.submitted_by,
            auto_approve=payload.auto_approve,
        )
    return ApiEnvelope(data=res, meta=ResponseMeta(request_id=request_id))


@router.patch("/{memory_id}", response_model=ApiEnvelope[dict[str, Any]])
async def patch_memory(
    memory_id: UUID,
    payload: UpdateMemoryRequest,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict[str, Any]]:
    await authorize_workspace(principal, workspace_id, min_role="member", required_scope="write")
    async with tenant_session(workspace_id) as session:
        res = await update_or_supersede_memory(
            session,
            workspace_id=workspace_id,
            principal=principal,
            memory_id=memory_id,
            operation=payload.operation,
            replacement_content=payload.replacement_content,
            title=payload.title,
            reason=payload.reason,
            evidence=payload.evidence,
        )
    return ApiEnvelope(data=res, meta=ResponseMeta(request_id=request_id))


@router.post("/{memory_id}/stale", response_model=ApiEnvelope[dict[str, Any]])
async def post_stale_report(
    memory_id: UUID,
    payload: ReportStaleRequest,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict[str, Any]]:
    await authorize_workspace(principal, workspace_id, min_role="member", required_scope="write")
    async with tenant_session(workspace_id) as session:
        res = await report_stale_context(
            session,
            workspace_id=workspace_id,
            principal=principal,
            memory_id=memory_id,
            issue_type=payload.issue_type,
            explanation=payload.explanation,
            supporting_evidence=payload.supporting_evidence,
        )
    return ApiEnvelope(data=res, meta=ResponseMeta(request_id=request_id))


@router.get("/sessions", response_model=ApiEnvelope[list[dict[str, Any]]])
async def get_sessions_route(
    project_id: UUID = Query(...),
    session_id: str | None = Query(default=None),
    limit: int = Query(default=10, ge=1, le=50),
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[list[dict[str, Any]]]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    async with tenant_session(workspace_id) as session:
        items = await get_session_history(
            session,
            workspace_id=workspace_id,
            project_id=project_id,
            principal=principal,
            session_id=session_id,
            limit=limit,
        )
    return ApiEnvelope(data=items, meta=ResponseMeta(request_id=request_id, total=len(items)))


@router.post("/working", response_model=ApiEnvelope[dict[str, Any]])
async def set_working_memory_route(
    payload: WorkingMemoryRequest,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict[str, Any]]:
    await authorize_workspace(principal, workspace_id, min_role="member", required_scope="write")
    async with tenant_session(workspace_id) as session:
        await authorize_project_in_session(session, principal, workspace_id, payload.project_id)
    res = await set_working_memory(
        workspace_id,
        payload.project_id,
        payload.task_key,
        payload.data,
        ttl_seconds=payload.ttl_seconds,
    )
    return ApiEnvelope(data=res, meta=ResponseMeta(request_id=request_id))


@router.get("/working/{task_key}", response_model=ApiEnvelope[dict[str, Any] | None])
async def get_working_memory_route(
    task_key: str,
    project_id: UUID = Query(...),
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict[str, Any] | None]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    async with tenant_session(workspace_id) as session:
        await authorize_project_in_session(session, principal, workspace_id, project_id)
    res = await get_working_memory(workspace_id, project_id, task_key)
    return ApiEnvelope(data=res, meta=ResponseMeta(request_id=request_id))


@router.post("/consolidate", response_model=ApiEnvelope[dict[str, Any]])
async def consolidate_route(
    project_id: UUID = Query(...),
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict[str, Any]]:
    await authorize_workspace(principal, workspace_id, min_role="member", required_scope="write")
    async with tenant_session(workspace_id) as session:
        await authorize_project_in_session(session, principal, workspace_id, project_id)
        res = await consolidate_project_memory(
            session,
            workspace_id=workspace_id,
            project_id=project_id,
        )
    return ApiEnvelope(data=res, meta=ResponseMeta(request_id=request_id))
