"""Exercise a disposable local stack over HTTP, including the real ingestion worker.

Creates invented projects, records, files and project-bound API keys. Never use on a live
database, even through a localhost tunnel. See docs/deployment.md for preparation.
Does not call worker functions directly or load application database credentials.
"""

import argparse
import asyncio
import json
import os
import secrets
from urllib.parse import urlparse

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


def check(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def data(response: httpx.Response, expected: int = 200):
    # Do not dump login/key responses or authorization headers into logs on failure.
    check(response.status_code == expected, f"{response.request.method} {response.request.url.path}: expected {expected}, got {response.status_code}")
    return response.json()["data"]


async def wait_for_file(client: httpx.AsyncClient, document_id: str) -> None:
    for _ in range(120):
        status = data(await client.get(f"/v1/documents/{document_id}/status"))
        check(status["status"] != "failed", "Worker reported an ingestion failure")
        if status["status"] == "completed":
            check(status["progress_pct"] == 100, "Incomplete ingestion progress")
            return
        await asyncio.sleep(0.5)
    raise RuntimeError("File did not finish through the worker within 60 seconds")


async def run(base_url: str, email: str, password: str) -> None:
    parsed = urlparse(base_url)
    check(parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1"), "Only an isolated loopback HTTP stack is allowed")
    check(parsed.path in ("", "/") and not parsed.username and not parsed.query, "Use a local origin URL")
    tag = secrets.token_hex(4)
    async with httpx.AsyncClient(base_url=base_url, timeout=30, trust_env=False) as client:
        health = await client.get("/health")
        check(health.status_code == 200 and health.json() == {"status": "ok", "database": "ok", "redis": "ok"}, "Stack is unhealthy")
        for path in ("/", "/knowledge", "/review", "/tasks", "/ask", "/map", "/settings/agents"):
            page = await client.get(path)
            check(page.status_code == 200, f"Console route {path} failed")
            check(page.headers.get("x-content-type-options") == "nosniff", "Console security headers missing")
        print("PASS: healthy API and production console routes", flush=True)

        registration = await client.post("/v1/auth/register", json={"email": f"closed-{tag}@example.com", "password": password, "full_name": "Closed Registration"})
        check(registration.status_code == 403, "Production registration must be disabled for this validation")
        login = data(await client.post("/v1/auth/login", json={"email": email, "password": password}))
        workspace_id = login["default_workspace"]["id"]
        client.headers.update({"Authorization": f"Bearer {login['access_token']}", "X-Workspace-Id": workspace_id})
        project = data(await client.post("/v1/projects", json={"name": f"Harbour validation {tag}", "description": "Invented local deployment checks"}), 201)
        project_id = project["id"]
        keys = {}
        for name, scopes in (("reader", ["read", "mcp"]), ("writer", ["read", "write", "mcp"])):
            keys[name] = data(await client.post(f"/v1/workspaces/{workspace_id}/api-keys", json={"name": f"Local {name}", "project_id": project_id, "scopes": scopes}), 201)

        # Multiple independent jobs exercise connections across worker threads/event loops.
        documents = []
        for filename, text in (
            ("storage.md", "# Harbour storage\nHarbour uses AWS S3 for uploaded ferry photographs.\n"),
            ("queue.md", "# Harbour jobs\nHarbour uses Redis for booking queues.\n"),
            ("tickets.md", "# Ticket holds\nDecision: We decided to hold ferry tickets for 12 minutes because island networks are slow.\n"),
        ):
            uploaded = data(await client.post("/v1/documents/upload", data={"project_id": project_id, "title": filename}, files={"file": (filename, text.encode(), "text/markdown")}), 202)
            documents.append(uploaded["document"]["id"])
        await asyncio.gather(*(wait_for_file(client, doc) for doc in documents))
        source = data(await client.get(f"/v1/documents/{documents[0]}/source"))
        check("AWS S3" in source["content"], "Ingested file source is unavailable")
        print("PASS: three uploads processed by separate Redis/Dramatiq worker", flush=True)

        text = "# Harbour database\nHarbour uses PostgreSQL for booking records.\n"
        slot = data(await client.post("/v1/documents/presign", json={"project_id": project_id, "filename": "database.md", "mime_type": "text/markdown", "size_bytes": len(text.encode())}), 201)
        check(slot["upload"]["url"].startswith(base_url.rstrip("/") + "/v1/"), "Upload URL does not use the public local origin")
        data(await client.put(slot["upload"]["url"], content=text.encode()))
        data(await client.post(f"/v1/documents/{slot['document_id']}/process"), 202)
        await wait_for_file(client, slot["document_id"])
        edit = data(await client.put(f"/v1/documents/{documents[0]}/content", json={"content": "# Harbour storage\nHarbour uses Cloudflare R2 for uploaded ferry photographs.\n"}), 202)
        check(edit["version"] == 2, "File edit did not create version 2")
        await wait_for_file(client, documents[0])
        graph = data(await client.get(f"/v1/projects/{project_id}/entities"))
        names = {n["id"]: n["name"] for n in graph["nodes"]}
        targets = {names[e["target_id"]] for e in graph["edges"]}
        check("Cloudflare R2" in targets and "AWS S3" not in targets, "Graph did not retire the previous file version")
        print("PASS: presigned upload, file version 2 and source-backed graph refresh", flush=True)

        async def mcp_checks(key: str, write: bool):
            async with httpx.AsyncClient(headers={"Authorization": f"Bearer {key}", "Origin": base_url}, trust_env=False) as http:
                async with streamable_http_client(base_url + "/mcp", http_client=http) as (read, send):
                    async with ClientSession(read, send) as session:
                        await session.initialize()
                        tools = await session.list_tools()
                        check({"search_context", "record_memory", "resume_task"}.issubset({t.name for t in tools.tools}), "MCP tools missing")
                        result = await session.call_tool("record_memory", {"project_id": project_id, "title": "Harbour hosting", "content": "Harbour runs on a rented server in Oslo. The booking service is behind a proxy."})
                        if not write:
                            check(result.is_error, "Read-only MCP key could write")
                            return None
                        check(not result.is_error, "MCP write failed")
                        saved = json.loads(result.content[0].text)
                        check(saved["status"] == "pending", "Agent write was automatically approved")
                        for question, answer in (("Where is Harbour hosted?", "Oslo"), ("Which database stores Harbour booking records?", "PostgreSQL"), ("How long are Harbour ferry tickets held?", "12 minutes")):
                            found = await session.call_tool("search_context", {"project_id": project_id, "query": question})
                            check(not found.is_error and answer in found.content[0].text, f"MCP search missed the {answer} source")
                        opened = await session.call_tool("get_source_content", {"source_id": saved["id"]})
                        check(not opened.is_error and "Oslo" in opened.content[0].text, "MCP source opening failed")
                        return saved["id"]

        record_id = await mcp_checks(keys["writer"]["secret_key"], True)
        await mcp_checks(keys["reader"]["secret_key"], False)
        writer_headers = {"Authorization": f"Bearer {keys['writer']['secret_key']}", "X-Workspace-Id": workspace_id}
        denied = await client.patch(f"/v1/memory/{record_id}", headers=writer_headers, json={"operation": "approve"})
        check(denied.status_code == 403, "Ordinary writer could approve knowledge")
        data(await client.patch(f"/v1/memory/{record_id}", json={"operation": "approve"}))
        denied = await client.patch(f"/v1/memory/{record_id}", headers=writer_headers, json={"operation": "retract"})
        check(denied.status_code == 403, "Ordinary writer could retract trusted knowledge")
        brief = data(await client.get(f"/v1/projects/{project_id}/brief"))
        check("Harbour" in json.dumps(brief), "Project brief is unavailable")
        connections = data(await client.get("/v1/mcp/connections"))
        check(len(connections["connections"]) >= 2, "Console cannot see MCP connections")
        await client.delete(f"/v1/workspaces/{workspace_id}/api-keys/{keys['reader']['id']}")
        revoked = await client.get("/v1/projects", headers={"Authorization": f"Bearer {keys['reader']['secret_key']}", "X-Workspace-Id": workspace_id})
        check(revoked.status_code == 401, "Revoked key remained usable")
        print("PASS: authenticated MCP write/search/source, read-only denial, human approval and revocation", flush=True)
        print(f"PASS: full local stack; invented project {project['name']} ({project_id})", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:3111")
    parser.add_argument("--email", required=True)
    args = parser.parse_args()
    password = os.environ.get("STACK_VALIDATION_PASSWORD")
    if not password:
        parser.error("Set STACK_VALIDATION_PASSWORD to the disposable account password")
    asyncio.run(run(args.base_url.rstrip("/"), args.email, password))
