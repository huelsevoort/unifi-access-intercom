import logging

import aiohttp
import pytest
from multidict import CIMultiDict, CIMultiDictProxy
from yarl import URL

from unifi_access_intercom import (
    Permission,
    UnifiAccessApiError,
    UnifiAccessAuthenticationError,
    UnifiAccessConnectionError,
    UnifiAccessError,
    UnifiAccessPermissionError,
)
from unifi_access_intercom.client import REQUEST_TIMEOUT

from .conftest import FakeSession, Reply, make


async def test_returns_data() -> None:
    session = FakeSession(default=(200, {"code": "SUCCESS", "data": [{"id": "a"}]}))
    assert await make(session).request("GET", "/devices") == [{"id": "a"}]
    method, url, kwargs = session.calls[0]
    assert (method, url) == (
        "GET",
        "https://console.local:12445/api/v1/developer/devices",
    )
    assert kwargs["headers"] == {"Authorization": "Bearer token"}
    assert kwargs["ssl"] is False


@pytest.mark.parametrize(
    "reply",
    [
        (401, None),
        (200, {"code": "CODE_AUTH_FAILED", "msg": "auth failed"}),
        (200, {"code": "CODE_ACCESS_TOKEN_INVALID", "msg": "token invalid"}),
    ],
)
async def test_auth_error(reply: Reply) -> None:
    with pytest.raises(UnifiAccessAuthenticationError):
        await make(FakeSession(default=reply)).request("GET", "/devices")


@pytest.mark.parametrize(
    "reply",
    [
        (403, None),
        (200, {"code": "CODE_UNAUTHORIZED", "msg": "no permission"}),
        (200, {"code": "CODE_OPERATION_FORBIDDEN", "msg": "forbidden"}),
    ],
)
async def test_permission_error(reply: Reply) -> None:
    with pytest.raises(UnifiAccessPermissionError):
        await make(FakeSession(default=reply)).request("GET", "/devices")


async def test_api_error_in_http_200_carries_code() -> None:
    session = FakeSession(default=(200, {"code": "CODE_PARAMS_INVALID", "msg": "bad"}))
    with pytest.raises(UnifiAccessApiError) as err:
        await make(session).request("GET", "/devices")
    assert err.value.code == "CODE_PARAMS_INVALID"
    assert "bad" in str(err.value)


@pytest.mark.parametrize(
    "reply",
    [
        (500, None),
        aiohttp.ClientConnectionError("down"),
        TimeoutError(),
        (200, ["not", "a", "dict"]),
    ],
)
async def test_connection_errors(reply: Reply) -> None:
    with pytest.raises(UnifiAccessConnectionError):
        await make(FakeSession(default=reply)).request("GET", "/devices")


async def test_missing_permissions_none() -> None:
    session = FakeSession()
    assert await make(session).missing_permissions() == set()
    probed = {
        (method, url.split("/developer", 1)[1]) for method, url, _ in session.calls
    }
    assert probed == {
        ("GET", "/devices"),
        ("GET", "/doors"),
        ("GET", "/users"),
        ("GET", "/visitors"),
        ("GET", "/webhooks/endpoints"),
        ("POST", "/system/logs"),
    }


async def test_missing_permissions_reports_each_forbidden_scope() -> None:
    forbidden = (200, {"code": "CODE_UNAUTHORIZED", "msg": "no permission"})
    session = FakeSession(
        {
            ("POST", "/system/logs"): forbidden,
            ("GET", "/webhooks/endpoints"): (403, None),
        }
    )
    assert await make(session).missing_permissions() == {
        Permission.SYSTEM_LOG,
        Permission.WEBHOOKS,
    }


async def test_missing_permissions_propagates_other_errors() -> None:
    session = FakeSession({("GET", "/users"): (401, None)})
    with pytest.raises(UnifiAccessAuthenticationError):
        await make(session).missing_permissions()


async def test_requests_have_a_time_limit() -> None:
    """The session's own limit can be minutes; a caller may set another."""
    session = FakeSession()
    client = make(session)
    await client.request("GET", "/devices")
    assert session.calls[0][2]["timeout"] == REQUEST_TIMEOUT
    longer = aiohttp.ClientTimeout(total=60)
    await client.request("GET", "/devices", timeout=longer)
    assert session.calls[1][2]["timeout"] == longer


@pytest.mark.parametrize("error", [TimeoutError(), ValueError("Expecting value")])
async def test_errors_always_say_something(error: Exception) -> None:
    """A timeout has no text of its own; a broken JSON body is a ValueError."""
    with pytest.raises(UnifiAccessConnectionError) as err:
        await make(FakeSession(default=error)).request("GET", "/devices")
    assert str(err.value) == (str(error) or "TimeoutError")


async def test_errors_never_quote_the_body() -> None:
    session = FakeSession(default=(200, ["Resident Surname"]))
    with pytest.raises(UnifiAccessConnectionError) as err:
        await make(session).request("GET", "/users")
    assert str(err.value) == "Unexpected response from /users: list"


async def test_stats_and_debug_log(caplog: pytest.LogCaptureFixture) -> None:
    url = URL("https://console.local")
    request_info = aiohttp.RequestInfo(url, "GET", CIMultiDictProxy(CIMultiDict()), url)
    session = FakeSession(
        {
            ("GET", "/users"): (401, None),
            ("GET", "/visitors"): (403, None),
            ("GET", "/doors"): aiohttp.ClientResponseError(
                request_info, (), status=502
            ),
        }
    )
    client = make(session)
    with caplog.at_level(logging.DEBUG):
        await client.request("PUT", "/visitors/v/pin_codes", json={"pin_code": "4711"})
        assert client.stats.failures == 0
        assert client.stats.last_failure is None
        for path, kind in (
            ("/users", "HTTP 401"),
            ("/visitors", "HTTP 403"),
            ("/doors", "HTTP 502"),
        ):
            with pytest.raises(UnifiAccessError):
                await client.request("GET", path)
            assert client.stats.last_failure == kind
    assert client.stats.requests == 4
    assert client.stats.failures == 3
    assert client.stats.last_failure_at is not None
    assert client.stats.slowest_s >= 0
    assert "PUT /visitors/v/pin_codes: ok in" in caplog.text
    assert "GET /doors: HTTP 502 in" in caplog.text
    assert "4711" not in caplog.text
    assert "token" not in caplog.text
