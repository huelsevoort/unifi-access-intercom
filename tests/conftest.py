"""Shared fakes: a recorded-response session standing in for aiohttp."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import aiohttp

from unifi_access_intercom import UnifiAccessClient

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


class FakeResponse:
    def __init__(self, status: int, body: object) -> None:
        self.status = status
        self._body = body
<<<<<<< HEAD
        self.content_type = (
            "image/jpeg" if isinstance(body, bytes) else "application/json"
        )
=======
>>>>>>> origin/main

    def raise_for_status(self) -> None:
        if self.status >= 400:
            raise aiohttp.ClientError(str(self.status))

    async def json(self) -> object:
        return self._body

<<<<<<< HEAD
    async def read(self) -> bytes:
        if isinstance(self._body, bytes):
            return self._body
        return json.dumps(self._body).encode()

=======
>>>>>>> origin/main

Reply = tuple[int, object] | BaseException


class FakeSession:
    """Replays one reply per ``(method, path)`` and records each call.

    ``default`` answers every path without its own reply.
    """

    def __init__(
        self,
        replies: dict[tuple[str, str], Reply] | None = None,
        default: Reply = (200, {"code": "SUCCESS", "data": []}),
    ) -> None:
        self.replies = replies or {}
        self.default = default
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    @asynccontextmanager
    async def request(
        self, method: str, url: str, **kwargs: Any
    ) -> AsyncIterator[FakeResponse]:
        self.calls.append((method, url, kwargs))
        path = url.split("/api/v1/developer", 1)[1]
        reply = self.replies.get((method, path), self.default)
        if isinstance(reply, BaseException):
            raise reply
        yield FakeResponse(*reply)


def make(session: FakeSession) -> UnifiAccessClient:
    return UnifiAccessClient(
        cast("aiohttp.ClientSession", session),
        "console.local",
        "token",
        verify_ssl=False,
    )
