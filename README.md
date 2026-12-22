# unifi-access-intercom

Async, typed Python client for the official UniFi Access developer API, focused on the Intercom G3 and its Access chain (Intercom, Intercom Viewer, Doors). Built for the Home Assistant integration `unifi_access_intercom` (huelsevoort/access-intercom-homeassistant).

Status: pre-alpha. Available so far:

- `UnifiAccessClient.request()`: the response envelope's `code` decides success (the API reports errors as HTTP 200), with distinct `UnifiAccessAuthenticationError` (bad token) and `UnifiAccessPermissionError` (token lacks a scope). A request gives up after 20 s (5 s to connect) unless you pass `timeout`. The debug log names each request with its outcome and duration, never a body; `UnifiAccessClient.stats` counts requests and failures.
- `UnifiAccessClient.get_topology()`: joins `GET /devices` (a list of lists per location) and `GET /doors` into a `Topology` of Intercoms, Hubs, Intercom Viewers and Doors; unknown device types are kept as `DeviceKind.UNKNOWN` and still show up in `Topology.devices_at(door)`.
- `UnifiAccessClient.get_static(path)`: downloads a static resource from `GET /system/static/…`, such as a Door's `thumbnail_path` (`Door.thumbnail_updated_at` says when it changed); error envelopes raise like any other call.
- `UnifiAccessClient.missing_permissions()`: probes one read per token scope.
- `EventStream`: keeps the notification WebSocket (`/devices/notifications`) open, reconnects with capped exponential backoff (1 s doubling to 60 s, reset after a good connection), treats 30 s without a frame as a dead link, gives up on a handshake after 15 s, and reports connection changes once each. A frame it cannot read is skipped and counted (`unreadable`). `parse_event()` turns frames into typed events (`DeviceUpdate`, `LocationUpdate`, `SettingUpdate`, `RemoteUnlock`, `LogAdded`, `RemoteView`, `RemoteViewChange`), skips the `Hello` heartbeat, and passes unknown events through as `AccessEvent` with the raw frame. A rejected token stops the stream with `UnifiAccessAuthenticationError` / `UnifiAccessPermissionError`.
- `UnifiAccessClient.unlock_door(door_id, actor_id=…, actor_name=…)`: unlocks a Door once (`PUT /doors/:id/unlock`); the actor shows up in the Access system log.
- `LocationUpdate.is_locked` / `is_open` carry pushed lock and door position state (v2 `state.lock` / `state.dps`, or the v1 relay fields).
- Call targets: `DeviceUpdate.call_targets` parses the Intercom's undocumented `extensions[]` (`intercom_pair`) into `CallTarget(id, viewer_ids, has_app_users)`, or `None` when the frame has no such list. `UnifiAccessClient.get_call_target_names(since=…)` names them from the system log (`access.remotecall.request`, `directory` target, numeric order prefix stripped by `strip_order_prefix()`).
- `UnifiAccessClient.get_system_logs(topic="all", since=…, until=…)` reads `POST /system/logs` page by page.
- Webhooks: `list_webhooks()`, `create_webhook()`, `update_webhook()`, `delete_webhook()` manage controller endpoints for `RING_WEBHOOK_EVENTS` (`access.doorbell.incoming`, `access.doorbell.completed`, `access.door.unlock`). `read_delivery(secret, header, body)` checks `Signature: t=…,v1=…` (HMAC-SHA256 over `"<t>.<body>"`, 5-minute window) and returns the delivery with `sent_at`: `DoorbellIncoming` (request id, Call target id and name, capture path), `DoorbellCompleted` (`outcome`: 400 answered, 105 missed, else ended) or `DoorUnlockDelivery`. It raises `WebhookSignatureError` for a wrong or old signature and returns `None` for a signed body that is no event.
- Ring fallback: `parse_ring_log(hit)` turns system log hits into `LogRing` (`access.remotecall.request`, with Call target and capture id) or `LogMissedCall` (`access.door.unlock` `BLOCKED` with log key `access.doorbell.missed.*`). `SystemLogPoller.poll()` returns only entries new since the last poll, oldest first, de-duplicated by log id; its first poll sets a baseline so old Rings never fire.
- Door access: `LogAdded.access` (and `parse_access_log(hit)` for system log hits) gives an `AccessLogEntry` with `method` (`viewer`, `app`, `remote`, `pin`, `nfc`, `touch_pass`, `qr`, `face`, `other`), `result` (`granted`, `blocked`, `unknown`), actor type and id, the raw `credential_provider`, and a capture id. Missed Rings, logged as blocked unlocks, are left out. `actor_name` is a person's name: keep it out of anything shared.
- Lock rules and emergency (ADR 0002): `get_lock_rule()` / `set_lock_rule(door, LockRuleType, interval=…)` on `/doors/:id/lock_rule` (`keep_lock`, `keep_unlock`, `custom` with minutes, `reset` ends a temporary unlock, `lock_early` a running schedule, `lock_now` both; `schedule` is read-only), `get_emergency()` / `set_emergency(EmergencyStatus(evacuation, lockdown))` on `/doors/settings/emergency`. `SettingUpdate` carries pushed `evacuation`, `lockdown` and `pin_code_length`.
- Visitors (ADR 0002): `create_visitor(first, last, start=…, end=…, door_ids=[…])`, `generate_pin()` (the controller picks a free PIN of the site's length), `assign_pin()`, `assign_qr()`, `download_qr()` (image bytes), `cancel_visitor()`, `delete_visitor()` (force). `get_access_methods(device_id)` and `DeviceUpdate.access_methods` say whether PIN and QR are enabled on the Intercom; the library never changes that.
- Firmware: `DeviceUpdate.firmware` and `WebhookDelivery.firmware` name the device's version (`1.12.16`), `UnifiAccessClient.get_upgraded_firmware(since=…)` reads the last upgrades from the system log. No endpoint can be asked for it.
- Hints at something to read again: `LocationUpdate.lock_rule_state` differs once a Door is held by another lock rule, `LogAdded.maybe_missed_ring` is set for a log entry that is probably a missed Ring.
- `Topology.door(id)`, `Topology.device(id)` and `Topology.devices` look things up.
- `Topology.with_online()` and `Topology.with_door_state()` apply pushed changes.
- `parse_yes_no()` for the API's `"yes"`/`"no"` settings.

## Development

```sh
uv sync
uv run ruff check . && uv run mypy && uv run pytest
```

The client never creates its own HTTP session: pass in an `aiohttp.ClientSession` you own (in Home Assistant, `async_get_clientsession`).

## Releasing

Bump `__version__` in `src/unifi_access_intercom/__init__.py`, then publish a GitHub release tagged `v<version>`. The `Release` workflow checks the tag against the version, builds, and uploads to PyPI through trusted publishing (no token stored in the repo).
