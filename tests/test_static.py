"""Static resources: the Door thumbnail behind ``/system/static``."""

import pytest

from unifi_access_intercom import (
    UnifiAccessApiError,
    UnifiAccessAuthenticationError,
    UnifiAccessConnectionError,
    UnifiAccessPermissionError,
)

from .conftest import FakeSession, Reply, make

JPEG = b"\xff\xd8\xff\xe0thumbnail"
PATH = "/preview/reader_000000000000_door000000000000000947d_1766300000.jpg"


async def test_returns_image_bytes() -> None:
    session = FakeSession({("GET", f"/system/static{PATH}"): (200, JPEG)})
    assert await make(session).get_static(PATH) == JPEG
    _, url, kwargs = session.calls[0]
    assert url == f"https://console.local:12445/api/v1/developer/system/static{PATH}"
    assert kwargs["headers"] == {"Authorization": "Bearer token"}
    assert kwargs["ssl"] is False


async def test_adds_missing_leading_slash() -> None:
    session = FakeSession({("GET", f"/system/static{PATH}"): (200, JPEG)})
    assert await make(session).get_static(PATH.lstrip("/")) == JPEG


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        ((401, None), UnifiAccessAuthenticationError),
        ((403, None), UnifiAccessPermissionError),
        ((404, None), UnifiAccessConnectionError),
        (
            (200, {"code": "CODE_AUTH_FAILED", "msg": "x"}),
            UnifiAccessAuthenticationError,
        ),
        ((200, {"code": "CODE_RESOURCE_NOT_FOUND", "msg": "x"}), UnifiAccessApiError),
        ((200, {"code": "SUCCESS", "data": None}), UnifiAccessApiError),
    ],
)
async def test_errors(reply: Reply, error: type[Exception]) -> None:
    with pytest.raises(error):
        await make(FakeSession(default=reply)).get_static(PATH)
