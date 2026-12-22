"""Firmware versions of the Access chain devices.

No endpoint can be asked for a device's firmware. It travels with events
instead: every webhook delivery and every device update on the WebSocket
carries the device with ``firmware`` (``v1.12.16.0``). The ``updates`` topic
of the system log fills the gap until the first event: each
``access.device.upgrade`` entry names the device and the version it went to
(``v1.12.16``). Both forms are read as ``1.12.16``.

Shapes checked against the 2026-12-21 capture (Access 4.3.26).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from .parse import mapping, str_or_none

if TYPE_CHECKING:
    from collections.abc import Iterable

UPGRADE_LOG_TYPE = "access.device.upgrade"
UPDATES_TOPIC = "updates"
_VERSION = re.compile(r"v?(\d+(?:\.\d+)*)")
# Targets of an upgrade entry that are not the device itself.
_NOT_A_DEVICE = frozenset({"door", "building", "floor", "device_version"})


def parse_firmware(value: object) -> str | None:
    """Return ``1.12.16`` for ``v1.12.16`` and ``v1.12.16.0``; junk is ``None``."""
    if not isinstance(value, str) or not (match := _VERSION.fullmatch(value.strip())):
        return None
    parts = match.group(1).split(".")
    if len(parts) == 4 and parts[3] == "0":  # noqa: PLR2004 - build number
        parts = parts[:3]
    return ".".join(parts)


def upgraded_firmware(hits: Iterable[object]) -> dict[str, str]:
    """Return the newest firmware by device id from ``updates`` log hits."""
    newest: dict[str, tuple[int, str]] = {}
    for hit in hits:
        source = mapping(mapping(hit).get("_source"))
        event = mapping(source.get("event"))
        if event.get("type") != UPGRADE_LOG_TYPE or event.get("result") != "SUCCESS":
            continue
        listed = source.get("target")
        targets = [mapping(t) for t in (listed if isinstance(listed, list) else [])]
        device_id = next(
            (
                found
                for t in targets
                if t.get("type") not in _NOT_A_DEVICE
                and (found := str_or_none(t.get("id")))
            ),
            None,
        )
        firmware = next(
            (
                parse_firmware(t.get("display_name"))
                for t in targets
                if t.get("type") == "device_version"
            ),
            None,
        )
        if device_id is None or firmware is None:
            continue
        published = event.get("published")
        when = published if isinstance(published, int) else 0
        if device_id not in newest or when > newest[device_id][0]:
            newest[device_id] = (when, firmware)
    return {device_id: firmware for device_id, (_, firmware) in newest.items()}
