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
- `GET /health` — Database & Redis liveness.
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
- `GET/DELETE /v1/mcp/connections`, `GET /v1/usage`
- Interactive OpenAPI docs available at `/docs` and `/openapi.json`.
