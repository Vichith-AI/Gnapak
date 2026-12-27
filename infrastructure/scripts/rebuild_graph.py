"""Repair one project's derived graph. Dry-run by default; no model/API calls.

    python infrastructure/scripts/rebuild_graph.py --project-id <uuid>
    python infrastructure/scripts/rebuild_graph.py --project-id <uuid> --apply

Run only after operator approval for the configured database. Source records are unchanged.
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.database.models import Project  # noqa: E402
from backend.database.session import dispose_engine, system_session, tenant_session  # noqa: E402
from backend.modules.knowledge.rebuild import rebuild_graph  # noqa: E402


async def main(project_id: UUID, apply: bool):
    try:
        async with system_session(bypass_rls=True) as session:
            project = await session.get(Project, project_id)
            if project is None or project.deleted_at is not None:
                raise ValueError("Project not found")
            workspace_id = project.workspace_id
        async with tenant_session(workspace_id) as session:
            report = await rebuild_graph(session, workspace_id=workspace_id, project_id=project_id, apply=apply)
        print(json.dumps(report))
    finally:
        await dispose_engine()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-id", type=UUID, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    asyncio.run(main(args.project_id, args.apply))
