"""Visitors with PIN or QR code, and the Intercom's access methods."""

import json
from datetime import UTC, datetime

import pytest

from unifi_access_intercom import (
    AccessMethods,
    DeviceUpdate,
    UnifiAccessApiError,
    Visitor,
    parse_event,
)

from .conftest import FakeSession, make

DOOR = "door000000000000000947d"
INTERCOM = "intercom0000000000000ccf2"
START = datetime(2026, 12, 22, 9, tzinfo=UTC)
END = datetime(2026, 12, 22, 17, tzinfo=UTC)
VISITOR = {
    "id": "visitor0000000000000001",
    "first_name": "Guest",
    "last_name": "One",
    "status": 1,
    "start_time": int(START.timestamp()),
    "end_time": int(END.timestamp()),
}


def ok(data: object) -> tuple[int, object]:
    return (200, {"code": "SUCCESS", "data": data})


async def test_create_visitor() -> None:
    session = FakeSession(default=ok(VISITOR))
    visitor = await make(session).create_visitor(
        "Guest", "One", start=START, end=END, door_ids=[DOOR]
    )
    assert visitor == Visitor(id="visitor0000000000000001", status=1)
    method, url, kwargs = session.calls[0]
    assert (method, url.rsplit("/developer", 1)[1]) == ("POST", "/visitors")
    assert kwargs["json"] == {
        "first_name": "Guest",
        "last_name": "One",
        "start_time": int(START.timestamp()),
        "end_time": int(END.timestamp()),
        "visit_reason": "Others",
        "resources": [{"id": DOOR, "type": "door"}],
    }


async def test_create_visitor_rejects_bad_window_and_odd_answer() -> None:
    session = FakeSession(default=ok(VISITOR))
    with pytest.raises(ValueError, match="end"):
        await make(session).create_visitor("G", "O", start=END, end=START, door_ids=[])
    assert session.calls == []
    odd = FakeSession(default=ok({"no": "id"}))
    with pytest.raises(UnifiAccessApiError):
        await make(odd).create_visitor("G", "O", start=START, end=END, door_ids=[])


async def test_pin_generate_and_assign() -> None:
    session = FakeSession(
        {("POST", "/credentials/pin_codes"): ok("4711")}, default=ok(None)
    )
    client = make(session)
    pin = await client.generate_pin()
    assert pin == "4711"
    await client.assign_pin("v1", pin)
    method, url, kwargs = session.calls[1]
    assert (method, url.rsplit("/developer", 1)[1]) == ("PUT", "/visitors/v1/pin_codes")
    assert kwargs["json"] == {"pin_code": "4711"}


@pytest.mark.parametrize("data", [None, 4711, ""])
async def test_generate_pin_odd_answer(data: object) -> None:
    session = FakeSession(default=ok(data))
    if data == 4711:
        assert await make(session).generate_pin() == "4711"
        return
    with pytest.raises(UnifiAccessApiError):
        await make(session).generate_pin()


async def test_qr_assign_and_download() -> None:
    png = b"\x89PNG\r\n\x1a\nqr"
    session = FakeSession(
        {("GET", "/credentials/qr_codes/download/v1"): (200, png)},
        default=ok(None),
    )
    client = make(session)
    await client.assign_qr("v1")
    assert session.calls[0][:2] == (
        "PUT",
        "https://console.local:12445/api/v1/developer/visitors/v1/qr_codes",
    )
    assert await client.download_qr("v1") == png


async def test_qr_download_error_envelope_raises() -> None:
    session = FakeSession(default=(200, {"code": "CODE_NOT_EXISTS", "msg": "x"}))
    with pytest.raises(UnifiAccessApiError):
        await make(session).download_qr("v1")


async def test_cancel_and_delete() -> None:
    session = FakeSession(default=ok(None))
    client = make(session)
    await client.cancel_visitor("v1")
    await client.delete_visitor("v1")
    assert [
        (c[0], c[1].rsplit("/developer", 1)[1], c[2].get("params"))
        for c in session.calls
    ] == [
        ("DELETE", "/visitors/v1", None),
        ("DELETE", "/visitors/v1", {"is_force": "true"}),
    ]


async def test_access_methods_from_settings() -> None:
    session = FakeSession(
        default=ok(
            {
                "access_methods": {
                    "pin_code": {"enabled": "no", "pin_code_shuffle": "yes"},
                    "qr_code": {"enabled": "yes"},
                    "touch_pass": {"enabled": "yes"},
                    "nfc": {"enabled": "maybe"},
                }
            }
        )
    )
    methods = await make(session).get_access_methods(INTERCOM)
    assert methods == AccessMethods(
        {"pin_code": False, "qr_code": True, "touch_pass": True}
    )
    assert methods.pin is False
    assert methods.qr is True
    assert session.calls[0][1].endswith(f"/devices/{INTERCOM}/settings")


async def test_access_methods_odd() -> None:
    session = FakeSession(default=ok(None))
    methods = await make(session).get_access_methods(INTERCOM)
    assert methods.pin is None
    assert methods.qr is None


def test_v2_device_update_access_methods() -> None:
    frame = {
        "event": "access.data.v2.device.update",
        "data": {
            "id": INTERCOM,
            "access_method": {
                "pin_code": {"enabled": "yes"},
                "qr_code": False,
                "nfc": "no",
            },
        },
    }
    event = parse_event(json.dumps(frame))
    assert isinstance(event, DeviceUpdate)
    assert event.access_methods == AccessMethods(
        {"pin_code": True, "qr_code": False, "nfc": False}
    )
    plain = parse_event(
        json.dumps({"event": "access.data.v2.device.update", "data": {}})
    )
    assert isinstance(plain, DeviceUpdate)
    assert plain.access_methods is None


async def test_qr_download_success_envelope_without_image_raises() -> None:
    session = FakeSession(default=ok(None))
    with pytest.raises(UnifiAccessApiError, match="No QR code image"):
        await make(session).download_qr("v1")
