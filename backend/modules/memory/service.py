import json
import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.exceptions import (
    AuthorizationError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from backend.database.models import (
    Decision,
    Entity,
    Episode,
    Fact,
    KnowledgeEvidence,
    MemoryEvent,
    Message,
    Relationship,
    UsageRecord,
)
from backend.modules.security.service import (
    AuthPrincipal,
    authorize_project_in_session,
    get_redis,
    record_audit_log,
)
from backend.modules.snapshots.service import invalidate_snapshot, lock_project
from backend.providers.extraction.service import get_extraction_provider


# --- Working Memory (Redis TTL ephemeral task state) ---

async def set_working_memory(
    workspace_id: UUID,
    project_id: UUID,
    task_key: str,
    data: dict[str, Any],
    *,
    ttl_seconds: int = 3600,
) -> dict[str, Any]:
    r = get_redis()
    redis_key = f"wm:{workspace_id}:{project_id}:{task_key}"
    payload = {"updated_at": datetime.now(UTC).isoformat(), "data": data}
    await r.set(redis_key, json.dumps(payload), ex=ttl_seconds)
    return payload


async def get_working_memory(
    workspace_id: UUID,
    project_id: UUID,
    task_key: str,
) -> dict[str, Any] | None:
    r = get_redis()
    redis_key = f"wm:{workspace_id}:{project_id}:{task_key}"
    raw = await r.get(redis_key)
    return json.loads(raw) if raw else None


async def delete_working_memory(workspace_id: UUID, project_id: UUID, task_key: str) -> None:
    r = get_redis()
    await r.delete(f"wm:{workspace_id}:{project_id}:{task_key}")


# --- Episodic Memory (Sessions & Ordered Messages) ---

async def start_or_get_episode(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
    session_key: str,
    agent_name: str = "agent",
    title: str = "Agent Session",
    goal: str = "",
    metadata: dict[str, Any] | None = None,
) -> Episode:
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="write")
    existing = await session.scalar(
        select(Episode).where(
            Episode.project_id == project_id,
            Episode.session_key == session_key,
        )
    )
    if existing is not None:
        return existing

    episode = Episode(
        workspace_id=workspace_id,
        project_id=project_id,
        session_key=session_key,
        agent_name=agent_name,
        title=title,
        goal=goal,
        status="active",
        metadata_=metadata or {},
    )
    session.add(episode)
    await session.flush()
    return episode


async def append_episode_message(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    episode_id: UUID,
    role: str,
    content: str,
    tool_calls: list[dict[str, Any]] | None = None,
    metadata: dict[str, Any] | None = None,
) -> Message:
    max_seq = await session.scalar(
        select(func.coalesce(func.max(Message.seq_num), 0)).where(Message.episode_id == episode_id)
    )
    msg = Message(
        workspace_id=workspace_id,
        project_id=project_id,
        episode_id=episode_id,
        seq_num=int(max_seq or 0) + 1,
        role=role,
        content=content,
        tool_calls=tool_calls or [],
        metadata_=metadata or {},
    )
    session.add(msg)
    await session.flush()
    return msg


async def complete_episode(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    episode_id: UUID,
    summary: str,
    unfinished_tasks: list[str] | None = None,
    status: str = "completed",
) -> Episode:
    ep = await session.scalar(
        select(Episode).where(Episode.id == episode_id, Episode.project_id == project_id)
    )
    if ep is None:
        raise NotFoundError("Episode not found")
    ep.summary = summary
    if unfinished_tasks is not None:
        ep.unfinished_tasks = unfinished_tasks
    ep.status = status
    ep.ended_at = datetime.now(UTC)
    await session.flush()
    return ep


async def get_session_history(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
    session_id: str | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="read")
    stmt = select(Episode).where(
        Episode.workspace_id == workspace_id,
        Episode.project_id == project_id,
    )
    if session_id:
        try:
            ep_uuid = UUID(session_id)
            stmt = stmt.where(or_(Episode.id == ep_uuid, Episode.session_key == session_id))
        except ValueError:
            stmt = stmt.where(Episode.session_key == session_id)
    stmt = stmt.order_by(Episode.started_at.desc()).limit(limit)
    episodes = (await session.scalars(stmt)).all()

    out: list[dict[str, Any]] = []
    for ep in episodes:
        msgs = (
            await session.scalars(
                select(Message)
                .where(Message.episode_id == ep.id)
                .order_by(Message.seq_num.asc())
                .limit(50)
            )
        ).all()
        events = (
            await session.scalars(
                select(MemoryEvent)
                .where(MemoryEvent.episode_id == ep.id)
                .order_by(MemoryEvent.created_at.asc())
                .limit(50)
            )
        ).all()
        out.append(
            {
                "episode_id": str(ep.id),
                "session_key": ep.session_key,
                "agent_name": ep.agent_name,
                "title": ep.title,
                "goal": ep.goal,
                "summary": ep.summary,
                "status": ep.status,
                "unfinished_tasks": ep.unfinished_tasks,
                "started_at": ep.started_at.isoformat(),
                "ended_at": ep.ended_at.isoformat() if ep.ended_at else None,
                "messages": [
                    {"seq_num": m.seq_num, "role": m.role, "content": m.content, "created_at": m.created_at.isoformat()}
                    for m in msgs
                ],
                "memory_events": [
                    {
                        "id": str(e.id),
                        "memory_type": e.memory_type,
                        "content": e.content,
                        "validation_status": e.validation_status,
                    }
                    for e in events
                ],
            }
        )
    return out


# --- Memory Write & Validation Pipeline ---

def _detect_statement_conflict(existing: str, candidate: str) -> bool:
    """Flag a *possible* contradiction for review. A lexical heuristic, not reasoning.

    Catches opposite polarity on a shared subject, and two near-identical statements
    that differ in a value ("engine is PostgreSQL" vs "engine is MySQL").
    """
    e_low, c_low = existing.lower(), candidate.lower()
    e_words = set(re.findall(r"[a-z0-9]+(?:[.\-][a-z0-9]+)*", e_low))
    c_words = set(re.findall(r"[a-z0-9]+(?:[.\-][a-z0-9]+)*", c_low))
    if len({w for w in e_words & c_words if len(w) > 4}) < 2:
        return False
    neg_markers = ("not ", "never ", "deprecated", "replaced", "removed", "instead of", "no longer")
    if any(m in e_low for m in neg_markers) != any(m in c_low for m in neg_markers):
        return True
    only_e, only_c = e_words - c_words, c_words - e_words
    similarity = len(e_words & c_words) / len(e_words | c_words)
    return bool(only_e) and bool(only_c) and similarity >= 0.6


async def record_memory(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
    memory_type: str,
    content: str,
    session_id: str | None = None,
    evidence: list[dict[str, Any]] | None = None,
    metadata: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    submitted_by: str | None = None,
    auto_approve: bool = False,
) -> dict[str, Any]:
    """Validate and record new agent memory into episodic/proposed semantic storage."""
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="write")
    if not content.strip():
        raise ValidationError("Memory content cannot be empty")
    await lock_project(session, project_id)

    if idempotency_key:
        existing_ev = await session.scalar(
            select(MemoryEvent).where(
                MemoryEvent.project_id == project_id,
                MemoryEvent.idempotency_key == idempotency_key,
            )
        )
        if existing_ev is not None:
            return {
                "memory_event_id": str(existing_ev.id),
                "validation_status": existing_ev.validation_status,
                "deduplicated": True,
                "created_facts": [],
                "created_decisions": [],
                "conflicts_detected": [],
            }

    episode: Episode | None = None
    if session_id:
        episode = await start_or_get_episode(
            session,
            workspace_id=workspace_id,
            project_id=project_id,
            principal=principal,
            session_key=session_id,
            agent_name=submitted_by or (metadata or {}).get("agent_name", "agent"),
            title=(metadata or {}).get("session_title", f"Session {session_id}"),
            goal=(metadata or {}).get("goal", ""),
        )
        await append_episode_message(
            session,
            workspace_id=workspace_id,
            project_id=project_id,
            episode_id=episode.id,
            role="assistant",
            content=content,
            metadata={"memory_type": memory_type},
        )
        if unfinished := (metadata or {}).get("unfinished_tasks"):
            episode.unfinished_tasks = list(unfinished)
        if summary := (metadata or {}).get("session_summary"):
            episode.summary = summary
        if (metadata or {}).get("session_completed"):
            episode.status = "completed"
            episode.ended_at = datetime.now(UTC)

    if auto_approve and not principal.can_review:
        raise AuthorizationError("Only a human user or admin key can auto-approve memory")
    ev_status = "approved" if auto_approve else "pending"
    mem_event = MemoryEvent(
        workspace_id=workspace_id,
        project_id=project_id,
        episode_id=episode.id if episode else None,
        memory_type=memory_type,
        operation="record",
        content=content.strip(),
        evidence=evidence or [],
        validation_status=ev_status,
        idempotency_key=idempotency_key,
        submitted_by=submitted_by or principal.actor_id,
        metadata_=metadata or {},
    )
    session.add(mem_event)
    await session.flush()

    # Extract structured entities/facts/decisions (never silently overwrite verified facts!)
    extractor = get_extraction_provider()
    bundle = await extractor.extract_knowledge(content, context_hint=memory_type)

    target_status = "accepted" if auto_approve else "proposed"
    created_facts: list[str] = []
    created_decisions: list[str] = []
    conflicts: list[dict[str, Any]] = []

    entity_map: dict[str, Entity] = {}
    for ent in bundle.entities:
        norm = ent.name.strip().lower()
        row = await session.scalar(
            select(Entity).where(Entity.project_id == project_id, Entity.normalized_name == norm)
        )
        if row is None:
            row = Entity(
                workspace_id=workspace_id,
                project_id=project_id,
                entity_type=ent.entity_type,
                canonical_name=ent.name.strip(),
                normalized_name=norm,
                aliases=ent.aliases,
                summary=ent.summary,
                status=target_status,
            )
            session.add(row)
            await session.flush()
        entity_map[norm] = row

    # Load existing active facts for duplicate/conflict checks
    existing_facts = (
        await session.scalars(
            select(Fact).where(
                Fact.project_id == project_id,
                Fact.valid_to.is_(None),
                Fact.status.in_(["verified", "accepted", "proposed"]),
            )
        )
    ).all()

    fact_inputs = list(bundle.facts)
    if not fact_inputs and memory_type in {"semantic", "issue", "task"}:
        from backend.providers.extraction.service import ExtractedFact

        fact_inputs = [
            ExtractedFact(
                topic=(metadata or {}).get("topic", memory_type),
                statement=content.strip(),
                fact_type="issue" if memory_type == "issue" else "task" if memory_type == "task" else "technical",
                confidence=0.75,
                excerpt=content.strip()[:300],
            )
        ]

    for f in fact_inputs:
        # Exact duplicate check
        dup = next(
            (ef for ef in existing_facts if ef.statement.strip().lower() == f.statement.strip().lower()),
            None,
        )
        if dup is not None:
            session.add(
                KnowledgeEvidence(
                    workspace_id=workspace_id,
                    project_id=project_id,
                    knowledge_type="fact",
                    knowledge_id=dup.id,
                    memory_event_id=mem_event.id,
                    evidence_type="agent_observation",
                    stance="supporting",
                    excerpt=f.excerpt or content[:300],
                    confidence=f.confidence,
                )
            )
            continue

        subj = entity_map.get((f.subject_entity or "").lower())
        fact_row = Fact(
            workspace_id=workspace_id,
            project_id=project_id,
            subject_entity_id=subj.id if subj else None,
            topic=f.topic,
            statement=f.statement,
            fact_type=f.fact_type,
            status=target_status,
            confidence=f.confidence,
            metadata_={"memory_event_id": str(mem_event.id), **(metadata or {})},
        )
        session.add(fact_row)
        await session.flush()
        created_facts.append(str(fact_row.id))

        session.add(
            KnowledgeEvidence(
                workspace_id=workspace_id,
                project_id=project_id,
                knowledge_type="fact",
                knowledge_id=fact_row.id,
                memory_event_id=mem_event.id,
                evidence_type="agent_observation",
                stance="supporting",
                excerpt=f.excerpt or content[:300],
                confidence=f.confidence,
            )
        )

        # Conflict check against existing facts
        for ef in existing_facts:
            if _detect_statement_conflict(ef.statement, f.statement):
                conflicts.append(
                    {
                        "existing_fact_id": str(ef.id),
                        "existing_statement": ef.statement,
                        "new_fact_id": str(fact_row.id),
                        "new_statement": fact_row.statement,
                    }
                )
                session.add(
                    KnowledgeEvidence(
                        workspace_id=workspace_id,
                        project_id=project_id,
                        knowledge_type="fact",
                        knowledge_id=ef.id,
                        memory_event_id=mem_event.id,
                        evidence_type="agent_observation",
                        stance="contradicting",
                        excerpt=f.statement[:300],
                        confidence=0.65,
                    )
                )

    for dec in bundle.decisions:
        dec_row = Decision(
            workspace_id=workspace_id,
            project_id=project_id,
            title=dec.title,
            topic=dec.topic,
            summary=dec.summary,
            rationale=dec.rationale,
            alternatives=dec.alternatives,
            consequences=dec.consequences,
            status=target_status,
            decided_by=submitted_by or principal.actor_id,
            metadata_={"memory_event_id": str(mem_event.id)},
        )
        session.add(dec_row)
        await session.flush()
        created_decisions.append(str(dec_row.id))
        session.add(
            KnowledgeEvidence(
                workspace_id=workspace_id,
                project_id=project_id,
                knowledge_type="decision",
                knowledge_id=dec_row.id,
                memory_event_id=mem_event.id,
                evidence_type="agent_observation",
                stance="supporting",
                excerpt=dec.excerpt or content[:300],
                confidence=0.8,
            )
        )

    for rel in bundle.relationships:
        src = entity_map.get(rel.source_entity.lower())
        tgt = entity_map.get(rel.target_entity.lower())
        if src and tgt:
            rel_row = Relationship(
                workspace_id=workspace_id,
                project_id=project_id,
                source_entity_id=src.id,
                target_entity_id=tgt.id,
                relation_type=rel.relation_type,
                description=rel.description,
                confidence=rel.confidence,
                status=target_status,
            )
            session.add(rel_row)
            await session.flush()

    await invalidate_snapshot(session, project_id)

    session.add(
        UsageRecord(
            workspace_id=workspace_id,
            project_id=project_id,
            metric_type="memory_writes",
            quantity=1.0,
            unit="events",
        )
    )
    await record_audit_log(
        session,
        principal=principal,
        action="memory.record",
        resource_type="memory_event",
        resource_id=str(mem_event.id),
        workspace_id=workspace_id,
        project_id=project_id,
        details={"memory_type": memory_type, "conflicts": len(conflicts)},
    )

    return {
        "memory_event_id": str(mem_event.id),
        "episode_id": str(episode.id) if episode else None,
        "validation_status": mem_event.validation_status,
        "deduplicated": False,
        "created_facts": created_facts,
        "created_decisions": created_decisions,
        "conflicts_detected": conflicts,
    }


def _require_reviewer_for_trusted(principal: AuthPrincipal, status: str) -> None:
    if status in {"accepted", "verified", "approved", "consolidated"} and not principal.can_review:
        raise AuthorizationError("Changing approved knowledge requires a human user or admin key")


async def _refuse_if_replaced(session: AsyncSession, operation: str, memory_id: UUID) -> None:
    for model in (Fact, Decision):
        row = await session.get(model, memory_id)
        if row is not None and row.superseded_by_id is not None:
            raise ConflictError("This record was already replaced; change the newer version instead")


async def _retire_knowledge_from_memory(session: AsyncSession, event_id: UUID, now: datetime) -> None:
    """Facts and decisions read out of a withdrawn note go with it, unless approved since."""
    for model in (Fact, Decision):
        rows = await session.scalars(
            select(model).where(
                model.metadata_["memory_event_id"].astext == str(event_id),
                model.status == "proposed",
                model.valid_to.is_(None),
            )
        )
        for row in rows:
            row.status = "retracted"
            row.valid_to = now


async def update_or_supersede_memory(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    principal: AuthPrincipal,
    memory_id: UUID,
    operation: str,  # approve | verify | reject | supersede | retract
    replacement_content: str | None = None,
    reason: str = "",
    evidence: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Perform an auditable lifecycle transition or bitemporal supersession on a fact/decision/event."""
    now = datetime.now(UTC)
    if operation in {"approve", "verify"} and not principal.can_review:
        raise AuthorizationError("Only a human user or admin key can approve or verify memory")

    # Locate target across Fact, Decision, or MemoryEvent
    await _refuse_if_replaced(session, operation, memory_id)
    fact = await session.scalar(select(Fact).where(Fact.id == memory_id, Fact.workspace_id == workspace_id))
    if fact is not None:
        await authorize_project_in_session(session, principal, workspace_id, fact.project_id, required_scope="write")
        _require_reviewer_for_trusted(principal, fact.status)
        if operation in {"approve", "verify"}:
            fact.status = "verified" if operation == "verify" else "accepted"
            fact.updated_at = now
            new_id = None
        elif operation == "reject":
            fact.status = "rejected"
            fact.valid_to = now
            new_id = None
        elif operation == "retract":
            fact.status = "retracted"
            fact.valid_to = now
            new_id = None
        elif operation == "supersede":
            if not replacement_content or not replacement_content.strip():
                raise ValidationError("replacement_content is required for supersede operation")
            mem_ev = MemoryEvent(
                workspace_id=workspace_id,
                project_id=fact.project_id,
                memory_type="semantic",
                operation="supersede",
                content=replacement_content.strip(),
                evidence=evidence or [],
                validation_status="approved",
                submitted_by=principal.actor_id,
                metadata_={"supersedes_id": str(fact.id), "reason": reason},
            )
            session.add(mem_ev)
            await session.flush()
            new_fact = Fact(
                workspace_id=workspace_id,
                project_id=fact.project_id,
                subject_entity_id=fact.subject_entity_id,
                topic=fact.topic,
                statement=replacement_content.strip(),
                fact_type=fact.fact_type,
                status="accepted" if principal.can_review else "proposed",
                confidence=0.9 if principal.can_review else 0.75,
                valid_from=now,
                transaction_at=now,
                metadata_={"supersedes_id": str(fact.id), "reason": reason, "memory_event_id": str(mem_ev.id)},
            )
            session.add(new_fact)
            await session.flush()
            fact.status = "superseded"
            fact.valid_to = now
            fact.superseded_by_id = new_fact.id
            fact.updated_at = now
            session.add(
                KnowledgeEvidence(
                    workspace_id=workspace_id,
                    project_id=fact.project_id,
                    knowledge_type="fact",
                    knowledge_id=new_fact.id,
                    memory_event_id=mem_ev.id,
                    evidence_type="manual_approval",
                    stance="supporting",
                    excerpt=replacement_content.strip()[:300],
                    confidence=0.95,
                )
            )
            new_id = str(new_fact.id)
        else:
            raise ValidationError(f"Unsupported operation '{operation}'")

        await record_audit_log(
            session,
            principal=principal,
            action=f"memory.{operation}",
            resource_type="fact",
            resource_id=str(fact.id),
            workspace_id=workspace_id,
            project_id=fact.project_id,
            details={"reason": reason, "new_id": new_id},
        )
        await invalidate_snapshot(session, fact.project_id)
        return {"id": str(fact.id), "record_type": "fact", "status": fact.status, "replacement_id": new_id}

    dec = await session.scalar(select(Decision).where(Decision.id == memory_id, Decision.workspace_id == workspace_id))
    if dec is not None:
        await authorize_project_in_session(session, principal, workspace_id, dec.project_id, required_scope="write")
        _require_reviewer_for_trusted(principal, dec.status)
        if operation in {"approve", "verify"}:
            dec.status = "verified" if operation == "verify" else "accepted"
            dec.updated_at = now
            new_id = None
        elif operation == "reject":
            dec.status = "rejected"
            dec.valid_to = now
            new_id = None
        elif operation == "retract":
            dec.status = "retracted"
            dec.valid_to = now
            new_id = None
        elif operation == "supersede":
            if not replacement_content or not replacement_content.strip():
                raise ValidationError("replacement_content is required for supersede operation")
            new_dec = Decision(
                workspace_id=workspace_id,
                project_id=dec.project_id,
                title=f"Supersedes: {dec.title}"[:500],
                topic=dec.topic,
                summary=replacement_content.strip(),
                rationale=reason or "Supersedes prior decision.",
                status="accepted" if principal.can_review else "proposed",
                decided_by=principal.actor_id,
                valid_from=now,
                transaction_at=now,
                metadata_={"supersedes_id": str(dec.id)},
            )
            session.add(new_dec)
            await session.flush()
            dec.status = "superseded"
            dec.valid_to = now
            dec.superseded_by_id = new_dec.id
            dec.updated_at = now
            new_id = str(new_dec.id)
        else:
            raise ValidationError(f"Unsupported operation '{operation}'")

        await record_audit_log(
            session,
            principal=principal,
            action=f"memory.{operation}",
            resource_type="decision",
            resource_id=str(dec.id),
            workspace_id=workspace_id,
            project_id=dec.project_id,
            details={"reason": reason, "new_id": new_id},
        )
        await invalidate_snapshot(session, dec.project_id)
        return {"id": str(dec.id), "record_type": "decision", "status": dec.status, "replacement_id": new_id}

    ev = await session.scalar(
        select(MemoryEvent).where(MemoryEvent.id == memory_id, MemoryEvent.workspace_id == workspace_id)
    )
    if ev is not None:
        await authorize_project_in_session(session, principal, workspace_id, ev.project_id, required_scope="write")
        _require_reviewer_for_trusted(principal, ev.validation_status)
        if operation in {"approve", "verify"}:
            ev.validation_status = "approved"
        elif operation in {"reject", "retract"}:
            ev.validation_status = "rejected"
        elif operation == "supersede":
            if not replacement_content or not replacement_content.strip():
                raise ValidationError("replacement_content is required for supersede operation")
            replacement = MemoryEvent(
                workspace_id=workspace_id,
                project_id=ev.project_id,
                episode_id=ev.episode_id,
                memory_type=ev.memory_type,
                operation="supersede",
                content=replacement_content.strip(),
                evidence=evidence or [],
                validation_status="approved" if principal.can_review else "pending",
                submitted_by=principal.actor_id,
                metadata_={"supersedes_id": str(ev.id), "reason": reason},
            )
            session.add(replacement)
            await session.flush()
            ev.validation_status = "superseded"
        else:
            raise ValidationError(f"Unsupported operation '{operation}'")
        if ev.validation_status in {"rejected", "superseded"}:
            await _retire_knowledge_from_memory(session, ev.id, now)
        await record_audit_log(
            session,
            principal=principal,
            action=f"memory.{operation}",
            resource_type="memory_event",
            resource_id=str(ev.id),
            workspace_id=workspace_id,
            project_id=ev.project_id,
            details={"reason": reason},
        )
        await invalidate_snapshot(session, ev.project_id)
        return {
            "id": str(ev.id),
            "record_type": "memory_event",
            "status": ev.validation_status,
            "replacement_id": str(replacement.id) if operation == "supersede" else None,
        }

    raise NotFoundError("Memory record not found")


async def report_stale_context(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    principal: AuthPrincipal,
    memory_id: UUID,
    issue_type: str,
    explanation: str,
    supporting_evidence: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Flag an existing fact/decision/chunk as disputed/stale with supporting evidence."""
    fact = await session.scalar(select(Fact).where(Fact.id == memory_id, Fact.workspace_id == workspace_id))
    if fact is not None:
        await authorize_project_in_session(session, principal, workspace_id, fact.project_id, required_scope="write")
        fact.status = "disputed"
        ev_row = MemoryEvent(
            workspace_id=workspace_id,
            project_id=fact.project_id,
            memory_type="issue",
            operation="stale_report",
            content=f"[{issue_type}] {explanation}",
            evidence=supporting_evidence or [],
            validation_status="pending",
            submitted_by=principal.actor_id,
            metadata_={"target_id": str(memory_id), "target_type": "fact"},
        )
        session.add(ev_row)
        await session.flush()
        session.add(
            KnowledgeEvidence(
                workspace_id=workspace_id,
                project_id=fact.project_id,
                knowledge_type="fact",
                knowledge_id=fact.id,
                memory_event_id=ev_row.id,
                evidence_type="agent_observation",
                stance="contradicting",
                excerpt=explanation[:400],
                confidence=0.85,
            )
        )
        await invalidate_snapshot(session, fact.project_id)
        return {"memory_id": str(fact.id), "status": "disputed", "report_event_id": str(ev_row.id)}

    dec = await session.scalar(select(Decision).where(Decision.id == memory_id, Decision.workspace_id == workspace_id))
    if dec is not None:
        await authorize_project_in_session(session, principal, workspace_id, dec.project_id, required_scope="write")
        dec.status = "disputed"
        ev_row = MemoryEvent(
            workspace_id=workspace_id,
            project_id=dec.project_id,
            memory_type="issue",
            operation="stale_report",
            content=f"[{issue_type}] {explanation}",
            evidence=supporting_evidence or [],
            validation_status="pending",
            submitted_by=principal.actor_id,
            metadata_={"target_id": str(memory_id), "target_type": "decision"},
        )
        session.add(ev_row)
        await session.flush()
        session.add(
            KnowledgeEvidence(
                workspace_id=workspace_id,
                project_id=dec.project_id,
                knowledge_type="decision",
                knowledge_id=dec.id,
                memory_event_id=ev_row.id,
                evidence_type="agent_observation",
                stance="contradicting",
                excerpt=explanation[:400],
                confidence=0.85,
            )
        )
        await invalidate_snapshot(session, dec.project_id)
        return {"memory_id": str(dec.id), "status": "disputed", "report_event_id": str(ev_row.id)}

    raise NotFoundError("Target memory record not found")
