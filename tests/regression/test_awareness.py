"""Preflight warns about related records and busy files; catch-up lists what moved."""

import pytest
from httpx import AsyncClient

from tests.regression.test_audit_regressions import Env, _no_queue  # noqa: F401
from tests.regression.test_tasks_explore_accounts import _run_mcp_uvicorn, mcp_session


@pytest.mark.asyncio
async def test_preflight_and_catch_up(api_client: AsyncClient):
    env = await Env(api_client).setup()
    for title, kind, content in [
        ("Billing safety rules", "semantic", "Never delete invoice rows. Mark them void instead."),
        ("Invoices move to a queue", "decision", "We decided invoices are processed through the Redis queue."),
    ]:
        resp = await api_client.post(
            "/v1/memory", headers=env.h,
            json={"project_id": env.alpha, "memory_type": kind, "title": title, "content": content},
        )
        assert resp.status_code == 201, resp.text
    one = (await env.key(["read", "write", "mcp"])).json()["data"]["secret_key"]
    two = (await env.key(["read", "write", "mcp"])).json()["data"]["secret_key"]

    async with _run_mcp_uvicorn() as url:
        async with mcp_session(url, one) as call:
            _, task = await call("create_task", project_id=env.alpha, title="Queue invoices",
                                 steps=["Add queue"], refs={"files": ["billing/invoices.py"]}, agent="one")
            await call("update_task", task_id=task["id"], note="Started on the worker", agent="one")
        async with mcp_session(url, two) as call:
            _, found = await call("check_before", project_id=env.alpha, agent="two",
                                  plan="Change how invoices are processed by the queue",
                                  files=["src/billing/invoices.py"])
            assert found["verdict"] == "coordinate"
            assert found["others_on_these_files"][0]["worker"] == "one"
            assert found["rules"][0]["title"] == "Billing safety rules"
            assert any("queue" in r["title"].lower() for r in found["related"])
            _, clear = await call("check_before", project_id=env.alpha,
                                  plan="Repaint the reception lobby ceiling", files=["lobby.css"])
            assert "others_on_these_files" not in clear and "related" not in clear
            _, news = await call("whats_new", project_id=env.alpha, since="1h")
            kinds = {e["kind"] for e in news["events"]}
            assert {"decision", "semantic", "task_progress"} <= kinds
            failed, message = await call("whats_new", project_id=env.alpha, since="yesterday-ish")
            assert failed and "since must look like" in message

    path = f"/v1/projects/{env.alpha}/changes"
    assert (await api_client.get(path, headers=env.h)).json()["data"]["events"]
    _, _, stranger = await env.register("other@example.com")
    assert (await api_client.get(path, headers=stranger)).status_code == 404
