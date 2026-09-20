"""Shared entity base + payload helpers."""

from __future__ import annotations

import re
from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import DongleCoordinator


def parse_hhmmss(value: Any) -> int | None:
    """``"01:15:00"`` -> minutes. Returns None on anything unexpected."""
    if not isinstance(value, str):
        return None
    if not re.fullmatch(r"[0-9]+:[0-5][0-9]:[0-5][0-9]", value):
        return None
    parts = value.split(":")
    try:
        hours, minutes, seconds = (int(p) for p in parts)
    except ValueError:
        return None
    return hours * 60 + minutes + (1 if seconds >= 30 else 0)


class DongleEntity(CoordinatorEntity[DongleCoordinator]):
    """Base for every entity backed by one appliance."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: DongleCoordinator, key: str, index: str = "0"
    ) -> None:
        super().__init__(coordinator)
        self.index = index
        discovery = coordinator.catalog[index]
        uuid = discovery["uuid"]
        self._attr_unique_id = f"{uuid}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, str(uuid))},
            manufacturer=discovery["manufacturer"],
            model=discovery["model"],
            name=discovery["name"],
            sw_version=discovery["sw_version"] or None,
            configuration_url=f"https://{coordinator.client.host}:8888/devices/{index}",
        )

    @property
    def _device(self) -> dict[str, Any]:
        return (self.coordinator.data or {}).get(self.index, {})

    @property
    def _operation(self) -> dict[str, Any]:
        return self._device.get("Operation", {}) or {}

    @property
    def _appliance(self) -> dict[str, Any]:
        """The device-specific block.

        Confusingly, Samsung labels this ``Washer`` on *both* washers and
        dryers -- the dryer just puts ``dryLevel``/``dryTime`` in it where the
        washer puts ``soilLevel``/``spinLevel``.
        """
        return self._device.get("Washer", {}) or {}

    @property
    def available(self) -> bool:
        return (
            super().available
            and bool(self._device)
            and self._device.get("connected") is not False
        )
