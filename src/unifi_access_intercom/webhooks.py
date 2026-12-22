"""Controller webhooks: the only sub-second source of every Ring.

The WebSocket never carries Viewer-only Rings; a webhook endpoint gets
``access.doorbell.incoming`` under a second after the button press, naming
the Call target, and ``access.doorbell.completed`` with the outcome
(2026-12-21 capture, Access 4.3.26). Deliveries come chunked without a
``Content-Length`` and carry ``Signature: t=<unix>,v1=<hex>``.

The signature scheme is not documented. It is checked as HMAC-SHA256 over
``"<t>.<body>"`` with the endpoint secret (the common ``t=…,v1=…`` scheme),
which a live delivery confirmed on 2026-12-22.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from .directory import strip_order_prefix
from .exceptions import WebhookSignatureError
from .firmware import parse_firmware
from .parse import mapping, str_or_none

INCOMING = "access.doorbell.incoming"
COMPLETED = "access.doorbell.completed"
DOOR_UNLOCK = "access.door.unlock"
RING_WEBHOOK_EVENTS: tuple[str, ...] = (INCOMING, COMPLETED, DOOR_UNLOCK)
SIGNATURE_HEADER = "Signature"
DEFAULT_TOLERANCE = 300
_TIMESTAMP_DIGITS = 12

_ANSWERED = 400
_MISSED = 105


class RingOutcome(StrEnum):
    """How a Ring ended: ``400`` answered, ``105`` timed out, else ended."""

    ANSWERED = "answered"
    MISSED = "missed"
    ENDED = "ended"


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
            name=str_or_none(raw.get("name")) or "",
            endpoint=str_or_none(raw.get("endpoint")) or "",
            events=tuple(e for e in events or () if isinstance(e, str)),
            secret=str_or_none(raw.get("secret")),
        )


def _signed_at(
    secret: str, header: str | None, body: bytes, *, now: float, tolerance: int
) -> datetime:
    """Check the ``Signature`` header; return the time it carries."""
    timestamp: int | None = None
    candidates: list[str] = []
    for part in (header or "").split(","):
        key, _, value = part.strip().partition("=")
        # int() rejects what isdigit() alone lets through ("²") and huge numbers.
        if (
            key == "t"
            and value.isascii()
            and value.isdigit()
            and len(value) <= _TIMESTAMP_DIGITS
        ):
            timestamp = int(value)
        elif key == "v1" and value:
            candidates.append(value)
    if timestamp is None or not candidates:
        msg = "no signature"
        raise WebhookSignatureError(msg)
    if abs(now - timestamp) > tolerance:
        msg = "signed at another time"
        raise WebhookSignatureError(msg)
    expected = hmac.new(
        secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256
    ).hexdigest()
    # compare_digest() takes no other text than ASCII.
    if not any(
        hmac.compare_digest(expected.encode(), c.encode(errors="replace"))
        for c in candidates
    ):
        msg = "wrong signature"
        raise WebhookSignatureError(msg)
    return datetime.fromtimestamp(timestamp, UTC)


@dataclass(frozen=True, slots=True)
class WebhookDelivery:
    """Any delivery; unknown event names arrive as this base type.

    ``sent_at`` is the controller's time, from the signature.
    """

    name: str
    sent_at: datetime
    data: dict[str, Any]
    raw: dict[str, Any] = field(repr=False)

    @property
    def device_id(self) -> str | None:
        """The device that sent the event (Intercom for Rings, Hub for unlocks)."""
        return str_or_none(mapping(self.data.get("device")).get("id"))

    @property
    def firmware(self) -> str | None:
        """The firmware of that device (``1.12.16``)."""
        return parse_firmware(mapping(self.data.get("device")).get("firmware"))

    @property
    def door_id(self) -> str | None:
        """The Door (location) the event happened at."""
        return str_or_none(mapping(self.data.get("location")).get("id"))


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
    obj = mapping(data.get("object"))
    name = str_or_none(obj.get("directory_name"))
    extras = mapping(mapping(data.get("location")).get("extras"))
    return DoorbellIncoming(
        **base,
        request_id=str_or_none(obj.get("request_id")),
        call_target_id=str_or_none(obj.get("directory_id")),
        call_target_name=strip_order_prefix(name) if name else None,
        capture_path=str_or_none(extras.get("door_thumbnail")),
    )


def _completed(base: dict[str, Any]) -> DoorbellCompleted:
    obj = mapping(base["data"].get("object"))
    code = obj.get("reason_code")
    return DoorbellCompleted(
        **base,
        request_id=str_or_none(obj.get("request_id")),
        reason_code=code
        if isinstance(code, int) and not isinstance(code, bool)
        else None,
    )


def _door_unlock(base: dict[str, Any]) -> DoorUnlockDelivery:
    data = base["data"]
    actor = mapping(data.get("actor"))
    obj = mapping(data.get("object"))
    return DoorUnlockDelivery(
        **base,
        actor_id=str_or_none(actor.get("id")),
        actor_name=str_or_none(actor.get("name")),
        actor_type=str_or_none(actor.get("type")),
        authentication_type=str_or_none(obj.get("authentication_type")),
        result=str_or_none(obj.get("result")),
    )


_PARSERS = {INCOMING: _incoming, COMPLETED: _completed, DOOR_UNLOCK: _door_unlock}


def read_delivery(
    secret: str,
    header: str | None,
    body: bytes,
    *,
    now: float | None = None,
    tolerance: int = DEFAULT_TOLERANCE,
) -> WebhookDelivery | None:
    """Check a delivery's ``Signature`` header and parse its body.

    ``secret`` is the endpoint's. Raises ``WebhookSignatureError`` unless the
    controller signed this body at most ``tolerance`` seconds ago, so a
    recorded delivery cannot be replayed later. ``None`` means the controller
    did sign it, but it is no event.
    """
    sent_at = _signed_at(
        secret,
        header,
        body,
        now=time.time() if now is None else now,
        tolerance=tolerance,
    )
    try:
        raw = json.loads(body)
    except ValueError:
        return None
    if not isinstance(raw, dict) or not isinstance(name := raw.get("event"), str):
        return None
    base: dict[str, Any] = {
        "name": name,
        "sent_at": sent_at,
        "data": mapping(raw.get("data")),
        "raw": raw,
    }
    parser = _PARSERS.get(name)
    return parser(base) if parser else WebhookDelivery(**base)
