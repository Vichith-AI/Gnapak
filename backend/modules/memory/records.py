"""Read a saved record the way a person would: its title, statements, date and reason.

Nothing here changes stored text. Old records are read the same way as new ones.
"""

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

TITLE_LIMIT = 110

_SENTENCE = re.compile(r"(?<=[.!?])[\"')\]]?\s+(?=[\"'(\[]?[A-Z0-9])|\n+")
_ABBREVIATION = re.compile(r"(?:\b(?:e\.g|i\.e|vs|etc|approx|no|dr|mr|ms|st)\.|\b[A-Za-z]\.)$", re.IGNORECASE)
_DECISION = re.compile(r"^\s*(?:#+\s*)?(?:architecture\s+)?decision\s*(?:\(([^)]*)\))?\s*[:\-–—]\s*", re.IGNORECASE)
_SHOUTED = re.compile(r"^([A-Z][A-Z0-9 ,'&/()\-–—:]{2,90}?)[.:]\s+(?=\S)")
_ASIDE = re.compile(r"\s*\((?=[^)]*(?:as of|in force|written|read|\d{4}))[^)]*\)", re.IGNORECASE)
_AS_OF = re.compile(r"^(?:as of|updated|date)[: ]+[^.]{4,40}\.?$", re.IGNORECASE)
_REASON = re.compile(r"^(?:why|reason|rationale)\s*[:\-–]\s*|^(?:the|its|our) reason (?:is|was)(?: that)?\s+", re.IGNORECASE)
_MONTHS = {
    m: i + 1
    for i, m in enumerate(
        ("january", "february", "march", "april", "may", "june", "july", "august",
         "september", "october", "november", "december")
    )
}


@dataclass(slots=True)
class ParsedRecord:
    title: str
    body: str
    statements: list[str] = field(default_factory=list)
    is_decision: bool = False
    decided_on: date | None = None
    decided_by: str | None = None
    rationale: str = ""

    @property
    def decided_at(self) -> datetime | None:
        return datetime(*self.decided_on.timetuple()[:3], tzinfo=UTC) if self.decided_on else None


def shorten(text: str, limit: int = TITLE_LIMIT) -> str:
    """A title: no Markdown, cut at a clause or a word, never inside one."""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", " ".join(text.split())).replace("`", "").rstrip(" .;:,")
    if len(text) <= limit:
        return text
    head = text[:limit]
    for mark in ("; ", ": ", " because ", " so that ", " instead of ", ", "):
        cut = head.rfind(mark)
        if cut >= 40:
            return head[:cut].rstrip(" .;:,")
    return head[: head.rfind(" ")].rstrip(" .;:,") + "…"


def sentences(text: str) -> list[str]:
    """Split into statements. Short leftovers join the sentence before them."""
    out: list[str] = []
    for raw in _SENTENCE.split(text):
        part = raw.strip().lstrip("-*•").strip()
        if not part:
            continue
        if out and (_ABBREVIATION.search(out[-1]) or len(part) < 12):
            out[-1] = f"{out[-1]} {part}"
        else:
            out.append(part)
    return out


def parse_date(text: str) -> date | None:
    try:
        if m := re.search(r"\b(20\d\d)-(\d\d)-(\d\d)\b", text):
            return date(int(m[1]), int(m[2]), int(m[3]))
        names = "|".join(_MONTHS)
        if m := re.search(rf"\b(?:(\d{{1,2}})\s+)?({names})\s+(20\d\d)\b", text, re.IGNORECASE):
            return date(int(m[3]), _MONTHS[m[2].lower()], int(m[1] or 1))
    except ValueError:
        pass
    return None


def _quiet(heading: str, body: str) -> str:
    """A heading in capitals, in sentence case. Words that the text itself capitalises stay."""
    shouted = set(re.findall(r"\b[A-Z0-9]{2,}\b", body))
    named = {w.upper(): w for w in re.findall(r"(?<=[a-z,;] )[A-Z][a-z]+", body)}
    text = "".join(
        w if w in shouted else named.get(w, w.lower()) for w in re.split(r"([^A-Z0-9]+)", heading.upper())
    )
    return re.sub(r"(^|[—–] )([a-z])", lambda m: m[1] + m[2].upper(), text)


def _rationale(statements: list[str]) -> str:
    for s in statements:
        if m := _REASON.match(s):
            rest = s[m.end():]
            return rest[:1].upper() + rest[1:]
    for s in statements:
        if m := re.search(r"\bbecause\s+(.+)", s, re.IGNORECASE):
            return m[1][:1].upper() + m[1][1:]
    return ""


def parse_record(content: str, memory_type: str = "semantic", title: str | None = None) -> ParsedRecord:
    text = content.strip()
    who = when = None
    is_decision = memory_type == "decision"
    if m := _DECISION.match(text):
        is_decision = True
        text = text[m.end():].strip()
        text = text[:1].upper() + text[1:]
        if m[1]:
            when = parse_date(m[1])
            name = re.split(r",|\b20\d\d", m[1])[0].strip()
            who = name if name and not parse_date(name) and not re.search(r"\d", name) else None

    heading, body = "", text
    first, _, rest = text.partition("\n")
    if rest.strip() and len(first.strip()) <= 220 and not re.search(r"[.!?]\s+[A-Z]", _ASIDE.sub("", first)):
        heading, body = first.strip().lstrip("#").strip(), rest.strip()
    elif m := _SHOUTED.match(text):
        heading, body = m[1], text[m.end():].strip()

    statements = [s for s in sentences(body) if not _AS_OF.match(s)]
    if heading:
        clean = _ASIDE.sub("", heading).strip(" .:")
        letters = [c for c in clean if c.isalpha()]
        if letters and sum(c.isupper() for c in letters) / len(letters) > 0.6:
            clean = _quiet(clean, body)
        derived = shorten(clean) or shorten(statements[0] if statements else text)
    else:
        derived = shorten(statements[0] if statements else text)
    return ParsedRecord(
        title=shorten(title) if title and title.strip() else derived,
        body=body,
        statements=statements or [body or text],
        is_decision=is_decision,
        decided_on=when,
        decided_by=who,
        rationale=_rationale(statements) if is_decision else "",
    )


# --- Possible contradictions -------------------------------------------------

_FILLER = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "to", "of", "in", "on", "at", "for", "and",
    "or", "it", "its", "this", "that", "with", "by", "as", "from", "now", "currently", "still", "only",
}
_NEGATIVE = {"not", "never", "no", "cannot", "can't", "don't", "doesn't", "isn't", "aren't", "won't", "without"}
_WORD = re.compile(r"[a-z0-9]+(?:[.\-_/'][a-z0-9]+)*")
_CONTRAST = re.compile(
    r"^(.*\b(?:as|in|on|with|to)\s+)([^,;]+)[,;]\s*(?:but\s+)?(?:never|not)\s+"
    r"(?:(?:as|in|on|with|to)\s+)?([^.;]+)[.!]?$", re.IGNORECASE,
)


def _tokens(text: str) -> list[str]:
    return [w for w in _WORD.findall(text.lower()) if w not in _FILLER]


def contradicts(existing: str, candidate: str) -> bool:
    """A possible contradiction, for a person to judge. A rule about wording, not reasoning.

    Two shapes count: the same statement with a different value ("held for 8 minutes",
    "held for 10 minutes"), and the same statement with the opposite meaning.
    """
    # Compare what each sentence affirms before its explicit exclusion. Otherwise
    # swapping X and Y leaves the same bag of words and the same negative word.
    old_contrast, new_contrast = _CONTRAST.match(existing), _CONTRAST.match(candidate)
    if old_contrast or new_contrast:
        affirmative_old = old_contrast[1] + old_contrast[2] if old_contrast else existing
        affirmative_new = new_contrast[1] + new_contrast[2] if new_contrast else candidate
        for contrast, other in ((old_contrast, affirmative_new), (new_contrast, affirmative_old)):
            if contrast and _tokens(contrast[1] + contrast[3]) == _tokens(other):
                return True
        return contradicts(affirmative_old, affirmative_new)
    old, new = _tokens(existing), _tokens(candidate)
    if old == new or min(len(old), len(new)) < 3:
        return False
    helpers = _NEGATIVE | {"can", "do", "does", "will"}
    old_words, new_words = set(old) - helpers, set(new) - helpers
    shared = len(old_words & new_words) / max(len(old_words | new_words), 1)
    if bool(set(old) & _NEGATIVE) != bool(set(new) & _NEGATIVE):
        return shared >= 0.8

    start = 0
    while start < min(len(old), len(new)) and old[start] == new[start]:
        start += 1
    end = 0
    while end < min(len(old), len(new)) - start and old[-1 - end] == new[-1 - end]:
        end += 1
    old_value, new_value = old[start : len(old) - end], new[start : len(new) - end]
    if start < 2 or not old_value or not new_value or max(len(old_value), len(new_value)) > 3:
        return False
    if (start + end) / max(len(old), len(new)) < 0.6 and start < 3:
        return False
    names = _names(existing) if len(old_value) <= len(new_value) else _names(candidate)
    return start >= 3 or any(re.search(r"\d", w) or w in names for w in [*old_value, *new_value])


def _names(text: str) -> set[str]:
    return {w.lower() for w in re.findall(r"(?<=\s)[A-Z][\w.\-]+", text)}
