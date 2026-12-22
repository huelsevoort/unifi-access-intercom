"""Typed events from the controller's notification WebSocket.

Only the event names and the fields below are relied on; everything else is
undocumented and may change with a firmware update, so every field is
optional and the raw frame is always kept. Ids come from ``data``, never
from ``event_object_id``: in v2 events and ``remote_unlock`` that is another
object. v2 updates can be partial, so a missing field means "unchanged".

Shapes checked against the 2026-12-21 capture (Access 4.3.26).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from .accesslog import AccessLogEntry, parse_access_log
from .directory import CallTarget, parse_call_targets
from .firmware import parse_firmware
from .logpoll import UNLOCK_LOG_TYPE
from .models import parse_yes_no
from .parse import mapping, str_or_none
from .visitors import AccessMethods

HEARTBEAT = "Hello"


def _bool_or_none(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


@dataclass(frozen=True, slots=True)
class AccessEvent:
    """Any event; unknown event names arrive as this base type."""

    name: str
    object_id: str | None
    data: dict[str, Any]
    raw: dict[str, Any] = field(repr=False)


@dataclass(frozen=True, slots=True)
class DeviceUpdate(AccessEvent):
    """``access.data.device.update`` / ``access.data.v2.device.update``.

    The v1 form carries the full device object, including the Intercom's
    ``extensions[]`` (Call targets, parsed into ``call_targets``; ``None``
    when the frame has no ``extensions`` list); the v2 form carries settings
    such as ``access_method``. Both name the ``firmware`` (``1.12.16``).
    """

    device_id: str | None
    is_online: bool | None
    device_name: str | None
    alias: str | None
    location_id: str | None
    call_targets: tuple[CallTarget, ...] | None = None
    access_methods: AccessMethods | None = None
    firmware: str | None = None


@dataclass(frozen=True, slots=True)
class LocationUpdate(AccessEvent):
    """``access.data.location.update`` / ``access.data.v2.location.update``.

    v1 has ``unique_id`` and ``extras.door_thumbnail``; v2 has ``id`` and
    ``thumbnail.url``. Lock and door position come from v2 ``state.lock``
    (``locked`` / ``unlocked``) and ``state.dps`` (``open`` / ``close``), or
    the v1 ``door_lock_relay_status`` / ``door_position_status`` fields.

    ``lock_rule_state`` tells whether the Door is held by another lock rule
    than before: compare it with the last one, and read the rule with
    ``get_lock_rule()`` when it differs. What it says is undocumented.
    ``None`` means the frame does not tell.
    """

    location_id: str | None
    location_name: str | None
    thumbnail_path: str | None
    is_locked: bool | None
    is_open: bool | None
    lock_rule_state: str | None = None


@dataclass(frozen=True, slots=True)
class SettingUpdate(AccessEvent):
    """``access.data.setting.update``: site settings such as ``pin_code_length``.

    Updates can be partial: ``None`` means not in this frame.
    """

    evacuation: bool | None = None
    lockdown: bool | None = None
    pin_code_length: int | None = None


@dataclass(frozen=True, slots=True)
class RemoteUnlock(AccessEvent):
    """``access.data.device.remote_unlock``: a Door was unlocked remotely."""

    door_id: str | None


@dataclass(frozen=True, slots=True)
class LogAdded(AccessEvent):
    """``access.logs.add``: a new system log entry, e.g. ``access.door.unlock``.

    ``access`` is set for Door access attempts (not for missed Rings).
    """

    log_type: str | None
    access: AccessLogEntry | None = None

    @property
    def maybe_missed_ring(self) -> bool:
        """Whether this hints at a missed Ring.

        Missed Rings are filed as Door unlocks too, so an unlock entry that is
        no access attempt is probably one. ``SystemLogPoller`` tells for sure.
        """
        return self.log_type == UNLOCK_LOG_TYPE and self.access is None


@dataclass(frozen=True, slots=True)
class RemoteView(AccessEvent):
    """``access.remote_view``: a Ring that reached an app user (not every Ring)."""

    request_id: str | None


@dataclass(frozen=True, slots=True)
class RemoteViewChange(AccessEvent):
    """``access.remote_view.change``: the outcome of a ``remote_view``."""

    request_id: str | None
    reason_code: int | None


def _device_update(base: dict[str, Any]) -> DeviceUpdate:
    data = base["data"]
    online = data.get("online", data.get("is_online"))
    return DeviceUpdate(
        **base,
        device_id=str_or_none(data.get("unique_id")) or str_or_none(data.get("id")),
        is_online=_bool_or_none(online),
        device_name=str_or_none(data.get("name")),
        alias=str_or_none(data.get("alias")),
        location_id=str_or_none(data.get("location_id")),
        call_targets=parse_call_targets(data.get("extensions")),
        access_methods=AccessMethods.from_api(methods)
        if isinstance(methods := data.get("access_method"), dict)
        else None,
        firmware=parse_firmware(data.get("firmware")),
    )


_LOCKED = {"locked": True, "lock": True, "unlocked": False, "unlock": False}
_OPEN = {"open": True, "close": False, "closed": False}


def _lock_rule_state(state: dict[str, Any]) -> str | None:
    """Both fields are left out while no rule holds the Door."""
    if "lock" not in state:
        return None
    return json.dumps(
        [state.get("remain_lock"), state.get("remain_unlock")], sort_keys=True
    )


def _location_update(base: dict[str, Any]) -> LocationUpdate:
    data = base["data"]
    state = mapping(data.get("state"))
    lock = state.get("lock", data.get("door_lock_relay_status"))
    dps = state.get("dps", data.get("door_position_status"))
    return LocationUpdate(
        **base,
        location_id=str_or_none(data.get("unique_id")) or str_or_none(data.get("id")),
        location_name=str_or_none(data.get("name")),
        thumbnail_path=str_or_none(mapping(data.get("extras")).get("door_thumbnail"))
        or str_or_none(mapping(data.get("thumbnail")).get("url")),
        is_locked=_LOCKED.get(lock) if isinstance(lock, str) else None,
        is_open=_OPEN.get(dps) if isinstance(dps, str) else None,
        lock_rule_state=_lock_rule_state(state),
    )


def _remote_unlock(base: dict[str, Any]) -> RemoteUnlock:
    data = base["data"]
    # ``event_object_id`` is the hub here, not the Door.
    return RemoteUnlock(**base, door_id=str_or_none(data.get("unique_id")))


def _log_added(base: dict[str, Any]) -> LogAdded:
    event = mapping(mapping(base["data"].get("_source")).get("event"))
    return LogAdded(
        **base,
        log_type=str_or_none(event.get("type")),
        access=parse_access_log(base["data"]),
    )


def _remote_view(base: dict[str, Any]) -> RemoteView:
    return RemoteView(**base, request_id=str_or_none(base["data"].get("request_id")))


def _remote_view_change(base: dict[str, Any]) -> RemoteViewChange:
    data = base["data"]
    code = data.get("reason_code")
    return RemoteViewChange(
        **base,
        request_id=str_or_none(data.get("remote_call_request_id"))
        or str_or_none(data.get("request_id")),
        reason_code=code
        if isinstance(code, int) and not isinstance(code, bool)
        else None,
    )


def _yes_no_or_none(value: object) -> bool | None:
    try:
        return parse_yes_no(value)
    except ValueError:
        return None


def _setting_update(base: dict[str, Any]) -> SettingUpdate:
    data = base["data"]
    length = data.get("pin_code_length")
    return SettingUpdate(
        **base,
        evacuation=_yes_no_or_none(data.get("evacuation")),
        lockdown=_yes_no_or_none(data.get("lockdown")),
        pin_code_length=length
        if isinstance(length, int) and not isinstance(length, bool)
        else None,
    )


_PARSERS = {
    "access.data.device.update": _device_update,
    "access.data.v2.device.update": _device_update,
    "access.data.location.update": _location_update,
    "access.data.v2.location.update": _location_update,
    "access.data.setting.update": _setting_update,
    "access.data.device.remote_unlock": _remote_unlock,
    "access.logs.add": _log_added,
    "access.remote_view": _remote_view,
    "access.remote_view.change": _remote_view_change,
}


def parse_event(text: str) -> AccessEvent | None:
    """Parse one text frame; ``None`` for the ``Hello`` heartbeat and junk."""
    if text.strip() == HEARTBEAT:
        return None
    try:
        raw = json.loads(text)
    except ValueError:
        return None
    if not isinstance(raw, dict) or not isinstance(name := raw.get("event"), str):
        return None
    base: dict[str, Any] = {
        "name": name,
        "object_id": str_or_none(raw.get("event_object_id")),
        "data": mapping(raw.get("data")),
        "raw": raw,
    }
    parser = _PARSERS.get(name)
    return parser(base) if parser else AccessEvent(**base)
