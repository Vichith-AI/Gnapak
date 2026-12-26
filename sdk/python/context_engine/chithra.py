from typing import Any

from context_engine.client import ContextClient


class ChithraContextSession:
    """Dedicated Gnapak integration helper for Vichith's Chithra agent.

    Loads project overview, architecture, decisions, known issues, and previous sessions
    at session start, and submits structured, evidence-grounded discoveries at session end.
    """

    def __init__(self, client: ContextClient, *, project_id: str, session_id: str) -> None:
        self.client = client
        self.project_id = project_id
        self.session_id = session_id

    async def initialize(self, *, focus: str = "") -> dict[str, Any]:
        snapshot = await self.client.get_project_context(self.project_id)
        decisions = await self.client.get_decisions(self.project_id, include_history=False)
        sessions = await self.client.get_sessions(self.project_id, limit=5)
        focused = (
            await self.client.search(project_id=self.project_id, query=focus, max_tokens=3000)
            if focus
            else None
        )
        return {
            "overview": snapshot.get("overview", ""),
            "architecture": snapshot.get("architecture_summary", ""),
            "tech_stack": snapshot.get("tech_stack", []),
            "decisions": decisions,
            "known_issues": snapshot.get("known_issues", []),
            "recent_sessions": sessions,
            "focused_context": focused.raw if focused else None,
        }

    async def finalize(
        self,
        *,
        summary: str,
        files_modified: list[str],
        findings: list[str],
        decisions_made: list[str] | None = None,
        problems_discovered: list[str] | None = None,
        unfinished_work: list[str] | None = None,
        evidence: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Submit structured end-of-session knowledge as proposed memories for validation."""
        results: list[dict[str, Any]] = []

        ep_res = await self.client.record_memory(
            project_id=self.project_id,
            session_id=self.session_id,
            memory_type="episodic",
            content=summary,
            evidence=evidence or [],
            metadata={
                "agent_name": "Chithra",
                "session_summary": summary,
                "files_modified": files_modified,
                "unfinished_tasks": unfinished_work or [],
                "session_completed": True,
            },
            idempotency_key=f"chithra:{self.session_id}:summary",
        )
        results.append(ep_res)

        for idx, finding in enumerate(findings):
            results.append(
                await self.client.record_memory(
                    project_id=self.project_id,
                    session_id=self.session_id,
                    memory_type="semantic",
                    content=finding,
                    evidence=evidence or [],
                    metadata={"agent_name": "Chithra", "files_modified": files_modified},
                    idempotency_key=f"chithra:{self.session_id}:finding:{idx}",
                )
            )

        for idx, dec in enumerate(decisions_made or []):
            results.append(
                await self.client.record_memory(
                    project_id=self.project_id,
                    session_id=self.session_id,
                    memory_type="decision",
                    content=f"Decision: {dec}",
                    evidence=evidence or [],
                    metadata={"agent_name": "Chithra"},
                    idempotency_key=f"chithra:{self.session_id}:decision:{idx}",
                )
            )

        for idx, prob in enumerate(problems_discovered or []):
            results.append(
                await self.client.record_memory(
                    project_id=self.project_id,
                    session_id=self.session_id,
                    memory_type="issue",
                    content=prob,
                    evidence=evidence or [],
                    metadata={"agent_name": "Chithra"},
                    idempotency_key=f"chithra:{self.session_id}:issue:{idx}",
                )
            )

        return {"submitted_count": len(results), "records": results}
