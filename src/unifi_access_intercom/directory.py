"""Call targets: the Intercom's directory entries a visitor can ring.

No REST endpoint lists them. Their ids and receivers come from the
undocumented ``extensions[]`` (``intercom_pair``) on the Intercom's
WebSocket device update; their names only from the system log, where
``access.remotecall.request`` names the rung ``directory`` target with a
numeric order prefix (``"1 Entry A"``). Both are guarded: junk is skipped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

RING_LOG_TYPE = "access.remotecall.request"
_ORDER_PREFIX = re.compile(r"^\d+\s+(?=\S)")


@dataclass(frozen=True, slots=True)
class CallTarget:
    """One directory entry and who it rings.

    ``viewer_ids`` are the Intercom Viewers it rings; ``has_app_users`` says
    whether it also rings users in the Access app.
    """

    id: str
    viewer_ids: tuple[str, ...] = ()
    has_app_users: bool = False


def _str_or_none(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def parse_call_targets(extensions: object) -> tuple[CallTarget, ...] | None:
    """Build Call targets from the Intercom's ``extensions[]``.

    ``None`` when there is no list at all (unknown: fall back to the log);
    an empty tuple when the list has no ``intercom_pair`` entries. Order
    follows first appearance.
    """
    if not isinstance(extensions, list):
        return None
    viewers: dict[str, list[str]] = {}
    app_users: set[str] = set()
    for item in extensions:
        if not isinstance(item, dict) or item.get("extension_name") != "intercom_pair":
            continue
        if (target_id := _str_or_none(item.get("target_value"))) is None:
            continue
        receivers = viewers.setdefault(target_id, [])
        if item.get("target_type") == "viewer_device":
            source = _str_or_none(item.get("source_id"))
            if source and source not in receivers:
                receivers.append(source)
        elif item.get("target_type") == "admin":
            app_users.add(target_id)
    return tuple(
        CallTarget(id=t, viewer_ids=tuple(v), has_app_users=t in app_users)
        for t, v in viewers.items()
    )


def strip_order_prefix(name: str) -> str | None:
    """Drop the directory's numeric order prefix: ``"1 Entry A"`` → ``"Entry A"``."""
    name = name.strip()
    return _ORDER_PREFIX.sub("", name) or None


def _source(hit: object) -> Mapping[str, Any]:
    source = hit.get("_source") if isinstance(hit, dict) else None
    return source if isinstance(source, dict) else {}


def ring_directory_targets(hit: object) -> list[tuple[str, str | None]]:
    """Return ``(id, name)`` of each ``directory`` target of a Ring log entry."""
    source = _source(hit)
    event = source.get("event")
    if not isinstance(event, dict) or event.get("type") != RING_LOG_TYPE:
        return []
    targets = source.get("target")
    result: list[tuple[str, str | None]] = []
    for target in targets if isinstance(targets, list) else []:
        if not isinstance(target, dict) or target.get("type") != "directory":
            continue
        if (target_id := _str_or_none(target.get("id"))) is None:
            continue
        raw = _str_or_none(target.get("display_name"))
        result.append((target_id, strip_order_prefix(raw) if raw else None))
    return result


def call_target_names(hits: Iterable[object]) -> dict[str, str]:
    """Map Call target ids to names from system log hits, newest first."""
    names: dict[str, str] = {}
    for hit in hits:
        for target_id, name in ring_directory_targets(hit):
            if name is not None:
                names.setdefault(target_id, name)
    return names
