"""Door control: unlock and live lock / position state."""

import copy
import json
from typing import Any

import pytest

from unifi_access_intercom import LocationUpdate, Topology, parse_event

from .conftest import FakeSession, load, make

DOOR = "door000000000000000947d"


def topology() -> Topology:
    devices = copy.deepcopy(load("devices.json"))["data"]
    return Topology.from_api(devices, copy.deepcopy(load("doors.json"))["data"])


async def test_unlock_sends_actor() -> None:
    session = FakeSession(default=(200, {"code": "SUCCESS", "data": None}))
    await make(session).unlock_door(DOOR, actor_id="ha", actor_name="Home Assistant")
    method, url, kwargs = session.calls[0]
    assert (method, url.rsplit("/developer", 1)[1]) == ("PUT", f"/doors/{DOOR}/unlock")
    assert kwargs["json"] == {"actor_id": "ha", "actor_name": "Home Assistant"}


async def test_unlock_without_actor_sends_no_body() -> None:
    session = FakeSession(default=(200, {"code": "SUCCESS", "data": None}))
    await make(session).unlock_door(DOOR)
    assert "json" not in session.calls[0][2]


def location(name: str, data: dict[str, Any]) -> LocationUpdate:
    event = parse_event(json.dumps({"event": name, "data": data}))
    assert isinstance(event, LocationUpdate)
    return event


@pytest.mark.parametrize(
    ("state", "locked", "is_open"),
    [
        ({"lock": "locked", "dps": "open"}, True, True),
        ({"lock": "unlocked", "dps": "close"}, False, False),
        ({"lock": "weird"}, None, None),
        ({}, None, None),
        (None, None, None),
    ],
)
def test_v2_location_state(
    state: Any,
    locked: bool | None,  # noqa: FBT001
    is_open: bool | None,  # noqa: FBT001
) -> None:
    event = location("access.data.v2.location.update", {"id": DOOR, "state": state})
    assert event.is_locked is locked
    assert event.is_open is is_open


def test_v1_location_state_from_relay_fields() -> None:
    event = location(
        "access.data.location.update",
        {
            "unique_id": DOOR,
            "door_lock_relay_status": "unlock",
            "door_position_status": "close",
        },
    )
    assert event.is_locked is False
    assert event.is_open is False


def test_with_door_state_changes_only_given_fields() -> None:
    before = topology()
    after = before.with_door_state(DOOR, is_locked=False)
    (door,) = after.doors
    assert door.is_locked is False
    assert door.is_open is True
    after = after.with_door_state(DOOR, is_open=False)
    assert after.doors[0].is_open is False
    assert after.doors[0].is_locked is False


def test_with_door_state_unchanged_returns_same_object() -> None:
    before = topology()
    assert before.with_door_state(DOOR, is_locked=True, is_open=True) is before
    assert before.with_door_state("other", is_locked=False) is before
    assert before.with_door_state(DOOR) is before
