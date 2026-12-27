"""Score records against a question: rare words count more, and the best passage decides."""

import math
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Text, bindparam, func, literal, select, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.models import Chunk, MemoryEvent

# Words people swap for each other when they talk about running software and a company.
_SAME_MEANING = [
    "deploy release ship publish launch rollout",
    "undo revert rollback roll restore previous",
    "cost price charge pay fee bill",
    "money revenue funding fundraising raise investor budget",
    "spend spent cost budget",
    "delete remove drop erase purge",
    "server host machine vm hosted hosting runs",
    "backup restore snapshot",
    "database db postgres postgresql",
    "bug issue problem error failure broken outage",
    "cause caused reason because why",
    "limit cap quota maximum",
    "secret password credential token key",
    "allowed permitted forbidden banned may",
    "colour color palette",
    "font typeface typography",
    "photo picture image",
    "offline signal",
    "reserve reserved hold held lock",
    "email mail",
    "next upcoming roadmap plan first",
    "stop stopped down unavailable",
    "test check verify checked tested",
    "owner owns charge responsible runs",
    "phone mobile app",
    "customer client company",
    "employee hire staff team",
    "decide decided decision choose chosen",
    "website web site",
    "replace replaced instead swap",
    "license licence licensing",
    "gpu graphics nvidia cuda",
    "folder directory path file",
    "branch branches git repo repository",
    "sign signup register account",
    "share equity ownership own",
]
_GROUPS: dict[str, set[str]] = {}
for _line in _SAME_MEANING:
    _group = set(_line.split())
    for _word in _group:
        _GROUPS.setdefault(_word, set()).update(_group - {_word})

# Words that say little about what is being asked for
_FAINT = set(
    "use used uses using do does get gets make made work works need want happen happens thing things way "
    "current currently now many much long often kind type new tell know should would could may must us our "
    "we someone something anything there here also please give show find explain describe right good bad "
    "exactly today still ever going keep project mean means meant supposed trying try".split()
)
_WORDS = re.compile(r"[^\W_][\w.\-/@+#]*", re.UNICODE)
SYNONYM = 0.7
_SAMPLE = 1000  # records read to estimate how common a word is
_ENOUGH = 20  # hits in the sample that make the estimate good
_NEVER_SEEN = 0.8  # an unknown word lowers confidence, but people also just phrase things differently


@dataclass(slots=True)
class Term:
    word: str
    lexemes: dict[str, float]  # lexeme -> how well it stands for the word
    weight: float = 1.0
    seen: bool = True
    found_in: dict[str, int] = field(default_factory=dict)  # lexeme -> records holding it, about


@dataclass(slots=True)
class Item:
    """One thing search can return: a whole record, a passage of a file, a session or a task."""

    id: str
    kind: str  # note | decision | issue | fact | document | session | task ...
    title: str
    text: str
    status: str
    at: datetime | None
    source: dict[str, Any] | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    channels: set[str] = field(default_factory=set)
    similarity: float | None = None  # closeness in meaning, when a real embedding model is set
    lexical: float = 0.0
    passages: list[str] = field(default_factory=list)
    best: int = 0
    score: float = 0.0
    coverage: float = 0.0

    @property
    def retired(self) -> bool:
        return self.status in {"superseded", "rejected", "retracted"} or bool(self.extra.get("valid_to"))


def _base_forms(word: str) -> set[str]:
    forms = {word}
    for ending in ("s", "es", "d", "ed", "ing"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            forms.add(word[: -len(ending)])
            forms.add(word[: -len(ending)] + "e")
    return forms


async def lexemes_of(session: AsyncSession, texts: list[str]) -> list[set[str]]:
    """How the database itself breaks each text into word stems."""
    if not texts:
        return []
    rows = await session.execute(
        text(
            "SELECT tsvector_to_array(to_tsvector('english', t)) FROM unnest(:texts) WITH ORDINALITY AS u(t, n) ORDER BY n"
        ).bindparams(bindparam("texts", value=texts, type_=ARRAY(Text)))
    )
    return [set(row[0] or []) for row in rows]


def tsquery(lexeme: str) -> Any:
    quoted = "'" + lexeme.replace("\\", "\\\\").replace("'", "''") + "'"
    return literal(quoted, Text).op("::")(text("tsquery"))


async def _frequencies(
    session: AsyncSession, project_id: UUID, lexemes: list[str]
) -> tuple[dict[str, int], int]:
    """How many records hold each word, and how many records there are.

    Rare words are counted exactly. Common ones are estimated from a sample (ids are random, so
    the lowest ids are one), which keeps this quick however much has been saved.
    """
    frequency = dict.fromkeys(lexemes, 0)
    total = 0
    for model in (MemoryEvent, Chunk):
        size = await session.scalar(select(func.count()).select_from(model).where(model.project_id == project_id)) or 0
        total += size
        if not size:
            continue
        sample = (
            select(model.search_tsv.label("tsv")).where(model.project_id == project_id).order_by(model.id)
            .limit(_SAMPLE).subquery()
        )
        seen = (await session.execute(
            select(*[func.count().filter(sample.c.tsv.op("@@")(tsquery(x))) for x in lexemes])
        )).one()
        exact: list[str] = []
        for lexeme, hits in zip(lexemes, seen, strict=True):
            if size <= _SAMPLE or hits >= _ENOUGH:
                frequency[lexeme] += round(hits * max(1.0, size / _SAMPLE))
            else:
                exact.append(lexeme)
        if exact:
            counts = [
                select(func.count()).select_from(
                    select(literal(1))
                    .where(model.project_id == project_id, model.search_tsv.op("@@")(tsquery(x)))
                    .limit(2000).subquery()
                ).scalar_subquery()
                for x in exact
            ]
            for lexeme, hits in zip(exact, (await session.execute(select(*counts))).one(), strict=True):
                frequency[lexeme] += hits
    return frequency, max(total, 12)


async def query_terms(session: AsyncSession, *, project_id: UUID, query: str) -> list[Term]:
    """The words worth searching for, weighted by how rare they are in this project."""
    words: list[str] = []
    for raw in _WORDS.findall(query):
        word = raw.strip(".-/#+").lower()
        if word and word not in words:
            words.append(word)
    words = words[:24]
    swaps = [sorted(set().union(*(_GROUPS.get(f, set()) for f in _base_forms(w))) - {w}) for w in words]
    flat = [*words, *(s for group in swaps for s in group)]
    stems = await lexemes_of(session, flat)
    terms: list[Term] = []
    position = len(words)
    for index, word in enumerate(words):
        own = stems[index]
        others = stems[position : position + len(swaps[index])]
        position += len(swaps[index])
        if not own:
            continue
        whole = max(own, key=len)
        lexemes = {whole: 1.0}
        for part in own - {whole}:
            lexemes[part] = 0.5
        for group in others:
            for lexeme in group:
                lexemes.setdefault(lexeme, SYNONYM)
        if not any(whole in t.lexemes and t.lexemes[whole] == 1.0 for t in terms):
            terms.append(Term(word=word, lexemes=lexemes))
    if not terms:
        return []

    frequency, total = await _frequencies(session, project_id, sorted({x for t in terms for x in t.lexemes}))
    for term in terms:
        found = {x: frequency[x] for x in term.lexemes if frequency[x]}
        term.seen = bool(found)
        term.found_in = found
        whole = next(x for x, factor in term.lexemes.items() if factor == 1.0)
        df = found.get(whole) or (min(found.values()) if found else 0)
        rarity = math.log(1 + (total - min(df, total) + 0.5) / (df + 0.5))
        term.weight = rarity * (1.0 if term.seen else _NEVER_SEEN)
        if term.word in _FAINT:
            term.weight *= 0.2
    return terms


def _presence(term: Term, words: set[str]) -> float:
    return max((factor for lexeme, factor in term.lexemes.items() if lexeme in words), default=0.0)


def _expects(query: str) -> re.Pattern[str] | None:
    """What an answer to this kind of question usually contains."""
    q = query.lower()
    if re.search(r"\bwhy\b|\breason\b", q):
        return re.compile(r"\b(because|reason|why|so that|since|instead)\b", re.IGNORECASE)
    if re.search(r"\bhow (many|much|long|often|old|big|far)\b|\bwhen\b|\blimit\b|\brate\b", q):
        return re.compile(r"\d")
    if re.search(r"\bhow (do|can|should|to)\b", q):
        return re.compile(r"\b(run|use|call|open|set|must|first|then|with)\b|[\w\-]+\.\w{2,4}\b", re.IGNORECASE)
    return None


def score_items(
    items: list[Item], terms: list[Term], title_words: list[set[str]], passage_words: list[list[set[str]]],
    query: str, *, wants_decision: bool,
) -> list[Item]:
    """Set score, coverage and best passage on each item, best first."""
    total = sum(t.weight for t in terms) or 1.0
    expects = _expects(query)
    close = [i.similarity for i in items if i.similarity is not None]
    middle = sorted(close)[len(close) // 2] if close else 0.0
    spread = max(max(close) - middle, 0.08) if close else 1.0
    now = datetime.now(UTC)
    neighbours = [(a, b) for a, b in zip(terms, terms[1:], strict=False)]

    for item, in_title, in_passages in zip(items, title_words, passage_words, strict=True):
        title = [_presence(t, in_title) for t in terms]
        everywhere = set().union(in_title, *in_passages) if in_passages else in_title
        whole = [_presence(t, everywhere) for t in terms]
        best_value, item.best = -1.0, 0
        for n, words in enumerate(in_passages):
            here = [_presence(t, words) for t in terms]
            value = sum(t.weight * max(h, 0.7 * tt) for t, h, tt in zip(terms, here, title, strict=True)) / total
            value += 0.05 * sum(
                here[terms.index(a)] > 0.9 and here[terms.index(b)] > 0.9 for a, b in neighbours
            ) / max(len(neighbours), 1)
            if expects and expects.search(item.passages[n]):
                value += 0.04 * min(1.0, value * 2)
            if value > best_value:
                best_value, item.best = value, n
        share = lambda found: sum(t.weight * f for t, f in zip(terms, found, strict=True)) / total  # noqa: E731
        item.coverage = share(whole)
        item.score = 0.55 * max(best_value, 0.0) + 0.27 * item.coverage + 0.18 * share(title)
        if item.similarity is not None:
            item.score += 0.35 * max(-0.5, min(1.0, (item.similarity - middle) / spread))
        # Small nudges only: they settle near ties, they do not lift a poor match over a good one
        if wants_decision and item.kind == "decision":
            item.score += 0.05
        if item.status in {"verified", "accepted", "approved", "consolidated"}:
            item.score += 0.02
        elif item.status == "disputed":
            item.score -= 0.04
        if item.at:
            age = max((now - item.at).days, 0)
            item.score += 0.02 * math.exp(-age / 120)
        if item.retired:
            item.score -= 0.05
    items.sort(key=lambda i: i.score, reverse=True)
    return items


def match_strength(items: list[Item], terms: list[Term], *, by_meaning: bool) -> str:
    """strong, partial or weak. Weak means: this project probably does not hold the answer."""
    if not items:
        return "weak"
    top = items[0]
    if top.coverage >= 0.62:
        return "strong"
    telling = [t for t in terms if t.word not in _FAINT]
    if top.coverage >= 0.4 and (len(telling) == 1 or top.coverage * len(telling) >= 1.0):
        return "partial"
    if by_meaning and top.similarity is not None:
        close = sorted(i.similarity for i in items if i.similarity is not None)
        if len(close) >= 5 and top.similarity - close[len(close) // 2] >= 0.15:
            return "partial"
    return "weak"
