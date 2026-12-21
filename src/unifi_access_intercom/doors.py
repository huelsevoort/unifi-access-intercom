"""Door lock rules and the site-wide emergency modes (ADR 0002)."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from .models import parse_yes_no


class LockRuleType(StrEnum):
    """Lock rule types; ``schedule`` is only ever read, never set."""

    KEEP_LOCK = "keep_lock"
    KEEP_UNLOCK = "keep_unlock"
    CUSTOM = "custom"
    RESET = "reset"
    LOCK_EARLY = "lock_early"
    # Ends a temporary unlock and a running schedule alike (API reference 7.x).
    LOCK_NOW = "lock_now"
    SCHEDULE = "schedule"


SETTABLE_LOCK_RULES = frozenset(LockRuleType) - {LockRuleType.SCHEDULE}


@dataclass(frozen=True, slots=True)
class LockRule:
    """A Door's current lock rule.

    ``type`` is ``None`` when none is set or the controller sent a type this
    library does not know (kept in ``raw_type``); ``ended_at`` is when a
    temporary rule ends.
    """

    type: LockRuleType | None
    ended_at: datetime | None
    raw_type: str | None

    @classmethod
    def from_api(cls, data: object) -> LockRule:
        """Build from ``GET /doors/:id/lock_rule``; junk reads as no rule."""
        raw = data if isinstance(data, dict) else {}
        raw_type = raw.get("type") if isinstance(raw.get("type"), str) else None
        rule_type = None
        if raw_type:
            with contextlib.suppress(ValueError):
                rule_type = LockRuleType(raw_type)
        ended = raw.get("ended_time")
        return cls(
            type=rule_type,
            ended_at=datetime.fromtimestamp(ended, UTC)
            if isinstance(ended, int) and not isinstance(ended, bool) and ended > 0
            else None,
            raw_type=raw_type or None,
        )


@dataclass(frozen=True, slots=True)
class EmergencyStatus:
    """Site-wide evacuation (all Doors unlocked) and lockdown (all locked)."""

    evacuation: bool
    lockdown: bool

    @classmethod
    def from_api(cls, data: object) -> EmergencyStatus:
        """Build from ``GET /doors/settings/emergency``; junk reads as off."""
        raw = data if isinstance(data, dict) else {}
        return cls(
            evacuation=_flag(raw.get("evacuation")),
            lockdown=_flag(raw.get("lockdown")),
        )


def _flag(value: object) -> bool:
    try:
        return parse_yes_no(value)
    except ValueError:
        return False
