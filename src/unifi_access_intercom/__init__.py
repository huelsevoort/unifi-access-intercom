"""Async, typed client for the UniFi Access developer API."""

from .client import UnifiAccessClient
from .exceptions import (
    UnifiAccessAuthenticationError,
    UnifiAccessConnectionError,
    UnifiAccessError,
)

__version__ = "0.0.1"

__all__ = [
    "UnifiAccessAuthenticationError",
    "UnifiAccessClient",
    "UnifiAccessConnectionError",
    "UnifiAccessError",
    "__version__",
]
