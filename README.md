# unifi-access-intercom

Async, typed Python client for the official UniFi Access developer API, focused on the Intercom G3 and its Access chain (Intercom, Intercom Viewer, Doors). Built for the Home Assistant integration `unifi_access_intercom` (huelsevoort/access-intercom-homeassistant).

Status: pre-alpha, no API surface yet.

## Development

```sh
uv sync
uv run ruff check . && uv run mypy && uv run pytest
```

The client never creates its own HTTP session: pass in an `aiohttp.ClientSession` you own (in Home Assistant, `async_get_clientsession`).

## Releasing

Bump `__version__` in `src/unifi_access_intercom/__init__.py`, then publish a GitHub release tagged `v<version>`. The `Release` workflow checks the tag against the version, builds, and uploads to PyPI through trusted publishing (no token stored in the repo).
