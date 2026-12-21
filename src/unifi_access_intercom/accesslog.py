"""Door access entries from the system log: who opened the Door, and how.

They arrive at once as ``access.logs.add`` on the WebSocket (the frame's
``data`` is the log hit) and in ``POST /system/logs``. The method comes
from ``authentication.credential_provider`` and, for remote unlocks, the
actor type: a remote unlock by an Intercom Viewer is ``viewer``, by an app
user ``app``, anything else remote (such as the API) ``remote``. Missed
Rings are logged as blocked ``access.door.unlock`` too; they are not
access attempts and are left out.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from .logpoll import UNLOCK_LOG_TYPE, _is_missed

REMOTE_PROVIDER = "REMOTE_THROUGH_UAH"


class AccessMethod(StrEnum):
    """How a Door was opened (or an attempt was made)."""

    VIEWER = "viewer"
    APP = "app"
    REMOTE = "remote"
    PIN = "pin"
    NFC = "nfc"
    TOUCH_PASS = "touch_pass"  # noqa: S105 - not a secret
    QR = "qr"
    FACE = "face"
    OTHER = "other"


class AccessResult(StrEnum):
    """Whether the Door opened."""

    GRANTED = "granted"
    BLOCKED = "blocked"
    UNKNOWN = "unknown"


_METHOD_BY_PROVIDER = {
    "PIN_CODE": AccessMethod.PIN,
    "NFC": AccessMethod.NFC,
    "NFC_CARD": AccessMethod.NFC,
    "TOUCH_PASS": AccessMethod.TOUCH_PASS,
    "APPLE_PASS": AccessMethod.TOUCH_PASS,
    "WALLET": AccessMethod.TOUCH_PASS,
    "QR_CODE": AccessMethod.QR,
    "FACE": AccessMethod.FACE,
}
_VIEWER_ACTORS = frozenset({"intercom", "viewer"})
_RESULTS = {
    "ACCESS": AccessResult.GRANTED,
    "ACCESS GRANTED": AccessResult.GRANTED,
    "BLOCKED": AccessResult.BLOCKED,
    "ACCESS DENIED": AccessResult.BLOCKED,
    # A Touch Pass tap read only partly ("Access Denied / scan incomplete").
    "INCOMPLETE": AccessResult.BLOCKED,
}


def _mapping(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _str_or_none(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


@dataclass(frozen=True, slots=True)
class AccessLogEntry:
    """One Door access attempt.

    ``actor_name`` is a person's name for users and visitors: keep it out of
    anything shared. ``credential_provider`` is the raw value behind
    ``method``, for providers not mapped yet.
    """

    log_id: str
    door_id: str | None
    method: AccessMethod
    result: AccessResult
    actor_type: str | None
    actor_id: str | None
    actor_name: str | None
    credential_provider: str | None
    capture_id: str | None
    published: datetime | None


def _method(provider: str | None, actor_type: str | None) -> AccessMethod:
    if provider in _METHOD_BY_PROVIDER:
        return _METHOD_BY_PROVIDER[provider]
    # Touch Pass logs the wallet device: WALLET_NFC_IPHONE, _IWATCH, _APPLE.
    if provider and provider.startswith("WALLET_"):
        return AccessMethod.TOUCH_PASS
    if provider == REMOTE_PROVIDER:
        if actor_type in _VIEWER_ACTORS:
            return AccessMethod.VIEWER
        if actor_type == "user":
            return AccessMethod.APP
        return AccessMethod.REMOTE
    return AccessMethod.OTHER


def parse_access_log(hit: object) -> AccessLogEntry | None:
    """Turn a log hit into an access entry; ``None`` for anything else."""
    if not isinstance(hit, dict) or (log_id := _str_or_none(hit.get("_id"))) is None:
        return None
    source = _mapping(hit.get("_source"))
    event = _mapping(source.get("event"))
    if event.get("type") != UNLOCK_LOG_TYPE or _is_missed(event):
        return None
    actor = _mapping(source.get("actor"))
    actor_type = _str_or_none(actor.get("type"))
    provider = _str_or_none(
        _mapping(source.get("authentication")).get("credential_provider")
    )
    result = _str_or_none(event.get("result"))
    door_id = capture_id = None
    for target in source.get("target") or ():
        if not isinstance(target, dict):
            continue
        if target.get("type") == "door":
            door_id = door_id or _str_or_none(target.get("id"))
        elif target.get("type") == "activities_resource":
            capture_id = capture_id or _str_or_none(target.get("id"))
    published = event.get("published")
    return AccessLogEntry(
        log_id=log_id,
        door_id=door_id,
        method=_method(provider, actor_type),
        result=_RESULTS.get((result or "").upper(), AccessResult.UNKNOWN),
        actor_type=actor_type,
        actor_id=_str_or_none(actor.get("id")),
        actor_name=_str_or_none(actor.get("display_name")),
        credential_provider=provider,
        capture_id=capture_id,
        published=datetime.fromtimestamp(published / 1000, UTC)
        if isinstance(published, int) and not isinstance(published, bool)
        else None,
    )
