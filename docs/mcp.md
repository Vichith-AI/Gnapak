# Gnapak — Remote MCP Server Guide

## Transport & Security
- **Protocol**: Model Context Protocol (MCP) Python SDK 2.x, **Streamable HTTP** transport at `/mcp` (`http://localhost:8001/mcp` locally, `https://api.contextengine.com/mcp` in production).
- **Authentication**: Bearer token (`Authorization: Bearer ctx_live_...`) validated via `GnapakTokenVerifier`.
- **Origin & DNS Rebinding Protection**: `TransportSecuritySettings` validates `Host` and `Origin` headers.
- **Permission Isolation**: Read-only API keys (`["read", "mcp"]`) are blocked from `record_memory`, `update_memory`, and `report_stale_context`.

## Tools (15)
1. `search_context` — Multi-channel hybrid retrieval with RRF + reranking + citations.
2. `get_project_context` — Immutable project snapshot + optional focused search.
3. `get_entity_context` — Entity profile, facts, and direct relationships.
4. `get_decisions` — Bitemporal decisions with supersession history.
5. `get_related_context` — Recursive SQL graph traversal (`depth` 1..4).
6. `get_source_content` — Raw source document text / section retrieval.
7. `get_session_history` — Episodic session summaries, messages, and unfinished tasks.
8. `record_memory` — Idempotent write pipeline with conflict detection & provenance.
9. `update_memory` — Verify, approve, reject, retract, or bitemporally supersede records.
10. `report_stale_context` — Flag outdated/contradictory context with contradicting evidence.
11. `list_projects` — Projects this credential can use; call it first to get a `project_id`.
12. `create_task` — Start tracking multi-step work with a goal and ordered steps.
13. `list_tasks` — Tracked tasks in a project.
14. `resume_task` — Goal, plan, next step, open blockers, decisions and recent progress within a token budget.
15. `update_task` — Log progress, decisions and blockers; change step status.

## Resources (6)
- `context://projects/{id}/overview`
- `context://projects/{id}/snapshot`
- `context://projects/{id}/architecture`
- `context://projects/{id}/decisions`
- `context://projects/{id}/issues`
- `context://projects/{id}/entities/{entity}`

## Prompts (4)
- `initialize_project_session`
- `continue_previous_work`
- `review_architecture_change`
- `save_session_learnings`

## Signing in with OAuth (ChatGPT and other clients without API keys)

Give the client only the server URL, for example `https://gnapak.vichith.in/mcp`. It discovers the
sign-in pages, registers itself and opens Gnapak, where a workspace owner or admin picks one project
and allows read-only or read and write access.

- The client receives a project-scoped API key valid for 90 days. It appears under **Connect agents**
  as "<client> (sign-in)" and can be revoked there. There are no refresh tokens: after 90 days the
  user signs in again.
- Authorization code with PKCE (S256) only; codes last 5 minutes and work once.
- Anyone can register a client, so check the address shown on the consent page before allowing.
- Redirect URIs must use https, or http on localhost. Apps that use a custom URL scheme are refused.
- Routing: `/.well-known` goes to the MCP server, `/v1/oauth/*` to the API, `/oauth/authorize` to the web app.

