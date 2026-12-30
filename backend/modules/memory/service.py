import asyncio
import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.exceptions import (
    AuthorizationError,
    ConflictError,
    GnapakError,
    NotFoundError,
    ValidationError,
)
from backend.core.logging import get_logger
from backend.core.secrets import refuse_secrets
from backend.database.models import (
    AgentTask,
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
from backend.modules.ingestion.service import ensure_default_embedding_model
from backend.modules.memory.records import ParsedRecord, contradicts, parse_record
from backend.modules.memory.refs import find_by_ref
from backend.modules.security.service import (
    AuthPrincipal,
    authorize_project_in_session,
    get_redis,
    record_audit_log,
)
from backend.modules.snapshots.service import invalidate_snapshot, lock_project
from backend.providers.embeddings.service import get_embedding_provider
from backend.providers.extraction.relationships import canonical_name
from backend.providers.extraction.service import ExtractionBundle, get_extraction_provider, ground_relationships

logger = get_logger(__name__)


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
    refuse_secrets(content, tool_calls)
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


# --- Saving records ---

TYPES = {"semantic", "episodic", "procedural", "decision", "issue", "task"}
TRUSTED = {"accepted", "verified", "approved", "consolidated"}
OPEN = ["pending", "approved", "consolidated", "disputed"]
MAX_CONTENT = 32_000
_EVENT_STATUS = {"proposed": "pending", "accepted": "approved", "verified": "approved", "retracted": "rejected"}


async def embed_record(title: str, content: str) -> list[float] | None:
    """The record's meaning as a vector. Saving must not fail when the model is unavailable."""
    try:
        vectors = await asyncio.wait_for(
            get_embedding_provider().embed_texts([f"{title}\n{content}"[:8000]]), timeout=20
        )
        return vectors[0]
    except Exception as exc:  # noqa: BLE001 - the backfill script fills in what is missing
        logger.warning("Record saved without an embedding", error=str(exc)[:200])
        return None


async def _likely_conflicts(
    session: AsyncSession, *, project_id: UUID, event: MemoryEvent, statements: list[str]
) -> list[dict[str, Any]]:
    """Compare with the few records that share this one's rare words, not with everything."""
    from backend.modules.retrieval import channels
    from backend.modules.retrieval.ranking import query_terms

    terms = await query_terms(session, project_id=project_id, query=f"{event.title} {' '.join(statements)}"[:1500])
    near = await channels.records(session, project_id, terms, None, history=False, limit=12)
    near += await channels.loose_knowledge(session, project_id, terms, history=False, limit=12)
    out: list[dict[str, Any]] = []
    for item in near:
        if item.id == str(event.id):
            continue
        for old in item.passages[:40]:
            new = next((s for s in statements[:40] if contradicts(old, s)), None)
            if new is None:
                continue
            kind = item.extra["record_type"]
            out.append(
                {
                    "record_id": item.id,
                    "record_title": item.title,
                    "existing_statement": old,
                    "new_statement": new,
                }
            )
            session.add(
                KnowledgeEvidence(
                    workspace_id=event.workspace_id,
                    project_id=project_id,
                    knowledge_type=kind,
                    knowledge_id=UUID(item.id),
                    memory_event_id=event.id,
                    evidence_type="agent_observation",
                    stance="contradicting",
                    excerpt=new[:300],
                    confidence=0.65,
                )
            )
            break
        if len(out) == 5:
            break
    return out


async def _add_knowledge(
    session: AsyncSession, *, event: MemoryEvent, parsed: ParsedRecord, bundle: ExtractionBundle,
    split_facts: bool, reviewed: bool, metadata: dict[str, Any],
) -> tuple[list[str], list[str]]:
    """Facts, decisions and links read out of a record. The record itself stays whole."""
    status = "accepted" if reviewed else "proposed"
    where = {"workspace_id": event.workspace_id, "project_id": event.project_id}

    def evidence(kind: str, row_id: UUID, excerpt: str, stance: str = "supporting") -> KnowledgeEvidence:
        return KnowledgeEvidence(
            **where, knowledge_type=kind, knowledge_id=row_id, memory_event_id=event.id,
            evidence_type="agent_observation", stance=stance, excerpt=excerpt[:1000], confidence=0.8,
        )

    entities: dict[str, Entity] = {}
    for ent in bundle.entities:
        name = canonical_name(ent.name)
        norm = name.casefold()
        row = await session.scalar(
            select(Entity).where(Entity.project_id == event.project_id, Entity.normalized_name == norm)
        )
        if row is None:
            row = Entity(
                **where, entity_type=ent.entity_type, canonical_name=name, normalized_name=norm,
                aliases=ent.aliases, summary=ent.summary, status=status,
            )
            session.add(row)
            await session.flush()
        entities[norm] = row

    facts: list[str] = []
    decisions: list[str] = []
    if parsed.is_decision:
        row = Decision(
            **where,
            title=parsed.title[:512],
            topic=str(metadata.get("topic") or "decision")[:255],
            summary=" ".join(parsed.statements)[:4000],
            rationale=parsed.rationale,
            alternatives=list(metadata.get("alternatives") or []),
            consequences=list(metadata.get("consequences") or []),
            status=status,
            decided_by=parsed.decided_by or metadata.get("agent_name"),
            valid_from=parsed.decided_at or event.created_at or datetime.now(UTC),
            metadata_={"memory_event_id": str(event.id)},
        )
        session.add(row)
        await session.flush()
        decisions.append(str(row.id))
        session.add(evidence("decision", row.id, event.content))
    else:
        kind = {"issue": "issue", "task": "task"}.get(event.memory_type, "technical")
        if split_facts:
            found = [(f.statement, f.topic, f.fact_type, f.confidence, f.subject_entity) for f in bundle.facts]
        elif len(parsed.statements) == 1:
            subject = bundle.entities[0].name if bundle.entities else None
            found = [(event.content, str(metadata.get("topic") or event.memory_type), kind, 0.75, subject)]
        else:
            found = []
        for statement, topic, fact_type, confidence, subject in found:
            entity = entities.get(canonical_name(subject or "").casefold())
            fact = Fact(
                **where, subject_entity_id=entity.id if entity else None, topic=topic[:255], statement=statement,
                fact_type=fact_type, status=status, confidence=confidence,
                metadata_={"memory_event_id": str(event.id)},
            )
            session.add(fact)
            await session.flush()
            facts.append(str(fact.id))
            session.add(evidence("fact", fact.id, statement))

    for rel, stance in [*[(r, "supporting") for r in bundle.relationships], *[(r, "contradicting") for r in bundle.denied_relationships]]:
        src, tgt = entities.get(canonical_name(rel.source_entity).casefold()), entities.get(canonical_name(rel.target_entity).casefold())
        if not (src and tgt):
            continue
        same = await session.scalar(
            select(Relationship).where(
                Relationship.source_entity_id == src.id, Relationship.target_entity_id == tgt.id,
                Relationship.relation_type == rel.relation_type, Relationship.valid_to.is_(None),
                Relationship.status.not_in(["rejected", "retracted", "superseded"]),
            )
        )
        if same is None:
            same = Relationship(
                    **where, source_entity_id=src.id, target_entity_id=tgt.id, relation_type=rel.relation_type,
                    description=rel.description, confidence=rel.confidence, status=status,
                    metadata_={"memory_event_id": str(event.id)},
                )
            session.add(same)
            await session.flush()
        session.add(evidence("relationship", same.id, rel.description or event.content, stance))
    await session.flush()
    return facts, decisions


async def _save_event(
    session: AsyncSession, *, workspace_id: UUID, project_id: UUID, principal: AuthPrincipal, memory_type: str,
    content: str, title: str | None, reviewed: bool, metadata: dict[str, Any], evidence: list[dict[str, Any]],
    episode_id: UUID | None = None, task_id: UUID | None = None, idempotency_key: str | None = None,
    operation: str = "record", vector: list[float] | None = None,
) -> tuple[MemoryEvent, ParsedRecord, list[str], list[str]]:
    parsed = parse_record(content, memory_type, title)
    metadata = {"agent_name": principal.display_name, **metadata}
    model = await ensure_default_embedding_model(session) if vector is not None else None
    event = MemoryEvent(
        workspace_id=workspace_id,
        project_id=project_id,
        episode_id=episode_id,
        task_id=task_id,
        memory_type="decision" if parsed.is_decision else memory_type,
        operation=operation,
        title=parsed.title[:300],
        content=content.strip(),
        evidence=evidence,
        validation_status="approved" if reviewed else "pending",
        idempotency_key=idempotency_key,
        submitted_by=principal.actor_id,
        metadata_=metadata,
        embedding=vector,
        embedding_model_id=model.id if model else None,
    )
    session.add(event)
    await session.flush()
    extractor = get_extraction_provider()
    bundle = ground_relationships(await extractor.extract_knowledge(content, context_hint=memory_type), content)
    facts, decisions = await _add_knowledge(
        session, event=event, parsed=parsed, bundle=bundle, reviewed=reviewed, metadata=metadata,
        split_facts=extractor.provider_name != "heuristic" and bool(bundle.facts),
    )
    return event, parsed, facts, decisions


async def record_memory(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
    memory_type: str,
    content: str,
    title: str | None = None,
    task_id: UUID | None = None,
    session_id: str | None = None,
    evidence: list[dict[str, Any]] | None = None,
    metadata: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    submitted_by: str | None = None,
    auto_approve: bool = False,
) -> dict[str, Any]:
    """Save one record. It waits for a person unless a person (or admin key) saves it as approved."""
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="write")
    content = content.strip()
    if not content:
        raise ValidationError("content is empty. Write the knowledge as one or more full sentences.")
    if len(content) > MAX_CONTENT:
        raise ValidationError(
            f"content is {len(content):,} characters; the limit is {MAX_CONTENT:,}. "
            "Split it into one record per subject, or upload it as a file."
        )
    if memory_type not in TYPES:
        raise ValidationError(f"memory_type must be one of: {', '.join(sorted(TYPES))}")
    if auto_approve and not principal.can_review:
        raise AuthorizationError("Only a person or an admin key can save knowledge as approved")
    refuse_secrets(content, title, evidence, metadata)
    metadata = dict(metadata or {})
    if submitted_by:
        metadata.setdefault("agent_name", submitted_by[:120])
    if task_id is not None:
        task = await session.get(AgentTask, task_id)
        if task is None or task.project_id != project_id:
            raise NotFoundError("No task with that task_id in this project. Call list_tasks to see the ids.")

    # Before taking the project lock: this may call a model over the network
    parsed = parse_record(content, memory_type, title)
    vector = await embed_record(parsed.title, content)
    await lock_project(session, project_id)

    def known(event: MemoryEvent, note: str) -> dict[str, Any]:
        return {
            "id": str(event.id),
            "memory_event_id": str(event.id),
            "title": event.title or parsed.title,
            "validation_status": event.validation_status,
            "deduplicated": True,
            "created_facts": [],
            "created_decisions": [],
            "conflicts_detected": [],
            "note": note,
        }

    if idempotency_key:
        existing = await session.scalar(
            select(MemoryEvent).where(
                MemoryEvent.project_id == project_id, MemoryEvent.idempotency_key == idempotency_key
            )
        )
        if existing is not None:
            return known(existing, "This idempotency_key was already used; nothing new was saved.")

    episode: Episode | None = None
    if session_id:
        episode = await start_or_get_episode(
            session,
            workspace_id=workspace_id,
            project_id=project_id,
            principal=principal,
            session_key=session_id,
            agent_name=str(metadata.get("agent_name") or principal.display_name),
            title=metadata.get("session_title", f"Session {session_id}"),
            goal=metadata.get("goal", ""),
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
        if unfinished := metadata.get("unfinished_tasks"):
            episode.unfinished_tasks = list(unfinished)
        if summary := metadata.get("session_summary"):
            episode.summary = summary
        if metadata.get("session_completed"):
            episode.status = "completed"
            episode.ended_at = datetime.now(UTC)

    twin = await session.scalar(
        select(MemoryEvent)
        .where(
            MemoryEvent.project_id == project_id,
            func.md5(MemoryEvent.content) == func.md5(content),
            MemoryEvent.validation_status.in_(OPEN),
            MemoryEvent.operation != "stale_report",
        )
        .limit(1)
    )
    if twin is not None:
        await session.flush()
        return known(twin, "The same text is already saved; nothing new was saved.")

    event, parsed, facts, decisions = await _save_event(
        session, workspace_id=workspace_id, project_id=project_id, principal=principal, memory_type=memory_type,
        content=content, title=title, reviewed=auto_approve, metadata=metadata, evidence=evidence or [],
        episode_id=episode.id if episode else None, task_id=task_id, idempotency_key=idempotency_key, vector=vector,
    )
    conflicts = await _likely_conflicts(
        session, project_id=project_id, event=event, statements=parsed.statements
    )
    await invalidate_snapshot(session, project_id)
    session.add(
        UsageRecord(
            workspace_id=workspace_id, project_id=project_id, metric_type="memory_writes", quantity=1.0, unit="events"
        )
    )
    await record_audit_log(
        session,
        principal=principal,
        action="memory.record",
        resource_type="memory_event",
        resource_id=str(event.id),
        workspace_id=workspace_id,
        project_id=project_id,
        details={"memory_type": memory_type, "conflicts": len(conflicts)},
    )
    return {
        "id": str(event.id),
        "memory_event_id": str(event.id),
        "title": event.title,
        "episode_id": str(episode.id) if episode else None,
        "validation_status": event.validation_status,
        "deduplicated": False,
        "created_facts": facts,
        "created_decisions": decisions,
        "conflicts_detected": conflicts,
    }


# --- Changing records ---

Record = MemoryEvent | Fact | Decision


def record_type(row: Record) -> str:
    return {MemoryEvent: "memory_event", Fact: "fact", Decision: "decision"}[type(row)]


def status_of(row: Record) -> str:
    return row.validation_status if isinstance(row, MemoryEvent) else row.status


def _set_status(row: Record, status: str, now: datetime) -> None:
    if isinstance(row, MemoryEvent):
        row.validation_status = _EVENT_STATUS.get(status, status)
        return
    row.status = status
    row.updated_at = now
    if status in {"rejected", "retracted", "superseded"}:
        row.valid_to = now


async def find_record(session: AsyncSession, workspace_id: UUID, ref: UUID | str) -> Record:
    """A saved record, fact or decision by its full id or the first 8 characters."""
    row = await find_by_ref(session, workspace_id, ref, (MemoryEvent, Fact, Decision))
    if row is None:
        raise NotFoundError(
            f"No record with id '{ref}'. Use the id that search_context or record_memory returned."
        )
    return row


async def _derived(session: AsyncSession, event_id: UUID) -> list[Fact | Decision]:
    rows: list[Fact | Decision] = []
    for model in (Fact, Decision):
        rows += (
            await session.scalars(select(model).where(model.memory_event_id == event_id))
        ).all()
    return rows


async def _family(session: AsyncSession, row: Record) -> tuple[MemoryEvent | None, list[Fact | Decision]]:
    """The saved record behind a row, and everything read out of it."""
    if isinstance(row, MemoryEvent):
        return row, await _derived(session, row.id)
    parent_id = (row.metadata_ or {}).get("memory_event_id")
    parent = await session.get(MemoryEvent, UUID(parent_id)) if parent_id else None
    return (parent, await _derived(session, parent.id)) if parent else (None, [row])


def _require_reviewer(principal: AuthPrincipal, *rows: Record | None) -> None:
    """Approved knowledge, or knowledge that was approved before someone disputed it."""
    if principal.can_review:
        return
    for row in rows:
        if row is not None and (status_of(row) in TRUSTED or (row.metadata_ or {}).get("approved_before")):
            raise AuthorizationError(
                "This record was approved by a person. Only a person or an admin key can change it; "
                "use report_stale_context to flag it for review."
            )


async def _settle_reports(session: AsyncSession, ids: list[UUID], outcome: str) -> None:
    """Close open stale reports once a reviewer has decided."""
    for report in await session.scalars(
        select(MemoryEvent).where(
            MemoryEvent.operation == "stale_report",
            MemoryEvent.validation_status == "pending",
            MemoryEvent.metadata_["target_id"].astext.in_([str(i) for i in ids]),
        )
    ):
        report.validation_status = outcome


async def update_or_supersede_memory(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    principal: AuthPrincipal,
    memory_id: UUID | str,
    operation: str,  # approve | verify | reject | supersede | retract
    replacement_content: str | None = None,
    title: str | None = None,
    reason: str = "",
    evidence: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Approve, reject, withdraw or replace a record, together with what was read out of it."""
    if operation not in {"approve", "verify", "reject", "retract", "supersede"}:
        raise ValidationError("operation must be one of: approve, verify, reject, retract, supersede")
    if operation in {"approve", "verify"} and not principal.can_review:
        raise AuthorizationError("Only a person or an admin key can approve knowledge")
    refuse_secrets(replacement_content, title, reason, evidence)
    row = await find_record(session, workspace_id, memory_id)
    await authorize_project_in_session(session, principal, workspace_id, row.project_id, required_scope="write")
    if not isinstance(row, MemoryEvent) and row.superseded_by_id is not None:
        raise ConflictError("This record was already replaced; change the newer version instead")
    if isinstance(row, MemoryEvent) and row.validation_status == "superseded":
        raise ConflictError("This record was already replaced; change the newer version instead")

    now = datetime.now(UTC)
    event, derived = await _family(session, row)
    # A row that is the whole of its record moves with it. One sentence of an older,
    # split-up record changes alone.
    whole = isinstance(row, MemoryEvent) or (event is not None and len(derived) == 1)
    _require_reviewer(principal, row, event)
    group: list[Record] = [event, *derived] if whole and event else [row]
    replacement: Record | None = None

    if operation in {"approve", "verify"}:
        if isinstance(event, MemoryEvent):  # a person looked: file changes before now are settled
            event.metadata_ = {**(event.metadata_ or {}), "checked_at": now.isoformat()}
        for r in group:
            if r is row or status_of(r) in {"proposed", "pending", "disputed"}:
                _set_status(r, "verified" if operation == "verify" else "accepted", now)
                r.metadata_ = {k: v for k, v in (r.metadata_ or {}).items() if k != "approved_before"}
        await _settle_reports(session, [r.id for r in group], "rejected")
    elif operation in {"reject", "retract"}:
        for r in group:
            # Something a person approved on its own outlives the note it came from
            if r is row or r is event or status_of(r) in {"proposed", "disputed"}:
                _set_status(r, "rejected" if operation == "reject" else "retracted", now)
        await _settle_reports(session, [r.id for r in group], "approved")
    else:
        text = (replacement_content or "").strip()
        if not text:
            raise ValidationError("replacement_content is required: write the full corrected text")
        kind = event.memory_type if event else "decision" if isinstance(row, Decision) else "semantic"
        fragment = not whole
        title = (title or "").strip() or None
        if title is None and whole and event and event.title != parse_record(event.content, event.memory_type).title:
            title = event.title  # someone wrote this title, so it outlives the old text
        vector = await embed_record(parse_record(text, kind, title).title, text)
        new_event, _, facts, decisions = await _save_event(
            session, workspace_id=workspace_id, project_id=row.project_id, principal=principal,
            memory_type="semantic" if fragment and isinstance(row, Fact) else kind,
            content=text, title=title, reviewed=principal.can_review, operation="supersede", vector=vector,
            evidence=evidence or [], episode_id=event.episode_id if event else None,
            task_id=event.task_id if event else None,
            metadata={"supersedes_id": str(row.id), "reason": reason},
        )
        for old in group:
            if isinstance(old, MemoryEvent):
                old.metadata_ = {**(old.metadata_ or {}), "superseded_by": str(new_event.id)}
                _set_status(old, "superseded", now)
                continue
            ids = facts if isinstance(old, Fact) else decisions
            if not ids and old is row:
                ids = [str(await _mirror(session, old, new_event, reviewed=principal.can_review))]
            if ids:
                old.superseded_by_id = UUID(ids[0])
            if old is row or old.status in {"proposed", "disputed"}:
                _set_status(old, "superseded", now)
        replacement = new_event if isinstance(row, MemoryEvent) else await session.get(type(row), row.superseded_by_id)
        await _settle_reports(session, [r.id for r in group], "approved")

    await session.flush()
    new_id = str(replacement.id) if replacement else None
    await record_audit_log(
        session,
        principal=principal,
        action=f"memory.{operation}",
        resource_type=record_type(row),
        resource_id=str(row.id),
        workspace_id=workspace_id,
        project_id=row.project_id,
        details={"reason": reason, "new_id": new_id},
    )
    await invalidate_snapshot(session, row.project_id)
    return {"id": str(row.id), "record_type": record_type(row), "status": status_of(row), "replacement_id": new_id}


async def _mirror(session: AsyncSession, old: Fact | Decision, event: MemoryEvent, *, reviewed: bool) -> UUID:
    """The new version of a fact or decision, when the new text did not produce one itself."""
    shared = {
        "workspace_id": old.workspace_id,
        "project_id": old.project_id,
        "topic": old.topic,
        "status": "accepted" if reviewed else "proposed",
        "metadata_": {"memory_event_id": str(event.id)},
    }
    row: Fact | Decision
    if isinstance(old, Fact):
        row = Fact(
            **shared, subject_entity_id=old.subject_entity_id, statement=event.content, fact_type=old.fact_type,
            confidence=0.9 if reviewed else 0.75,
        )
    else:
        row = Decision(**shared, title=(event.title or old.title)[:512], summary=event.content[:4000])
    session.add(row)
    await session.flush()
    session.add(
        KnowledgeEvidence(
            workspace_id=old.workspace_id, project_id=old.project_id, knowledge_type=record_type(row),
            knowledge_id=row.id, memory_event_id=event.id, evidence_type="agent_observation",
            stance="supporting", excerpt=event.content[:300], confidence=0.8,
        )
    )
    return row.id


async def review_many(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    principal: AuthPrincipal,
    ids: list[UUID],
    operation: str,
    reason: str = "",
) -> dict[str, Any]:
    """Approve or reject many records at once. One bad id does not stop the rest."""
    if operation not in {"approve", "reject"}:
        raise ValidationError("operation must be approve or reject")
    if not principal.can_review:
        raise AuthorizationError("Only a person or an admin key can review knowledge")
    done: list[str] = []
    failed: list[dict[str, str]] = []
    for memory_id in dict.fromkeys(ids):
        try:
            async with session.begin_nested():
                await update_or_supersede_memory(
                    session, workspace_id=workspace_id, principal=principal, memory_id=memory_id,
                    operation=operation, reason=reason,
                )
            done.append(str(memory_id))
        except GnapakError as exc:
            failed.append({"id": str(memory_id), "message": exc.message})
    return {"done": done, "failed": failed}


async def report_stale_context(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    principal: AuthPrincipal,
    memory_id: UUID | str,
    issue_type: str,
    explanation: str,
    supporting_evidence: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Flag a record as out of date or wrong. It stays readable, with a warning, until reviewed."""
    if len(explanation.strip()) < 3:
        raise ValidationError("explanation is empty. Say what is wrong and what is true now.")
    refuse_secrets(explanation, supporting_evidence)
    row = await find_record(session, workspace_id, memory_id)
    await authorize_project_in_session(session, principal, workspace_id, row.project_id, required_scope="write")
    if status_of(row) in {"rejected", "retracted", "superseded"}:
        raise ConflictError(f"This record is already {status_of(row)}, so there is nothing to report")
    event, derived = await _family(session, row)
    whole = isinstance(row, MemoryEvent) or (event is not None and len(derived) == 1)
    group: list[Record] = [event, *derived] if whole and event else [row]
    now = datetime.now(UTC)
    for r in group:
        if status_of(r) in {"rejected", "retracted", "superseded"}:
            continue
        if status_of(r) in TRUSTED:
            r.metadata_ = {**(r.metadata_ or {}), "approved_before": True}
        _set_status(r, "disputed", now)
    target = group[0]
    title = (target.title if isinstance(target, MemoryEvent) else None) or str(row.id)[:8]
    report = MemoryEvent(
        workspace_id=workspace_id,
        project_id=row.project_id,
        memory_type="issue",
        operation="stale_report",
        title=f"Out of date: {title}"[:300],
        content=f"[{issue_type}] {explanation.strip()}",
        evidence=supporting_evidence or [],
        validation_status="pending",
        submitted_by=principal.actor_id,
        metadata_={
            "target_id": str(target.id), "target_type": record_type(target), "agent_name": principal.display_name
        },
    )
    session.add(report)
    await session.flush()
    for r in {target.id: target, row.id: row}.values():
        session.add(
            KnowledgeEvidence(
                workspace_id=workspace_id, project_id=row.project_id, knowledge_type=record_type(r),
                knowledge_id=r.id, memory_event_id=report.id, evidence_type="agent_observation",
                stance="contradicting", excerpt=explanation.strip()[:400], confidence=0.85,
            )
        )
    await record_audit_log(
        session, principal=principal, action="memory.report_stale", resource_type=record_type(row),
        resource_id=str(row.id), workspace_id=workspace_id, project_id=row.project_id,
        details={"issue_type": issue_type},
    )
    await invalidate_snapshot(session, row.project_id)
    return {"memory_id": str(row.id), "status": "disputed", "report_event_id": str(report.id)}
