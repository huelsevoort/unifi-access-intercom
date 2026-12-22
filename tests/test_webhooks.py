"""Controller webhooks: endpoint CRUD, signature check and delivery parsing."""

import copy
import hashlib
import hmac
import json
from datetime import UTC, datetime
from typing import Any

import pytest

from unifi_access_intercom import (
    RING_WEBHOOK_EVENTS,
    DoorbellCompleted,
    DoorbellIncoming,
    DoorUnlockDelivery,
    RingOutcome,
    UnifiAccessApiError,
    WebhookDelivery,
    WebhookEndpoint,
    WebhookSignatureError,
    read_delivery,
)

from .conftest import FakeSession, load, make

SECRET = "0123456789abcdef"  # noqa: S105
URL = "http://ha.local:8123/api/webhook/abc"
ENDPOINT = {
    "id": "endpoint-0001",
    "name": "Home Assistant",
    "endpoint": URL,
    "events": list(RING_WEBHOOK_EVENTS),
    "headers": {},
    "secret": SECRET,
}


def delivery(name: str) -> dict[str, Any]:
    raw: dict[str, Any] = copy.deepcopy(load("webhook_deliveries.json"))[name]
    return raw


def sign(body: bytes, t: int, secret: str = SECRET) -> str:
    mac = hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256)
    return f"t={t},v1={mac.hexdigest()}"


def read(body: bytes) -> WebhookDelivery | None:
    return read_delivery(SECRET, sign(body, 1000), body, now=1001)


async def test_list_endpoints() -> None:
    session = FakeSession(
        default=(200, {"code": "SUCCESS", "data": [ENDPOINT, {"x": 1}, None]})
    )
    (endpoint,) = await make(session).list_webhooks()
    assert endpoint == WebhookEndpoint(
        id="endpoint-0001",
        name="Home Assistant",
        endpoint=URL,
        events=RING_WEBHOOK_EVENTS,
        secret=SECRET,
    )
    assert session.calls[0][:2] == (
        "GET",
        "https://console.local:12445/api/v1/developer/webhooks/endpoints",
    )


async def test_list_endpoints_odd_data() -> None:
    session = FakeSession(default=(200, {"code": "SUCCESS", "data": None}))
    assert await make(session).list_webhooks() == []


async def test_create_endpoint() -> None:
    session = FakeSession(default=(200, {"code": "SUCCESS", "data": ENDPOINT}))
    endpoint = await make(session).create_webhook("Home Assistant", URL)
    assert endpoint.id == "endpoint-0001"
    assert endpoint.secret == SECRET
    method, url, kwargs = session.calls[0]
    assert method == "POST"
    assert url.endswith("/webhooks/endpoints")
    assert kwargs["json"] == {
        "name": "Home Assistant",
        "endpoint": URL,
        "events": list(RING_WEBHOOK_EVENTS),
    }


async def test_update_endpoint() -> None:
    session = FakeSession(default=(200, {"code": "SUCCESS", "data": ENDPOINT}))
    endpoint = await make(session).update_webhook(
        "endpoint-0001", "Home Assistant", URL, events=("access.door.unlock",)
    )
    assert endpoint.name == "Home Assistant"
    method, url, kwargs = session.calls[0]
    assert method == "PUT"
    assert url.endswith("/webhooks/endpoints/endpoint-0001")
    assert kwargs["json"]["events"] == ["access.door.unlock"]


async def test_update_endpoint_without_data_returns_request() -> None:
    session = FakeSession(default=(200, {"code": "SUCCESS", "data": None}))
    endpoint = await make(session).update_webhook("endpoint-0001", "HA", URL)
    assert endpoint == WebhookEndpoint(
        id="endpoint-0001",
        name="HA",
        endpoint=URL,
        events=RING_WEBHOOK_EVENTS,
        secret=None,
    )


async def test_delete_endpoint() -> None:
    session = FakeSession(default=(200, {"code": "SUCCESS", "data": None}))
    await make(session).delete_webhook("endpoint-0001")
    method, url, _ = session.calls[0]
    assert method == "DELETE"
    assert url.endswith("/webhooks/endpoints/endpoint-0001")


def test_signed_delivery_tells_when_it_was_sent() -> None:
    event = read(json.dumps(delivery("incoming")).encode())
    assert event is not None
    assert event.sent_at == datetime.fromtimestamp(1000, UTC)


@pytest.mark.parametrize(
    "header",
    [
        None,
        "",
        "garbage",
        "t=abc,v1=00",
        "t=\u00b2,v1=00",
        "t=1000",
        "v1=00",
        "t=1000,v1=\u00e9",
        "t=1000,v1=\udce9",
        "t=99999999999999999999,v1=00",
        "t=" + "9" * 5000 + ",v1=00",
    ],
)
def test_signature_malformed(header: str | None) -> None:
    with pytest.raises(WebhookSignatureError):
        read_delivery(SECRET, header, b"{}", now=1000)


@pytest.mark.parametrize(
    ("header", "body", "now"),
    [
        (sign(b"{}", 1000, "other"), b"{}", 1000),
        (sign(b"{}", 1000), b"[]", 1000),
        (sign(b"{}", 1000), b"{}", 1000 + 301),
        (sign(b"{}", 1000), b"{}", 1000 - 301),
        # Without ``now``, today counts.
        (sign(b"{}", 1000), b"{}", None),
    ],
)
def test_signature_wrong_secret_body_or_time(
    header: str, body: bytes, now: float | None
) -> None:
    with pytest.raises(WebhookSignatureError):
        read_delivery(SECRET, header, body, now=now)


def test_signature_any_of_several_v1() -> None:
    body = b'{"event": "x"}'
    good = sign(body, 1000).split(",")[1]
    header = f"t=1000, v1=00,{good}"
    assert read_delivery(SECRET, header, body, now=1000) is not None


def test_delivery_names_the_firmware() -> None:
    raw = delivery("incoming")
    event = read(json.dumps(raw).encode())
    assert event is not None
    assert event.firmware == "1.12.16"
    del raw["data"]["device"]["firmware"]
    event = read(json.dumps(raw).encode())
    assert event is not None
    assert event.firmware is None


def test_parse_incoming() -> None:
    event = read(json.dumps(delivery("incoming")).encode())
    assert isinstance(event, DoorbellIncoming)
    assert event.request_id == "request000000000000000001"
    assert event.call_target_id == "directory00000000000000a1"
    assert event.call_target_name == "Entry A"
    assert event.device_id == "intercom0000000000000ccf2"
    assert event.door_id == "door000000000000000947d"
    assert event.capture_path is not None
    assert event.capture_path.startswith("/preview/")


@pytest.mark.parametrize(
    ("name", "outcome"),
    [
        ("completed_missed", RingOutcome.MISSED),
        ("completed_answered", RingOutcome.ANSWERED),
        ("completed_unknown", RingOutcome.ENDED),
    ],
)
def test_parse_completed(name: str, outcome: RingOutcome) -> None:
    event = read(json.dumps(delivery(name)).encode())
    assert isinstance(event, DoorbellCompleted)
    assert event.request_id == "request000000000000000001"
    assert event.outcome is outcome


def test_parse_door_unlock() -> None:
    event = read(json.dumps(delivery("door_unlock")).encode())
    assert isinstance(event, DoorUnlockDelivery)
    assert event.door_id == "door000000000000000947d"
    assert event.actor_type == "viewer"
    assert event.actor_id == "viewer000000000000005a13"
    assert event.authentication_type == "REMOTE_THROUGH_UAH"
    assert event.result == "Access Granted"


def test_parse_unknown_event_passes_through() -> None:
    event = read(b'{"event": "access.visitor.status.changed", "data": {}}')
    assert type(event) is WebhookDelivery
    assert event.name == "access.visitor.status.changed"


@pytest.mark.parametrize(
    "body", [b"not json", b"[]", b"{}", b'{"event": 1}', b"\xff\xfe"]
)
def test_parse_junk(body: bytes) -> None:
    assert read(body) is None


def test_parse_tolerates_missing_fields() -> None:
    incoming = read(b'{"event": "access.doorbell.incoming", "data": null}')
    assert isinstance(incoming, DoorbellIncoming)
    assert incoming.request_id is None
    assert incoming.call_target_name is None
    completed = read(
        b'{"event": "access.doorbell.completed",'
        b' "data": {"object": {"reason_code": "x"}}}'
    )
    assert isinstance(completed, DoorbellCompleted)
    assert completed.reason_code is None
    assert completed.outcome is RingOutcome.ENDED
    unlock = read(b'{"event": "access.door.unlock", "data": {"actor": 1}}')
    assert isinstance(unlock, DoorUnlockDelivery)
    assert unlock.actor_type is None


@pytest.mark.parametrize("data", [None, {}, []])
async def test_create_endpoint_without_answer(data: object) -> None:
    session = FakeSession(default=(200, {"code": "SUCCESS", "data": data}))
    with pytest.raises(UnifiAccessApiError):
        await make(session).create_webhook("Home Assistant", URL)
