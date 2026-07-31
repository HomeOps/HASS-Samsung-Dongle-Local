"""Sensors for Samsung dongle appliances."""

from __future__ import annotations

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
from .coordinator import DongleCoordinator
from .entity import DongleEntity, parse_hhmmss


@dataclass(frozen=True, kw_only=True)
class DongleSensorDescription(SensorEntityDescription):
    """A sensor plus how to pull it out of the payload."""

    value_fn: Callable[[dict[str, Any], dict[str, Any]], Any]
    # Only create the entity if the appliance actually reports the field --
    # washers and dryers share a schema but populate different halves of it.
    exists_fn: Callable[[dict[str, Any], dict[str, Any]], bool]


def _op(key: str) -> Callable[[dict, dict], Any]:
    return lambda operation, _appliance: operation.get(key)


def _app(key: str) -> Callable[[dict, dict], Any]:
    return lambda _operation, appliance: appliance.get(key)


SENSORS: tuple[DongleSensorDescription, ...] = (
    DongleSensorDescription(
        key="state",
        translation_key="state",
        icon="mdi:state-machine",
        value_fn=_op("state"),
        exists_fn=lambda op, _a: "state" in op,
    ),
    DongleSensorDescription(
        key="progress",
        translation_key="progress",
        icon="mdi:progress-clock",
        value_fn=_op("progress"),
        exists_fn=lambda op, _a: "progress" in op,
    ),
    DongleSensorDescription(
        key="progress_percentage",
        translation_key="progress_percentage",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:percent",
        value_fn=_op("progressPercentage"),
        exists_fn=lambda op, _a: "progressPercentage" in op,
    ),
    DongleSensorDescription(
        key="remaining_time",
        translation_key="remaining_time",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        device_class=SensorDeviceClass.DURATION,
        icon="mdi:timer-sand",
        # Note: while idle this is the *estimate* for the selected cycle, not
        # a countdown. It only counts down once a cycle is running.
        value_fn=lambda op, _a: parse_hhmmss(op.get("remainingTime")),
        exists_fn=lambda op, _a: "remainingTime" in op,
    ),
    # --- dryer-specific ---
    DongleSensorDescription(
        key="dry_level",
        translation_key="dry_level",
        icon="mdi:tumble-dryer",
        value_fn=_app("dryLevel"),
        exists_fn=lambda _op, a: "dryLevel" in a,
    ),
    DongleSensorDescription(
        key="dry_time",
        translation_key="dry_time",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        device_class=SensorDeviceClass.DURATION,
        icon="mdi:timer",
        value_fn=lambda _op, a: parse_hhmmss(a.get("dryTime")),
        exists_fn=lambda _op, a: "dryTime" in a,
    ),
    # --- washer-specific ---
    DongleSensorDescription(
        key="soil_level",
        translation_key="soil_level",
        icon="mdi:liquid-spot",
        value_fn=_app("soilLevel"),
        exists_fn=lambda _op, a: "soilLevel" in a,
    ),
    DongleSensorDescription(
        key="spin_level",
        translation_key="spin_level",
        icon="mdi:rotate-3d-variant",
        value_fn=_app("spinLevel"),
        exists_fn=lambda _op, a: "spinLevel" in a,
    ),
    # --- shared ---
    DongleSensorDescription(
        key="water_temperature",
        translation_key="water_temperature",
        icon="mdi:thermometer-water",
        value_fn=_app("waterTemperature"),
        exists_fn=lambda _op, a: "waterTemperature" in a,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create sensors the appliance actually reports."""
    coordinator: DongleCoordinator = hass.data[DOMAIN][entry.entry_id]
    device = coordinator.data or {}
    operation = device.get("Operation", {}) or {}
    appliance = device.get("Washer", {}) or {}

    async_add_entities(
        DongleSensor(coordinator, description)
        for description in SENSORS
        if description.exists_fn(operation, appliance)
    )


class DongleSensor(DongleEntity, SensorEntity):
    """One field of the appliance payload."""

    entity_description: DongleSensorDescription

    def __init__(
        self, coordinator: DongleCoordinator, description: DongleSensorDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self._operation, self._appliance)
