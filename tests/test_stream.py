import asyncio
import logging
from typing import Any

import aiohttp
import pytest

from unifi_access_intercom import (
    AccessEvent,
    DeviceUpdate,
    EventStream,
    UnifiAccessAuthenticationError,
    UnifiAccessPermissionError,
    parse_event,
)

from .conftest import FakeSession, FakeWebSocket, make

DEVICE_UPDATE = (
    '{"event": "access.data.v2.device.update", "data": {"id": "v", "online": true}}'
)


class Recorder:
    def __init__(self) -> None:
        self.events: list[AccessEvent] = []
        self.connection: list[bool] = []
        self.sleeps: list[float] = []

    def on_event(self, event: AccessEvent) -> None:
        self.events.append(event)

    def on_connection(self, connected: bool) -> None:  # noqa: FBT001
        self.connection.append(connected)

    async def sleep(self, delay: float) -> None:
        self.sleeps.append(delay)


def stream(session: FakeSession, rec: Recorder, **kwargs: Any) -> EventStream:
    return EventStream(
        make(session),
        rec.on_event,
        on_connection=rec.on_connection,
        sleep=rec.sleep,
        **kwargs,
    )


async def run_until_exhausted(s: EventStream) -> None:
    """Run until the fake session has no connections left to give."""
    with pytest.raises(FakeSession.Exhausted):
        await s.run()


async def test_connects_with_token_and_delivers_events() -> None:
    session = FakeSession(websockets=[FakeWebSocket(["Hello", DEVICE_UPDATE, "Hello"])])
    rec = Recorder()
    await run_until_exhausted(stream(session, rec))

    url, kwargs = session.ws_calls[0]
    assert url == "wss://console.local:12445/api/v1/developer/devices/notifications"
    assert kwargs["headers"] == {"Authorization": "Bearer token"}
    assert kwargs["ssl"] is False
    assert [type(e) for e in rec.events] == [DeviceUpdate]
    assert rec.connection == [True, False]


async def test_reconnects_with_capped_exponential_backoff() -> None:
    down = aiohttp.ClientConnectionError("down")
    session = FakeSession(websockets=[down, down, down, down, down, down, down, down])
    rec = Recorder()
    await run_until_exhausted(stream(session, rec, initial_delay=1, max_delay=10))
    assert rec.sleeps == [1, 2, 4, 8, 10, 10, 10, 10]
    # Repeated failures report the drop once.
    assert rec.connection == [False]


async def test_socket_dropped_before_any_frame_keeps_backing_off() -> None:
    session = FakeSession(
        websockets=[FakeWebSocket([]), FakeWebSocket([]), FakeWebSocket([])]
    )
    rec = Recorder()
    await run_until_exhausted(stream(session, rec, initial_delay=1, max_delay=10))
    assert rec.sleeps == [1, 2, 4]
    assert rec.connection == [False]
    assert all(ws.closed for ws in session.websockets_used)


async def test_close_errors_are_ignored() -> None:
    ws = FakeWebSocket([DEVICE_UPDATE])
    ws.close_error = RuntimeError("already gone")
    session = FakeSession(websockets=[ws])
    rec = Recorder()
    await run_until_exhausted(stream(session, rec))
    assert rec.connection == [True, False]


async def test_connection_callback_error_is_contained(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def on_connection(_: bool) -> None:  # noqa: FBT001
        raise RuntimeError

    session = FakeSession(websockets=[FakeWebSocket([DEVICE_UPDATE])])
    rec = Recorder()
    with caplog.at_level(logging.ERROR):
        await run_until_exhausted(
            EventStream(
                make(session),
                rec.on_event,
                on_connection=on_connection,
                sleep=rec.sleep,
            )
        )
    assert len(rec.events) == 1
    assert "connection callback" in caplog.text


async def test_connect_os_error_retries() -> None:
    session = FakeSession(websockets=[OSError("unreachable")])
    rec = Recorder()
    await run_until_exhausted(stream(session, rec))
    assert rec.sleeps == [1.0]


async def test_backoff_resets_after_a_good_connection() -> None:
    down = aiohttp.ClientConnectionError("down")
    session = FakeSession(
        websockets=[down, down, FakeWebSocket([DEVICE_UPDATE]), down, down]
    )
    rec = Recorder()
    await run_until_exhausted(stream(session, rec, initial_delay=1, max_delay=10))
    assert rec.sleeps == [1, 2, 1, 2, 4]
    assert rec.connection == [False, True, False]
    assert len(rec.events) == 1


async def test_receive_error_reconnects() -> None:
    session = FakeSession(
        websockets=[
            FakeWebSocket(["Hello", aiohttp.ClientConnectionError("reset")]),
            FakeWebSocket([DEVICE_UPDATE]),
        ]
    )
    rec = Recorder()
    await run_until_exhausted(stream(session, rec))
    assert rec.connection == [True, False, True, False]
    assert len(rec.events) == 1


async def test_silent_connection_counts_as_dropped() -> None:
    session = FakeSession(websockets=[FakeWebSocket(["Hello", TimeoutError()])])
    rec = Recorder()
    await run_until_exhausted(stream(session, rec, idle_timeout=30))
    assert session.websockets_used[0].receive_timeouts == [30, 30]
    assert session.websockets_used[0].closed
    assert rec.connection == [True, False]


@pytest.mark.parametrize(
    "message",
    [
        aiohttp.WSMessage(aiohttp.WSMsgType.CLOSE, 1000, ""),
        aiohttp.WSMessage(aiohttp.WSMsgType.ERROR, None, None),
    ],
)
async def test_close_or_error_reconnects(message: aiohttp.WSMessage) -> None:
    session = FakeSession(
        websockets=[
            FakeWebSocket(["Hello", message]),
            FakeWebSocket([DEVICE_UPDATE]),
        ]
    )
    rec = Recorder()
    await run_until_exhausted(stream(session, rec))
    assert len(session.ws_calls) == 3
    assert rec.connection == [True, False, True, False]
    assert len(rec.events) == 1


async def test_ignores_binary_frames() -> None:
    binary = aiohttp.WSMessage(aiohttp.WSMsgType.BINARY, b"\x00", None)
    session = FakeSession(websockets=[FakeWebSocket([binary, DEVICE_UPDATE])])
    rec = Recorder()
    await run_until_exhausted(stream(session, rec))
    assert len(rec.events) == 1


async def test_callback_error_does_not_stop_the_stream(
    caplog: pytest.LogCaptureFixture,
) -> None:
    session = FakeSession(websockets=[FakeWebSocket([DEVICE_UPDATE, DEVICE_UPDATE])])
    seen: list[AccessEvent] = []

    def on_event(event: AccessEvent) -> None:
        seen.append(event)
        if len(seen) == 1:
            raise RuntimeError

    with caplog.at_level(logging.ERROR):
        await run_until_exhausted(
            EventStream(make(session), on_event, sleep=Recorder().sleep)
        )
    assert len(seen) == 2
    assert "event callback" in caplog.text


@pytest.mark.parametrize(
    ("status", "error"),
    [(401, UnifiAccessAuthenticationError), (403, UnifiAccessPermissionError)],
)
async def test_rejected_token_stops(status: int, error: type[Exception]) -> None:
    handshake = aiohttp.WSServerHandshakeError(
        request_info=None,  # type: ignore[arg-type]
        history=(),
        status=status,
    )
    session = FakeSession(websockets=[handshake])
    rec = Recorder()
    with pytest.raises(error):
        await stream(session, rec).run()
    assert rec.sleeps == []


async def test_other_handshake_errors_retry() -> None:
    handshake = aiohttp.WSServerHandshakeError(
        request_info=None,  # type: ignore[arg-type]
        history=(),
        status=502,
    )
    session = FakeSession(websockets=[handshake])
    rec = Recorder()
    await run_until_exhausted(stream(session, rec))
    assert rec.sleeps == [1.0]


async def test_cancel_closes_the_socket() -> None:
    blocker = asyncio.Event()
    ws = FakeWebSocket([DEVICE_UPDATE], block=blocker)
    session = FakeSession(websockets=[ws])
    rec = Recorder()
    received = asyncio.Event()
    task = asyncio.create_task(
        EventStream(
            make(session),
            lambda _: received.set(),
            on_connection=rec.on_connection,
            sleep=rec.sleep,
        ).run()
    )
    await received.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert ws.closed
    assert rec.connection == [True]


async def test_connected_property() -> None:
    session = FakeSession(websockets=[FakeWebSocket([])])
    rec = Recorder()
    s = stream(session, rec)
    assert s.connected is None
    await run_until_exhausted(s)
    assert s.connected is False


async def test_silent_handshake_is_given_up(monkeypatch: pytest.MonkeyPatch) -> None:
    """A controller that restarts may accept the connection and say nothing."""
    monkeypatch.setattr("unifi_access_intercom.client.WS_CONNECT_TIMEOUT", 0.01)

    class SilentOnce(FakeSession):
        async def ws_connect(self, url: str, **kwargs: Any) -> FakeWebSocket:
            if not self.ws_calls:
                self.ws_calls.append((url, kwargs))
                await asyncio.Event().wait()
            return await super().ws_connect(url, **kwargs)

    session = SilentOnce(websockets=[FakeWebSocket([DEVICE_UPDATE])])
    rec = Recorder()
    async with asyncio.timeout(5):
        await run_until_exhausted(stream(session, rec))
    assert rec.connection == [False, True, False]


async def test_unreadable_frame_costs_only_itself(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    real = parse_event

    def picky(text: str) -> AccessEvent | None:
        if "odd" in text:
            raise RuntimeError
        return real(text)

    monkeypatch.setattr("unifi_access_intercom.stream.parse_event", picky)
    session = FakeSession(
        websockets=[FakeWebSocket(["odd Surname", "odd", DEVICE_UPDATE])]
    )
    rec = Recorder()
    s = stream(session, rec)
    await run_until_exhausted(s)
    assert len(rec.events) == 1
    assert rec.connection == [True, False]
    assert caplog.text.count("Could not read an event frame") == 1
    assert "Surname" not in caplog.text
    assert (s.connects, s.frames, s.unreadable) == (1, 3, 2)
    assert s.last_frame_at is not None
