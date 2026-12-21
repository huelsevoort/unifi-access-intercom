"""Client for the UniFi Access developer API."""

from __future__ import annotations

import asyncio
from enum import StrEnum
from http import HTTPStatus
from typing import Any

import aiohttp

from .exceptions import (
    UnifiAccessApiError,
    UnifiAccessAuthenticationError,
    UnifiAccessConnectionError,
    UnifiAccessPermissionError,
)
from .models import Topology

DEFAULT_PORT = 12445
API_PREFIX = "/api/v1/developer"
NOTIFICATIONS_PATH = "/devices/notifications"

_AUTH_CODES = frozenset({"CODE_AUTH_FAILED", "CODE_ACCESS_TOKEN_INVALID"})
_PERMISSION_CODES = frozenset({"CODE_UNAUTHORIZED", "CODE_OPERATION_FORBIDDEN"})


class Permission(StrEnum):
    """Token permission scopes the integration reads, as named in the Access app."""

    DEVICES = "devices"
    LOCATIONS = "locations"
    USERS = "users"
    VISITORS = "visitors"
    SYSTEM_LOG = "system_log"
    WEBHOOKS = "webhooks"


# One cheap read per scope. Edit rights cannot be probed without side effects.
_PROBES: dict[Permission, tuple[str, str, dict[str, Any]]] = {
    Permission.DEVICES: ("GET", "/devices", {}),
    Permission.LOCATIONS: ("GET", "/doors", {}),
    Permission.USERS: ("GET", "/users", {"params": {"page_size": 1}}),
    Permission.VISITORS: ("GET", "/visitors", {"params": {"page_size": 1}}),
    Permission.WEBHOOKS: ("GET", "/webhooks/endpoints", {}),
    Permission.SYSTEM_LOG: (
        "POST",
        "/system/logs",
        {"params": {"page_size": 1}, "json": {"topic": "all"}},
    ),
}


class UnifiAccessClient:
    """Talk to one UniFi Access controller through its developer API.

    The caller owns the injected ``aiohttp.ClientSession`` and closes it.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        api_token: str,
        *,
        port: int = DEFAULT_PORT,
        verify_ssl: bool = True,
    ) -> None:
        """Set up the client; no request is made here."""
        self._session = session
        self._base_url = f"https://{host}:{port}{API_PREFIX}"
        self._ws_url = f"wss://{host}:{port}{API_PREFIX}{NOTIFICATIONS_PATH}"
        self._headers = {"Authorization": f"Bearer {api_token}"}
        self._ssl = verify_ssl

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:  # noqa: ANN401
        """Send a request and return the ``data`` field of the response envelope."""
        url = f"{self._base_url}{path}"
        try:
            async with self._session.request(
                method, url, headers=self._headers, ssl=self._ssl, **kwargs
            ) as resp:
                status = resp.status
                if status not in {HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN}:
                    resp.raise_for_status()
                    body = await resp.json()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise UnifiAccessConnectionError(str(err)) from err
        if status == HTTPStatus.UNAUTHORIZED:
            raise UnifiAccessAuthenticationError(str(status))
        if status == HTTPStatus.FORBIDDEN:
            raise UnifiAccessPermissionError(str(status))
        if not isinstance(body, dict):
            msg = f"Unexpected response from {path}: {body!r}"
            raise UnifiAccessConnectionError(msg)
        code = str(body.get("code"))
        if code == "SUCCESS":
            return body.get("data")
        message = str(body.get("msg") or "")
        if code in _AUTH_CODES:
            raise UnifiAccessAuthenticationError(code, message)
        if code in _PERMISSION_CODES:
            raise UnifiAccessPermissionError(code, message)
        raise UnifiAccessApiError(code, message)

    async def ws_connect(self) -> aiohttp.ClientWebSocketResponse:
        """Open the notification WebSocket; ``EventStream`` wraps this."""
        return await self._session.ws_connect(
            self._ws_url, headers=self._headers, ssl=self._ssl
        )

    async def get_topology(self) -> Topology:
        """Read devices and Doors and join them into the Access chain."""
        devices, doors = await asyncio.gather(
            self.request("GET", "/devices"), self.request("GET", "/doors")
        )
        return Topology.from_api(devices, doors)

    async def missing_permissions(self) -> set[Permission]:
        """Probe each scope with a read and return those the token lacks.

        Errors other than a missing permission (bad token, unreachable) raise.
        """

        async def lacks(permission: Permission) -> bool:
            method, path, kwargs = _PROBES[permission]
            try:
                await self.request(method, path, **kwargs)
            except UnifiAccessPermissionError:
                return True
            return False

        results = await asyncio.gather(*(lacks(p) for p in Permission))
        return {p for p, missing in zip(Permission, results, strict=True) if missing}
