"""Exceptions raised by the client."""

from __future__ import annotations


class UnifiAccessError(Exception):
    """Base error for all client errors."""


class UnifiAccessConnectionError(UnifiAccessError):
    """The controller could not be reached or sent an unreadable answer."""


class UnifiAccessApiError(UnifiAccessError):
    """The controller answered with a non-``SUCCESS`` envelope ``code``.

    The developer API reports most errors as HTTP 200 with an error ``code``.
    """

    def __init__(self, code: str, message: str = "") -> None:
        """Keep the envelope ``code`` for callers that branch on it."""
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code


class UnifiAccessAuthenticationError(UnifiAccessApiError):
    """The controller rejected the API token."""


class UnifiAccessPermissionError(UnifiAccessApiError):
    """The API token is valid but lacks the permission for this call."""


class WebhookSignatureError(UnifiAccessError):
    """A webhook delivery was not signed by the controller, or long ago."""
