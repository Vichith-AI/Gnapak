"""Conservative links from explicit current clauses, shared by ingestion and repair.

This does not infer links from co-occurrence, headings or a list of technologies.
"""

import re
from dataclasses import dataclass


ALIASES = {
    "s3": "AWS S3", "amazon s3": "AWS S3", "aws s3": "AWS S3",
    "postgres": "PostgreSQL", "postgresql": "PostgreSQL",
    "nextjs": "Next.js", "next.js": "Next.js",
    "r2": "Cloudflare R2", "cloudflare r2": "Cloudflare R2",
}


def canonical_name(name: str) -> str:
    clean = " ".join(name.strip(" \t\n.,:;\"'`*").split())
    return ALIASES.get(clean.casefold(), clean)


_WORD = r"[A-Z][A-Za-z0-9]*(?:[._-][A-Za-z0-9]+)*"
_NAME = re.compile(rf"\b{_WORD}(?:\s+(?:{_WORD}|[0-9][A-Za-z0-9.-]*)){{0,3}}\b")
_VERB = re.compile(
    r"\b(?i:uses?|depends? on|implements?|replaces?|connects? to|runs?(?: on)?|"
    r"(?:is |are )?(?:powered by|hosted (?:on|by)|stored (?:on|in)|written in|built (?:with|on))|"
    r"stores?\b[^.;!?\n]{0,70}?\b(?:in|on))\s+"
)
_NON_CURRENT = re.compile(
    r"\b(not|never|no longer|formerly|previously|historical(?:ly)?|earlier|older|used to|"
    r"out of date|outdated|obsolete|wrong|false|removed|replaced by|was|were|would|could|"
    r"might|may|if|unless|should|must|will|plan(?:s|ned)?|example|suppose|says|said|quote)\b",
    re.IGNORECASE,
)
_GENERIC = {"the", "a", "an", "our", "it", "this", "that", "example", "decision"}


@dataclass(frozen=True)
class Link:
    source: str
    target: str
    relation: str
    excerpt: str


def explicit_links(text: str) -> list[Link]:
    """Present-tense named subjects, lists of named targets, and exact evidence.

    A negative or historical *prefix* invalidates that clause, not the next clause.
    Passive storage wording keeps its named owner: 'Harbour files are stored on S3'.
    """
    text = re.sub(r"```[\s\S]*?(?:```|$)", "", text)
    links: dict[tuple[str, str, str], Link] = {}
    for raw in re.split(r";|(?<=[.!?])\s+|\n+|\bbut\s+(?=[A-Z])", text):
        clause = raw.strip().lstrip("-*• ")
        if not clause or clause.endswith("?"):
            continue
        carried_subject = None
        for verb in _VERB.finditer(clause):
            prefix, tail = clause[:verb.start()], clause[verb.end():]
            if _NON_CURRENT.search(prefix) or re.search(r"\b(until|at that time|in the past)\b", tail, re.I):
                continue
            # 'Harbour uses Redis and depends on S3' keeps Harbour as
            # subject; Redis is an object, not a new owner of the next link.
            subject_prefix = prefix
            if _VERB.search(prefix):
                parts = re.split(r",|\band\b", prefix)
                if len(parts) == 1:
                    continue
                subject_prefix = parts[-1]
            names = list(_NAME.finditer(subject_prefix))
            if not names:
                if not carried_subject:
                    continue
                subject = carried_subject
            else:
                subject = names[-1].group()
            if names and re.search(r"\b(?:in|of|for|from|with|via|to|on|at|by)\s+$", subject_prefix[:names[-1].start()], re.I):
                continue  # 'a team in Oslo uses X' does not mean 'Oslo uses X'
            if subject in {"GPU", "CPU"} and len(names) > 1 and re.match(r"\s+(?:machine|workers?|server)\b", subject_prefix[names[-1].end():]):
                subject = names[-2].group()
            subject = re.sub(r"^(?:The|A|An|Our|Decision)\s+", "", subject)
            if names and re.match(r"\s+(?:machine|workers?|server|website|files?)\b", subject_prefix[names[-1].end():]):
                subject = re.sub(r"\s+(?:GPU|Web)$", "", subject)
            if subject.casefold() in _GENERIC:
                continue
            carried_subject = subject
            targets = list(_NAME.finditer(tail))
            previous = 0
            for i, target in enumerate(targets):
                gap = tail[previous:target.start()]
                allowed = r"\s*(?:(?:an?|the|only)\s+)?" if i == 0 else r"\s*(?:,\s*(?:and\s+)?|and\s+|for\s+[^;.!?]{1,100}(?:,\s*(?:and\s+)?|\s+and\s+))"
                if not re.fullmatch(allowed, gap):
                    if i == 0 or len(gap) > 110:
                        break
                    continue
                value = canonical_name(target.group())
                source = canonical_name(subject)
                label = verb.group().strip().casefold()
                relation = (
                    "DEPENDS_ON" if label.startswith("depend") else
                    "IMPLEMENTS" if label.startswith("implement") else
                    "REPLACES" if label.startswith("replace") else
                    "CONNECTS_TO" if label.startswith("connect") else "USES"
                )
                if source.casefold() != value.casefold() and value.casefold() not in _GENERIC:
                    links[(source.casefold(), relation, value.casefold())] = Link(source, value, relation, clause)
                previous = target.end()
    return list(links.values())


def denied_links(text: str) -> list[Link]:
    """Explicit present-day denials are evidence against a link, not new edges."""
    out = []
    for raw in re.split(r";|(?<=[.!?])\s+|\n+", text):
        if not re.search(r"\b(?:does not|do not|doesn't|don't|never|no longer)\b", raw, re.I):
            continue
        affirmative = re.sub(r"\b(?:does not|do not|doesn't|don't|never|no longer)\s+", "", raw, flags=re.I)
        positives = {(l.source, l.relation, l.target) for l in explicit_links(raw)}
        for link in explicit_links(affirmative):
            if (link.source, link.relation, link.target) not in positives:
                out.append(Link(link.source, link.target, link.relation, raw.strip()))
    return out
