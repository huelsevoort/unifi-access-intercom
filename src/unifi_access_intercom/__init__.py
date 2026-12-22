"""Async, typed client for the UniFi Access developer API."""

from .accesslog import AccessLogEntry, AccessMethod, AccessResult, parse_access_log
from .client import DEFAULT_PORT, ClientStats, Permission, UnifiAccessClient
from .directory import (
    CallTarget,
    call_target_names,
    parse_call_targets,
    ring_directory_targets,
    strip_order_prefix,
)
from .doors import EmergencyStatus, LockRule, LockRuleType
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
    WebhookSignatureError,
)
from .logpoll import LogMissedCall, LogRing, SystemLogPoller, parse_ring_log
from .models import Device, DeviceKind, Door, Topology, parse_yes_no
from .stream import EventStream
from .visitors import AccessMethods, Visitor
from .webhooks import (
    RING_WEBHOOK_EVENTS,
    SIGNATURE_HEADER,
    DoorbellCompleted,
    DoorbellIncoming,
    DoorUnlockDelivery,
    RingOutcome,
    WebhookDelivery,
    WebhookEndpoint,
    read_delivery,
)

__version__ = "0.6.1"

__all__ = [
    "DEFAULT_PORT",
    "RING_WEBHOOK_EVENTS",
    "SIGNATURE_HEADER",
    "AccessEvent",
    "AccessLogEntry",
    "AccessMethod",
    "AccessMethods",
    "AccessResult",
    "CallTarget",
    "ClientStats",
    "Device",
    "DeviceKind",
    "DeviceUpdate",
    "Door",
    "DoorUnlockDelivery",
    "DoorbellCompleted",
    "DoorbellIncoming",
    "EmergencyStatus",
    "EventStream",
    "LocationUpdate",
    "LockRule",
    "LockRuleType",
    "LogAdded",
    "LogMissedCall",
    "LogRing",
    "Permission",
    "RemoteUnlock",
    "RemoteView",
    "RemoteViewChange",
    "RingOutcome",
    "SettingUpdate",
    "SystemLogPoller",
    "Topology",
    "UnifiAccessApiError",
    "UnifiAccessAuthenticationError",
    "UnifiAccessClient",
    "UnifiAccessConnectionError",
    "UnifiAccessError",
    "UnifiAccessPermissionError",
    "Visitor",
    "WebhookDelivery",
    "WebhookEndpoint",
    "WebhookSignatureError",
    "__version__",
    "call_target_names",
    "parse_access_log",
    "parse_call_targets",
    "parse_event",
    "parse_ring_log",
    "parse_yes_no",
    "read_delivery",
    "ring_directory_targets",
    "strip_order_prefix",
]
