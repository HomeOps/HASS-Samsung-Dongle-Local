"""Sensors for Samsung dongle appliances."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import DongleCoordinator, SECONDARY_DEVICE_INDEX
from .entity import DongleEntity, parse_hhmmss


@dataclass(frozen=True, kw_only=True)
class DongleSensorDescription(SensorEntityDescription):
    """A sensor plus how to pull it out of the payload."""

    value_fn: Callable[[dict[str, Any], dict[str, Any]], Any]
    exists_fn: Callable[[dict[str, Any], dict[str, Any]], bool]
    options_fn: Callable[[dict[str, Any], dict[str, Any]], list[str] | None] | None = None


def slugify_state(value: str) -> str:
    """Convert Samsung CamelCase to a Home Assistant enum slug."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", value).lower()


def _op(key: str) -> Callable[[dict, dict], Any]:
    return lambda operation, _appliance: operation.get(key)


def _app(key: str) -> Callable[[dict, dict], Any]:
    return lambda _operation, appliance: appliance.get(key)


SENSORS: tuple[DongleSensorDescription, ...] = (
    DongleSensorDescription(
        key="state",
        translation_key="state",
        value_fn=_op("state"),
        exists_fn=lambda op, _a: "state" in op,
    ),
    DongleSensorDescription(
        key="progress",
        translation_key="progress",
        device_class=SensorDeviceClass.ENUM,
        options_fn=_op("supportedProgress"),
        value_fn=_op("progress"),
        exists_fn=lambda op, _a: "progress" in op,
    ),
    DongleSensorDescription(
        key="progress_percentage",
        translation_key="progress_percentage",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_op("progressPercentage"),
        exists_fn=lambda op, _a: "progressPercentage" in op,
    ),
    DongleSensorDescription(
        key="remaining_time",
        translation_key="remaining_time",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        device_class=SensorDeviceClass.DURATION,
        value_fn=lambda op, _a: parse_hhmmss(op.get("remainingTime")),
        exists_fn=lambda op, _a: "remainingTime" in op,
    ),
    DongleSensorDescription(
        key="dry_level",
        translation_key="dry_level",
        device_class=SensorDeviceClass.ENUM,
        options_fn=_app("supportedDryLevel"),
        value_fn=_app("dryLevel"),
        exists_fn=lambda _op, a: "dryLevel" in a,
    ),
    DongleSensorDescription(
        key="dry_time",
        translation_key="dry_time",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        device_class=SensorDeviceClass.DURATION,
        value_fn=lambda _op, a: parse_hhmmss(a.get("dryTime")),
        exists_fn=lambda _op, a: "dryTime" in a,
    ),
    DongleSensorDescription(
        key="soil_level",
        translation_key="soil_level",
        device_class=SensorDeviceClass.ENUM,
        options_fn=_app("supportedSoilLevel"),
        value_fn=_app("soilLevel"),
        exists_fn=lambda _op, a: "soilLevel" in a,
    ),
    DongleSensorDescription(
        key="spin_level",
        translation_key="spin_level",
        device_class=SensorDeviceClass.ENUM,
        options_fn=_app("supportedSpinLevel"),
        value_fn=_app("spinLevel"),
        exists_fn=lambda _op, a: "spinLevel" in a,
    ),
    DongleSensorDescription(
        key="water_temperature",
        translation_key="water_temperature",
        device_class=SensorDeviceClass.ENUM,
        options_fn=_app("supportedWaterTemperature"),
        value_fn=_app("waterTemperature"),
        exists_fn=lambda _op, a: "waterTemperature" in a,
    ),
)


def _entities_for_device(
    coordinator: DongleCoordinator, device_index: int
) -> list[DongleSensor]:
    """Build sensors present in one logical appliance payload."""
    device = (
        coordinator.secondary_data
        if device_index == SECONDARY_DEVICE_INDEX
        else coordinator.data or {}
    )
    operation = device.get("Operation", {}) or {}
    appliance = device.get("Washer", {}) or {}
    return [
        DongleSensor(coordinator, description, device_index)
        for description in SENSORS
        if description.exists_fn(operation, appliance)
    ]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create sensors the appliance actually reports."""
    coordinator: DongleCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(_entities_for_device(coordinator, coordinator.index))
    secondary_added = False

    def _async_add_secondary_entities() -> None:
        nonlocal secondary_added
        if secondary_added or not coordinator.secondary_data:
            return
        entities = _entities_for_device(coordinator, SECONDARY_DEVICE_INDEX)
        if not entities:
            return
        async_add_entities(entities)
        secondary_added = True

    _async_add_secondary_entities()
    entry.async_on_unload(coordinator.async_add_listener(_async_add_secondary_entities))


class DongleSensor(DongleEntity, SensorEntity):
    """One field of the appliance payload."""

    entity_description: DongleSensorDescription

    def __init__(
        self,
        coordinator: DongleCoordinator,
        description: DongleSensorDescription,
        device_index: int = 0,
    ) -> None:
        super().__init__(coordinator, description.key, device_index)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        value = self.entity_description.value_fn(self._operation, self._appliance)
        if self.entity_description.options_fn is not None and isinstance(value, str):
            return slugify_state(value)
        return value

    @property
    def options(self) -> list[str] | None:
        if self.entity_description.options_fn is None:
            return None
        advertised = self.entity_description.options_fn(self._operation, self._appliance)
        if not advertised:
            return None
        options = [slugify_state(option) for option in advertised]
        current = self.native_value
        if isinstance(current, str) and current not in options:
            options.append(current)
        return options

    @property
    def device_class(self) -> SensorDeviceClass | None:
        if self.entity_description.options_fn is not None and not self.options:
            return None
        return self.entity_description.device_class
