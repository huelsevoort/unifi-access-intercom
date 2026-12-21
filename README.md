# unifi-access-intercom

Async, typed Python client for the official UniFi Access developer API, focused on the Intercom G3 and its Access chain (Intercom, Intercom Viewer, Doors). Built for the Home Assistant integration `unifi_access_intercom` (huelsevoort/access-intercom-homeassistant).

Status: pre-alpha. Available so far:

- `UnifiAccessClient.request()`: the response envelope's `code` decides success (the API reports errors as HTTP 200), with distinct `UnifiAccessAuthenticationError` (bad token) and `UnifiAccessPermissionError` (token lacks a scope).
- `UnifiAccessClient.get_topology()`: joins `GET /devices` (a list of lists per location) and `GET /doors` into a `Topology` of Intercoms, Hubs, Intercom Viewers and Doors; unknown device types are kept as `DeviceKind.UNKNOWN` and still show up in `Topology.devices_at(door)`.
<<<<<<< HEAD
- `UnifiAccessClient.get_static(path)`: downloads a static resource from `GET /system/static/…`, such as a Door's `thumbnail_path` (`Door.thumbnail_updated_at` says when it changed); error envelopes raise like any other call.
=======
>>>>>>> origin/main
- `UnifiAccessClient.missing_permissions()`: probes one read per token scope.
- `parse_yes_no()` for the API's `"yes"`/`"no"` settings.

## Development

```sh
uv sync
uv run ruff check . && uv run mypy && uv run pytest
```

The client never creates its own HTTP session: pass in an `aiohttp.ClientSession` you own (in Home Assistant, `async_get_clientsession`).

## Releasing

Bump `__version__` in `src/unifi_access_intercom/__init__.py`, then publish a GitHub release tagged `v<version>`. The `Release` workflow checks the tag against the version, builds, and uploads to PyPI through trusted publishing (no token stored in the repo).
