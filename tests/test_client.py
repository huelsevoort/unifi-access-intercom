from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, cast

import aiohttp
import pytest

from unifi_access_intercom import (
    UnifiAccessAuthenticationError,
    UnifiAccessClient,
    UnifiAccessConnectionError,
)


class FakeResponse:
    def __init__(self, status: int, body: object) -> None:
        self.status = status
        self._body = body

    def raise_for_status(self) -> None:
        if self.status >= 400:
            raise aiohttp.ClientError(str(self.status))

    async def json(self) -> object:
        return self._body


class FakeSession:
    """Stands in for aiohttp.ClientSession and records each call."""

    def __init__(
        self, status: int = 200, body: object = None, exc: BaseException | None = None
    ) -> None:
        self.status, self.body, self.exc = status, body, exc
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    @asynccontextmanager
    async def request(
        self, method: str, url: str, **kwargs: Any
    ) -> AsyncIterator[FakeResponse]:
        self.calls.append((method, url, kwargs))
        if self.exc is not None:
            raise self.exc
        yield FakeResponse(self.status, self.body)


def make(session: FakeSession) -> UnifiAccessClient:
    return UnifiAccessClient(
        cast("aiohttp.ClientSession", session),
        "console.local",
        "token",
        verify_ssl=False,
    )


async def test_returns_data() -> None:
    session = FakeSession(body={"code": "SUCCESS", "data": [{"id": "a"}]})
    assert await make(session).request("GET", "/devices") == [{"id": "a"}]
    method, url, kwargs = session.calls[0]
    assert (method, url) == (
        "GET",
        "https://console.local:12445/api/v1/developer/devices",
    )
    assert kwargs["headers"] == {"Authorization": "Bearer token"}
    assert kwargs["ssl"] is False


async def test_unauthorized() -> None:
    with pytest.raises(UnifiAccessAuthenticationError):
        await make(FakeSession(status=401)).request("GET", "/devices")


@pytest.mark.parametrize(
    "session",
    [
        FakeSession(status=500),
        FakeSession(exc=aiohttp.ClientConnectionError("down")),
        FakeSession(exc=TimeoutError()),
        FakeSession(body={"code": "CODE_PARAMS_INVALID", "msg": "bad"}),
        FakeSession(body=["not", "a", "dict"]),
    ],
)
async def test_errors(session: FakeSession) -> None:
    with pytest.raises(UnifiAccessConnectionError):
        await make(session).request("GET", "/devices")
