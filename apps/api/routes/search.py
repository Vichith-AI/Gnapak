from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from apps.api.deps import get_current_principal, get_request_id, resolve_workspace_id
from apps.api.schemas import ApiEnvelope, ResponseMeta
from backend.database.session import tenant_session
from backend.modules.retrieval.engine import hybrid_search
from backend.modules.security.service import AuthPrincipal, authorize_workspace

router = APIRouter(prefix="/v1/search", tags=["search"])


class SearchRequest(BaseModel):
    project_id: UUID
    query: str = Field(min_length=1, max_length=4000)
    filters: dict[str, Any] = Field(default_factory=dict)
    temporal_mode: str | None = Field(
        default=None, pattern="^(current|current_with_history|historical)$"
    )
    max_tokens: int = Field(default=4000, ge=256, le=32000)
    include_sources: bool = True
    output_mode: str = Field(
        default="standard", pattern="^(compact|standard|detailed|evidence_only|agent)$"
    )
    include_debug: bool = False


@router.post("", response_model=ApiEnvelope[dict[str, Any]])
async def search_endpoint(
    payload: SearchRequest,
    workspace_id: UUID = Depends(resolve_workspace_id),
    principal: AuthPrincipal = Depends(get_current_principal),
    request_id: str = Depends(get_request_id),
) -> ApiEnvelope[dict[str, Any]]:
    await authorize_workspace(principal, workspace_id, min_role="viewer", required_scope="read")
    async with tenant_session(workspace_id) as session:
        result = await hybrid_search(
            session,
            workspace_id=workspace_id,
            project_id=payload.project_id,
            principal=principal,
            query=payload.query,
            filters=payload.filters,
            temporal_mode=payload.temporal_mode,
            max_tokens=payload.max_tokens,
            include_sources=payload.include_sources,
            output_mode=payload.output_mode,
            channel="playground" if payload.include_debug else "rest",
            request_id=request_id,
            include_debug=payload.include_debug,
        )
    return ApiEnvelope(data=result, meta=ResponseMeta(request_id=request_id))
