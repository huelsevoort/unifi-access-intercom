"""Async, typed client for the UniFi Access developer API."""

from .client import DEFAULT_PORT, Permission, UnifiAccessClient
from .exceptions import (
    UnifiAccessApiError,
    UnifiAccessAuthenticationError,
    UnifiAccessConnectionError,
    UnifiAccessError,
    UnifiAccessPermissionError,
)
from .models import Device, DeviceKind, Door, Topology, parse_yes_no

__version__ = "0.1.0"

__all__ = [
    "DEFAULT_PORT",
    "Device",
    "DeviceKind",
    "Door",
    "Permission",
    "Topology",
    "UnifiAccessApiError",
    "UnifiAccessAuthenticationError",
    "UnifiAccessClient",
    "UnifiAccessConnectionError",
    "UnifiAccessError",
    "UnifiAccessPermissionError",
    "__version__",
    "parse_yes_no",
]
