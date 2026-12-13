"""Client for the UniFi Access developer API."""

from __future__ import annotations

from http import HTTPStatus
from typing import Any

import aiohttp

from .exceptions import UnifiAccessAuthenticationError, UnifiAccessConnectionError

DEFAULT_PORT = 12445
API_PREFIX = "/api/v1/developer"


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
                if status != HTTPStatus.UNAUTHORIZED:
                    resp.raise_for_status()
                    body = await resp.json()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise UnifiAccessConnectionError(str(err)) from err
        if status == HTTPStatus.UNAUTHORIZED:
            raise UnifiAccessAuthenticationError
        if not isinstance(body, dict) or body.get("code") != "SUCCESS":
            msg = f"Unexpected response from {path}: {body!r}"
            raise UnifiAccessConnectionError(msg)
        return body.get("data")
