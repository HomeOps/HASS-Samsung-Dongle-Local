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

# See sensor.py for the (operation, appliance, device) convention. The oven
# blocks (Doors, Alarms) live at the top level, so they are read off ``device``.
ValueFn = Callable[[dict[str, Any], dict[str, Any], dict[str, Any]], bool | None]
ExistsFn = Callable[[dict[str, Any], dict[str, Any], dict[str, Any]], bool]


@dataclass(frozen=True, kw_only=True)
class DongleBinarySensorDescription(BinarySensorEntityDescription):
    """A binary sensor plus how to derive it."""

    value_fn: ValueFn
    exists_fn: ExistsFn


def _is_running(
    operation: dict[str, Any], _appliance: dict[str, Any], _device: dict[str, Any]
) -> bool | None:
    """A cycle is under way.

    Derived from both fields because neither is sufficient alone: ``progress``
    reads ``None`` while idle *and* briefly at cycle start, and ``state`` reads
    ``Ready`` on an idle machine with a cycle merely selected.
    """
    progress = operation.get("progress")
    state = operation.get("state")
    if progress is None and state is None:
        return None
    if progress in RUNNING_PROGRESS:
        return True
    return state not in IDLE_STATES


def _door_open(
    _operation: dict[str, Any], _appliance: dict[str, Any], device: dict[str, Any]
) -> bool | None:
    """Whether an oven door is open.

    ``Doors`` is a top-level list. The NV9900J never populates it — it stays
    empty whether the door is open or shut (confirmed by a full-payload diff
    across an open/close), so the door sensor is not created for it (see
    ``exists_fn``). This reads tolerantly for any appliance that *does* report
    door entries: a state that reads open-ish counts as open, an explicit closed
    state as closed, and a non-empty list of unrecognised shape as open.
    """
    doors = device.get("Doors")
    if not doors:
        return False
    for door in doors:
        if isinstance(door, dict):
            state = str(door.get("state") or door.get("doorState") or "").lower()
            if state in ("open", "opened"):
                return True
            if state in ("close", "closed"):
                return False
        elif isinstance(door, str) and door.lower() in ("open", "opened"):
            return True
    return True


def _probe_connected(
    _operation: dict[str, Any], _appliance: dict[str, Any], device: dict[str, Any]
) -> bool | None:
    """Whether the meat/temperature probe is plugged into the cavity jack.

    The oven advertises a hardware-detection flag in ``Mode.options`` —
    ``meatprobe_connected`` or ``meatprobe_disconnected`` — independent of the
    selected program. Connected => on (connectivity device class).
    """
    options = (device.get("Mode") or {}).get("options") or []
    return "meatprobe_connected" in options


BINARY_SENSORS: tuple[DongleBinarySensorDescription, ...] = (
    DongleBinarySensorDescription(
        key="running",
        translation_key="running",
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=_is_running,
        exists_fn=lambda op, _a, _d: "state" in op or "progress" in op,
    ),
    DongleBinarySensorDescription(
        key="power",
        translation_key="power",
        device_class=BinarySensorDeviceClass.POWER,
        value_fn=lambda op, _a, _d: op.get("power") == "On",
        exists_fn=lambda op, _a, _d: "power" in op,
    ),
    DongleBinarySensorDescription(
        key="child_lock",
        translation_key="child_lock",
        # "Ready" means unlocked. Worth surfacing: while Child Lock is engaged
        # Samsung disables Smart Control entirely, so pairing and any future
        # remote control silently stop working.
        value_fn=lambda op, _a, _d: op.get("kidsLock") not in ("Ready", None),
        exists_fn=lambda op, _a, _d: "kidsLock" in op,
    ),
    DongleBinarySensorDescription(
        key="wrinkle_prevent",
        translation_key="wrinkle_prevent",
        value_fn=lambda _op, a, _d: a.get("wrinklePrevent") == "On",
        exists_fn=lambda _op, a, _d: "wrinklePrevent" in a,
    ),
    # --- oven-specific ---
    DongleBinarySensorDescription(
        key="door",
        translation_key="door",
        device_class=BinarySensorDeviceClass.DOOR,
        value_fn=_door_open,
        # Only when the appliance actually reports a door entry. The Doors list
        # exists but stays empty on the NV9900J even with the door open, so a
        # sensor keyed on mere presence would be stuck reading "closed" and
        # mislead. Requiring a non-empty list suppresses it there while still
        # creating it for any appliance that reports real door state.
        exists_fn=lambda _op, _a, d: bool(d.get("Doors")),
    ),
    DongleBinarySensorDescription(
        key="alarm",
        translation_key="alarm",
        device_class=BinarySensorDeviceClass.PROBLEM,
        # Any entry in the Alarms list means the appliance is reporting a fault
        # (e.g. a self-clean lock or a sensor error). Empty => no problem.
        value_fn=lambda _op, _a, d: bool(d.get("Alarms")),
        exists_fn=lambda _op, _a, d: "Alarms" in d,
    ),
    DongleBinarySensorDescription(
        key="probe",
        translation_key="probe",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        value_fn=_probe_connected,
        # Created only when the oven advertises a meatprobe flag at all.
        exists_fn=lambda _op, _a, d: any(
            o.startswith("meatprobe") for o in (d.get("Mode") or {}).get("options") or []
        ),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: DongleCoordinator = hass.data[DOMAIN][entry.entry_id]
    device = coordinator.data or {}
    operation = device.get("Operation", {}) or {}
    appliance = device.get("Washer", {}) or {}

    async_add_entities(
        DongleBinarySensor(coordinator, description)
        for description in BINARY_SENSORS
        if description.exists_fn(operation, appliance, device)
    )


class DongleBinarySensor(DongleEntity, BinarySensorEntity):
    """A derived boolean about the appliance."""

    entity_description: DongleBinarySensorDescription

    def __init__(
        self, coordinator: DongleCoordinator, description: DongleBinarySensorDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        return self.entity_description.value_fn(
            self._operation, self._appliance, self._device
        )
