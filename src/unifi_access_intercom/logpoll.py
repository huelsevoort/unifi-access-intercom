"""The system log as a Ring source, for when the webhook cannot be used.

A Ring shows up as ``access.remotecall.request`` 2-9 s after the press,
naming the rung ``directory`` (Call target); a missed Ring as an
``access.door.unlock`` with result ``BLOCKED`` and log key
``access.doorbell.missed.*`` about 60 s later (2026-12-21 capture). Neither
carries the webhook's request id, so log entries are keyed by their ``_id``.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from .directory import RING_LOG_TYPE, ring_directory_targets

if TYPE_CHECKING:
    from collections.abc import Callable

    from .client import UnifiAccessClient

UNLOCK_LOG_TYPE = "access.door.unlock"
MISSED_LOG_KEY = "access.doorbell.missed"
DEFAULT_LOOKBACK = timedelta(minutes=5)
DEFAULT_MAX_SEEN = 512


def _mapping(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _str_or_none(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


@dataclass(frozen=True, slots=True)
class LogRing:
    """A Ring found in the system log."""

    log_id: str
    intercom_id: str | None
    door_id: str | None
    call_target_id: str | None
    call_target_name: str | None
    capture_id: str | None
    published: datetime | None


@dataclass(frozen=True, slots=True)
class LogMissedCall:
    """A Ring nobody answered, found in the system log."""

    log_id: str
    intercom_id: str | None
    door_id: str | None
    published: datetime | None


def _target_id(targets: object, *types: str) -> str | None:
    for target in targets if isinstance(targets, list) else []:
        if isinstance(target, dict) and target.get("type") in types:
            return _str_or_none(target.get("id"))
    return None


def _published(event: dict[str, Any]) -> datetime | None:
    value = event.get("published")
    if isinstance(value, int) and not isinstance(value, bool):
        return datetime.fromtimestamp(value / 1000, UTC)
    return None


def _is_missed(event: dict[str, Any]) -> bool:
    if event.get("type") != UNLOCK_LOG_TYPE or event.get("result") != "BLOCKED":
        return False
    key = _str_or_none(event.get("log_key")) or ""
    message = (_str_or_none(event.get("display_message")) or "").lower()
    return key.startswith(MISSED_LOG_KEY) or "missed" in message


def parse_ring_log(hit: object) -> LogRing | LogMissedCall | None:
    """Turn one log hit into a Ring or missed call; ``None`` for anything else."""
    if not isinstance(hit, dict) or (log_id := _str_or_none(hit.get("_id"))) is None:
        return None
    source = _mapping(hit.get("_source"))
    event = _mapping(source.get("event"))
    targets = source.get("target")
    intercom_id = _target_id(targets, "UA-G3-Intercom")
    door_id = _target_id(targets, "door")
    if event.get("type") == RING_LOG_TYPE:
        directory = ring_directory_targets(hit)
        target_id, name = directory[0] if directory else (None, None)
        return LogRing(
            log_id=log_id,
            intercom_id=intercom_id,
            door_id=door_id,
            call_target_id=target_id,
            call_target_name=name,
            capture_id=_target_id(targets, "activities_resource"),
            published=_published(event),
        )
    if _is_missed(event):
        return LogMissedCall(
            log_id=log_id,
            intercom_id=intercom_id,
            door_id=door_id,
            published=_published(event),
        )
    return None


class SystemLogPoller:
    """Return Rings and missed calls new since the last poll, oldest first.

    The first poll (and the first after ``reset``) only records what is
    already in the log, so old Rings never fire. Each poll reads the last
    ``lookback`` of log and skips ids it has seen.
    """

    def __init__(
        self,
        client: UnifiAccessClient,
        *,
        lookback: timedelta = DEFAULT_LOOKBACK,
        max_seen: int = DEFAULT_MAX_SEEN,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """Set up; nothing is read until ``poll``."""
        self._client = client
        self._lookback = lookback
        self._max_seen = max_seen
        self._now = now
        self._seen: OrderedDict[str, None] = OrderedDict()
        self._baseline = False

    @property
    def seen_count(self) -> int:
        """How many log ids are remembered."""
        return len(self._seen)

    def reset(self) -> None:
        """Forget everything; the next poll sets a new baseline."""
        self._seen.clear()
        self._baseline = False

    async def poll(self) -> list[LogRing | LogMissedCall]:
        """Read the log once; raise like any client call on failure."""
        hits = await self._client.get_system_logs(since=self._now() - self._lookback)
        found: list[LogRing | LogMissedCall] = []
        for hit in reversed(hits):
            entry = parse_ring_log(hit)
            if entry is None or entry.log_id in self._seen:
                continue
            self._seen[entry.log_id] = None
            if self._baseline:
                found.append(entry)
        while len(self._seen) > self._max_seen:
            self._seen.popitem(last=False)
        self._baseline = True
        return found
