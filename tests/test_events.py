import json
from typing import Any

import pytest

from unifi_access_intercom import (
    AccessEvent,
    DeviceUpdate,
    LocationUpdate,
    LogAdded,
    RemoteUnlock,
    RemoteView,
    RemoteViewChange,
    SettingUpdate,
    parse_event,
)

from .conftest import FIXTURES

FRAMES: dict[str, str] = {
    json.loads(line)["event"]: line
    for line in (FIXTURES / "ws_frames.jsonl").read_text().splitlines()
}


def frame(name: str) -> str:
    return FRAMES[name]


def test_device_update() -> None:
    event = parse_event(frame("access.data.device.update"))
    assert isinstance(event, DeviceUpdate)
    assert event.name == "access.data.device.update"
    assert event.device_id == "intercom0000000000000ccf2"
    assert event.is_online is True
    assert event.device_name == "UA G3 Intercom ccf2"
    assert event.alias == "Front Door"
    assert event.location_id == "door000000000000000947d"
    assert event.data["extensions"][0]["extension_name"] == "intercom_pair"


def test_device_update_firmware() -> None:
    def firmware(value: object) -> str | None:
        raw = {"event": "access.data.v2.device.update", "data": {"firmware": value}}
        event = parse_event(json.dumps(raw))
        assert isinstance(event, DeviceUpdate)
        return event.firmware

    assert firmware("v1.12.17.0") == "1.12.17"
    assert firmware(None) is None


def test_lock_rule_state_changes_with_the_rule() -> None:
    def state(value: object) -> str | None:
        raw = {"event": "access.data.v2.location.update", "data": {"state": value}}
        event = parse_event(json.dumps(raw))
        assert isinstance(event, LocationUpdate)
        return event.lock_rule_state

    none = state({"lock": "locked"})
    held = state({"lock": "locked", "remain_lock": {"type": "lock", "until": 0}})
    assert none is not None
    assert held is not None
    assert none != held
    assert state({"lock": "unlocked"}) == none
    # Frames without the lock say nothing about its rule.
    assert state({"dps": "open"}) is None
    assert state(None) is None


@pytest.mark.parametrize(
    ("log_type", "log_id", "expected"),
    [
        ("access.door.unlock", "1", False),
        # An opening, as the controller sends it.
        ("access.door.unlock", "", False),
        ("access.door.unlock", None, False),
        ("access.device.upgrade", "", False),
    ],
)
def test_maybe_missed_ring(
    log_type: str,
    log_id: str | None,
    expected: bool,  # noqa: FBT001
) -> None:
    hit = {"_id": log_id, "_source": {"event": {"type": log_type}}}
    event = parse_event(json.dumps({"event": "access.logs.add", "data": hit}))
    assert isinstance(event, LogAdded)
    assert event.maybe_missed_ring is expected


def test_missed_ring_is_hinted_at() -> None:
    entry = {"type": "access.door.unlock", "result": "BLOCKED"}
    entry["log_key"] = "access.doorbell.missed.from_door_to_viewer"
    hit = {"_id": "1", "_source": {"event": entry}}
    event = parse_event(json.dumps({"event": "access.logs.add", "data": hit}))
    assert isinstance(event, LogAdded)
    assert event.maybe_missed_ring


def test_v2_device_update() -> None:
    event = parse_event(frame("access.data.v2.device.update"))
    assert isinstance(event, DeviceUpdate)
    # v2: the id is in data, event_object_id is something else.
    assert event.device_id == "viewer0000000000000059dc"
    assert event.is_online is False
    assert event.alias == "Viewer B"


@pytest.mark.parametrize(
    "name", ["access.data.location.update", "access.data.v2.location.update"]
)
def test_location_update(name: str) -> None:
    event = parse_event(frame(name))
    assert isinstance(event, LocationUpdate)
    assert event.location_id == "door000000000000000947d"
    assert event.location_name == "Front Door"


def test_location_update_thumbnail() -> None:
    event = parse_event(frame("access.data.location.update"))
    assert isinstance(event, LocationUpdate)
    assert event.thumbnail_path is not None
    assert event.thumbnail_path.startswith("/preview/")
    v2 = parse_event(frame("access.data.v2.location.update"))
    assert isinstance(v2, LocationUpdate)
    assert v2.thumbnail_path is not None
    assert v2.thumbnail_path.endswith("1766300060.jpg")


def test_setting_update() -> None:
    event = parse_event(frame("access.data.setting.update"))
    assert isinstance(event, SettingUpdate)
    assert event.data["pin_code_length"] == 6


def test_remote_unlock() -> None:
    event = parse_event(frame("access.data.device.remote_unlock"))
    assert isinstance(event, RemoteUnlock)
    assert event.door_id == "door000000000000000947d"


def test_log_added() -> None:
    event = parse_event(frame("access.logs.add"))
    assert isinstance(event, LogAdded)
    assert event.log_type == "access.door.unlock"


def test_remote_view_pair() -> None:
    view = parse_event(frame("access.remote_view"))
    change = parse_event(frame("access.remote_view.change"))
    assert isinstance(view, RemoteView)
    assert isinstance(change, RemoteViewChange)
    assert view.request_id == change.request_id == "request000000000000000001"
    assert change.reason_code == 400


def test_unknown_event_passes_through_raw() -> None:
    event = parse_event(frame("access.base.info"))
    assert type(event) is AccessEvent
    assert event.name == "access.base.info"
    assert event.data == {"top_log_count": 3}
    assert event.raw["event"] == "access.base.info"


@pytest.mark.parametrize("text", ["Hello", "  Hello\n", "not json", "[1, 2]", "{}"])
def test_ignores_heartbeat_and_garbage(text: str) -> None:
    assert parse_event(text) is None


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("access.data.device.update", {}),
        ("access.data.device.update", {"online": "yes"}),
        ("access.data.v2.location.update", {"extras": "x"}),
        ("access.logs.add", {"_source": None}),
        ("access.logs.add", {"_source": {"event": None}}),
        ("access.remote_view.change", {"reason_code": "400"}),
        ("access.remote_view", None),
        ("access.data.device.remote_unlock", {}),
    ],
)
def test_tolerates_missing_fields(name: str, data: Any) -> None:
    event = parse_event(json.dumps({"event": name, "data": data}))
    assert event is not None
    assert event.name == name


def test_missing_fields_default_to_none() -> None:
    device = parse_event(json.dumps({"event": "access.data.device.update"}))
    assert isinstance(device, DeviceUpdate)
    assert device.device_id is None
    assert device.is_online is None
    assert device.device_name is device.alias is device.location_id is None
    assert device.data == {}
    change = parse_event(
        json.dumps({"event": "access.remote_view.change", "data": {"reason_code": "x"}})
    )
    assert isinstance(change, RemoteViewChange)
    assert change.reason_code is None
    assert change.request_id is None


def test_ids_never_come_from_event_object_id() -> None:
    for name in (
        "access.data.v2.device.update",
        "access.data.v2.location.update",
        "access.data.device.remote_unlock",
    ):
        event = parse_event(
            json.dumps({"event": name, "event_object_id": "other", "data": {}})
        )
        assert event is not None
        assert event.object_id == "other"
        assert "other" not in {
            getattr(event, a, None) for a in ("device_id", "location_id", "door_id")
        }


def test_v1_online_flag() -> None:
    event = parse_event(
        json.dumps(
            {
                "event": "access.data.device.update",
                "data": {"unique_id": "a", "is_online": False},
            }
        )
    )
    assert isinstance(event, DeviceUpdate)
    assert event.is_online is False
