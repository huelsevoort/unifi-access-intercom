"""Typed models of the Access chain, parsed from developer API responses."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from .parse import str_or_none
from .times import from_seconds

if TYPE_CHECKING:
    from collections.abc import Mapping
    from datetime import datetime


class DeviceKind(StrEnum):
    """The role of a device in the Access chain."""

    INTERCOM = "intercom"
    VIEWER = "viewer"
    HUB = "hub"
    UNKNOWN = "unknown"


_KIND_BY_TYPE = {
    "UA-G3-Intercom": DeviceKind.INTERCOM,
    "UA-Int-Viewer": DeviceKind.VIEWER,
    "UA-Hub-Door-Mini": DeviceKind.HUB,
}


def parse_yes_no(value: object) -> bool:
    """Parse the API's setting strings and real booleans.

    Controllers send ``"yes"``/``"no"``; the API reference's tables say
    ``"true"``/``"false"``, so both are read.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.lower() in {"yes", "no", "true", "false"}:
        return value.lower() in {"yes", "true"}
    msg = f"Expected yes/no, got {value!r}"
    raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class Device:
    """One device from ``GET /devices``."""

    id: str
    name: str
    alias: str | None
    model: str | None
    kind: DeviceKind
    location_id: str | None
    is_online: bool
    capabilities: frozenset[str]

    @property
    def display_name(self) -> str:
        """The alias set on the controller, else the device name, else the id."""
        return self.alias or self.name or self.id

    @classmethod
    def from_api(cls, raw: Mapping[str, Any]) -> Device:
        """Build from one API object; missing fields get safe defaults."""
        model = str_or_none(raw.get("type"))
        capabilities = raw.get("capabilities")
        return cls(
            id=str(raw["id"]),
            name=str_or_none(raw.get("name")) or "",
            alias=str_or_none(raw.get("alias")),
            model=model,
            kind=_KIND_BY_TYPE.get(model or "", DeviceKind.UNKNOWN),
            location_id=str_or_none(raw.get("location_id")),
            is_online=raw.get("is_online") is True,
            capabilities=frozenset(c for c in capabilities or () if isinstance(c, str)),
        )


@dataclass(frozen=True, slots=True)
class Door:
    """One Door from ``GET /doors``."""

    id: str
    name: str
    lock_relay_status: str | None
    position_status: str | None
    thumbnail_path: str | None
    thumbnail_updated_at: datetime | None

    @property
    def is_locked(self) -> bool | None:
        """Whether the lock relay is locked; ``None`` when unknown."""
        if self.lock_relay_status is None:
            return None
        return self.lock_relay_status == "lock"

    @property
    def is_open(self) -> bool | None:
        """Whether the door position sensor reports open; ``None`` when unknown."""
        if self.position_status is None:
            return None
        return self.position_status == "open"

    @classmethod
    def from_api(cls, raw: Mapping[str, Any]) -> Door:
        """Build from one API object; missing fields get safe defaults."""
        extras = raw.get("extras")
        if not isinstance(extras, dict):
            extras = {}
        thumbnail = extras.get("door_thumbnail")
        return cls(
            id=str(raw["id"]),
            name=str_or_none(raw.get("name")) or str(raw["id"]),
            lock_relay_status=str_or_none(raw.get("door_lock_relay_status")),
            position_status=str_or_none(raw.get("door_position_status")),
            thumbnail_path=str_or_none(thumbnail),
            thumbnail_updated_at=from_seconds(extras.get("door_thumbnail_last_update")),
        )


def _objects_with_id(items: object) -> list[Mapping[str, Any]]:
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict) and "id" in item]


@dataclass(frozen=True, slots=True)
class Topology:
    """The Access chain: Intercoms, Hubs, Intercom Viewers and Doors.

    Doors join their Intercom and Hub through ``location_id`` (a device's
    ``location_id`` is the id of the Door it is mounted at).
    """

    intercoms: tuple[Device, ...]
    viewers: tuple[Device, ...]
    hubs: tuple[Device, ...]
    unknown_devices: tuple[Device, ...]
    doors: tuple[Door, ...]

    @classmethod
    def from_api(cls, devices: object, doors: object) -> Topology:
        """Build from the ``data`` of ``GET /devices`` and ``GET /doors``.

        ``/devices`` returns one inner list per location; a flat list works too.
        """
        flat: list[object] = []
        for item in devices if isinstance(devices, list) else []:
            flat.extend(item if isinstance(item, list) else [item])
        parsed = [Device.from_api(raw) for raw in _objects_with_id(flat)]

        def of(kind: DeviceKind) -> tuple[Device, ...]:
            return tuple(d for d in parsed if d.kind is kind)

        return cls(
            intercoms=of(DeviceKind.INTERCOM),
            viewers=of(DeviceKind.VIEWER),
            hubs=of(DeviceKind.HUB),
            unknown_devices=of(DeviceKind.UNKNOWN),
            doors=tuple(Door.from_api(raw) for raw in _objects_with_id(doors)),
        )

    @property
    def devices(self) -> tuple[Device, ...]:
        """Every device, including unknown types."""
        return (*self.intercoms, *self.viewers, *self.hubs, *self.unknown_devices)

    def device(self, device_id: str | None) -> Device | None:
        """Return the device with this id."""
        return next((d for d in self.devices if d.id == device_id), None)

    def door(self, door_id: str | None) -> Door | None:
        """Return the Door with this id."""
        return next((d for d in self.doors if d.id == door_id), None)

    def with_online(self, device_id: str, *, is_online: bool) -> Topology:
        """Return a copy with one device's online state changed.

        Unknown ids return the Topology unchanged (the same object).
        """

        def update(devices: tuple[Device, ...]) -> tuple[Device, ...]:
            return tuple(
                replace(d, is_online=is_online) if d.id == device_id else d
                for d in devices
            )

        if all(d.id != device_id or d.is_online is is_online for d in self.devices):
            return self
        return replace(
            self,
            intercoms=update(self.intercoms),
            viewers=update(self.viewers),
            hubs=update(self.hubs),
            unknown_devices=update(self.unknown_devices),
        )

    def with_door_state(
        self,
        door_id: str,
        *,
        is_locked: bool | None = None,
        is_open: bool | None = None,
    ) -> Topology:
        """Return a copy with a Door's pushed lock or position state applied.

        ``None`` leaves a field as it is. An unknown id or no change returns
        the Topology unchanged (the same object).
        """
        door = self.door(door_id)
        if door is None:
            return self
        updated = replace(
            door,
            lock_relay_status=door.lock_relay_status
            if is_locked is None
            else ("lock" if is_locked else "unlock"),
            position_status=door.position_status
            if is_open is None
            else ("open" if is_open else "close"),
        )
        if updated == door:
            return self
        return replace(
            self, doors=tuple(updated if d is door else d for d in self.doors)
        )

    def doors_of(self, device: Device) -> tuple[Door, ...]:
        """Return the Doors a device is mounted at."""
        return tuple(door for door in self.doors if door.id == device.location_id)

    def devices_at(self, door: Door) -> tuple[Device, ...]:
        """Return every device mounted at a Door, including unknown types."""
        return tuple(
            device
            for device in (*self.intercoms, *self.hubs, *self.unknown_devices)
            if device.location_id == door.id
        )

    def intercom_of(self, door: Door) -> Device | None:
        """Return the Intercom mounted at a Door, if any."""
        return next((i for i in self.intercoms if i.location_id == door.id), None)
