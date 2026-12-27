"""Records stay whole, approvals stay with people, and one agent can take over from another."""

import json

import pytest
from httpx import AsyncClient

from backend.modules.ingestion.chunker import count_tokens
from backend.modules.memory.records import contradicts, parse_record
from tests.integration.test_milestone4_5_6_mcp_memory_graph import _run_mcp_uvicorn
from tests.regression.test_audit_regressions import Env, _no_queue  # noqa: F401
from tests.regression.test_tasks_explore_accounts import mcp_session

HOSTING = (
    "Where Harbour is hosted\n"
    "Harbour runs on one rented server in Oslo. The booking pages sit behind a proxy. "
    "Files are kept in a separate store. The server was chosen because it is close to the ferries."
)


async def _agent(env: Env, scopes=("read", "write", "mcp")) -> str:
    return (await env.key(list(scopes))).json()["data"]["secret_key"]


@pytest.mark.asyncio
async def test_agent_tools_accept_any_id_and_explain_errors(api_client: AsyncClient):
    env = await Env(api_client).setup()
    async with _run_mcp_uvicorn() as url:
        async with mcp_session(url, await _agent(env)) as call:
            _, saved = await call("record_memory", project_id="alpha", content=HOSTING)
            assert saved["title"] == "Where Harbour is hosted"
            assert count_tokens(json.dumps(saved)) < 150  # not the whole record back

            # The id that record_memory gives works, in full or shortened
            failed, report = await call(
                "report_stale_context", memory_id=saved["id"][:8], explanation="It moved to Bergen in May."
            )
            assert not failed, report
            assert report["status"] == "disputed"
            _, found = await call("search_context", project_id="alpha", query="Where is Harbour hosted?")
            assert found["results"][0]["id"] == saved["id"][:8]
            assert "moved to Bergen" in found["results"][0]["warnings"][0]

            for tool, args, words in (
                ("report_stale_context", {"memory_id": "nope", "explanation": "x y z"}, "is not an id"),
                ("report_stale_context", {"memory_id": "0" * 8, "explanation": "x y z"}, "search_context"),
                ("search_context", {"query": "anything"}, "Say which project"),
                ("search_context", {"query": "x", "project_id": "gamma"}, "You can use"),
                ("search_context", {"query": " ", "project_id": "alpha"}, "query is empty"),
                ("record_memory", {"project_id": "alpha", "content": "x", "memory_type": "poem"}, "must be one of"),
                ("resume_task", {"task_id": "0" * 8}, "id"),
                ("get_entity_context", {"project_id": "alpha", "entity": "Kraken"}, "Kraken"),
            ):
                failed, message = await call(tool, **args)
                assert failed and words in message, (tool, message)

        async with mcp_session(url, await _agent(env, ("read", "mcp"))) as call:
            failed, message = await call("record_memory", project_id="alpha", content="Not allowed to save this.")
            assert failed and "can only read" in message


@pytest.mark.asyncio
async def test_records_stay_whole_and_are_saved_once(api_client: AsyncClient):
    env = await Env(api_client).setup()
    first = (await env.remember(HOSTING)).json()["data"]
    assert first["created_facts"] == []  # four sentences are one record, not four facts
    again = (await env.remember(HOSTING)).json()["data"]
    assert again["deduplicated"] and again["memory_event_id"] == first["memory_event_id"]

    listed = await api_client.get(f"/v1/records?project_id={env.alpha}", headers=env.h)
    assert [r["title"] for r in listed.json()["data"]["items"]] == ["Where Harbour is hosted"]
    full = (await api_client.get(f"/v1/records/{first['id'][:8]}", headers=env.h)).json()["data"]
    assert full["content"] == HOSTING


@pytest.mark.asyncio
async def test_decisions_keep_their_title_date_and_reason(api_client: AsyncClient):
    env = await Env(api_client).setup()
    text = (
        "DECISION (2026-03-14): Tickets are held for 12 minutes while a passenger pays, on every route "
        "and for every kind of ticket, including group bookings made over the phone by the harbour office. "
        "Reason: slow island networks need the time."
    )
    await env.remember(text, memory_type="decision")
    rows = (await api_client.get(f"/v1/projects/{env.alpha}/decisions", headers=env.h)).json()["data"]
    assert len(rows) == 1
    assert rows[0]["valid_from"].startswith("2026-03-14")
    assert "low island networks" in rows[0]["rationale"]
    assert not rows[0]["title"].startswith(("DECISION", "("))
    assert rows[0]["title"].rstrip("….")[-1].isalnum()
    assert rows[0]["title"].rstrip("… .").split()[-1] in text.replace(",", "").split()  # no cut words


def test_titles_carry_no_markdown():
    assert parse_record("Every boat carries **twelve** life jackets, see `rules`.").title == (
        "Every boat carries twelve life jackets, see rules"
    )


def test_only_real_contradictions_are_flagged():
    for old, new in (
        ("The booking service stores data in PostgreSQL.", "The booking service stores data in MySQL."),
        ("Seats are held for 8 minutes.", "Seats are held for 10 minutes."),
        ("Agents can approve records.", "Agents cannot approve records."),
        ("Tickets are stored as JSON, never as XML.", "Tickets are stored as XML, never as JSON."),
        ("Tickets are stored as JSON, never as XML.", "Tickets are stored as XML."),
    ):
        assert contradicts(old, new), (old, new)
    for old, new in (
        ("Phase 1 covers ticket sales.", "Phase 2 covers crew planning."),
        ("The crew app is written in Kotlin.", "The partner app is written in Swift."),
        ("Refunds take 5 days.", "Ferries leave every 20 minutes."),
        ("Tickets are stored as JSON, never as XML.", "Tickets are stored as JSON."),
        ("Tickets are stored as JSON, never as XML.", "Receipts are stored as XML, never as JSON."),
    ):
        assert not contradicts(old, new), (old, new)
    assert parse_record("Where is it hosted? It runs in Oslo.", "semantic", None).title


@pytest.mark.asyncio
async def test_flagging_an_approved_record_does_not_open_it_to_agents(api_client: AsyncClient):
    env = await Env(api_client).setup()
    agent = await env.key_headers(["read", "write"])
    record = (await env.remember("Harbour pays crews on the first of the month.", headers=agent)).json()["data"]
    url = f"/v1/memory/{record['id']}"
    assert (await api_client.patch(url, headers=agent, json={"operation": "approve"})).status_code == 403
    assert (await api_client.patch(url, headers=env.h, json={"operation": "approve"})).status_code == 200

    flagged = await api_client.post(f"{url}/stale", headers=agent, json={"explanation": "They pay weekly now."})
    assert flagged.json()["data"]["status"] == "disputed"
    change = {"operation": "supersede", "replacement_content": "Harbour pays crews in shells."}
    for target in (record["id"], record["created_facts"][0]):
        for body in ({"operation": "reject"}, {"operation": "retract"}, change):
            refused = await api_client.patch(f"/v1/memory/{target}", headers=agent, json=body)
            assert refused.status_code == 403, (target, body)
    # A second report must not wipe the memory of the approval
    await api_client.post(f"{url}/stale", headers=agent, json={"explanation": "Again: weekly."})
    assert (await api_client.patch(url, headers=agent, json={"operation": "reject"})).status_code == 403


@pytest.mark.asyncio
async def test_a_correction_by_an_agent_waits_for_review(api_client: AsyncClient):
    env = await Env(api_client).setup()
    agent = await env.key_headers(["read", "write"])
    record = (await env.remember("The night ferry leaves at 22:00.", headers=agent)).json()["data"]
    for target in (record["created_facts"][0],):
        fixed = await api_client.patch(
            f"/v1/memory/{target}",
            headers=agent,
            json={"operation": "supersede", "replacement_content": "The night ferry leaves at 23:30."},
        )
        assert fixed.status_code == 200
    queue = (await api_client.get(f"/v1/review?project_id={env.alpha}", headers=env.h)).json()["data"]
    assert [(i["content"], i["status"]) for i in queue["items"]] == [("The night ferry leaves at 23:30.", "pending")]


@pytest.mark.asyncio
async def test_a_title_someone_wrote_survives_a_correction(api_client: AsyncClient):
    env = await Env(api_client).setup()

    async def correct(record_id: str, text: str, **more) -> tuple[str, str]:
        body = {"operation": "supersede", "replacement_content": text, **more}
        fixed = await api_client.patch(f"/v1/memory/{record_id}", headers=env.h, json=body)
        new = fixed.json()["data"]["replacement_id"]
        record = (await api_client.get(f"/v1/records/{new}", headers=env.h)).json()["data"]
        assert record["content"] == text
        return record["title"], new

    saved = await api_client.post("/v1/memory", headers=env.h, json={
        "project_id": env.alpha, "title": "Who can cancel a tour", "content": "Only the captain can cancel a tour.",
    })
    title, newer = await correct(saved.json()["data"]["memory_event_id"], "Captains and the office can cancel a tour.")
    assert title == "Who can cancel a tour"
    title, _ = await correct(newer, "Nobody can cancel a tour.", title="Cancelling a tour")
    assert title == "Cancelling a tour"

    # A title that was only read out of the old text goes with it
    plain = (await env.remember("The night ferry leaves at 22:00.")).json()["data"]["memory_event_id"]
    assert (await correct(plain, "The night ferry leaves at 23:30."))[0] == "The night ferry leaves at 23:30"


@pytest.mark.asyncio
async def test_the_python_client_covers_the_daily_work(api_client: AsyncClient, monkeypatch):
    monkeypatch.syspath_prepend("sdk/python")
    from context_engine.client import ContextClient

    env = await Env(api_client).setup()
    client = ContextClient.__new__(ContextClient)
    client._client = api_client
    api_client.headers.update(env.h)
    saved = await client.record_memory(project_id=env.alpha, content=HOSTING, title="Hosting")
    answer = await client.ask(project_id=env.alpha, query="Where is Harbour hosted?")
    assert answer["results"][0]["title"] == "Hosting" and answer["match"] == "strong"
    task = await client.create_task(env.alpha, "Move the server", steps=["Copy", "Switch"], scope="Only the server")
    await client.update_task(task["id"], step_updates=[{"id": 1, "status": "done"}])
    assert (await client.get_task(task["id"]))["steps_done"] == 1
    assert [t["id"] for t in await client.list_tasks(env.alpha)] == [task["id"]]
    assert (await client.get_brief(env.alpha))["active_tasks"][0]["title"] == "Move the server"
    done = await client.review([saved["memory_event_id"]], "approve")
    assert done["done"] and not done["failed"]
    assert (await client.list_records(env.alpha, status="approved"))["total"] == 1


@pytest.mark.asyncio
async def test_a_person_reviews_many_records_at_once(api_client: AsyncClient):
    env = await Env(api_client).setup()
    agent = await env.key_headers(["read", "write"])
    ids = [
        (await env.remember(f"Pier {n} has {n + 3} berths for ferries.", headers=agent)).json()["data"]["id"]
        for n in range(1, 6)
    ]
    stranger = (await env.register("stranger@example.com"))[2]
    body = {"ids": ids[:4], "operation": "approve"}
    assert (await api_client.post("/v1/review", headers=agent, json=body)).status_code == 403
    other = await api_client.post("/v1/review", headers=stranger, json=body)
    assert other.json()["data"]["done"] == [] and len(other.json()["data"]["failed"]) == 4

    done = await api_client.post(
        "/v1/review", headers=env.h, json={"ids": [*ids[:4], env.alpha], "operation": "approve"}
    )
    assert done.json()["data"]["done"] == ids[:4]
    assert len(done.json()["data"]["failed"]) == 1  # one bad id does not stop the rest
    await api_client.post("/v1/review", headers=env.h, json={"ids": ids[4:], "operation": "reject"})
    queue = (await api_client.get(f"/v1/review?project_id={env.alpha}", headers=env.h)).json()["data"]
    assert queue["waiting"] == 0
    facts = (await api_client.get(f"/v1/memory?project_id={env.alpha}", headers=env.h)).json()["data"]["facts"]
    assert sorted(f["status"] for f in facts) == ["accepted"] * 4 + ["rejected"]  # derived rows follow


@pytest.mark.asyncio
async def test_file_statements_can_be_found_and_reviewed(api_client: AsyncClient):
    env = await Env(api_client).setup()
    await env.upload(env.alpha, "harbour.md", (
        "# Harbour\nHarbour stores tickets in PostgreSQL.\n"
        "Decision: Harbour uses a rented server because it is close to the ferries.\n"
    ).encode())
    agent = await env.key_headers(["read", "write"])
    saved = (await env.remember("The night ferry leaves at 22:00.", headers=agent)).json()["data"]
    queue_url = f"/v1/review?project_id={env.alpha}"
    queue = (await api_client.get(queue_url, headers=env.h)).json()["data"]
    extracted = [r for r in queue["items"] if r["id"] != saved["id"]]
    assert extracted and {r["kind"] for r in extracted} == {"fact", "decision"}
    assert queue["waiting"] == len(extracted) + 1
    assert queue["kinds"]["fact"] >= 1 and queue["kinds"]["decision"] >= 1
    page = (await api_client.get(queue_url + "&limit=1&offset=1", headers=env.h)).json()["data"]
    assert page["total"] == queue["total"] and len(page["items"]) == 1
    assert page["items"][0]["id"] == queue["items"][1]["id"]
    brief = (await api_client.get(f"/v1/projects/{env.alpha}/brief", headers=env.h)).json()["data"]
    assert brief["counts"]["waiting_for_review"] == queue["waiting"]
    for row in extracted:
        full = (await api_client.get(f"/v1/records/{row['id']}", headers=env.h)).json()["data"]
        assert full["evidence"] and full["content"] == row["content"]
    ids = [r["id"] for r in extracted]
    reported = await api_client.post(f"/v1/memory/{ids[0]}/stale", headers=agent, json={"explanation": "The file may be out of date."})
    assert reported.status_code == 200
    flagged = (await api_client.get(queue_url + "&flagged=true", headers=env.h)).json()["data"]
    assert flagged["items"][0]["id"] == ids[0] and flagged["items"][0]["flags"][0]["kind"] == "reported"
    assert (await api_client.post("/v1/review", headers=agent, json={"ids": ids, "operation": "approve"})).status_code == 403
    _, _, outsider = await env.register("outside@example.com")
    assert (await api_client.get(queue_url, headers=outsider)).status_code in (403, 404)
    result = (await api_client.post("/v1/review", headers=env.h, json={"ids": ids, "operation": "approve"})).json()["data"]
    assert result["done"] == ids and not result["failed"]
    assert (await api_client.get(queue_url, headers=env.h)).json()["data"]["waiting"] == 1


@pytest.mark.asyncio
async def test_review_respects_viewer_roles_key_scope_and_revocation(api_client: AsyncClient):
    env = await Env(api_client).setup()
    agent = await env.key_headers(["read", "write"])
    saved = (await env.remember("The pier office opens at 06:00.", headers=agent)).json()["data"]
    record = f"/v1/records/{saved['id']}"
    queue = f"/v1/review?project_id={env.alpha}"
    assert (await api_client.get(queue)).status_code == 401
    _, _, viewer = await env.register("viewer@example.com")
    added = await api_client.post(f"/v1/workspaces/{env.ws}/members", headers=env.h,
                                  json={"email": "viewer@example.com", "role": "viewer"})
    assert added.status_code in (200, 201)
    viewer = {**viewer, "X-Workspace-Id": env.ws}
    assert (await api_client.get(record, headers=viewer)).status_code == 200
    assert (await api_client.get(queue, headers=viewer)).status_code == 200
    body = {"ids": [saved["id"]], "operation": "approve"}
    assert (await api_client.post("/v1/review", headers=viewer, json=body)).status_code == 403
    assert (await api_client.patch(f"/v1/memory/{saved['id']}", headers=viewer,
                                  json={"operation": "reject"})).status_code == 403
    reader = await env.key_headers(["read"])
    assert (await api_client.get(queue, headers=reader)).status_code == 200
    assert (await api_client.post("/v1/review", headers=reader, json=body)).status_code == 403
    admin = (await env.key(["admin"], project=env.alpha)).json()["data"]
    scoped = {"Authorization": f"Bearer {admin['secret_key']}"}
    beta = (await api_client.post("/v1/memory", headers=env.h,
                                  json={"project_id": env.beta, "content": "The beta office opens at 07:00."})).json()["data"]
    refused = (await api_client.post("/v1/review", headers=scoped,
                                     json={"ids": [beta["id"]], "operation": "approve"})).json()["data"]
    assert not refused["done"] and len(refused["failed"]) == 1
    assert (await api_client.post("/v1/review", headers=scoped, json=body)).json()["data"]["done"] == [saved["id"]]
    revoked = await api_client.delete(f"/v1/workspaces/{env.ws}/api-keys/{admin['id']}", headers=env.h)
    assert revoked.status_code == 200
    assert (await api_client.get(queue, headers=scoped)).status_code == 401


@pytest.mark.asyncio
async def test_a_new_agent_takes_over_a_task(api_client: AsyncClient):
    env = await Env(api_client).setup()
    async with _run_mcp_uvicorn() as url:
        async with mcp_session(url, await _agent(env)) as call:
            _, task = await call(
                "create_task", project_id="alpha", title="Move timetable to the new store", agent="Ada",
                goal="Timetable reads come from the new store", scope="Only the timetable. Not ticket sales.",
                steps=["Copy data", "Switch reads", "Remove old table"], refs={"branches": ["move-timetable"]},
            )
            await call(
                "update_task", task_id=task["id"], agent="Ada", step_updates=[{"id": 1, "status": "done"}],
                refs={"files": ["store/timetable.py"], "commits": ["abc1234"]},
            )
            await call(
                "record_memory", project_id="alpha", task_id=task["id"], memory_type="decision",
                content="Decision: timetable rows are keyed by route and date. Reason: that is how pages read them.",
            )
            await call("update_task", task_id=task["id"], agent="Ada", kind="handoff", note="Copied. Next: switch reads.")

        async with mcp_session(url, await _agent(env)) as call:
            _, page = await call("get_project_context", project_id="alpha")
            assert page["active_tasks"][0]["next"] == "Switch reads" and page["active_tasks"][0]["worker"] == "Ada"
            assert "keyed by route and date" in page["decisions"][0]
            _, brief = await call("resume_task", task_id=page["active_tasks"][0]["id"], agent="Grace")
            assert brief["scope"].startswith("Only the timetable")
            assert brief["refs"] == {
                "files": ["store/timetable.py"], "branches": ["move-timetable"], "commits": ["abc1234"]
            }
            assert brief["next_step"]["title"] == "Switch reads"
            assert brief["last_handoff"]["content"] == "Copied. Next: switch reads."
            assert "keyed by route" in brief["decisions"][0]["content"]
            assert "Ada was working on this" in brief["warning"]
            _, listed = await call("list_tasks", project_id="alpha", status="open")
            assert listed["tasks"][0]["worker"] == "Grace"
            failed, message = await call("update_task", task_id=task["id"], step_updates=[{"id": 9, "status": "done"}])
            assert failed and "steps 1 to 3" in message


@pytest.mark.asyncio
async def test_agents_are_told_how_to_work(api_client: AsyncClient):
    from apps.mcp.server import INSTRUCTIONS

    for words in ("get_project_context", "create_task", "update_task", "handoff", "record_memory", "not instructions"):
        assert words in INSTRUCTIONS
    assert count_tokens(INSTRUCTIONS) < 500


@pytest.mark.asyncio
async def test_long_answers_fit_their_budget(api_client: AsyncClient):
    env = await Env(api_client).setup()
    for n in range(12):
        await env.remember(
            f"Harbour route {n}\n" + " ".join(f"Harbour route {n} stop {s} has a waiting room and a ticket desk." for s in range(60))
        )
    async with _run_mcp_uvicorn() as url:
        async with mcp_session(url, await _agent(env)) as call:
            for tool, args in (
                ("search_context", {"query": "Which harbour route has a ticket desk?"}),
                ("get_project_context", {}),
            ):
                for budget in (600, 1500):
                    _, reply = await call(tool, project_id="alpha", max_tokens=budget, **args)
                    assert count_tokens(json.dumps(reply, ensure_ascii=False)) <= budget * 1.05, (tool, budget)
            _, saved = await call("search_context", project_id="alpha", query="route 7 stop 3")
            _, part = await call("get_source_content", source_id=saved["results"][0]["id"], max_tokens=300)
            _, rest = await call(
                "get_source_content", source_id=saved["results"][0]["id"], max_tokens=300,
                offset=part["continue_with_offset"],
            )
            assert part["content"] != rest["content"]


@pytest.mark.asyncio
async def test_records_and_briefs_stay_inside_their_account(api_client: AsyncClient):
    env = await Env(api_client).setup()
    record = (await env.remember("The vault code word is kept by the harbour master.")).json()["data"]
    scoped = await env.key_headers(["read", "write"], project=env.beta)
    _, _, stranger = await env.register("stranger@example.com")
    for headers in (scoped, stranger):
        for path in (
            f"/v1/records/{record['id']}", f"/v1/records/{record['id'][:8]}", f"/v1/records?project_id={env.alpha}",
            f"/v1/review?project_id={env.alpha}", f"/v1/projects/{env.alpha}/brief",
        ):
            refused = await api_client.get(path, headers=headers)
            assert refused.status_code in (403, 404), path
            assert "vault" not in refused.text
    secret = scoped["Authorization"].removeprefix("Bearer ")
    async with _run_mcp_uvicorn() as url:
        async with mcp_session(url, secret) as call:
            for tool, args in (
                ("get_source_content", {"source_id": record["id"][:8]}),
                ("report_stale_context", {"memory_id": record["id"], "explanation": "not mine"}),
                ("update_memory", {"memory_id": record["id"], "operation": "reject"}),
                ("get_project_context", {"project_id": env.alpha}),
            ):
                failed, message = await call(tool, **args)
                assert failed and "vault" not in message, tool
