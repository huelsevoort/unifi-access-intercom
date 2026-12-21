"""Async, typed client for the UniFi Access developer API."""

from .client import DEFAULT_PORT, Permission, UnifiAccessClient
from .events import (
    AccessEvent,
    DeviceUpdate,
    LocationUpdate,
    LogAdded,
    RemoteUnlock,
    RemoteView,
    RemoteViewChange,
    SettingUpdate,
    parse_event,
)
from .exceptions import (
    UnifiAccessApiError,
    UnifiAccessAuthenticationError,
    UnifiAccessConnectionError,
    UnifiAccessError,
    UnifiAccessPermissionError,
)
from .models import Device, DeviceKind, Door, Topology, parse_yes_no
from .stream import EventStream

__version__ = "0.3.0"

__all__ = [
    "DEFAULT_PORT",
    "AccessEvent",
    "Device",
    "DeviceKind",
    "DeviceUpdate",
    "Door",
    "EventStream",
    "LocationUpdate",
    "LogAdded",
    "Permission",
    "RemoteUnlock",
    "RemoteView",
    "RemoteViewChange",
    "SettingUpdate",
    "Topology",
    "UnifiAccessApiError",
    "UnifiAccessAuthenticationError",
    "UnifiAccessClient",
    "UnifiAccessConnectionError",
    "UnifiAccessError",
    "UnifiAccessPermissionError",
    "__version__",
    "parse_event",
    "parse_yes_no",
]
