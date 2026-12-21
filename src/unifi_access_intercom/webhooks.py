"""Controller webhooks: the only sub-second source of every Ring.

The WebSocket never carries Viewer-only Rings; a webhook endpoint gets
``access.doorbell.incoming`` under a second after the button press, naming
the Call target, and ``access.doorbell.completed`` with the outcome
(2026-12-21 capture, Access 4.3.26). Deliveries come chunked without a
``Content-Length`` and carry ``Signature: t=<unix>,v1=<hex>``.

The signature scheme is not documented. It is checked as HMAC-SHA256 over
``"<t>.<body>"`` with the endpoint secret (the common ``t=…,v1=…`` scheme);
this was not yet confirmed against a live delivery.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from .directory import strip_order_prefix

INCOMING = "access.doorbell.incoming"
COMPLETED = "access.doorbell.completed"
DOOR_UNLOCK = "access.door.unlock"
RING_WEBHOOK_EVENTS: tuple[str, ...] = (INCOMING, COMPLETED, DOOR_UNLOCK)
SIGNATURE_HEADER = "Signature"
DEFAULT_TOLERANCE = 300

_ANSWERED = 400
_MISSED = 105


class RingOutcome(StrEnum):
    """How a Ring ended: ``400`` answered, ``105`` timed out, else ended."""

    ANSWERED = "answered"
    MISSED = "missed"
    ENDED = "ended"


def _mapping(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _str_or_none(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


@dataclass(frozen=True, slots=True)
class WebhookEndpoint:
    """A webhook endpoint registered on the controller."""

    id: str
    name: str
    endpoint: str
    events: tuple[str, ...]
    secret: str | None = field(default=None, repr=False)

    @classmethod
    def from_api(cls, raw: dict[str, Any]) -> WebhookEndpoint:
        """Build from one API object; ``id`` is required."""
        events = raw.get("events")
        return cls(
            id=str(raw["id"]),
            name=_str_or_none(raw.get("name")) or "",
            endpoint=_str_or_none(raw.get("endpoint")) or "",
            events=tuple(e for e in events or () if isinstance(e, str)),
            secret=_str_or_none(raw.get("secret")),
        )


def verify_signature(
    secret: str,
    header: str | None,
    body: bytes,
    *,
    now: float | None = None,
    tolerance: int = DEFAULT_TOLERANCE,
) -> bool:
    """Check a delivery's ``Signature`` header against the endpoint secret.

    Also rejects a timestamp further than ``tolerance`` seconds from now, so
    a recorded delivery cannot be replayed later.
    """
    if not header:
        return False
    timestamp: int | None = None
    candidates: list[str] = []
    for part in header.split(","):
        key, _, value = part.strip().partition("=")
        # isdigit() alone lets "²" through, which int() then rejects.
        if key == "t" and value.isascii() and value.isdigit():
            timestamp = int(value)
        elif key == "v1" and value:
            candidates.append(value)
    if timestamp is None or not candidates:
        return False
    if abs((time.time() if now is None else now) - timestamp) > tolerance:
        return False
    expected = hmac.new(
        secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256
    ).hexdigest()
    return any(hmac.compare_digest(expected, c) for c in candidates)


@dataclass(frozen=True, slots=True)
class WebhookDelivery:
    """Any delivery; unknown event names arrive as this base type."""

    name: str
    data: dict[str, Any]
    raw: dict[str, Any] = field(repr=False)

    @property
    def device_id(self) -> str | None:
        """The device that sent the event (Intercom for Rings, Hub for unlocks)."""
        return _str_or_none(_mapping(self.data.get("device")).get("id"))

    @property
    def door_id(self) -> str | None:
        """The Door (location) the event happened at."""
        return _str_or_none(_mapping(self.data.get("location")).get("id"))


@dataclass(frozen=True, slots=True)
class DoorbellIncoming(WebhookDelivery):
    """A Ring: who was rung (the Call target) and a snapshot reference."""

    request_id: str | None
    call_target_id: str | None
    call_target_name: str | None
    capture_path: str | None


@dataclass(frozen=True, slots=True)
class DoorbellCompleted(WebhookDelivery):
    """The end of a Ring, paired with its ``incoming`` by ``request_id``."""

    request_id: str | None
    reason_code: int | None

    @property
    def outcome(self) -> RingOutcome:
        """Map the reason code: 400 answered, 105 missed, else ended."""
        if self.reason_code == _ANSWERED:
            return RingOutcome.ANSWERED
        if self.reason_code == _MISSED:
            return RingOutcome.MISSED
        return RingOutcome.ENDED


@dataclass(frozen=True, slots=True)
class DoorUnlockDelivery(WebhookDelivery):
    """A Door unlock, with who did it and how."""

    actor_id: str | None
    actor_name: str | None
    actor_type: str | None
    authentication_type: str | None
    result: str | None


def _incoming(base: dict[str, Any]) -> DoorbellIncoming:
    data = base["data"]
    obj = _mapping(data.get("object"))
    name = _str_or_none(obj.get("directory_name"))
    extras = _mapping(_mapping(data.get("location")).get("extras"))
    return DoorbellIncoming(
        **base,
        request_id=_str_or_none(obj.get("request_id")),
        call_target_id=_str_or_none(obj.get("directory_id")),
        call_target_name=strip_order_prefix(name) if name else None,
        capture_path=_str_or_none(extras.get("door_thumbnail")),
    )


def _completed(base: dict[str, Any]) -> DoorbellCompleted:
    obj = _mapping(base["data"].get("object"))
    code = obj.get("reason_code")
    return DoorbellCompleted(
        **base,
        request_id=_str_or_none(obj.get("request_id")),
        reason_code=code
        if isinstance(code, int) and not isinstance(code, bool)
        else None,
    )


def _door_unlock(base: dict[str, Any]) -> DoorUnlockDelivery:
    data = base["data"]
    actor = _mapping(data.get("actor"))
    obj = _mapping(data.get("object"))
    return DoorUnlockDelivery(
        **base,
        actor_id=_str_or_none(actor.get("id")),
        actor_name=_str_or_none(actor.get("name")),
        actor_type=_str_or_none(actor.get("type")),
        authentication_type=_str_or_none(obj.get("authentication_type")),
        result=_str_or_none(obj.get("result")),
    )


_PARSERS = {INCOMING: _incoming, COMPLETED: _completed, DOOR_UNLOCK: _door_unlock}


def parse_webhook(body: bytes | dict[str, Any]) -> WebhookDelivery | None:
    """Parse a delivery body; ``None`` for anything that is not an event."""
    raw: object = body
    if isinstance(body, bytes):
        try:
            raw = json.loads(body)
        except ValueError:
            return None
    if not isinstance(raw, dict) or not isinstance(name := raw.get("event"), str):
        return None
    base: dict[str, Any] = {
        "name": name,
        "data": _mapping(raw.get("data")),
        "raw": raw,
    }
    parser = _PARSERS.get(name)
    return parser(base) if parser else WebhookDelivery(**base)
