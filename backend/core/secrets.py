"""Stop passwords and keys from being saved where every agent can read them."""

import re
from typing import Any

from backend.core.exceptions import ValidationError

# Shapes that are secrets wherever they turn up, uploaded files included
_KEYS = [
    ("private key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----\s*\n[A-Za-z0-9+/=]{20,}"),
    ("AWS access key", r"\b(?:AKIA|ASIA)(?![A-Z0-9]*EXAMPLE)[0-9A-Z]{16}\b"),
    ("GitHub token", r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})"),
    ("model provider key", r"\bsk-(?:ant-|proj-)?(?=[A-Za-z_-]*\d)[A-Za-z0-9_-]{24,}"),
    ("payment key", r"\b[rs]k_live_[A-Za-z0-9]{20,}"),
    ("Slack token", r"\bxox[abprs]-\d{6,}-[A-Za-z0-9-]{10,}"),
    ("Google API key", r"\bAIza[0-9A-Za-z_-]{35}\b"),
    ("Gnapak key", r"\bctx_live_(?=[A-Za-z_-]*\d)[A-Za-z0-9_-]{30,}"),
]
# Looser shapes, only for text someone writes into a record or task
_PLACEHOLDER = r"(?!\$|<|\*|\{|x{4}|password\b|passwd\b|changeme|example|your|secret\b|redacted|[A-Z_]+@)"
_WRITTEN = [
    ("signed-in token", r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    ("password in a connection address", rf"\b[a-z][a-z0-9+.-]*://[^\s:/@]+:{_PLACEHOLDER}[^\s/@]{{6,}}@"),
    (
        "password or secret",
        rf"(?i)\b(?:password|passwd|pwd|secret|api[_-]?key|access[_-]?key|token)\b\s*(?:is\s+|[:=]\s*)"
        rf"['\"]?{_PLACEHOLDER}(?=[^\s'\"]*\d)(?=[^\s'\"]*[A-Za-z])[^\s'\"().\[\]]{{10,}}",
    ),
    ("bearer token", r"(?i)\bbearer\s+(?=[A-Za-z_.-]*\d)[A-Za-z0-9._-]{24,}"),
]


def find_secret(text: str, *, written: bool = True) -> str | None:
    for label, pattern in _KEYS + (_WRITTEN if written else []):
        if re.search(pattern, text):
            return label
    return None


def refuse_secrets(*values: Any, written: bool = True) -> None:
    """Raise if any text, or text inside a list or dict, looks like it holds a secret."""
    pending = list(values)
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            pending += value.values()
        elif isinstance(value, (list, tuple)):
            pending += value
        elif isinstance(value, str) and (label := find_secret(value, written=written)):
            raise ValidationError(
                f"This looks like it holds a {label}, so nothing was saved. "
                "Take it out and say where it is kept instead."
            )
