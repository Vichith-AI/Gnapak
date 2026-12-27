from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from apps.api.deps import get_current_principal, get_request_id, resolve_workspace_id
from apps.api.schemas import ApiEnvelope, ResponseMeta
from backend.core.config import get_settings
from backend.core.exceptions import AuthorizationError, NotFoundError
from backend.database.models import McpConnection, RetrievalLog
from backend.database.session import tenant_session
from backend.modules.analytics.service import get_workspace_analytics
from backend.modules.security.service import AuthPrincipal, authorize_workspace

router = APIRouter(tags=["operations"])


@router.get("/v1/mcp/connections", response_model=ApiEnvelope[dict[str, Any]])
async def list_mcp_connections(
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict[str, Any]]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    settings = get_settings()
    async with tenant_session(workspace_id) as session:
        conns = (
            await session.scalars(
                select(McpConnection)
                .where(
                    McpConnection.workspace_id == workspace_id,
                    *(
                        [McpConnection.project_id == principal.project_id]
                        if principal.project_id
                        else []
                    ),
                )
                .order_by(McpConnection.created_at.desc())
            )
        ).all()
        items = [
            {
                "id": str(c.id),
                "project_id": str(c.project_id) if c.project_id else None,
                "client_name": c.client_name,
                "client_version": c.client_version,
                "transport": c.transport,
                "status": c.status,
                "last_seen_at": c.last_seen_at.isoformat() if c.last_seen_at else None,
                "created_at": c.created_at.isoformat(),
            }
            for c in conns
        ]
    return ApiEnvelope(
        data={
            "endpoint": settings.mcp_public_url,
            "transport": "streamable-http",
            "connections": items,
        },
        meta=ResponseMeta(request_id=request_id, total=len(items)),
    )


@router.delete("/v1/mcp/connections/{connection_id}", response_model=ApiEnvelope[dict[str, str]])
async def revoke_mcp_connection(
    connection_id: UUID,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict[str, str]]:
    await authorize_workspace(
        principal, workspace_id, min_role="admin", required_scope="admin", workspace_wide=True
    )
    async with tenant_session(workspace_id) as session:
        conn = await session.scalar(
            select(McpConnection).where(
                McpConnection.id == connection_id,
                McpConnection.workspace_id == workspace_id,
            )
        )
        if conn is None:
            raise NotFoundError("MCP connection not found")
        conn.status = "revoked"
        await session.flush()
    return ApiEnvelope(
        data={"id": str(connection_id), "status": "revoked"},
        meta=ResponseMeta(request_id=request_id),
    )


@router.get("/v1/usage", response_model=ApiEnvelope[dict[str, Any]])
async def get_usage_analytics(
    project_id: UUID | None = Query(default=None),
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict[str, Any]]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    if principal.project_id is not None:
        if project_id not in (None, principal.project_id):
            raise AuthorizationError("API key is scoped to a different project")
        project_id = principal.project_id
    async with tenant_session(workspace_id) as session:
        analytics = await get_workspace_analytics(
            session,
            workspace_id=workspace_id,
            project_id=project_id,
        )
        recent_logs = (
            await session.scalars(
                select(RetrievalLog)
                .where(
                    RetrievalLog.workspace_id == workspace_id,
                    *([RetrievalLog.project_id == project_id] if project_id else []),
                )
                .order_by(RetrievalLog.created_at.desc())
                .limit(15)
            )
        ).all()
        # Questions nobody could answer: the best list of what to write down next
        weak = (
            await session.execute(
                select(RetrievalLog.query, func.max(RetrievalLog.created_at), func.count())
                .where(
                    RetrievalLog.workspace_id == workspace_id,
                    RetrievalLog.query_plan["match"].astext == "weak",
                    RetrievalLog.created_at >= datetime.now(UTC) - timedelta(days=30),
                    *([RetrievalLog.project_id == project_id] if project_id else []),
                )
                .group_by(RetrievalLog.query)
                .order_by(func.max(RetrievalLog.created_at).desc())
                .limit(20)
            )
        ).all()
        analytics["unanswered"] = [
            {"query": q[:300], "last_asked": at.isoformat(), "times": times} for q, at, times in weak
        ]
        analytics["recent_queries"] = [
            {
                "id": str(r.id),
                "query": r.query,
                "channel": r.channel,
                "match": (r.query_plan or {}).get("match"),
                "total_latency_ms": r.total_latency_ms,
                "tokens_returned": r.tokens_returned,
                "created_at": r.created_at.isoformat(),
            }
            for r in recent_logs
        ]
    return ApiEnvelope(data=analytics, meta=ResponseMeta(request_id=request_id))
