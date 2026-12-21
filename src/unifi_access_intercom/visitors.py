"""Visitors and the Intercom's access methods (ADR 0002, #16).

A visitor PIN or QR code only opens the Door if that method is enabled on
the Intercom (on the owner's site only Touch Pass is). This library reads
the setting but never changes it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .models import parse_yes_no

PIN_CODE = "pin_code"
QR_CODE = "qr_code"


@dataclass(frozen=True, slots=True)
class Visitor:
    """A created visitor (status: 1 upcoming … 6 active, per the API)."""

    id: str
    status: int | None = None

    @classmethod
    def from_api(cls, raw: dict[str, Any]) -> Visitor:
        """Build from one API object; ``id`` is required."""
        status = raw.get("status")
        return cls(
            id=str(raw["id"]),
            status=status
            if isinstance(status, int) and not isinstance(status, bool)
            else None,
        )


def _enabled(value: object) -> bool | None:
    if isinstance(value, dict):
        value = value.get("enabled")
    try:
        return parse_yes_no(value)
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class AccessMethods:
    """Which access methods are enabled on a device, by API name."""

    enabled: dict[str, bool] = field(default_factory=dict)

    @classmethod
    def from_api(cls, methods: object) -> AccessMethods:
        """Build from an ``access_methods`` / ``access_method`` map."""
        if not isinstance(methods, dict):
            return cls()
        parsed = {str(k): _enabled(v) for k, v in methods.items()}
        return cls({k: v for k, v in parsed.items() if v is not None})

    @property
    def pin(self) -> bool | None:
        """Whether PIN entry is enabled; ``None`` when unknown."""
        return self.enabled.get(PIN_CODE)

    @property
    def qr(self) -> bool | None:
        """Whether QR codes are enabled; ``None`` when unknown."""
        return self.enabled.get(QR_CODE)
