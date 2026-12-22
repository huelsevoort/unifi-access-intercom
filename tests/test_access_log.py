"""Door access entries from ``access.logs.add`` and the system log."""

import json
from typing import Any

import pytest

from unifi_access_intercom import (
    AccessMethod,
    AccessResult,
    LogAdded,
    parse_access_log,
    parse_event,
)

from .conftest import FIXTURES

DOOR = "door000000000000000947d"
# The controller leaves the entry's id empty in these frames.
FRAMES = dict(
    zip(
        ("viewer", "app", "pin", "touch", "missed"),
        (FIXTURES / "ws_access_logs.jsonl").read_text().splitlines(),
        strict=True,
    )
)


def frame(name: str) -> LogAdded:
    event = parse_event(FRAMES[name])
    assert isinstance(event, LogAdded)
    return event


@pytest.mark.parametrize(
    ("name", "method", "actor_type"),
    [
        ("viewer", AccessMethod.VIEWER, "intercom"),
        ("app", AccessMethod.APP, "user"),
        ("pin", AccessMethod.PIN, "visitor"),
        ("touch", AccessMethod.TOUCH_PASS, "user"),
    ],
)
def test_recorded_unlocks(name: str, method: AccessMethod, actor_type: str) -> None:
    event = frame(name)
    access = event.access
    assert access is not None
    assert access.log_id is None
    assert not event.maybe_missed_ring
    assert access.door_id == DOOR
    assert access.method is method
    assert access.result is AccessResult.GRANTED
    assert access.actor_type == actor_type


def test_capture_and_published() -> None:
    pin = frame("pin").access
    assert pin is not None
    assert pin.capture_id == "capture0000000000000002"
    assert pin.credential_provider == "PIN_CODE"
    assert pin.actor_name == "Guest One"
    viewer = frame("viewer").access
    assert viewer is not None
    assert viewer.published is not None
    assert viewer.capture_id is None


def test_missed_ring_is_not_access() -> None:
    event = frame("missed")
    assert event.log_type == "access.door.unlock"
    assert event.access is None


@pytest.mark.parametrize(
    ("provider", "actor", "method"),
    [
        ("NFC", "user", AccessMethod.NFC),
        ("QR_CODE", "visitor", AccessMethod.QR),
        ("FACE", "user", AccessMethod.FACE),
        # Seen live on Access 4.3.26.
        ("WALLET_NFC_IPHONE", "user", AccessMethod.TOUCH_PASS),
        ("WALLET_NFC_IWATCH", "user", AccessMethod.TOUCH_PASS),
        ("WALLET_NFC_APPLE", "user", AccessMethod.TOUCH_PASS),
        ("REMOTE_THROUGH_UAH", "viewer", AccessMethod.VIEWER),
        ("REMOTE_THROUGH_UAH", "api", AccessMethod.REMOTE),
        ("REMOTE_THROUGH_UAH", None, AccessMethod.REMOTE),
        ("SOMETHING_NEW", "user", AccessMethod.OTHER),
        (None, None, AccessMethod.OTHER),
    ],
)
def test_method_mapping(
    provider: str | None, actor: str | None, method: AccessMethod
) -> None:
    hit: dict[str, Any] = {
        "_id": "x",
        "_source": {
            "event": {"type": "access.door.unlock", "result": "BLOCKED"},
            "actor": {"type": actor},
            "authentication": {"credential_provider": provider},
        },
    }
    access = parse_access_log(hit)
    assert access is not None
    assert access.method is method
    assert access.result is AccessResult.BLOCKED
    assert access.door_id is None


@pytest.mark.parametrize(
    "hit",
    [
        None,
        {},
        {"_id": "x", "_source": {"event": {"type": "access.remotecall.request"}}},
        {"_source": {"event": {"type": "access.device.upgrade"}}},
    ],
)
def test_not_access(hit: Any) -> None:
    assert parse_access_log(hit) is None


def test_system_log_entry_has_its_id() -> None:
    hit = {"_id": "l1", "_source": {"event": {"type": "access.door.unlock"}}}
    access = parse_access_log(hit)
    assert access is not None
    assert access.log_id == "l1"


def test_odd_fields() -> None:
    access = parse_access_log(
        {
            "_id": "x",
            "_source": {
                "event": {"type": "access.door.unlock", "result": 1, "published": "x"},
                "target": [
                    None,
                    {"type": "door", "id": "d1"},
                    {"type": "door", "id": "d2"},
                ],
            },
        }
    )
    assert access is not None
    assert access.result is AccessResult.UNKNOWN
    assert access.published is None
    assert access.door_id == "d1"


def test_log_added_without_unlock_has_no_access() -> None:
    event = parse_event(json.dumps({"event": "access.logs.add", "data": {}}))
    assert isinstance(event, LogAdded)
    assert event.access is None


def test_incomplete_scan_is_blocked() -> None:
    hit: dict[str, Any] = {
        "_id": "x",
        "_source": {
            "event": {"type": "access.door.unlock", "result": "INCOMPLETE"},
            "actor": {"type": "user"},
            "authentication": {"credential_provider": "WALLET_NFC_APPLE"},
        },
    }
    access = parse_access_log(hit)
    assert access is not None
    assert access.result is AccessResult.BLOCKED
    assert access.method is AccessMethod.TOUCH_PASS
