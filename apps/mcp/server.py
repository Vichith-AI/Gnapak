import json
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import AnyHttpUrl
from sqlalchemy import select
from starlette.requests import Request
from starlette.responses import JSONResponse

from backend.core.config import get_settings
from backend.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    GnapakError,
    NotFoundError,
)
from backend.core.logging import configure_logging
from backend.core.telemetry import init_telemetry
from backend.database.models import Document, DocumentVersion, McpConnection, Project
from backend.database.session import system_session, tenant_session
from backend.modules.knowledge.service import (
    get_entity_context as svc_get_entity_context,
    get_project_decisions as svc_get_decisions,
    get_related_graph_context as svc_get_related_context,
)
from backend.modules.memory.service import (
    get_session_history as svc_get_session_history,
    record_memory as svc_record_memory,
    report_stale_context as svc_report_stale,
    update_or_supersede_memory as svc_update_memory,
)
from backend.modules.oauth.service import server_metadata
from backend.modules.projects.service import list_projects as svc_list_projects
from backend.modules.retrieval.engine import hybrid_search
from backend.modules.security.service import (
    AuthPrincipal,
    authorize_project_in_session,
    authorize_workspace,
    check_rate_limit,
    resolve_bearer_credential,
)
from backend.modules.snapshots.service import get_current_snapshot
from backend.modules.tasks import service as svc_tasks
from backend.modules.workspaces.service import list_user_workspaces
from backend.providers.storage.service import get_storage_provider


class GnapakTokenVerifier(TokenVerifier):
    """Verify Gnapak API keys (ctx_live_...) and JWT bearer tokens for MCP clients."""

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            principal = await resolve_bearer_credential(token)
            await check_rate_limit(f"mcp:{principal.actor_id}", principal.rate_limit_rpm)
            if not await _admit_mcp_key(principal):
                return None
        except GnapakError:
            return None

        scopes = list(principal.scopes)
        if "mcp" not in scopes and ("*" in scopes or "read" in scopes or "write" in scopes):
            scopes.append("mcp")

        return AccessToken(
            token=token,
            client_id=principal.actor_id,
            scopes=scopes,
            subject=str(principal.user_id) if principal.user_id else principal.actor_id,
            claims={
                "kind": principal.kind,
                "user_id": str(principal.user_id) if principal.user_id else None,
                "email": principal.email,
                "api_key_id": str(principal.api_key_id) if principal.api_key_id else None,
                "workspace_id": str(principal.workspace_id) if principal.workspace_id else None,
                "project_id": str(principal.project_id) if principal.project_id else None,
                "scopes": list(principal.scopes),
            },
        )


def _principal_from_context() -> AuthPrincipal:
    tok = get_access_token()
    if tok is None or not tok.claims:
        raise AuthenticationError("Missing authenticated MCP bearer token")
    c = tok.claims
    return AuthPrincipal(
        kind=c["kind"],
        user_id=UUID(c["user_id"]) if c.get("user_id") else None,
        email=c.get("email"),
        api_key_id=UUID(c["api_key_id"]) if c.get("api_key_id") else None,
        workspace_id=UUID(c["workspace_id"]) if c.get("workspace_id") else None,
        project_id=UUID(c["project_id"]) if c.get("project_id") else None,
        scopes=list(c.get("scopes") or []),
    )


async def _resolve_workspace_for_project(principal: AuthPrincipal, project_id: UUID) -> UUID:
    """Resolve and strictly authorize the workspace owning project_id."""
    if principal.workspace_id is not None:
        await authorize_workspace(principal, principal.workspace_id, min_role="viewer", required_scope="read")
        return principal.workspace_id

    async with system_session(bypass_rls=True) as session:
        proj = await session.scalar(
            select(Project).where(Project.id == project_id, Project.deleted_at.is_(None))
        )
        if proj is None:
            raise NotFoundError("Project not found")
        ws_id = proj.workspace_id
    await authorize_workspace(principal, ws_id, min_role="viewer", required_scope="read")
    return ws_id


async def _admit_mcp_key(principal: AuthPrincipal) -> bool:
    """Record the connection for an API key; refuse keys whose connection was revoked."""
    if principal.kind != "api_key" or not principal.api_key_id or not principal.workspace_id:
        return True
    async with tenant_session(principal.workspace_id) as session:
        rows = (
            await session.scalars(
                select(McpConnection).where(McpConnection.api_key_id == principal.api_key_id)
            )
        ).all()
        if any(row.status == "revoked" for row in rows):
            return False
        now = datetime.now(UTC)
        if rows:
            rows[0].last_seen_at = now
        else:
            session.add(
                McpConnection(
                    workspace_id=principal.workspace_id,
                    project_id=principal.project_id,
                    api_key_id=principal.api_key_id,
                    client_name="mcp-remote-client",
                    transport="streamable-http",
                    status="active",
                    last_seen_at=now,
                )
            )
    return True


def create_mcp_server() -> MCPServer:
    settings = get_settings()
    mcp = MCPServer(
        name="Gnapak Context Engine",
        version="0.1.0",
        instructions=(
            "Persistent, source-grounded, temporally aware context infrastructure for AI agents. "
            "Start with list_projects, then list_tasks and resume_task to continue earlier work; use "
            "search_context before assuming anything about the project. While working, log progress, "
            "decisions and blockers with update_task, and durable knowledge with record_memory."
        ),
        token_verifier=GnapakTokenVerifier(),
        auth=AuthSettings(
            issuer_url=AnyHttpUrl(settings.api_base_url),
            resource_server_url=AnyHttpUrl(settings.mcp_public_url),
            required_scopes=["mcp"],
            validate_token_resource=False,
        ),
    )

    # Behind one domain, /.well-known is routed here, so sign-in discovery is served here too
    @mcp.custom_route("/.well-known/oauth-authorization-server", methods=["GET"])
    async def authorization_server_metadata(request: Request) -> JSONResponse:
        return JSONResponse(server_metadata(), headers={"Access-Control-Allow-Origin": "*"})

    # ------------------------------------------------------------------
    # MCP TOOLS
    # ------------------------------------------------------------------

    @mcp.tool(
        description=(
            "Search across project knowledge using hybrid retrieval (dense pgvector, sparse FTS, "
            "knowledge graph, bitemporal facts/decisions, and episodic sessions)."
        )
    )
    async def search_context(
        project_id: str,
        query: str,
        filters: dict[str, Any] | None = None,
        temporal_mode: str = "current",
        max_tokens: int = 4000,
        include_sources: bool = True,
        output_mode: str = "standard",
    ) -> dict[str, Any]:
        principal = _principal_from_context()
        pid = UUID(project_id)
        ws_id = await _resolve_workspace_for_project(principal, pid)
        req_id = f"mcp_{uuid.uuid4().hex[:12]}"
        async with tenant_session(ws_id) as session:
            return await hybrid_search(
                session,
                workspace_id=ws_id,
                project_id=pid,
                principal=principal,
                query=query,
                filters=filters,
                temporal_mode=temporal_mode,
                max_tokens=max(256, min(max_tokens, 16000)),
                include_sources=include_sources,
                output_mode=output_mode,
                channel="mcp",
                request_id=req_id,
            )

    @mcp.tool(
        description=(
            "Retrieve consolidated project context including overview, architecture summary, "
            "tech stack, key decisions, known issues, active unfinished work, and dependencies."
        )
    )
    async def get_project_context(
        project_id: str,
        focus: str = "",
        max_tokens: int = 4000,
        include: list[str] | None = None,
    ) -> dict[str, Any]:
        principal = _principal_from_context()
        pid = UUID(project_id)
        ws_id = await _resolve_workspace_for_project(principal, pid)
        async with tenant_session(ws_id) as session:
            snap = await get_current_snapshot(
                session, workspace_id=ws_id, project_id=pid, principal=principal, refresh=False
            )
            payload: dict[str, Any] = {
                "project_id": str(pid),
                "snapshot_version": snap.version_number,
                "overview": snap.overview,
                "architecture_summary": snap.architecture_summary,
                "tech_stack": snap.tech_stack,
                "key_decisions": snap.key_decisions,
                "current_status": snap.current_status,
                "known_issues": snap.known_issues,
                "active_work": snap.active_work,
                "dependencies": snap.dependencies,
                "source_refs": snap.source_refs,
            }
            if include:
                keep = {"project_id", "snapshot_version", *include}
                payload = {k: v for k, v in payload.items() if k in keep}
            if focus:
                focused = await hybrid_search(
                    session,
                    workspace_id=ws_id,
                    project_id=pid,
                    principal=principal,
                    query=focus,
                    max_tokens=max(256, min(max_tokens // 2, 8000)),
                    output_mode="compact",
                    channel="mcp",
                    request_id=f"mcp_{uuid.uuid4().hex[:12]}",
                )
                payload["focused_context"] = focused
            return payload

    @mcp.tool(
        description="Retrieve facts, attributes, and direct relationships for a specific entity in the project."
    )
    async def get_entity_context(
        project_id: str,
        entity: str,
        include: list[str] | None = None,
        max_tokens: int = 3000,
    ) -> dict[str, Any]:
        principal = _principal_from_context()
        pid = UUID(project_id)
        ws_id = await _resolve_workspace_for_project(principal, pid)
        async with tenant_session(ws_id) as session:
            data = await svc_get_entity_context(
                session, workspace_id=ws_id, project_id=pid, principal=principal, entity_ref=entity
            )
            if include:
                return {k: v for k, v in data.items() if k in {"entity", *include}}
            return data

    @mcp.tool(
        description="Retrieve accepted, proposed, historical, and superseded architectural decisions for a project."
    )
    async def get_decisions(
        project_id: str,
        topic: str | None = None,
        status: str | None = None,
        include_history: bool = True,
    ) -> dict[str, Any]:
        principal = _principal_from_context()
        pid = UUID(project_id)
        ws_id = await _resolve_workspace_for_project(principal, pid)
        async with tenant_session(ws_id) as session:
            items = await svc_get_decisions(
                session,
                workspace_id=ws_id,
                project_id=pid,
                principal=principal,
                topic=topic,
                status=status,
                include_history=include_history,
            )
            return {"decisions": items, "count": len(items)}

    @mcp.tool(
        description="Traverse the project knowledge graph from an entity up to configurable hop depth."
    )
    async def get_related_context(
        project_id: str,
        entity: str,
        depth: int = 2,
        relationship_types: list[str] | None = None,
    ) -> dict[str, Any]:
        principal = _principal_from_context()
        pid = UUID(project_id)
        ws_id = await _resolve_workspace_for_project(principal, pid)
        async with tenant_session(ws_id) as session:
            return await svc_get_related_context(
                session,
                workspace_id=ws_id,
                project_id=pid,
                principal=principal,
                entity_ref=entity,
                depth=depth,
                relation_types=relationship_types,
            )

    @mcp.tool(
        description="Retrieve original source document content or matching section excerpts by document ID."
    )
    async def get_source_content(
        source_id: str,
        section: str | None = None,
        max_tokens: int = 4000,
    ) -> dict[str, Any]:
        principal = _principal_from_context()
        doc_uuid = UUID(source_id)
        async with system_session(bypass_rls=True) as session:
            doc = await session.scalar(
                select(Document).where(Document.id == doc_uuid, Document.deleted_at.is_(None))
            )
            if doc is None or doc.current_version_id is None:
                raise NotFoundError("Source document not found")
            ws_id = doc.workspace_id
            pid = doc.project_id
            ver_id = doc.current_version_id
        await authorize_workspace(principal, ws_id, min_role="viewer", required_scope="read")
        async with tenant_session(ws_id) as session:
            await authorize_project_in_session(session, principal, ws_id, pid, required_scope="read")
            ver = await session.scalar(select(DocumentVersion).where(DocumentVersion.id == ver_id))
            if ver is None:
                raise NotFoundError("Document version not found")
            raw = get_storage_provider().get_bytes(ver.storage_key).decode("utf-8", errors="replace")
            if section:
                idx = raw.lower().find(section.lower())
                if idx != -1:
                    raw = raw[max(0, idx - 200) : idx + max_tokens * 4]
            else:
                raw = raw[: max_tokens * 4]
            return {
                "source_id": str(doc_uuid),
                "filename": doc.filename,
                "version_number": ver.version_number,
                "content": raw,
            }

    @mcp.tool(
        description="Retrieve previous AI agent session summaries, messages, unfinished tasks, and memory events."
    )
    async def get_session_history(
        project_id: str,
        session_id: str | None = None,
        include: list[str] | None = None,
        max_tokens: int = 4000,
    ) -> dict[str, Any]:
        principal = _principal_from_context()
        pid = UUID(project_id)
        ws_id = await _resolve_workspace_for_project(principal, pid)
        async with tenant_session(ws_id) as session:
            items = await svc_get_session_history(
                session,
                workspace_id=ws_id,
                project_id=pid,
                principal=principal,
                session_id=session_id,
                limit=10,
            )
            return {"sessions": items, "count": len(items)}

    @mcp.tool(
        description=(
            "Submit new source-grounded episodic, semantic, decision, issue, or task knowledge. "
            "Requires write permission."
        )
    )
    async def record_memory(
        project_id: str,
        session_id: str | None = None,
        memory_type: str = "semantic",
        content: str = "",
        evidence: list[dict[str, Any]] | None = None,
        metadata: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        principal = _principal_from_context()
        if not principal.has_scope("write"):
            raise AuthorizationError("Read-only credentials cannot call record_memory")
        pid = UUID(project_id)
        ws_id = await _resolve_workspace_for_project(principal, pid)
        await authorize_workspace(principal, ws_id, min_role="member", required_scope="write")
        async with tenant_session(ws_id) as session:
            return await svc_record_memory(
                session,
                workspace_id=ws_id,
                project_id=pid,
                principal=principal,
                memory_type=memory_type,
                content=content,
                session_id=session_id,
                evidence=evidence,
                metadata=metadata,
                idempotency_key=idempotency_key,
            )

    @mcp.tool(
        description=(
            "Approve, verify, reject, retract, or bitemporally supersede an existing memory record. "
            "Requires write permission."
        )
    )
    async def update_memory(
        memory_id: str,
        operation: str,
        replacement_content: str | None = None,
        reason: str = "",
        evidence: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        principal = _principal_from_context()
        if not principal.has_scope("write"):
            raise AuthorizationError("Read-only credentials cannot call update_memory")
        if principal.workspace_id is None:
            raise AuthorizationError("Workspace-scoped credentials required for update_memory")
        ws_id = principal.workspace_id
        await authorize_workspace(principal, ws_id, min_role="member", required_scope="write")
        async with tenant_session(ws_id) as session:
            return await svc_update_memory(
                session,
                workspace_id=ws_id,
                principal=principal,
                memory_id=UUID(memory_id),
                operation=operation,
                replacement_content=replacement_content,
                reason=reason,
                evidence=evidence,
            )

    @mcp.tool(
        description="Report existing knowledge as outdated, contradictory, or incorrect for review."
    )
    async def report_stale_context(
        memory_id: str,
        issue_type: str,
        explanation: str,
        supporting_evidence: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        principal = _principal_from_context()
        if not principal.has_scope("write"):
            raise AuthorizationError("Read-only credentials cannot call report_stale_context")
        if principal.workspace_id is None:
            raise AuthorizationError("Workspace-scoped credentials required for report_stale_context")
        ws_id = principal.workspace_id
        await authorize_workspace(principal, ws_id, min_role="member", required_scope="write")
        async with tenant_session(ws_id) as session:
            return await svc_report_stale(
                session,
                workspace_id=ws_id,
                principal=principal,
                memory_id=UUID(memory_id),
                issue_type=issue_type,
                explanation=explanation,
                supporting_evidence=supporting_evidence,
            )

    @mcp.tool(description="List the projects this credential can use. Call first to get a project_id.")
    async def list_projects() -> dict[str, Any]:
        principal = _principal_from_context()
        found: list[dict[str, Any]] = []
        for workspace, _ in await list_user_workspaces(principal):
            async with tenant_session(workspace.id) as session:
                for p in await svc_list_projects(session, workspace.id, principal=principal):
                    found.append({"project_id": str(p.id), "name": p.name, "description": p.description,
                                  "workspace": workspace.name})
        return {"projects": found}

    @mcp.tool(
        description=(
            "Start tracking a multi-step piece of work so any later session can continue it. "
            "Give the goal and an ordered list of steps."
        )
    )
    async def create_task(
        project_id: str, title: str, goal: str = "", steps: list[str] | None = None
    ) -> dict[str, Any]:
        principal = _principal_from_context()
        pid = UUID(project_id)
        ws_id = await _resolve_workspace_for_project(principal, pid)
        await authorize_workspace(principal, ws_id, min_role="member", required_scope="write")
        async with tenant_session(ws_id) as session:
            return await svc_tasks.create_task(
                session, workspace_id=ws_id, project_id=pid, principal=principal,
                title=title, goal=goal, steps=steps,
            )

    @mcp.tool(description="List tracked tasks in a project (status: active, blocked, done, abandoned).")
    async def list_tasks(project_id: str, status: str | None = None) -> dict[str, Any]:
        principal = _principal_from_context()
        pid = UUID(project_id)
        ws_id = await _resolve_workspace_for_project(principal, pid)
        async with tenant_session(ws_id) as session:
            items = await svc_tasks.list_tasks(
                session, workspace_id=ws_id, project_id=pid, principal=principal, status=status
            )
        return {"tasks": items}

    @mcp.tool(
        description=(
            "Get what is needed to continue a task: goal, plan, next step, open blockers, decisions "
            "and recent progress. Call this at the start of a session."
        )
    )
    async def resume_task(project_id: str, task_id: str, max_tokens: int = 3000) -> dict[str, Any]:
        principal = _principal_from_context()
        ws_id = await _resolve_workspace_for_project(principal, UUID(project_id))
        async with tenant_session(ws_id) as session:
            return await svc_tasks.resume_task(
                session, workspace_id=ws_id, principal=principal, task_id=UUID(task_id),
                max_tokens=max(500, min(max_tokens, 16000)),
            )

    @mcp.tool(
        description=(
            "Record progress on a task as you go. kind: progress, decision, blocker or handoff. "
            "step_updates: [{id, status, note}] with status pending, in_progress, done or skipped."
        )
    )
    async def update_task(
        project_id: str,
        task_id: str,
        note: str | None = None,
        kind: str = "progress",
        step_updates: list[dict[str, Any]] | None = None,
        add_steps: list[str] | None = None,
        resolve_blockers: list[str] | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        principal = _principal_from_context()
        ws_id = await _resolve_workspace_for_project(principal, UUID(project_id))
        await authorize_workspace(principal, ws_id, min_role="member", required_scope="write")
        async with tenant_session(ws_id) as session:
            return await svc_tasks.update_task(
                session, workspace_id=ws_id, principal=principal, task_id=UUID(task_id), note=note,
                kind=kind, step_updates=step_updates, add_steps=add_steps,
                resolve_blockers=resolve_blockers, status=status,
            )

    # ------------------------------------------------------------------
    # 6 MCP RESOURCES
    # ------------------------------------------------------------------

    @mcp.resource("context://projects/{id}/overview", mime_type="application/json")
    async def resource_overview(id: str) -> str:
        principal = _principal_from_context()
        pid = UUID(id)
        ws_id = await _resolve_workspace_for_project(principal, pid)
        async with tenant_session(ws_id) as session:
            snap = await get_current_snapshot(
                session, workspace_id=ws_id, project_id=pid, principal=principal
            )
            return json.dumps(
                {
                    "project_id": id,
                    "overview": snap.overview,
                    "current_status": snap.current_status,
                    "tech_stack": snap.tech_stack,
                },
                indent=2,
            )

    @mcp.resource("context://projects/{id}/snapshot", mime_type="application/json")
    async def resource_snapshot(id: str) -> str:
        principal = _principal_from_context()
        pid = UUID(id)
        ws_id = await _resolve_workspace_for_project(principal, pid)
        async with tenant_session(ws_id) as session:
            snap = await get_current_snapshot(
                session, workspace_id=ws_id, project_id=pid, principal=principal
            )
            return json.dumps(
                {
                    "version": snap.version_number,
                    "overview": snap.overview,
                    "architecture_summary": snap.architecture_summary,
                    "tech_stack": snap.tech_stack,
                    "key_decisions": snap.key_decisions,
                    "known_issues": snap.known_issues,
                    "active_work": snap.active_work,
                    "dependencies": snap.dependencies,
                },
                indent=2,
            )

    @mcp.resource("context://projects/{id}/architecture", mime_type="application/json")
    async def resource_architecture(id: str) -> str:
        principal = _principal_from_context()
        pid = UUID(id)
        ws_id = await _resolve_workspace_for_project(principal, pid)
        async with tenant_session(ws_id) as session:
            snap = await get_current_snapshot(
                session, workspace_id=ws_id, project_id=pid, principal=principal
            )
            return json.dumps(
                {
                    "architecture_summary": snap.architecture_summary,
                    "tech_stack": snap.tech_stack,
                    "dependencies": snap.dependencies,
                },
                indent=2,
            )

    @mcp.resource("context://projects/{id}/decisions", mime_type="application/json")
    async def resource_decisions(id: str) -> str:
        principal = _principal_from_context()
        pid = UUID(id)
        ws_id = await _resolve_workspace_for_project(principal, pid)
        async with tenant_session(ws_id) as session:
            decs = await svc_get_decisions(
                session, workspace_id=ws_id, project_id=pid, principal=principal, include_history=True
            )
            return json.dumps(decs, indent=2)

    @mcp.resource("context://projects/{id}/issues", mime_type="application/json")
    async def resource_issues(id: str) -> str:
        principal = _principal_from_context()
        pid = UUID(id)
        ws_id = await _resolve_workspace_for_project(principal, pid)
        async with tenant_session(ws_id) as session:
            snap = await get_current_snapshot(
                session, workspace_id=ws_id, project_id=pid, principal=principal
            )
            return json.dumps(
                {"known_issues": snap.known_issues, "active_work": snap.active_work}, indent=2
            )

    @mcp.resource("context://projects/{id}/entities/{entity}", mime_type="application/json")
    async def resource_entity(id: str, entity: str) -> str:
        principal = _principal_from_context()
        pid = UUID(id)
        ws_id = await _resolve_workspace_for_project(principal, pid)
        async with tenant_session(ws_id) as session:
            detail = await svc_get_entity_context(
                session, workspace_id=ws_id, project_id=pid, principal=principal, entity_ref=entity
            )
            return json.dumps(detail, indent=2)

    # ------------------------------------------------------------------
    # 4 MCP PROMPTS
    # ------------------------------------------------------------------

    @mcp.prompt(description="Retrieve and organize project context before starting work.")
    def initialize_project_session(project_id: str, task_goal: str = "") -> str:
        return (
            f"You are starting work on project {project_id}.\n"
            f"1. Call `get_project_context(project_id='{project_id}', focus='{task_goal}')`.\n"
            f"2. Call `get_decisions(project_id='{project_id}', include_history=false)`.\n"
            f"3. Call `get_session_history(project_id='{project_id}')` to review recent agent findings and unfinished tasks.\n"
            "Synthesize constraints and ground all claims in returned source references."
        )

    @mcp.prompt(description="Retrieve unfinished work, previous session summaries, and blockers.")
    def continue_previous_work(project_id: str, session_id: str = "") -> str:
        return (
            f"Resume prior engineering work on project {project_id}.\n"
            f"1. Call `get_session_history(project_id='{project_id}', session_id='{session_id}')`.\n"
            f"2. Call `get_project_context(project_id='{project_id}', include=['known_issues', 'active_work'])`.\n"
            "Identify unfinished tasks, blockers, and files previously touched before making changes."
        )

    @mcp.prompt(description="Review existing architecture and decisions before proposing modifications.")
    def review_architecture_change(project_id: str, component: str) -> str:
        return (
            f"Before modifying '{component}' in project {project_id}:\n"
            f"1. Call `get_entity_context(project_id='{project_id}', entity='{component}')`.\n"
            f"2. Call `get_related_context(project_id='{project_id}', entity='{component}', depth=2)`.\n"
            f"3. Call `get_decisions(project_id='{project_id}', topic='{component}', include_history=true)`.\n"
            "Verify whether any accepted decision restricts this change or needs formal supersession."
        )

    @mcp.prompt(description="Guide agents to submit structured, source-grounded learnings after finishing tasks.")
    def save_session_learnings(project_id: str, session_id: str) -> str:
        return (
            f"Before ending session '{session_id}' for project {project_id}, persist your findings:\n"
            f"1. Call `record_memory(project_id='{project_id}', session_id='{session_id}', memory_type='episodic', ...)` "
            "with summary, modified files, and unfinished_tasks in metadata.\n"
            "2. Submit any new architectural decisions (`memory_type='decision'`) or discovered bugs (`memory_type='issue'`) "
            "with supporting source references in `evidence`."
        )

    return mcp


def create_mcp_http_app():
    configure_logging()
    init_telemetry("gnapak-mcp")
    settings = get_settings()
    mcp = create_mcp_server()

    allowed_hosts = ["127.0.0.1:*", "localhost:*", "testserver", "mcp-server:*"]
    parsed_public = urlparse(settings.mcp_public_url)
    if parsed_public.netloc and parsed_public.netloc not in allowed_hosts:
        allowed_hosts.append(parsed_public.netloc)

    transport_security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=allowed_hosts,
        allowed_origins=list(settings.allowed_origins) + ["http://localhost:8001", "http://127.0.0.1:8001"],
        validate_host=True,
        validate_origin=True,
    )
    return mcp.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=False,
        json_response=True,
        transport_security=transport_security,
    )


mcp_server = create_mcp_server()
app = create_mcp_http_app()
