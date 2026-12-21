"""Call target directory: ``extensions[]`` plus names from the system log."""

import copy
import json
from datetime import UTC, datetime
from typing import Any

import pytest

from unifi_access_intercom import (
    CallTarget,
    DeviceUpdate,
    call_target_names,
    parse_call_targets,
    parse_event,
    strip_order_prefix,
)

from .conftest import FIXTURES, FakeSession, load, make

A = "directory00000000000000a1"
B = "directory00000000000000b2"
C = "directory00000000000000c3"
VIEWER_A = "viewer000000000000005a13"
VIEWER_B = "viewer0000000000000059dc"


def intercom_frame() -> dict[str, Any]:
    frame: dict[str, Any] = json.loads(
        (FIXTURES / "ws_intercom_extensions.json").read_text()
    )
    return frame


def test_device_update_parses_call_targets() -> None:
    event = parse_event(json.dumps(intercom_frame()))
    assert isinstance(event, DeviceUpdate)
    assert event.call_targets == (
        CallTarget(id=A, viewer_ids=(VIEWER_A,), has_app_users=False),
        CallTarget(id=B, viewer_ids=(VIEWER_B,), has_app_users=True),
        CallTarget(id=C, viewer_ids=(), has_app_users=True),
    )


def test_device_update_without_extensions_has_none() -> None:
    frame = intercom_frame()
    del frame["data"]["extensions"]
    event = parse_event(json.dumps(frame))
    assert isinstance(event, DeviceUpdate)
    assert event.call_targets is None


@pytest.mark.parametrize(
    "extensions",
    [
        [],
        [None, "x", {"extension_name": "intercom_pair"}],
        [{"extension_name": "intercom_pair", "target_value": ""}],
    ],
)
def test_empty_or_broken_extensions_give_empty_directory(extensions: Any) -> None:
    frame = intercom_frame()
    frame["data"]["extensions"] = extensions
    event = parse_event(json.dumps(frame))
    assert isinstance(event, DeviceUpdate)
    assert event.call_targets == ()


def test_extensions_not_a_list_is_unknown() -> None:
    frame = intercom_frame()
    frame["data"]["extensions"] = {"x": 1}
    event = parse_event(json.dumps(frame))
    assert isinstance(event, DeviceUpdate)
    assert event.call_targets is None


@pytest.mark.parametrize(
    ("raw", "name"),
    [
        ("1 Entry A", "Entry A"),
        ("12  Entry", "Entry"),
        ("Entry 1", "Entry 1"),
        ("1", "1"),
        ("  ", None),
    ],
)
def test_strip_order_prefix(raw: str, name: str | None) -> None:
    assert strip_order_prefix(raw) == name


def test_names_from_logs_newest_wins_and_only_rings() -> None:
    hits = load("system_logs_remotecall.json")["data"]["hits"]
    assert call_target_names(hits) == {A: "Entry A", B: "Entry B"}


def test_names_tolerate_junk() -> None:
    hits: list[Any] = [
        None,
        {"_source": None},
        {"_source": {"event": {"type": "access.remotecall.request"}, "target": None}},
        {
            "_source": {
                "event": {"type": "access.remotecall.request"},
                "target": [None, {"type": "directory"}, {"type": "directory", "id": A}],
            }
        },
    ]
    assert call_target_names(hits) == {}


async def test_get_system_logs_pages_until_short_page(
    caplog: pytest.LogCaptureFixture,
) -> None:
    full = {"code": "SUCCESS", "data": {"hits": [{"_id": str(i)} for i in range(2)]}}
    session = FakeSession(default=(200, full))
    client = make(session)
    since = datetime(2026, 11, 21, tzinfo=UTC)
    until = datetime(2026, 12, 21, tzinfo=UTC)
    hits = await client.get_system_logs(
        since=since, until=until, page_size=2, max_pages=3
    )
    assert len(hits) == 6
    method, url, kwargs = session.calls[0]
    assert (method, url.rsplit("/developer", 1)[1]) == ("POST", "/system/logs")
    assert kwargs["json"] == {
        "topic": "all",
        "since": int(since.timestamp()),
        "until": int(until.timestamp()),
    }
    assert [c[2]["params"] for c in session.calls] == [
        {"page_num": n, "page_size": 2} for n in (1, 2, 3)
    ]
    assert "stopped after 3 pages" in caplog.text


async def test_get_system_logs_stops_on_short_page_and_odd_data() -> None:
    recorded = copy.deepcopy(load("system_logs_remotecall.json"))
    session = FakeSession(default=(200, recorded))
    hits = await make(session).get_system_logs(topic="door_openings")
    assert len(hits) == 3
    assert len(session.calls) == 1
    assert session.calls[0][2]["json"] == {"topic": "door_openings"}
    for data in (None, [], {"hits": None}, [{"_id": "a"}, "x"]):
        odd = FakeSession(default=(200, {"code": "SUCCESS", "data": data}))
        result = await make(odd).get_system_logs()
        assert result == ([{"_id": "a"}] if data == [{"_id": "a"}, "x"] else [])


async def test_get_call_target_names() -> None:
    session = FakeSession(default=(200, load("system_logs_remotecall.json")))
    since = datetime(2026, 11, 21, tzinfo=UTC)
    names = await make(session).get_call_target_names(since=since)
    assert names == {A: "Entry A", B: "Entry B"}
    assert session.calls[0][2]["json"]["since"] == int(since.timestamp())


def test_receivers_deduplicated_and_odd_types_ignored() -> None:
    pair = {"extension_name": "intercom_pair", "target_value": A}
    extensions = [
        {**pair, "target_type": "viewer_device", "source_id": VIEWER_A},
        {**pair, "target_type": "viewer_device", "source_id": VIEWER_A},
        {**pair, "target_type": "viewer_device"},
        {**pair, "target_type": "something_new", "source_id": "x"},
    ]
    assert parse_call_targets(extensions) == (
        CallTarget(id=A, viewer_ids=(VIEWER_A,), has_app_users=False),
    )
