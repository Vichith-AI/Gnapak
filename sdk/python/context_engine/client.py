from dataclasses import dataclass, field
from typing import Any

import httpx


@dataclass(slots=True)
class ContextSearchResponse:
    query: str
    intent: str
    temporal_mode: str
    output_mode: str
    answer: str
    tokens_used: int
    facts: list[dict[str, Any]] = field(default_factory=list)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    excerpts: list[dict[str, Any]] = field(default_factory=list)
    relationships: list[dict[str, Any]] = field(default_factory=list)
    session_memories: list[dict[str, Any]] = field(default_factory=list)
    historical_context: list[dict[str, Any]] = field(default_factory=list)
    contradictions: list[str] = field(default_factory=list)
    missing_information: list[str] = field(default_factory=list)
    citations: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)


class ContextClient:
    """Official async Python SDK for Gnapak Context Engine REST API (/v1)."""

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "http://localhost:8000",
        workspace_id: str | None = None,
        timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.workspace_id = workspace_id
        headers: dict[str, str] = {"Authorization": f"Bearer {api_key}"}
        if workspace_id:
            headers["X-Workspace-Id"] = workspace_id
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers=headers,
            timeout=timeout,
            transport=transport,
        )

    async def __aenter__(self) -> "ContextClient":
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        resp = await self._client.request(method, path, **kwargs)
        resp.raise_for_status()
        body = resp.json()
        return body.get("data", body)

    async def search(
        self,
        *,
        project_id: str,
        query: str,
        max_tokens: int = 4000,
        temporal_mode: str | None = None,
        output_mode: str = "standard",
        include_sources: bool = True,
        filters: dict[str, Any] | None = None,
    ) -> ContextSearchResponse:
        payload: dict[str, Any] = {
            "project_id": project_id,
            "query": query,
            "max_tokens": max_tokens,
            "output_mode": output_mode,
            "include_sources": include_sources,
            "filters": filters or {},
        }
        if temporal_mode:
            payload["temporal_mode"] = temporal_mode
        data = await self._request("POST", "/v1/search", json=payload)
        return ContextSearchResponse(
            query=data["query"],
            intent=data["intent"],
            temporal_mode=data["temporal_mode"],
            output_mode=data["output_mode"],
            answer=data["answer"],
            tokens_used=data["tokens_used"],
            facts=data.get("facts", []),
            decisions=data.get("decisions", []),
            excerpts=data.get("excerpts", []),
            relationships=data.get("relationships", []),
            session_memories=data.get("session_memories", []),
            historical_context=data.get("historical_context", []),
            contradictions=data.get("contradictions", []),
            missing_information=data.get("missing_information", []),
            citations=data.get("citations", []),
            raw=data,
        )

    async def ask(self, *, project_id: str, query: str, max_tokens: int = 1500) -> dict[str, Any]:
        """The short answer an agent gets: the best records, whole, and how well they match."""
        return await self._request(
            "POST",
            "/v1/search",
            json={"project_id": project_id, "query": query, "max_tokens": max_tokens, "output_mode": "agent"},
        )

    async def get_brief(self, project_id: str, *, max_tokens: int = 1500) -> dict[str, Any]:
        """What a newcomer needs first: work in progress, latest decisions, rules and problems."""
        return await self._request("GET", f"/v1/projects/{project_id}/brief", params={"max_tokens": max_tokens})

    async def get_project_context(self, project_id: str, *, refresh: bool = False) -> dict[str, Any]:
        return await self._request("GET", f"/v1/projects/{project_id}/snapshot", params={"refresh": refresh})

    async def get_entity(self, project_id: str, entity: str) -> dict[str, Any]:
        return await self._request("GET", f"/v1/projects/{project_id}/entities/{entity}")

    async def get_related(self, project_id: str, entity: str, *, depth: int = 2) -> dict[str, Any]:
        return await self._request(
            "GET", f"/v1/projects/{project_id}/entities/{entity}/related", params={"depth": depth}
        )

    async def get_decisions(
        self,
        project_id: str,
        *,
        topic: str | None = None,
        status: str | None = None,
        include_history: bool = True,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"include_history": include_history}
        if topic:
            params["topic"] = topic
        if status:
            params["status"] = status
        return await self._request("GET", f"/v1/projects/{project_id}/decisions", params=params)

    async def record_memory(
        self,
        *,
        project_id: str,
        content: str,
        memory_type: str = "semantic",
        title: str | None = None,
        task_id: str | None = None,
        session_id: str | None = None,
        evidence: list[dict[str, Any]] | None = None,
        metadata: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        headers = {"Idempotency-Key": idempotency_key} if idempotency_key else {}
        return await self._request(
            "POST",
            "/v1/memory",
            headers=headers,
            json={
                "project_id": project_id,
                "session_id": session_id,
                "memory_type": memory_type,
                "title": title,
                "task_id": task_id,
                "content": content,
                "evidence": evidence or [],
                "metadata": metadata or {},
            },
        )

    async def update_memory(
        self,
        memory_id: str,
        *,
        operation: str,
        replacement_content: str | None = None,
        title: str | None = None,
        reason: str = "",
    ) -> dict[str, Any]:
        return await self._request(
            "PATCH",
            f"/v1/memory/{memory_id}",
            json={
                "operation": operation,
                "replacement_content": replacement_content,
                "title": title,
                "reason": reason,
            },
        )

    async def list_records(self, project_id: str, *, query: str | None = None, **filters: Any) -> dict[str, Any]:
        """filters: kind, status (live, approved, review, retired), sort, limit, offset."""
        params = {"project_id": project_id, **({"q": query} if query else {}), **filters}
        return await self._request("GET", "/v1/records", params=params)

    async def get_record(self, record_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/v1/records/{record_id}")

    async def review_queue(self, project_id: str, **filters: Any) -> dict[str, Any]:
        """filters: kind, author, flagged, limit, offset."""
        return await self._request("GET", "/v1/review", params={"project_id": project_id, **filters})

    async def review(self, ids: list[str], operation: str, *, reason: str = "") -> dict[str, Any]:
        """Approve or reject many records at once. Needs an admin key."""
        return await self._request(
            "POST", "/v1/review", json={"ids": ids, "operation": operation, "reason": reason}
        )

    async def list_tasks(self, project_id: str, *, status: str | None = "open") -> list[dict[str, Any]]:
        params = {"project_id": project_id, **({"status": status} if status else {})}
        return await self._request("GET", "/v1/tasks", params=params)

    async def create_task(self, project_id: str, title: str, **fields: Any) -> dict[str, Any]:
        """fields: goal, scope, steps, refs."""
        return await self._request("POST", "/v1/tasks", json={"project_id": project_id, "title": title, **fields})

    async def get_task(self, task_id: str) -> dict[str, Any]:
        """Everything needed to take the task over."""
        return await self._request("GET", f"/v1/tasks/{task_id}")

    async def update_task(self, task_id: str, **changes: Any) -> dict[str, Any]:
        """changes: status, step_updates, add_steps, note, kind, resolve_blockers, refs."""
        return await self._request("PATCH", f"/v1/tasks/{task_id}", json=changes)

    async def get_sessions(
        self, project_id: str, *, session_id: str | None = None, limit: int = 10
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"project_id": project_id, "limit": limit}
        if session_id:
            params["session_id"] = session_id
        return await self._request("GET", "/v1/memory/sessions", params=params)
