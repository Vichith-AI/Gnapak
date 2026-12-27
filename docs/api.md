# Gnapak — REST API Reference (`/v1`)

All endpoints return a consistent JSON envelope:
```json
{
  "data": {},
  "meta": { "request_id": "req_...", "total": null, "limit": null, "offset": null }
}
```
Errors return:
```json
{
  "error": { "code": "...", "message": "...", "details": {}, "request_id": "req_..." }
}
```

## Authentication
- **Human users**: `Authorization: Bearer <jwt_token>` via `POST /v1/auth/register` and `POST /v1/auth/login`.
- **Agents & SDKs**: `Authorization: Bearer ctx_live_...` or `X-API-Key: ctx_live_...`.
- **Workspace Selection**: `X-Workspace-Id` header, `workspace_id` query parameter, or bound from API key.

## Endpoints
- `GET /health` — Database & Redis readiness; HTTP 200 when both checks pass, 503 when degraded.
- `POST /v1/auth/register`, `POST /v1/auth/login`, `GET /v1/auth/me`, `POST /v1/auth/password`
- `GET/POST /v1/workspaces`, `PATCH /v1/workspaces/{id}`
- `GET/POST/PATCH /v1/workspaces/{id}/members`
- `GET/POST/DELETE /v1/workspaces/{id}/api-keys`
- `GET/POST /v1/projects`, `GET/PATCH/DELETE /v1/projects/{id}`
- `GET /v1/documents`, `POST /v1/documents/upload` (HTTP 202), `POST /v1/documents/presign`, `POST /v1/documents/{id}/process` (HTTP 202), `GET /v1/documents/{id}/status`, `GET /v1/documents/{id}`, `GET /v1/documents/{id}/chunks`, `GET /v1/documents/{id}/content`, `DELETE /v1/documents/{id}`
- `POST /v1/search` — Hybrid retrieval with `temporal_mode`, `output_mode`, `max_tokens`, and `include_debug`.
- `GET/POST /v1/memory`, `PATCH /v1/memory/{id}`, `POST /v1/memory/{id}/stale`, `GET /v1/memory/sessions`, `POST/GET /v1/memory/working`, `POST /v1/memory/consolidate`
- `GET /v1/projects/{id}/snapshot`, `GET /v1/projects/{id}/snapshots`, `GET /v1/projects/{id}/decisions`, `GET /v1/projects/{id}/entities`, `GET /v1/projects/{id}/entities/{entity}`, `GET /v1/projects/{id}/entities/{entity}/related`
- `GET /v1/explore` (`project_id`, `q`, `types`, `include_history`, `sort`, `limit`, `offset`), `GET /v1/explore/{fact|decision}/{id}/history`
- `GET /v1/documents/{id}/source`, `PUT /v1/documents/{id}/content` (saves a new version), `PATCH /v1/memory/sessions/{id}`
- `GET/POST /v1/tasks`, `GET/PATCH /v1/tasks/{id}`
- `GET /v1/projects/{id}/brief` (`max_tokens=600..16000`) — current project brief and counts.
- `GET /v1/records` (`project_id`, `q`, `kind`, `status=live|review|approved|retired`, `sort=newest|oldest`, `limit=1..100`, `offset`) — saved whole records.
- `GET /v1/records/{ref}` — full record or independent extracted fact/decision, sources and history links. `ref` may be a unique 8+ character id prefix.
- `GET /v1/review` (`project_id`, `kind`, `author`, `flagged`, `limit=1..200`, `offset`) — pending/disputed records and independent file statements. Returns `items`, filtered `total`, unfiltered `waiting`, and kind/author counts. Derived statements belonging to saved records are not repeated.
- `POST /v1/review` — `{ "ids": ["<uuid>"], "operation": "approve" }` (or `reject`), at most 200 ids. Returns `done` ids and `failed` entries with messages; one bad id does not cancel the rest. Requires a person with write access or an admin key.
- `GET/DELETE /v1/mcp/connections`, `GET /v1/usage`
- Interactive OpenAPI docs available at `/docs` and `/openapi.json`.

Search returns `results` in relevance order, `match`, `tokens_used` and timing details. A weak
match explicitly says there is no clear answer. `max_tokens` includes the assembled reply.
Saved memory accepts an optional `title` and `task_id`; responses contain ids, title, status
and real conflict candidates, without echoing the whole record. Corrections accept `title`
and preserve an explicitly written title when omitted.

Tasks accept `scope`, `refs` (lists of files, branches, commits and HTTP links), and `agent`.
Task updates accept `kind="handoff"` in addition to progress, decision and blocker, plus
step updates and resolved blocker ids. REST task reads do not claim work; MCP resume can.
The generated OpenAPI schema is authoritative for field constraints.

Graph responses from `GET /v1/projects/{id}/entities` include `sources` on each edge (up to
three current source excerpts, with `id`, `type=record|file`, `title` and source `status`),
`total_entities` and `truncated`. The default view is bounded to 120 nodes and 240 edges;
connected endpoints take priority over unrelated recent mentions. Unlinked nodes are mentions,
not inferred relationships. Entity detail and related-graph endpoints apply the same evidence
and lifecycle rules. Exact common service aliases resolve first; an ambiguous partial name
returns HTTP 409 instead of silently picking the shortest name.
