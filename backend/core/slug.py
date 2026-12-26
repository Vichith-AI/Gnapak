import re


def slugify(value: str) -> str:
    """Convert arbitrary display text into a URL-safe lowercase slug."""
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")
    return cleaned[:120] or "item"
