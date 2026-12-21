"""Lock rules and site-wide emergency modes."""

import json
from datetime import UTC, datetime

import pytest

from unifi_access_intercom import (
    EmergencyStatus,
    LockRule,
    LockRuleType,
    SettingUpdate,
    parse_event,
)

from .conftest import FIXTURES, FakeSession, make

DOOR = "door000000000000000947d"


def ok(data: object) -> tuple[int, object]:
    return (200, {"code": "SUCCESS", "data": data})


async def test_get_lock_rule() -> None:
    session = FakeSession(default=ok({"type": "keep_unlock", "ended_time": 1797849000}))
    rule = await make(session).get_lock_rule(DOOR)
    assert rule == LockRule(
        type=LockRuleType.KEEP_UNLOCK,
        ended_at=datetime(2026, 12, 21, 10, 30, tzinfo=UTC),
        raw_type="keep_unlock",
    )
    method, url, _ = session.calls[0]
    assert method == "GET"
    assert url.endswith(f"/doors/{DOOR}/lock_rule")


@pytest.mark.parametrize(
    ("data", "rule_type", "raw"),
    [
        ({"type": "schedule", "ended_time": 0}, LockRuleType.SCHEDULE, "schedule"),
        ({"type": "brand_new"}, None, "brand_new"),
        ({}, None, None),
        (None, None, None),
        ({"type": "custom", "ended_time": "x"}, LockRuleType.CUSTOM, "custom"),
    ],
)
async def test_get_lock_rule_odd(
    data: object, rule_type: LockRuleType | None, raw: str | None
) -> None:
    rule = await make(FakeSession(default=ok(data))).get_lock_rule(DOOR)
    assert rule.type is rule_type
    assert rule.raw_type == raw
    assert rule.ended_at is None


async def test_set_lock_rule() -> None:
    session = FakeSession(default=ok(None))
    client = make(session)
    await client.set_lock_rule(DOOR, LockRuleType.KEEP_LOCK)
    await client.set_lock_rule(DOOR, LockRuleType.CUSTOM, interval=15)
    await client.set_lock_rule(DOOR, LockRuleType.LOCK_NOW)
    assert [c[2]["json"] for c in session.calls] == [
        {"type": "keep_lock"},
        {"type": "custom", "interval": 15},
        {"type": "lock_now"},
    ]
    assert session.calls[0][0] == "PUT"
    assert session.calls[0][1].endswith(f"/doors/{DOOR}/lock_rule")


@pytest.mark.parametrize(
    ("rule", "interval"),
    [
        (LockRuleType.CUSTOM, None),
        (LockRuleType.CUSTOM, 0),
        (LockRuleType.KEEP_LOCK, 5),
        (LockRuleType.SCHEDULE, None),
    ],
)
async def test_set_lock_rule_rejects_bad_arguments(
    rule: LockRuleType, interval: int | None
) -> None:
    session = FakeSession(default=ok(None))
    with pytest.raises(ValueError, match="lock rule"):
        await make(session).set_lock_rule(DOOR, rule, interval=interval)
    assert session.calls == []


async def test_emergency() -> None:
    session = FakeSession(default=ok({"evacuation": False, "lockdown": "yes"}))
    client = make(session)
    assert await client.get_emergency() == EmergencyStatus(
        evacuation=False, lockdown=True
    )
    assert session.calls[0][1].endswith("/doors/settings/emergency")
    await client.set_emergency(EmergencyStatus(evacuation=True, lockdown=False))
    method, url, kwargs = session.calls[1]
    assert method == "PUT"
    assert url.endswith("/doors/settings/emergency")
    assert kwargs["json"] == {"evacuation": True, "lockdown": False}


async def test_emergency_odd_data() -> None:
    session = FakeSession(default=ok({"evacuation": "maybe"}))
    assert await make(session).get_emergency() == EmergencyStatus(
        evacuation=False, lockdown=False
    )


def test_setting_update_fields() -> None:
    line = next(
        line
        for line in (FIXTURES / "ws_frames.jsonl").read_text().splitlines()
        if "setting.update" in line
    )
    event = parse_event(line)
    assert isinstance(event, SettingUpdate)
    assert event.evacuation is False
    assert event.lockdown is False
    assert event.pin_code_length == 6
    partial = parse_event(
        json.dumps({"event": "access.data.setting.update", "data": {"lockdown": "yes"}})
    )
    assert isinstance(partial, SettingUpdate)
    assert partial.lockdown is True
    assert partial.evacuation is None
    assert partial.pin_code_length is None
