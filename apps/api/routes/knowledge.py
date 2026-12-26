from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from apps.api.deps import get_current_principal, get_request_id, resolve_workspace_id
from apps.api.schemas import ApiEnvelope, ResponseMeta
from backend.database.session import tenant_session
from backend.modules.knowledge.service import (
    get_entity_context,
    get_project_decisions,
    get_project_graph,
    get_related_graph_context,
)
from backend.modules.security.service import AuthPrincipal, authorize_workspace
from backend.modules.snapshots.service import get_current_snapshot, list_snapshot_history

router = APIRouter(prefix="/v1/projects", tags=["knowledge"])


def _snapshot_to_dict(snap) -> dict[str, Any]:
    return {
        "id": str(snap.id),
        "project_id": str(snap.project_id),
        "version_number": snap.version_number,
        "overview": snap.overview,
        "architecture_summary": snap.architecture_summary,
        "tech_stack": snap.tech_stack,
        "key_decisions": snap.key_decisions,
        "current_status": snap.current_status,
        "known_issues": snap.known_issues,
        "active_work": snap.active_work,
        "dependencies": snap.dependencies,
        "source_refs": snap.source_refs,
        "is_current": snap.is_current,
        "created_at": snap.created_at.isoformat(),
    }


@router.get("/{project_id}/snapshot", response_model=ApiEnvelope[dict[str, Any]])
async def get_snapshot_route(
    project_id: UUID,
    refresh: bool = Query(default=False),
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict[str, Any]]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    async with tenant_session(workspace_id) as session:
        snap = await get_current_snapshot(
            session,
            workspace_id=workspace_id,
            project_id=project_id,
            principal=principal,
            refresh=refresh,
        )
        out = _snapshot_to_dict(snap)
    return ApiEnvelope(data=out, meta=ResponseMeta(request_id=request_id))


@router.get("/{project_id}/snapshots", response_model=ApiEnvelope[list[dict[str, Any]]])
async def get_snapshots_history_route(
    project_id: UUID,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[list[dict[str, Any]]]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    async with tenant_session(workspace_id) as session:
        snaps = await list_snapshot_history(
            session,
            workspace_id=workspace_id,
            project_id=project_id,
            principal=principal,
        )
        items = [_snapshot_to_dict(s) for s in snaps]
    return ApiEnvelope(data=items, meta=ResponseMeta(request_id=request_id, total=len(items)))


@router.get("/{project_id}/decisions", response_model=ApiEnvelope[list[dict[str, Any]]])
async def get_decisions_route(
    project_id: UUID,
    topic: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    include_history: bool = Query(default=True),
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[list[dict[str, Any]]]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    async with tenant_session(workspace_id) as session:
        items = await get_project_decisions(
            session,
            workspace_id=workspace_id,
            project_id=project_id,
            principal=principal,
            topic=topic,
            status=status_filter,
            include_history=include_history,
        )
    return ApiEnvelope(data=items, meta=ResponseMeta(request_id=request_id, total=len(items)))


@router.get("/{project_id}/entities", response_model=ApiEnvelope[dict[str, Any]])
async def get_entities_and_graph_route(
    project_id: UUID,
    entity_type: str | None = Query(default=None),
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict[str, Any]]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    async with tenant_session(workspace_id) as session:
        graph = await get_project_graph(
            session,
            workspace_id=workspace_id,
            project_id=project_id,
            principal=principal,
            entity_type=entity_type,
        )
    return ApiEnvelope(data=graph, meta=ResponseMeta(request_id=request_id, total=len(graph["nodes"])))


@router.get("/{project_id}/entities/{entity_ref}", response_model=ApiEnvelope[dict[str, Any]])
async def get_entity_detail_route(
    project_id: UUID,
    entity_ref: str,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict[str, Any]]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    async with tenant_session(workspace_id) as session:
        detail = await get_entity_context(
            session,
            workspace_id=workspace_id,
            project_id=project_id,
            principal=principal,
            entity_ref=entity_ref,
        )
    return ApiEnvelope(data=detail, meta=ResponseMeta(request_id=request_id))


@router.get("/{project_id}/entities/{entity_ref}/related", response_model=ApiEnvelope[dict[str, Any]])
async def get_entity_related_route(
    project_id: UUID,
    entity_ref: str,
    depth: int = Query(default=2, ge=1, le=4),
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict[str, Any]]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    async with tenant_session(workspace_id) as session:
        graph = await get_related_graph_context(
            session,
            workspace_id=workspace_id,
            project_id=project_id,
            principal=principal,
            entity_ref=entity_ref,
            depth=depth,
        )
    return ApiEnvelope(data=graph, meta=ResponseMeta(request_id=request_id))
