"""Secrets are refused, finished steps can carry proof, and changed files flag records."""

import pytest
from httpx import AsyncClient

from backend.core.secrets import find_secret
from tests.regression.test_audit_regressions import Env, _no_queue  # noqa: F401

# built from parts so no scanner mistakes this file for a leak
AWS = "AKIA" + "Z9Q4" * 4


def test_what_counts_as_a_secret():
    for text in [
        f"the key is {AWS}",
        "DATABASE_URL=postgresql://app:" + "s3cretValue9@db:5432/x",
        "password: " + "hunter2hunter2",
        "Authorization: Bearer " + "abc123" * 6,
    ]:
        assert find_secret(text), text
    for text in [
        "The password is kept in the server's .env file.",
        "postgresql://gnapak_app:password@localhost:5432/gnapak",
        "Use Authorization: Bearer YOUR_API_KEY",
        "token = settings.access_token_expire_minutes",
        "api_key: ${OPENAI_API_KEY}",
    ]:
        assert find_secret(text) is None, text


@pytest.mark.asyncio
async def test_secrets_proof_and_changed_files(api_client: AsyncClient):
    env = await Env(api_client).setup()
    record = {"project_id": env.alpha, "memory_type": "semantic", "title": "Keys"}
    refused = await api_client.post("/v1/memory", headers=env.h, json=record | {"content": f"Use {AWS} for S3."})
    assert refused.status_code in (400, 422) and "AWS access key" in refused.text
    assert AWS not in refused.text

    task = (await api_client.post("/v1/tasks", headers=env.h, json={"project_id": env.alpha, "title": "Ship", "steps": ["Test", "Release"]})).json()["data"]
    path = f"/v1/tasks/{task['id']}"
    bare = (await api_client.patch(path, headers=env.h, json={"step_updates": [{"id": 1, "status": "done"}]})).json()["data"]
    assert "no proof" in bare["unproven"]
    shown = (await api_client.patch(path, headers=env.h, json={"step_updates": [{"id": 2, "status": "done", "proof": "pytest: 12 passed"}]})).json()["data"]
    assert "unproven" not in shown

    async def upload(body: bytes):
        resp = await api_client.post(
            "/v1/documents/upload", headers=env.h, data={"project_id": env.alpha},
            files={"file": ("pay.py", body, "text/x-python")},
        )
        assert resp.status_code < 300, resp.text

    await upload(b"def pay():\n    return 1\n")
    saved = await api_client.post("/v1/memory", headers=env.h, json=record | {"content": "Payments start in pay.py.", "auto_approve": True})
    rid = saved.json()["data"]["id"]

    async def flags():
        data = (await api_client.get(f"/v1/records/{rid}", headers=env.h)).json()["data"]
        return [f["kind"] for f in data["flags"]]

    assert "changed" not in await flags()
    await upload(b"def pay():\n    return 2\n")
    assert "changed" in await flags()
    ok = await api_client.patch(f"/v1/memory/{rid}", headers=env.h, json={"operation": "approve"})
    assert ok.status_code == 200, ok.text
    assert "changed" not in await flags()
