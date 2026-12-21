from datetime import UTC, datetime
from typing import Any

import pytest

from unifi_access_intercom import Door, LockRule, parse_access_log
from unifi_access_intercom.times import from_milliseconds, from_seconds

NOON = datetime(2026, 12, 21, 12, tzinfo=UTC)


def test_reads_both_units() -> None:
    assert from_seconds(NOON.timestamp()) == NOON
    assert from_seconds(int(NOON.timestamp())) == NOON
    assert from_milliseconds(int(NOON.timestamp() * 1000)) == NOON


@pytest.mark.parametrize(
    "junk", [None, True, "1766318400", [], {}, 10**18, -(10**18), float("nan")]
)
def test_junk_is_no_time(junk: Any) -> None:
    assert from_seconds(junk) is None
    assert from_milliseconds(junk) is None


def test_absurd_times_do_not_break_what_carries_them() -> None:
    """Such a frame used to end the event stream."""
    absurd = 10**21
    door = Door.from_api({"id": "d", "extras": {"door_thumbnail_last_update": absurd}})
    assert door.thumbnail_updated_at is None
    assert LockRule.from_api({"type": "custom", "ended_time": absurd}).ended_at is None
    entry = parse_access_log(
        {
            "_id": "l",
            "_source": {"event": {"type": "access.door.unlock", "published": absurd}},
        }
    )
    assert entry is not None
    assert entry.published is None
