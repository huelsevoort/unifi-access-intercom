import aiohttp
import pytest

from unifi_access_intercom import (
    Permission,
    UnifiAccessApiError,
    UnifiAccessAuthenticationError,
    UnifiAccessConnectionError,
    UnifiAccessPermissionError,
)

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
