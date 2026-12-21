"""System log as the Ring fallback: parsing and de-duplicated polling."""

import copy
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from unifi_access_intercom import (
    LogMissedCall,
    LogRing,
    SystemLogPoller,
    parse_ring_log,
)

from .conftest import FakeSession, load, make

INTERCOM = "intercom0000000000000ccf2"
DOOR = "door000000000000000947d"
A = "directory00000000000000a1"


def ring_hits() -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = copy.deepcopy(load("system_logs_remotecall.json"))[
        "data"
    ]["hits"]
    return hits


def missed_hit(log_id: str = "log-missed-0001") -> dict[str, Any]:
    return {
        "@timestamp": "2026-12-21T10:29:49Z",
        "_id": log_id,
        "_source": {
            "actor": {"id": INTERCOM, "type": "device"},
            "event": {
                "type": "access.door.unlock",
                "display_message": "Call Missed",
                "result": "BLOCKED",
                "log_key": "access.doorbell.missed.from_door_to_viewer",
                "published": 1797848989000,
            },
            "target": [
                {"type": "UA-G3-Intercom", "id": INTERCOM},
                {"type": "door", "id": DOOR},
            ],
        },
    }


def test_parse_ring() -> None:
    ring = parse_ring_log(ring_hits()[0])
    assert ring == LogRing(
        log_id="log-ring-0003",
        intercom_id=INTERCOM,
        door_id=DOOR,
        call_target_id=A,
        call_target_name="Entry A",
        capture_id="capture0000000000000001",
        published=datetime(2026, 12, 21, 10, 28, 49, tzinfo=UTC),
    )


def test_parse_missed() -> None:
    missed = parse_ring_log(missed_hit())
    assert missed == LogMissedCall(
        log_id="log-missed-0001",
        intercom_id=INTERCOM,
        door_id=DOOR,
        published=datetime(2026, 12, 21, 10, 29, 49, tzinfo=UTC),
    )


@pytest.mark.parametrize(
    "hit",
    [
        None,
        {},
        {"_id": "x"},
        {"_id": "x", "_source": {"event": {"type": "access.door.unlock"}}},
        {"_id": "x", "_source": {"event": {"type": "access.remotecall.request"}}},
        {"_source": {"event": {"type": "access.remotecall.request"}}},
    ],
)
def test_parse_other_or_broken(hit: Any) -> None:
    if hit and hit.get("_id") and "remotecall" in str(hit):
        ring = parse_ring_log(hit)
        assert isinstance(ring, LogRing)
        assert ring.call_target_id is None
        assert ring.published is None
        return
    assert parse_ring_log(hit) is None


def test_parse_missed_by_message_only_and_odd_published() -> None:
    hit = missed_hit()
    del hit["_source"]["event"]["log_key"]
    hit["_source"]["event"]["published"] = "x"
    hit["_source"]["target"] = None
    missed = parse_ring_log(hit)
    assert isinstance(missed, LogMissedCall)
    assert missed.published is None
    assert missed.intercom_id is None
    hit["_source"]["event"]["display_message"] = "Intercom Viewer Unlock"
    hit["_source"]["event"]["result"] = "ACCESS"
    assert parse_ring_log(hit) is None


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 21, 10, 30, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


async def test_poller_baseline_then_only_new_oldest_first() -> None:
    session = FakeSession(
        default=(200, {"code": "SUCCESS", "data": {"hits": ring_hits()}})
    )
    clock = Clock()
    poller = SystemLogPoller(make(session), now=clock)
    # The first poll only learns what is already there.
    assert await poller.poll() == []
    body = session.calls[0][2]["json"]
    assert body["since"] == int((clock.now - timedelta(minutes=5)).timestamp())
    assert body["topic"] == "all"

    newer = copy.deepcopy(ring_hits()[0])
    newer["_id"] = "log-ring-0004"
    session.default = (
        200,
        {"code": "SUCCESS", "data": {"hits": [missed_hit(), newer, *ring_hits()]}},
    )
    found = await poller.poll()
    assert [e.log_id for e in found] == ["log-ring-0004", "log-missed-0001"]
    assert await poller.poll() == []


async def test_poller_forgets_beyond_limit() -> None:
    session = FakeSession(default=(200, {"code": "SUCCESS", "data": {"hits": []}}))
    poller = SystemLogPoller(make(session), max_seen=2)
    await poller.poll()
    hits = [missed_hit(f"m{i}") for i in range(3)]
    session.default = (200, {"code": "SUCCESS", "data": {"hits": hits}})
    assert len(await poller.poll()) == 3
    assert poller.seen_count == 2


async def test_poller_reset_starts_a_new_baseline() -> None:
    session = FakeSession(
        default=(200, {"code": "SUCCESS", "data": {"hits": [missed_hit()]}})
    )
    poller = SystemLogPoller(make(session))
    await poller.poll()
    poller.reset()
    assert await poller.poll() == []
