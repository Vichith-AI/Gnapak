"""Look things up by full id or by its first 8 or more characters, so agents can pass short ids."""

import re
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.exceptions import ConflictError, ValidationError

_SHORT = re.compile(r"^[0-9a-f]{8,32}$")


def id_range(ref: UUID | str) -> tuple[UUID, UUID]:
    """The lowest and highest id that start with this text."""
    if isinstance(ref, UUID):
        return ref, ref
    digits = str(ref).strip().lower().strip("#[]").replace("-", "")
    if not _SHORT.match(digits):
        raise ValidationError(
            f"'{str(ref)[:60]}' is not an id. Use the full id, or its first 8 characters, as returned by Gnapak."
        )
    return UUID(digits.ljust(32, "0")), UUID(digits.ljust(32, "f"))


async def find_by_ref(
    session: AsyncSession, workspace_id: UUID, ref: UUID | str, models: tuple[type[Any], ...]
) -> Any | None:
    """The one row the id points to. The caller still has to authorize the project."""
    low, high = id_range(ref)
    for model in models:
        rows = (
            await session.scalars(
                select(model).where(model.workspace_id == workspace_id, model.id.between(low, high)).limit(2)
            )
        ).all()
        if len(rows) > 1:
            raise ConflictError(f"More than one record starts with '{ref}'. Use the full id.")
        if rows:
            return rows[0]
    return None
