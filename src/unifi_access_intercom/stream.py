"""The notification WebSocket, kept open with capped exponential backoff."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import UTC, datetime
from http import HTTPStatus
from typing import TYPE_CHECKING, NoReturn

import aiohttp

from .events import parse_event
from .exceptions import UnifiAccessAuthenticationError, UnifiAccessPermissionError

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from .client import UnifiAccessClient
    from .events import AccessEvent

_LOGGER = logging.getLogger(__name__)

DEFAULT_INITIAL_DELAY = 1.0
DEFAULT_MAX_DELAY = 60.0
# The controller sends "Hello" every 5 s; silence this long means a dead link.
DEFAULT_IDLE_TIMEOUT = 30.0


class EventStream:
    """Deliver controller events to a callback, reconnecting forever.

    ``on_connection`` hears about changes only: ``True`` once a connection
    is up, ``False`` once it is lost (or the first attempt fails), not on
    every failed retry.
    """

    def __init__(  # noqa: PLR0913
        self,
        client: UnifiAccessClient,
        on_event: Callable[[AccessEvent], None],
        *,
        on_connection: Callable[[bool], None] | None = None,
        initial_delay: float = DEFAULT_INITIAL_DELAY,
        max_delay: float = DEFAULT_MAX_DELAY,
        idle_timeout: float = DEFAULT_IDLE_TIMEOUT,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        """Set up the stream; nothing connects until ``run``."""
        self._client = client
        self._on_event = on_event
        self._on_connection = on_connection
        self._initial_delay = initial_delay
        self._max_delay = max_delay
        self._idle_timeout = idle_timeout
        self._sleep = sleep
        self._connected: bool | None = None
        self._delay = initial_delay
        # For diagnostics: connections made, frames received, unreadable ones.
        self.connects = 0
        self.frames = 0
        self.unreadable = 0
        self.last_frame_at: datetime | None = None

    @property
    def connected(self) -> bool | None:
        """Whether the socket is up; ``None`` before the first attempt ends."""
        return self._connected

    async def run(self) -> NoReturn:
        """Connect and dispatch until cancelled.

        A connection counts as up, and the backoff starts over, only once
        its first text frame (usually the ``Hello`` heartbeat) arrives, so a
        controller that accepts and drops sockets at once still backs off.

        Raises ``UnifiAccessAuthenticationError`` or
        ``UnifiAccessPermissionError`` when the controller rejects the token;
        every other failure is retried.
        """
        self._delay = self._initial_delay
        while True:
            try:
                ws = await self._client.ws_connect()
            except aiohttp.WSServerHandshakeError as err:
                if err.status == HTTPStatus.UNAUTHORIZED:
                    self._set_connected(value=False)
                    raise UnifiAccessAuthenticationError(str(err.status)) from err
                if err.status == HTTPStatus.FORBIDDEN:
                    self._set_connected(value=False)
                    raise UnifiAccessPermissionError(str(err.status)) from err
                _LOGGER.debug("WebSocket handshake failed: %s", err)
            except (aiohttp.ClientError, OSError) as err:
                _LOGGER.debug("WebSocket connect failed: %r", err)
            else:
                try:
                    await self._listen(ws)
                finally:
                    with contextlib.suppress(Exception):
                        await ws.close()
            self._set_connected(value=False)
            await self._sleep(self._delay)
            self._delay = min(self._delay * 2, self._max_delay)

    async def _listen(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        while True:
            try:
                message = await ws.receive(timeout=self._idle_timeout)
            except TimeoutError:
                _LOGGER.debug("No frame for %s s, reconnecting", self._idle_timeout)
                return
            except (aiohttp.ClientError, OSError) as err:
                _LOGGER.debug("WebSocket receive failed: %r", err)
                return
            if message.type is aiohttp.WSMsgType.TEXT:
                self.frames += 1
                self.last_frame_at = datetime.now(UTC)
                if not self._connected:
                    self.connects += 1
                    self._delay = self._initial_delay
                    self._set_connected(value=True)
                self._dispatch(message.data)
            elif message.type in {
                aiohttp.WSMsgType.CLOSE,
                aiohttp.WSMsgType.CLOSING,
                aiohttp.WSMsgType.CLOSED,
                aiohttp.WSMsgType.ERROR,
            }:
                _LOGGER.debug("WebSocket closed: %s", message)
                return

    def _dispatch(self, text: str) -> None:
        try:
            event = parse_event(text)
        except Exception:
            # Most of a frame is undocumented; one odd frame must not cost the
            # connection. The frame can hold names, so it is not logged.
            self.unreadable += 1
            if self.unreadable == 1:
                _LOGGER.exception("Could not read an event frame, skipping these")
            return
        if event is None:
            return
        _LOGGER.debug("Event %s", event.name)
        try:
            self._on_event(event)
        except Exception:
            _LOGGER.exception("Error in event callback for %s", event.name)

    def _set_connected(self, *, value: bool) -> None:
        if self._connected is value:
            return
        self._connected = value
        if self._on_connection is None:
            return
        try:
            self._on_connection(value)
        except Exception:
            _LOGGER.exception("Error in connection callback")
