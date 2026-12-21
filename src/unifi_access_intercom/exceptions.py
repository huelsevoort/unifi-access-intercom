"""Exceptions raised by the client."""


class UnifiAccessError(Exception):
    """Base error for all client errors."""


class UnifiAccessConnectionError(UnifiAccessError):
    """The controller could not be reached or answered with an error."""


class UnifiAccessAuthenticationError(UnifiAccessError):
    """The controller rejected the API token."""
