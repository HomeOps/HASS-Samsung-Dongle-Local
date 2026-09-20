"""Binary sensors for Samsung dongle appliances."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, IDLE_STATES, RUNNING_PROGRESS
from .coordinator import DongleCoordinator
from .entity import DongleEntity


@dataclass(frozen=True, kw_only=True)
class DongleBinarySensorDescription(BinarySensorEntityDescription):
    """A binary sensor plus how to derive it."""

    value_fn: Callable[[dict[str, Any], dict[str, Any]], bool | None]
    exists_fn: Callable[[dict[str, Any], dict[str, Any]], bool]


def _is_running(operation: dict[str, Any], _appliance: dict[str, Any]) -> bool | None:
    """A cycle is under way.

    Derived from both fields because neither is sufficient alone: ``progress``
    reads ``None`` while idle *and* briefly at cycle start, and ``state`` reads
    ``Ready`` on an idle machine with a cycle merely selected.
    """
    progress = operation.get("progress")
    state = operation.get("state")
    if progress is None and state is None:
        return None
    if (
        operation.get("power") == "Off"
        or state in {"Pause", "Finish"}
        or progress == "Finish"
    ):
        return False
    if state in IDLE_STATES:
        return False
    if progress in RUNNING_PROGRESS:
        return True
    return True if state == "Run" else None


BINARY_SENSORS: tuple[DongleBinarySensorDescription, ...] = (
    DongleBinarySensorDescription(
        key="running",
        translation_key="running",
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=_is_running,
        exists_fn=lambda op, _a: "state" in op or "progress" in op,
    ),
    DongleBinarySensorDescription(
        key="power",
        translation_key="power",
        device_class=BinarySensorDeviceClass.POWER,
        value_fn=lambda op, _a: {"On": True, "Off": False}.get(op.get("power")),
        exists_fn=lambda op, _a: "power" in op,
    ),
    DongleBinarySensorDescription(
        key="child_lock",
        translation_key="child_lock",
        # "Ready" means unlocked. Worth surfacing: while Child Lock is engaged
        # Samsung disables Smart Control entirely, so pairing and any future
        # remote control silently stop working.
        value_fn=lambda op, _a: (
            None if op.get("kidsLock") is None else op["kidsLock"] != "Ready"
        ),
        exists_fn=lambda op, _a: "kidsLock" in op,
    ),
    DongleBinarySensorDescription(
        key="wrinkle_prevent",
        translation_key="wrinkle_prevent",
        value_fn=lambda _op, a: {"On": True, "Off": False}.get(a.get("wrinklePrevent")),
        exists_fn=lambda _op, a: "wrinklePrevent" in a,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: DongleCoordinator = hass.data[DOMAIN][entry.entry_id]
    added: set[tuple[str, str]] = set()

    def add_discovered() -> None:
        entities = []
        for index, device in coordinator.catalog.items():
            for description in BINARY_SENSORS:
                identity = (index, description.key)
                if (
                    identity not in added
                    and description.key in device["binary_sensors"]
                ):
                    added.add(identity)
                    entities.append(DongleBinarySensor(coordinator, description, index))
            for key, entity in (
                ("remote_control", DongleRemoteControl),
                ("alarm", DongleAlarm),
            ):
                identity = (index, key)
                if identity not in added and key in device["binary_sensors"]:
                    added.add(identity)
                    entities.append(entity(coordinator, index))
        if entities:
            async_add_entities(entities)

    add_discovered()
    entry.async_on_unload(coordinator.async_add_listener(add_discovered))


class DongleBinarySensor(DongleEntity, BinarySensorEntity):
    """A derived boolean about the appliance."""

    entity_description: DongleBinarySensorDescription

    def __init__(
        self,
        coordinator: DongleCoordinator,
        description: DongleBinarySensorDescription,
        index: str = "0",
    ) -> None:
        super().__init__(coordinator, description.key, index)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        return self.entity_description.value_fn(self._operation, self._appliance)


class DongleRemoteControl(DongleEntity, BinarySensorEntity):
    """Physical Smart Control consent, independently for each compartment."""

    _attr_translation_key = "remote_control"

    def __init__(self, coordinator: DongleCoordinator, index: str) -> None:
        super().__init__(coordinator, "remote_control", index)

    @property
    def is_on(self) -> bool | None:
        value = self.coordinator.configuration.get(self.index, {}).get(
            "remoteControlEnabled"
        )
        return value if isinstance(value, bool) else None


class DongleAlarm(DongleEntity, BinarySensorEntity):
    """Raw appliance alarms without invented model-specific meanings."""

    _attr_translation_key = "alarm"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator: DongleCoordinator, index: str) -> None:
        super().__init__(coordinator, "alarm", index)

    @property
    def is_on(self) -> bool | None:
        alarms = self._device.get("Alarms")
        return bool(alarms) if isinstance(alarms, list) else None

    @property
    def extra_state_attributes(self) -> dict:
        return {"alarms": self._device.get("Alarms", [])}
