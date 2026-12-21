"""Unix timestamps from the controller, which may send anything."""

from __future__ import annotations

from datetime import UTC, datetime


def from_seconds(value: object) -> datetime | None:
    """Turn Unix seconds into a time; ``None`` for anything that is none."""
    if not isinstance(value, int | float) or isinstance(value, bool):
        return None
    try:
        return datetime.fromtimestamp(value, UTC)
    except (OverflowError, ValueError, OSError):
        return None


def from_milliseconds(value: object) -> datetime | None:
    """Turn Unix milliseconds into a time; ``None`` for anything that is none."""
    if not isinstance(value, int) or isinstance(value, bool):
        return None
    return from_seconds(value / 1000)
