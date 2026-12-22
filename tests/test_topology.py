import copy
from datetime import UTC, datetime
from typing import Any

import pytest

from unifi_access_intercom import (
    DeviceKind,
    Topology,
    UnifiAccessApiError,
    parse_yes_no,
)

from .conftest import FakeSession, load, make

INTERCOM = "intercom0000000000000ccf2"
DOOR = "door000000000000000947d"


def devices() -> Any:
    return copy.deepcopy(load("devices.json"))["data"]


def doors() -> Any:
    return copy.deepcopy(load("doors.json"))["data"]


def test_parses_recorded_access_chain() -> None:
    topology = Topology.from_api(devices(), doors())

    (intercom,) = topology.intercoms
    assert intercom.id == INTERCOM
    assert intercom.kind is DeviceKind.INTERCOM
    assert intercom.model == "UA-G3-Intercom"
    assert intercom.display_name == "Front Door"
    assert intercom.is_online is True
    assert "pin_code" in intercom.capabilities

    assert [hub.kind for hub in topology.hubs] == [DeviceKind.HUB]
    assert {v.id: v.is_online for v in topology.viewers} == {
        "viewer000000000000005a13": True,
        "viewer0000000000000059dc": False,
    }
    assert topology.unknown_devices == ()

    (door,) = topology.doors
    assert door.id == DOOR
    assert door.name == "Front Door"
    assert door.is_locked is True
    assert door.is_open is True
    assert door.thumbnail_path is not None
    assert door.thumbnail_path.startswith("/preview/")
    assert door.thumbnail_updated_at == datetime(2025, 12, 21, 6, 53, 20, tzinfo=UTC)


def test_joins_door_to_intercom_and_hub_by_location() -> None:
    topology = Topology.from_api(devices(), doors())
    (intercom,) = topology.intercoms
    (door,) = topology.doors
    assert topology.doors_of(intercom) == (door,)
    assert topology.intercom_of(door) == intercom
    assert topology.doors_of(topology.viewers[0]) == ()


def test_tolerates_unknown_device_types_and_missing_fields() -> None:
    raw = devices()
    raw.append([{"id": "reader1", "type": "UA-Reader-Lite", "name": "Reader"}])
    raw.append([{"id": "bare"}])
    topology = Topology.from_api(raw, doors())
    assert [d.id for d in topology.unknown_devices] == ["reader1", "bare"]
    bare = topology.unknown_devices[1]
    assert bare.kind is DeviceKind.UNKNOWN
    assert bare.display_name == "bare"
    assert bare.is_online is False
    assert bare.location_id is None


def test_accepts_flat_device_list() -> None:
    flat = [device for group in devices() for device in group]
    assert len(Topology.from_api(flat, doors()).viewers) == 2


def test_skips_entries_without_id_and_non_objects() -> None:
    topology = Topology.from_api(
        [[{"type": "UA-Int-Viewer"}, "junk"]], [{"name": "x"}, 3]
    )
    assert topology.viewers == ()
    assert topology.doors == ()


def test_door_states_unknown_and_unlocked() -> None:
    raw = doors()
    raw[0].update(
        door_lock_relay_status="unlock", door_position_status="close", extras=None
    )
    (door,) = Topology.from_api([], raw).doors
    assert door.is_locked is False
    assert door.is_open is False
    assert door.thumbnail_path is None
    assert door.thumbnail_updated_at is None
    raw[0].update(door_lock_relay_status=None, door_position_status=None)
    (door,) = Topology.from_api([], raw).doors
    assert door.is_locked is None
    assert door.is_open is None
    assert Topology.from_api([], raw).intercom_of(door) is None


async def test_client_fetches_topology() -> None:
    session = FakeSession(
        {
            ("GET", "/devices"): (200, load("devices.json")),
            ("GET", "/doors"): (200, load("doors.json")),
        }
    )
    topology = await make(session).get_topology()
    assert [i.id for i in topology.intercoms] == [INTERCOM]
    assert [d.id for d in topology.doors] == [DOOR]


async def test_client_topology_error() -> None:
    session = FakeSession({("GET", "/doors"): (200, {"code": "CODE_SYSTEM_ERROR"})})
    with pytest.raises(UnifiAccessApiError):
        await make(session).get_topology()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("yes", True),
        ("no", False),
        ("YES", True),
        ("true", True),
        ("false", False),
        (True, True),
        (False, False),
    ],
)
def test_parse_yes_no(value: object, expected: bool) -> None:  # noqa: FBT001
    assert parse_yes_no(value) is expected


@pytest.mark.parametrize("value", ["maybe", None, 1])
def test_parse_yes_no_rejects(value: object) -> None:
    with pytest.raises(ValueError, match="yes/no"):
        parse_yes_no(value)


def test_non_list_payloads_give_empty_topology() -> None:
    topology = Topology.from_api(None, {"unexpected": "object"})
    assert topology.intercoms == ()
    assert topology.doors == ()


def test_devices_at_door_includes_unknown_types() -> None:
    raw = devices()
    raw.append([{"id": "uahub", "type": "UA-Hub", "location_id": DOOR}])
    topology = Topology.from_api(raw, doors())
    (door,) = topology.doors
    assert [d.id for d in topology.devices_at(door)] == [
        INTERCOM,
        "hub00000000000000004bd9",
        "uahub",
    ]


def test_with_online_changes_one_device() -> None:
    topology = Topology.from_api(devices(), doors())
    viewer = "viewer0000000000000059dc"
    updated = topology.with_online(viewer, is_online=True)
    assert {v.id: v.is_online for v in updated.viewers} == {
        "viewer000000000000005a13": True,
        viewer: True,
    }
    assert updated.intercoms == topology.intercoms
    assert updated.doors == topology.doors
    hub = topology.hubs[0].id
    assert topology.with_online(hub, is_online=False).hubs[0].is_online is False


def test_with_online_unchanged_returns_same_topology() -> None:
    topology = Topology.from_api(devices(), doors())
    assert topology.with_online("unknown", is_online=True) is topology
    assert topology.with_online(INTERCOM, is_online=True) is topology


def test_lookups_by_id() -> None:
    topology = Topology.from_api(devices(), doors())
    device = topology.device(INTERCOM)
    assert device in topology.intercoms
    assert len(topology.devices) == len({d.id for d in topology.devices})
    assert topology.devices[0] is device
    assert topology.device("nobody") is None
    assert topology.device(None) is None
    assert topology.door(DOOR) is topology.doors[0]
    assert topology.door("nowhere") is None
