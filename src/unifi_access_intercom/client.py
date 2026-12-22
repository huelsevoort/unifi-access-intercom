"""Client for the UniFi Access developer API."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from http import HTTPStatus
from typing import Any

import aiohttp

from .directory import call_target_names
from .doors import SETTABLE_LOCK_RULES, EmergencyStatus, LockRule, LockRuleType
from .exceptions import (
    UnifiAccessApiError,
    UnifiAccessAuthenticationError,
    UnifiAccessConnectionError,
    UnifiAccessPermissionError,
)
from .firmware import UPDATES_TOPIC, upgraded_firmware
from .models import Topology
from .visitors import AccessMethods, Visitor
from .webhooks import RING_WEBHOOK_EVENTS, WebhookEndpoint

_LOGGER = logging.getLogger(__package__)

DEFAULT_PORT = 12445
API_PREFIX = "/api/v1/developer"
NOTIFICATIONS_PATH = "/devices/notifications"
# A controller answers within a second; one that restarts may accept a
# connection and then stay silent. The session's own limit can be minutes.
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=20, sock_connect=5)
WS_CONNECT_TIMEOUT = 15.0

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


@dataclass(slots=True)
class ClientStats:
    """How requests went so far, with nothing that identifies a site."""

    requests: int = 0
    failures: int = 0
    slowest_s: float = 0.0
    # The kind of the last failure (``HTTP 502``, ``TimeoutError``) and when.
    last_failure: str | None = None
    last_failure_at: datetime | None = None


def _kind(err: Exception) -> str:
    if isinstance(err, aiohttp.ClientResponseError):
        return f"HTTP {err.status}"
    return type(err).__name__


class UnifiAccessClient:
    """Talk to one UniFi Access controller through its developer API.

    The caller owns the injected ``aiohttp.ClientSession`` and closes it.
    Each request has its own time limit; pass ``timeout`` to ``request`` for
    another one. The debug log names each request with its outcome and
    duration, never a body: those hold PINs, names and secrets.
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
        self.stats = ClientStats()

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:  # noqa: ANN401
        """Send a request and return the ``data`` field of the response envelope."""
        body = await self._send(method, path, json_body=True, **kwargs)
        return _unwrap(path, body)

    async def get_static(self, path: str) -> bytes:
        """Download a static resource, such as a Door's ``thumbnail_path`` image.

        Errors still come as a JSON envelope (HTTP 200), so those raise.
        """
        path = f"/system/static/{path.lstrip('/')}"
        body = await self._send("GET", path, json_body=False)
        if isinstance(body, bytes):
            return body
        _unwrap(path, body)
        code, msg = "SUCCESS", f"No resource at {path}"
        raise UnifiAccessApiError(code, msg)

    async def _send(
        self,
        method: str,
        path: str,
        *,
        json_body: bool,
        **kwargs: Any,  # noqa: ANN401
    ) -> Any:  # noqa: ANN401
        """Send a request; return parsed JSON, or raw bytes for non-JSON bodies."""
        url = f"{self._base_url}{path}"
        kwargs.setdefault("timeout", REQUEST_TIMEOUT)
        started = time.monotonic()
        try:
            async with self._session.request(
                method, url, headers=self._headers, ssl=self._ssl, **kwargs
            ) as resp:
                status = resp.status
                if status not in {HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN}:
                    resp.raise_for_status()
                    if json_body or resp.content_type == "application/json":
                        body = await resp.json()
                    else:
                        body = await resp.read()
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            # ValueError: a body that claims to be JSON and is not.
            kind = _kind(err)
            self._note(method, path, started, failure=kind)
            raise UnifiAccessConnectionError(str(err) or kind) from err
        if status == HTTPStatus.UNAUTHORIZED:
            self._note(method, path, started, failure="HTTP 401")
            raise UnifiAccessAuthenticationError(str(status))
        if status == HTTPStatus.FORBIDDEN:
            self._note(method, path, started, failure="HTTP 403")
            raise UnifiAccessPermissionError(str(status))
        self._note(method, path, started)
        return body

    def _note(
        self, method: str, path: str, started: float, *, failure: str | None = None
    ) -> None:
        """Count a request and name it in the debug log."""
        took = time.monotonic() - started
        stats = self.stats
        stats.requests += 1
        stats.slowest_s = max(stats.slowest_s, took)
        if failure is not None:
            stats.failures += 1
            stats.last_failure = failure
            stats.last_failure_at = datetime.now(UTC)
        _LOGGER.debug("%s %s: %s in %.2f s", method, path, failure or "ok", took)

    async def ws_connect(self) -> aiohttp.ClientWebSocketResponse:
        """Open the notification WebSocket; ``EventStream`` wraps this.

        Raises ``TimeoutError`` when the handshake takes too long.
        """
        async with asyncio.timeout(WS_CONNECT_TIMEOUT):
            return await self._session.ws_connect(
                self._ws_url, headers=self._headers, ssl=self._ssl
            )

    async def get_topology(self) -> Topology:
        """Read devices and Doors and join them into the Access chain."""
        devices, doors = await asyncio.gather(
            self.request("GET", "/devices"), self.request("GET", "/doors")
        )
        return Topology.from_api(devices, doors)

    async def unlock_door(
        self,
        door_id: str,
        *,
        actor_id: str | None = None,
        actor_name: str | None = None,
    ) -> None:
        """Unlock a Door once; the controller locks it again by itself.

        ``actor_id`` and ``actor_name`` show up in the Access system log as
        who unlocked it; the API expects both or neither.
        """
        kwargs: dict[str, Any] = {}
        if actor_id is not None and actor_name is not None:
            kwargs["json"] = {"actor_id": actor_id, "actor_name": actor_name}
        await self.request("PUT", f"/doors/{door_id}/unlock", **kwargs)

    async def get_lock_rule(self, door_id: str) -> LockRule:
        """Read a Door's lock rule."""
        return LockRule.from_api(
            await self.request("GET", f"/doors/{door_id}/lock_rule")
        )

    async def set_lock_rule(
        self, door_id: str, rule: LockRuleType, *, interval: int | None = None
    ) -> None:
        """Set a Door's lock rule; ``custom`` needs ``interval`` in minutes.

        ``reset`` returns to the schedule, ``lock_early`` ends a temporary
        unlock now. Bad combinations raise ``ValueError`` before any call.
        """
        if rule not in SETTABLE_LOCK_RULES:
            msg = f"Cannot set lock rule {rule}"
            raise ValueError(msg)
        if (rule is LockRuleType.CUSTOM) != (interval is not None) or (
            interval is not None and interval < 1
        ):
            msg = "A custom lock rule needs an interval of at least 1 minute"
            raise ValueError(msg)
        body: dict[str, Any] = {"type": rule.value}
        if interval is not None:
            body["interval"] = interval
        await self.request("PUT", f"/doors/{door_id}/lock_rule", json=body)

    async def get_emergency(self) -> EmergencyStatus:
        """Read the site-wide evacuation and lockdown status."""
        return EmergencyStatus.from_api(
            await self.request("GET", "/doors/settings/emergency")
        )

    async def set_emergency(self, status: EmergencyStatus) -> None:
        """Set evacuation and lockdown for the whole site."""
        await self.request(
            "PUT",
            "/doors/settings/emergency",
            json={"evacuation": status.evacuation, "lockdown": status.lockdown},
        )

    async def create_visitor(  # noqa: PLR0913
        self,
        first_name: str,
        last_name: str,
        *,
        start: datetime,
        end: datetime,
        door_ids: list[str],
        visit_reason: str = "Others",
    ) -> Visitor:
        """Create a visitor allowed through the given Doors between two times.

        The controller groups the Doors into an automatic door group.
        """
        if end <= start:
            msg = "A visitor's end must be after its start"
            raise ValueError(msg)
        body = {
            "first_name": first_name,
            "last_name": last_name,
            "start_time": int(start.timestamp()),
            "end_time": int(end.timestamp()),
            "visit_reason": visit_reason,
            "resources": [{"id": door_id, "type": "door"} for door_id in door_ids],
        }
        data = await self.request("POST", "/visitors", json=body)
        if not isinstance(data, dict) or "id" not in data:
            code, msg = "SUCCESS", "No visitor in answer"
            raise UnifiAccessApiError(code, msg)
        return Visitor.from_api(data)

    async def generate_pin(self) -> str:
        """Let the controller generate a free PIN of the site's PIN length."""
        data = await self.request("POST", "/credentials/pin_codes")
        if isinstance(data, int) and not isinstance(data, bool):
            data = str(data)
        if not isinstance(data, str) or not data:
            code, msg = "SUCCESS", "No PIN in answer"
            raise UnifiAccessApiError(code, msg)
        return data

    async def assign_pin(self, visitor_id: str, pin: str) -> None:
        """Give a visitor a PIN (the API only ever returns its hash)."""
        await self.request(
            "PUT", f"/visitors/{visitor_id}/pin_codes", json={"pin_code": pin}
        )

    async def assign_qr(self, visitor_id: str) -> None:
        """Give a visitor a QR code (Access 3.3.10 or newer)."""
        await self.request("PUT", f"/visitors/{visitor_id}/qr_codes")

    async def download_qr(self, visitor_id: str) -> bytes:
        """Download a visitor's QR code image."""
        path = f"/credentials/qr_codes/download/{visitor_id}"
        body = await self._send("GET", path, json_body=False)
        if isinstance(body, bytes):
            return body
        _unwrap(path, body)
        code, msg = "SUCCESS", f"No QR code image at {path}"
        raise UnifiAccessApiError(code, msg)

    async def cancel_visitor(self, visitor_id: str) -> None:
        """Cancel a visitor; the record stays on the controller."""
        await self.request("DELETE", f"/visitors/{visitor_id}")

    async def delete_visitor(self, visitor_id: str) -> None:
        """Delete a visitor for good."""
        await self.request(
            "DELETE", f"/visitors/{visitor_id}", params={"is_force": "true"}
        )

    async def get_access_methods(self, device_id: str) -> AccessMethods:
        """Read which access methods are enabled on a device (never changed)."""
        data = await self.request("GET", f"/devices/{device_id}/settings")
        raw = data.get("access_methods") if isinstance(data, dict) else None
        return AccessMethods.from_api(raw)

    async def get_system_logs(
        self,
        *,
        topic: str = "all",
        since: datetime | None = None,
        until: datetime | None = None,
        page_size: int = 100,
        max_pages: int = 10,
    ) -> list[dict[str, Any]]:
        """Read system log hits, newest first, page by page.

        ``topic: "all"`` is undocumented but works (Access 4.3.26). Paging
        stops at the first short page or after ``max_pages``; stopping on a
        full page logs a warning, because the oldest hits are then missing.
        """
        body: dict[str, Any] = {"topic": topic}
        if since is not None:
            body["since"] = int(since.timestamp())
        if until is not None:
            body["until"] = int(until.timestamp())
        hits: list[dict[str, Any]] = []
        for page in range(1, max_pages + 1):
            data = await self.request(
                "POST",
                "/system/logs",
                params={"page_num": page, "page_size": page_size},
                json=body,
            )
            raw = data.get("hits") if isinstance(data, dict) else data
            items = raw if isinstance(raw, list) else []
            hits.extend(item for item in items if isinstance(item, dict))
            if len(items) < page_size:
                break
        else:
            _LOGGER.warning(
                "System log read stopped after %s pages of %s; older hits in "
                "the window were not read",
                max_pages,
                page_size,
            )
        return hits

    async def get_call_target_names(self, *, since: datetime) -> dict[str, str]:
        """Name the Call targets rung since a time, from the system log."""
        return call_target_names(await self.get_system_logs(since=since))

    async def get_upgraded_firmware(self, *, since: datetime) -> dict[str, str]:
        """Return the firmware devices upgraded to since a time, by device id.

        From the system log; events carry the version from then on.
        """
        hits = await self.get_system_logs(topic=UPDATES_TOPIC, since=since)
        return upgraded_firmware(hits)

    async def list_webhooks(self) -> list[WebhookEndpoint]:
        """List the controller's webhook endpoints, secrets included."""
        data = await self.request("GET", "/webhooks/endpoints")
        return [
            WebhookEndpoint.from_api(item)
            for item in (data if isinstance(data, list) else [])
            if isinstance(item, dict) and "id" in item
        ]

    async def create_webhook(
        self,
        name: str,
        endpoint: str,
        *,
        events: tuple[str, ...] = RING_WEBHOOK_EVENTS,
    ) -> WebhookEndpoint:
        """Register a webhook endpoint; the answer carries its secret."""
        body = {"name": name, "endpoint": endpoint, "events": list(events)}
        data = await self.request("POST", "/webhooks/endpoints", json=body)
        if not (isinstance(data, dict) and "id" in data):
            code, msg = "SUCCESS", "Webhook answer without an endpoint"
            raise UnifiAccessApiError(code, msg)
        return WebhookEndpoint.from_api(data)

    async def update_webhook(
        self,
        webhook_id: str,
        name: str,
        endpoint: str,
        *,
        events: tuple[str, ...] = RING_WEBHOOK_EVENTS,
    ) -> WebhookEndpoint:
        """Point an existing endpoint at a new URL or event list."""
        body = {"name": name, "endpoint": endpoint, "events": list(events)}
        data = await self.request("PUT", f"/webhooks/endpoints/{webhook_id}", json=body)
        if isinstance(data, dict) and "id" in data:
            return WebhookEndpoint.from_api(data)
        return WebhookEndpoint(webhook_id, name, endpoint, events)

    async def delete_webhook(self, webhook_id: str) -> None:
        """Remove a webhook endpoint from the controller."""
        await self.request("DELETE", f"/webhooks/endpoints/{webhook_id}")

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


def _unwrap(path: str, body: object) -> Any:  # noqa: ANN401
    """Return the envelope's ``data``, or raise for a non-``SUCCESS`` code."""
    if not isinstance(body, dict):
        msg = f"Unexpected response from {path}: {type(body).__name__}"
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
