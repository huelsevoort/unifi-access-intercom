from datetime import UTC, datetime
from typing import Any

import pytest

from unifi_access_intercom.firmware import parse_firmware

from .conftest import FakeSession, make

SINCE = datetime(2026, 1, 1, tzinfo=UTC)


def upgrade(
    device_id: object, version: str, published: object, *, result: str = "SUCCESS"
) -> dict[str, Any]:
    """An ``updates`` log hit, shaped like the 2026-12-21 capture."""
    return {
        "_id": str(published),
        "_source": {
            "event": {
                "published": published,
                "result": result,
                "type": "access.device.upgrade",
            },
            "target": [
                {"display_name": "Front Door", "id": "door-1", "type": "door"},
                {"id": device_id, "type": "UA-G3-Intercom"},
                {"display_name": version, "id": "", "type": "device_version"},
            ],
        },
    }


async def upgraded(*hits: object) -> dict[str, str]:
    session = FakeSession(
        default=(200, {"code": "SUCCESS", "data": {"hits": list(hits)}})
    )
    found = await make(session).get_upgraded_firmware(since=SINCE)
    assert session.calls[0][2]["json"]["topic"] == "updates"
    return found


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("v1.12.16", "1.12.16"),
        ("v1.12.16.0", "1.12.16"),
        ("v1.5.22.0", "1.5.22"),
        ("1.12.16.3", "1.12.16.3"),
        ("vua-g3-intercom-1.12.16", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_firmware(raw: object, expected: str | None) -> None:
    assert parse_firmware(raw) == expected


async def test_newest_successful_upgrade_wins() -> None:
    assert await upgraded(
        upgrade("intercom", "v1.12.16", 300),
        upgrade("hub", "v1.5.22.0", 200),
        upgrade("intercom", "v1.12.14", 100),
        upgrade("intercom", "v1.12.99", 400, result="FAILED"),
        upgrade("viewer", "v1.5.35", None),
    ) == {"intercom": "1.12.16", "hub": "1.5.22", "viewer": "1.5.35"}


async def test_unusable_entries_are_skipped() -> None:
    no_targets = upgrade("intercom", "v1.0.0", 1)
    no_targets["_source"]["target"] = 7
    assert (
        await upgraded(
            {"_source": None},
            no_targets,
            upgrade(None, "v1.0.0", 1),
            upgrade("intercom", "beta", 1),
        )
        == {}
    )
