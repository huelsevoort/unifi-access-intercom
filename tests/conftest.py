"""Shared fakes: a recorded-response session standing in for aiohttp."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import aiohttp

from unifi_access_intercom import UnifiAccessClient

if TYPE_CHECKING:
    import asyncio
    from collections.abc import AsyncIterator

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


class FakeResponse:
    def __init__(self, status: int, body: object) -> None:
        self.status = status
        self._body = body
        self.content_type = (
            "image/jpeg" if isinstance(body, bytes) else "application/json"
        )

    def raise_for_status(self) -> None:
        if self.status >= 400:
            raise aiohttp.ClientError(str(self.status))

    async def json(self) -> object:
        return self._body

    async def read(self) -> bytes:
        if isinstance(self._body, bytes):
            return self._body
        return json.dumps(self._body).encode()


Reply = tuple[int, object] | BaseException


class FakeWebSocket:
    """Plays back frames: text, ready ``WSMessage``s or exceptions to raise.

    When the frames run out it reports the socket closed, or with ``block``
    waits on that event (a socket that stays open).
    """

    def __init__(
        self,
        frames: list[str | aiohttp.WSMessage | BaseException],
        *,
        block: asyncio.Event | None = None,
    ) -> None:
        self.frames = list(frames)
        self.block = block
        self.closed = False
        self.close_error: BaseException | None = None
        self.receive_timeouts: list[float | None] = []

    async def receive(
        self,
        timeout: float | None = None,  # noqa: ASYNC109 - mirrors aiohttp
    ) -> aiohttp.WSMessage:
        self.receive_timeouts.append(timeout)
        if not self.frames:
            if self.block is not None:
                await self.block.wait()
            return aiohttp.WSMessage(aiohttp.WSMsgType.CLOSED, None, None)
        frame = self.frames.pop(0)
        if isinstance(frame, BaseException):
            raise frame
        if isinstance(frame, str):
            return aiohttp.WSMessage(aiohttp.WSMsgType.TEXT, frame, None)
        return frame

    async def close(self) -> bool:
        self.closed = True
        if self.close_error is not None:
            raise self.close_error
        return True


WsReply = FakeWebSocket | BaseException


class FakeSession:
    """Replays one reply per ``(method, path)`` and records each call.

    ``default`` answers every path without its own reply. ``websockets`` are
    handed out one per ``ws_connect``; when they run out, ``Exhausted`` ends
    the test's stream.
    """

    class Exhausted(Exception):  # noqa: N818
        """No more WebSocket connections scripted."""

    def __init__(
        self,
        replies: dict[tuple[str, str], Reply] | None = None,
        default: Reply = (200, {"code": "SUCCESS", "data": []}),
        websockets: list[WsReply] | None = None,
    ) -> None:
        self.replies = replies or {}
        self.default = default
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.websockets = list(websockets or [])
        self.websockets_used: list[FakeWebSocket] = []
        self.ws_calls: list[tuple[str, dict[str, Any]]] = []

    async def ws_connect(self, url: str, **kwargs: Any) -> FakeWebSocket:
        self.ws_calls.append((url, kwargs))
        if not self.websockets:
            raise self.Exhausted
        reply = self.websockets.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        self.websockets_used.append(reply)
        return reply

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
