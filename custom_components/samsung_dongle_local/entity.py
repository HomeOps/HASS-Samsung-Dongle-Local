"""Shared entity base + payload helpers."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import DongleCoordinator, SECONDARY_DEVICE_INDEX


def parse_hhmmss(value: Any) -> int | None:
    """``"01:15:00"`` -> minutes. Returns None on anything unexpected."""
    if not isinstance(value, str):
        return None
    parts = value.split(":")
    if len(parts) != 3:
        return None
    try:
        hours, minutes, seconds = (int(p) for p in parts)
    except ValueError:
        return None
    return hours * 60 + minutes + (1 if seconds >= 30 else 0)


class DongleEntity(CoordinatorEntity[DongleCoordinator]):
    """Base for every entity backed by one appliance."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: DongleCoordinator, key: str, device_index: int = 0
    ) -> None:
        super().__init__(coordinator)
        self.device_index = device_index

        # Both compartments belong to one physical appliance, so anchor the
        # registry identity to /devices/0 even if /devices/1 carries its own
        # id/uuid fields. Keep existing primary unique IDs unchanged.
        primary = coordinator.data or {}
        uuid = primary.get("uuid") or coordinator.client.host
        if device_index == SECONDARY_DEVICE_INDEX:
            self._attr_unique_id = f"{uuid}_upper_{key}"
            label = key.replace("_", " ").capitalize()
            self._attr_name = f"Upper {label}"
        else:
            self._attr_unique_id = f"{uuid}_{key}"

        info = coordinator.information or {}
        model = info.get("modelID") or primary.get("description") or "Samsung appliance"
        # modelID looks like "DONGLE_WF7500|00185441|" -- keep the useful half.
        model = model.split("|")[0]

        sw_version = None
        for version in info.get("Versions", []):
            if version.get("type") == "Software":
                sw_version = version.get("number")

        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, str(uuid))},
            manufacturer=info.get("manufacturer") or "Samsung Electronics",
            model=model,
            name=primary.get("name") or primary.get("type") or "Samsung appliance",
            sw_version=sw_version,
            configuration_url=f"https://{coordinator.client.host}:8888/devices",
        )

    @property
    def _device(self) -> dict[str, Any]:
        if self.device_index == SECONDARY_DEVICE_INDEX:
            return self.coordinator.secondary_data
        return self.coordinator.data or {}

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
        return super().available and bool(self._device)
