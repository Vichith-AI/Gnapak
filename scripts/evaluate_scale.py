"""Does search still find the right record when agents have saved tens of thousands of others?

    python scripts/evaluate_scale.py --records 30000 --with-files

Adds invented records from many other teams, in the same words and shapes, to the invented sample,
then asks the same plain questions. Runs against the local test database only and deletes what it added.
"""

import argparse
import asyncio
import json
import random
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import scripts.evaluate_recall as recall  # noqa: E402  (sets the test environment first)

from sqlalchemy import delete, func, insert, select, text  # noqa: E402

from backend.database.models import AgentTask, Decision, Fact, MemoryEvent, TaskEntry, Workspace  # noqa: E402
from backend.database.session import dispose_engine, system_session, tenant_session  # noqa: E402
from backend.modules.briefing.service import project_brief  # noqa: E402
from backend.modules.library.service import list_records, review_queue  # noqa: E402
from backend.modules.memory.service import record_memory  # noqa: E402
from backend.modules.security.service import close_redis  # noqa: E402

AREAS = (
    "billing search checkout ledger catalogue warehouse routing payroll chat calendar maps media sensor "
    "weather inventory loyalty onboarding reporting identity scheduler gateway archive translation survey"
).split()
PLACES = "Lima Kyoto Tartu Porto Accra Quito Hobart Split Turku Bergen Cork Malmo Leeds Ghent".split()
TOOLS = "PostgreSQL MySQL Redis Kafka Nginx Terraform Grafana Stripe Vault Celery React Kotlin Swift Rust".split()
SHAPES = [
    ("semantic", "The {area} service in {place}\nThe {area} service runs on {tool} in {place}. It handles {n} requests a minute. {who} is responsible for it."),
    ("decision", "Decision ({date}): the {area} team in {place} uses {tool} instead of {tool2}. Reason: {tool2} cost {n} euros a month and was slow."),
    ("issue", "The {area} page fails in {place}\nUsers in {place} see an error on the {area} page. The cause was a full disk on server {n}. Restart {tool} to fix it."),
    ("procedural", "How to deploy {area} to {place}\nRun deploy-{area} --site {place} from the release branch. Wait {n} seconds. Check the {tool} dashboard. To undo, run it with the previous tag."),
    ("episodic", "Session note, {date}\nWorked on the {area} app for {place}. Changed {n} files, tested on a phone, and moved the settings from {tool} to {tool2}. Next: write the tests."),
    ("semantic", "Rules for {area} in {place}\nBackups of {area} are kept for {n} days in {place}. Only {who} may delete them. Passwords are stored in {tool}."),
]
PEOPLE = "Noor Ilse Tomas Priya Bao Marta Idris Lena Oskar Yuki".split()


def crowd(count: int, workspace_id: uuid.UUID, project_id: uuid.UUID) -> list[dict]:
    rng = random.Random(7)
    start = datetime.now(UTC) - timedelta(days=400)
    rows = []
    for i in range(count):
        kind, shape = rng.choice(SHAPES)
        at = start + timedelta(minutes=int(i * 400 * 1440 / count))
        tool, tool2 = rng.sample(TOOLS, 2)
        body = shape.format(
            area=rng.choice(AREAS), place=rng.choice(PLACES), tool=tool, tool2=tool2, n=rng.randint(2, 9000),
            who=rng.choice(PEOPLE), date=at.date().isoformat(),
        )
        rows.append(
            {
                "id": uuid.uuid4(), "workspace_id": workspace_id, "project_id": project_id, "memory_type": kind,
                "operation": "record", "title": body.split("\n")[0][:120], "content": body,
                "validation_status": rng.choice(["pending", "approved", "approved"]), "submitted_by": "crowd",
                "evidence": [], "metadata_": {"agent_name": rng.choice(["Ada", "Grace", "Linus"])}, "created_at": at,
            }
        )
    return rows


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--records", type=int, default=30_000)
    parser.add_argument("--explain", action="store_true")
    args = parser.parse_args()
    folder = Path(recall.__file__).resolve().parents[1] / "tests" / "evaluation" / "recall"
    corpus = json.loads((folder / "corpus.json").read_text(encoding="utf-8"))
    questions = json.loads((folder / "questions.json").read_text(encoding="utf-8"))
    workspace_id, project_id, principal, ids, _ = await recall.load_corpus(corpus)
    where = {"workspace_id": workspace_id, "project_id": project_id, "principal": principal}
    try:
        rows = crowd(args.records, workspace_id, project_id)
        started = time.perf_counter()
        for at in range(0, len(rows), 500):
            batch = rows[at : at + 500]
            async with system_session(bypass_rls=True) as session:
                await session.execute(insert(MemoryEvent), batch)
                derived = {"workspace_id": workspace_id, "project_id": project_id}
                decisions = [r for r in batch if r["memory_type"] == "decision"]
                if decisions:
                    await session.execute(insert(Decision), [
                        {**derived, "id": uuid.uuid4(), "title": r["title"], "topic": "decision", "summary": r["content"],
                         "status": "accepted", "valid_from": r["created_at"],
                         "metadata_": {"memory_event_id": str(r["id"])}} for r in decisions])
                await session.execute(insert(Fact), [
                    {**derived, "id": uuid.uuid4(), "topic": "general", "statement": r["content"], "status": "accepted",
                     "fact_type": "technical", "metadata_": {"memory_event_id": str(r["id"])}}
                    for r in batch if r["memory_type"] != "decision"][:100])
        async with system_session(bypass_rls=True) as session:
            for table in ("memory_events", "facts", "decisions"):
                await session.execute(text(f"ANALYZE {table}"))
            size = await session.scalar(text("select pg_size_pretty(pg_total_relation_size('memory_events'))"))
        print(f"Loaded {args.records} records in {time.perf_counter() - started:.0f} s; table size {size}")

        report = await recall.ask(workspace_id, project_id, principal, ids, questions, 1500, args.explain)
        print(json.dumps(report, indent=2))

        async def timed(name: str, run) -> None:
            begun = time.perf_counter()
            async with tenant_session(workspace_id) as session:
                await run(session)
            print(f"{name:<28}{(time.perf_counter() - begun) * 1000:8.0f} ms")

        await timed("Project brief", lambda s: project_brief(s, **where))
        await timed("Knowledge page, first", lambda s: list_records(s, **where))
        await timed("Knowledge page, 200th", lambda s: list_records(s, **where, offset=6000))
        await timed("Knowledge page, search", lambda s: list_records(s, **where, query="Where is the app hosted?"))
        await timed("Review page", lambda s: review_queue(s, **where))
        await timed("Save a record", lambda s: record_memory(
            s, **where, memory_type="semantic",
            content="The ticket printer at pier nine needs a new ribbon every 40 days. The spare is in the office."))
    finally:
        async with system_session(bypass_rls=True) as session:
            for model in (TaskEntry, AgentTask, Fact, Decision, MemoryEvent):
                await session.execute(delete(model).where(model.project_id == project_id))
            await session.execute(delete(Workspace).where(Workspace.id == workspace_id))
            assert not await session.scalar(
                select(func.count()).select_from(MemoryEvent).where(MemoryEvent.project_id == project_id)
            )
        await close_redis()
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())
