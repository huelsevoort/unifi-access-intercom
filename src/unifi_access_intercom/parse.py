"""Read fields from the controller's JSON, which may hold anything."""

from __future__ import annotations

from typing import Any


def mapping(value: object) -> dict[str, Any]:
    """Return the object, or an empty one for anything else."""
    return value if isinstance(value, dict) else {}


def str_or_none(value: object) -> str | None:
    """Return the text; ``None`` for an empty one and for anything else."""
    return value if isinstance(value, str) and value else None
