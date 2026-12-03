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
from homeassistant.const import PERCENTAGE, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, IDLE_STATES
from .coordinator import DongleCoordinator
from .entity import DongleEntity, parse_hhmmss

# Every value_fn/exists_fn/options_fn receives three slices of the payload:
#   operation -- device["Operation"], shared by every appliance;
#   appliance -- device["Washer"], the washer/dryer-specific block (empty on
#                appliances that do not use it, e.g. ovens);
#   device    -- the whole device dict, so blocks that live at the top level
#                (Temperatures, Mode, Oven on ovens) are reachable without a
#                dedicated accessor per block.
# The washer/dryer descriptions ignore the third argument; the oven ones use it.
ValueFn = Callable[[dict[str, Any], dict[str, Any], dict[str, Any]], Any]
ExistsFn = Callable[[dict[str, Any], dict[str, Any], dict[str, Any]], bool]
OptionsFn = Callable[[dict[str, Any], dict[str, Any], dict[str, Any]], list[str] | None]


@dataclass(frozen=True, kw_only=True)
class DongleSensorDescription(SensorEntityDescription):
    """A sensor plus how to pull it out of the payload."""

    value_fn: ValueFn
    # Only create the entity if the appliance actually reports the field --
    # washers and dryers share a schema but populate different halves of it,
    # and ovens populate different blocks again.
    exists_fn: ExistsFn
    # Where the appliance advertises this field's vocabulary, e.g.
    # supportedProgress. Present => the sensor becomes a proper enum, which
    # gives HA long-term statistics (time-in-state) and translatable state
    # names. Absent => it stays a plain string sensor.
    options_fn: OptionsFn | None = None


def slugify_state(value: str) -> str:
    """Samsung's CamelCase -> a Home Assistant enum slug.

    ``RinseHold`` -> ``rinse_hold``, ``None`` -> ``none``.

    Required, not cosmetic: hassfest rejects translation keys that are not
    ``[a-z0-9-_]+``, so an enum whose states keep the vendor casing cannot have
    translated names at all.
    """
    return re.sub(r"(?<!^)(?=[A-Z])", "_", value).lower()


def _op(key: str) -> ValueFn:
    return lambda operation, _appliance, _device: operation.get(key)


def _app(key: str) -> ValueFn:
    return lambda _operation, appliance, _device: appliance.get(key)


def _oven(key: str) -> ValueFn:
    """Read a field from the top-level ``Oven`` block."""
    return lambda _operation, _appliance, device: (device.get("Oven") or {}).get(key)


def _first_temperature(device: dict[str, Any]) -> dict[str, Any]:
    """The primary cavity temperature reading, or ``{}``.

    ``Temperatures`` is a top-level list on the device. On the NV9900J the first
    entry is the cavity; a meat probe, where fitted, would appear as a further
    entry (not split out yet).
    """
    temperatures = device.get("Temperatures") or []
    return temperatures[0] if temperatures else {}


def _mode_current(_operation: dict, _appliance: dict, device: dict) -> Any:
    """The active mode -- the first entry of ``Mode.modes``."""
    modes = (device.get("Mode") or {}).get("modes") or []
    return modes[0] if modes else None


def _is_cooking(device: dict[str, Any]) -> bool:
    """True while a cycle is actually running, not merely selected.

    The oven keeps the last program's recipe code and setpoints sticky after a
    cycle is stopped (state returns to ``Ready`` but ``recipe``/``desired`` keep
    their last values), so values that only make sense mid-cycle are blanked
    when idle rather than reading as a program still in progress.
    """
    return (device.get("Operation") or {}).get("state") not in IDLE_STATES


def _probe_temperature(device: dict[str, Any]) -> dict[str, Any]:
    """The meat/temperature probe reading, or ``{}``.

    The cavity is ``Temperatures`` id ``"0"``; a connected probe appears as a
    further entry. Returns the first non-cavity entry so the probe sensor stays
    absent until the probe is actually plugged in.
    """
    for temperature in device.get("Temperatures") or []:
        if str(temperature.get("id")) != "0":
            return temperature
    return {}


SENSORS: tuple[DongleSensorDescription, ...] = (
    DongleSensorDescription(
        key="state",
        translation_key="state",
        # Deliberately NOT an enum: the payload advertises no vocabulary for
        # this field. Only "Ready" and "Run" have been observed, and an enum
        # that meets an unlisted value breaks the entity mid-cycle.
        value_fn=_op("state"),
        exists_fn=lambda op, _a, _d: "state" in op,
    ),
    DongleSensorDescription(
        key="progress",
        translation_key="progress",
        device_class=SensorDeviceClass.ENUM,
        options_fn=lambda op, _a, _d: op.get("supportedProgress"),
        value_fn=_op("progress"),
        exists_fn=lambda op, _a, _d: "progress" in op,
    ),
    DongleSensorDescription(
        key="progress_percentage",
        translation_key="progress_percentage",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_op("progressPercentage"),
        exists_fn=lambda op, _a, _d: "progressPercentage" in op,
    ),
    DongleSensorDescription(
        key="remaining_time",
        translation_key="remaining_time",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        device_class=SensorDeviceClass.DURATION,
        # Note: while idle this is the *estimate* for the selected cycle, not
        # a countdown. It only counts down once a cycle is running.
        value_fn=lambda op, _a, _d: parse_hhmmss(op.get("remainingTime")),
        exists_fn=lambda op, _a, _d: "remainingTime" in op,
    ),
    DongleSensorDescription(
        key="operation_time",
        translation_key="operation_time",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        device_class=SensorDeviceClass.DURATION,
        # The total duration selected for the cycle (ovens report this where
        # washers/dryers do not), as opposed to the remaining countdown.
        value_fn=lambda op, _a, _d: parse_hhmmss(op.get("operationTime")),
        exists_fn=lambda op, _a, _d: "operationTime" in op,
    ),
    # --- dryer-specific ---
    DongleSensorDescription(
        key="dry_level",
        translation_key="dry_level",
        device_class=SensorDeviceClass.ENUM,
        options_fn=lambda _op, a, _d: a.get("supportedDryLevel"),
        value_fn=_app("dryLevel"),
        exists_fn=lambda _op, a, _d: "dryLevel" in a,
    ),
    DongleSensorDescription(
        key="dry_time",
        translation_key="dry_time",
        native_unit_of_measurement=UnitOfTime.MINUTES,
        device_class=SensorDeviceClass.DURATION,
        value_fn=lambda _op, a, _d: parse_hhmmss(a.get("dryTime")),
        exists_fn=lambda _op, a, _d: "dryTime" in a,
    ),
    # --- washer-specific ---
    DongleSensorDescription(
        key="soil_level",
        translation_key="soil_level",
        device_class=SensorDeviceClass.ENUM,
        options_fn=lambda _op, a, _d: a.get("supportedSoilLevel"),
        value_fn=_app("soilLevel"),
        exists_fn=lambda _op, a, _d: "soilLevel" in a,
    ),
    DongleSensorDescription(
        key="spin_level",
        translation_key="spin_level",
        device_class=SensorDeviceClass.ENUM,
        options_fn=lambda _op, a, _d: a.get("supportedSpinLevel"),
        value_fn=_app("spinLevel"),
        exists_fn=lambda _op, a, _d: "spinLevel" in a,
    ),
    # --- shared (washer/dryer) ---
    DongleSensorDescription(
        key="water_temperature",
        translation_key="water_temperature",
        device_class=SensorDeviceClass.ENUM,
        options_fn=lambda _op, a, _d: a.get("supportedWaterTemperature"),
        value_fn=_app("waterTemperature"),
        exists_fn=lambda _op, a, _d: "waterTemperature" in a,
    ),
    # --- oven-specific ---
    DongleSensorDescription(
        key="temperature",
        translation_key="temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda _op, _a, d: _first_temperature(d).get("current"),
        exists_fn=lambda _op, _a, d: "current" in _first_temperature(d),
    ),
    DongleSensorDescription(
        key="target_temperature",
        translation_key="target_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        # The cavity's ``desired`` reading. Read-only here -- the write path
        # (setting a target) is deliberately not implemented.
        value_fn=lambda _op, _a, d: _first_temperature(d).get("desired"),
        exists_fn=lambda _op, _a, d: "desired" in _first_temperature(d),
    ),
    DongleSensorDescription(
        key="probe_temperature",
        translation_key="probe_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        # The food/core temperature from an inserted probe. Absent until the
        # oven reports a probe reading (see also the `probe` connectivity sensor).
        value_fn=lambda _op, _a, d: _probe_temperature(d).get("current"),
        exists_fn=lambda _op, _a, d: "current" in _probe_temperature(d),
    ),
    DongleSensorDescription(
        key="probe_target_temperature",
        translation_key="probe_target_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        # The target core temperature the program is cooking the food to. Only
        # while actually cooking -- the setpoint stays sticky after a stop.
        value_fn=lambda _op, _a, d: (
            _probe_temperature(d).get("desired") if _is_cooking(d) else None
        ),
        exists_fn=lambda _op, _a, d: "desired" in _probe_temperature(d),
    ),
    DongleSensorDescription(
        key="mode",
        translation_key="mode",
        device_class=SensorDeviceClass.ENUM,
        options_fn=lambda _op, _a, d: (d.get("Mode") or {}).get("supportedModes"),
        value_fn=_mode_current,
        exists_fn=lambda _op, _a, d: bool((d.get("Mode") or {}).get("modes")),
    ),
    DongleSensorDescription(
        key="cooking_state",
        translation_key="cooking_state",
        # Plain string, not an enum: the Oven block advertises no vocabulary for
        # ``state`` (only "Ready"/"Cooking" seen). Distinct from Operation.state
        # ("Ready"/"Run"): this is the oven-specific cook phase.
        value_fn=_oven("state"),
        exists_fn=lambda _op, _a, d: "state" in (d.get("Oven") or {}),
    ),
    DongleSensorDescription(
        key="power_level",
        translation_key="power_level",
        device_class=SensorDeviceClass.ENUM,
        options_fn=lambda _op, _a, d: (d.get("Oven") or {}).get("supportedPowerLevels"),
        value_fn=_oven("powerLevel"),
        # Only when the oven actually offers a choice. A model with a single
        # supported level (e.g. the NV9900J, which lists only "0") can never do
        # anything but read that value, so the sensor would be pure noise.
        exists_fn=lambda _op, _a, d: len(
            (d.get("Oven") or {}).get("supportedPowerLevels") or []
        ) > 1,
    ),
    DongleSensorDescription(
        key="steam_level",
        translation_key="steam_level",
        device_class=SensorDeviceClass.ENUM,
        options_fn=lambda _op, _a, d: (d.get("Oven") or {}).get("supportedSteamLevels"),
        value_fn=_oven("steamLevel"),
        exists_fn=lambda _op, _a, d: len(
            (d.get("Oven") or {}).get("supportedSteamLevels") or []
        ) > 1,
    ),
    DongleSensorDescription(
        key="recipe",
        translation_key="recipe",
        # The auto-cook program the oven is running, as Samsung's own recipe
        # code (e.g. "46.1.5" = "Flæskesteg med sprøde svær", "40.1.3" = roast
        # beef). The payload carries the code, not a dish name, and only for
        # AutoCook programs -- a manual program (Convection, Grill, …) reports
        # no recipe. Reads the code only while a program is actually running;
        # the oven keeps the last code sticky after a stop, which would
        # otherwise read as a program still selected. Everything else -- idle,
        # off, or a running program that uses no recipe -- reads "off" rather
        # than an empty "unknown", so the sensor always has a meaningful state.
        value_fn=lambda _op, _a, d: (
            (d.get("Oven") or {}).get("recipe") if _is_cooking(d) else None
        )
        or "off",
        exists_fn=lambda _op, _a, d: bool(d.get("Oven")),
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
        if description.exists_fn(operation, appliance, device)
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
        value = self.entity_description.value_fn(
            self._operation, self._appliance, self._device
        )
        # Enum states are slugified to satisfy HA's translation key rules; the
        # plain string sensors keep the appliance's own casing.
        if self.entity_description.options_fn is not None and isinstance(value, str):
            return slugify_state(value)
        return value

    @property
    def options(self) -> list[str] | None:
        """Vocabulary for enum sensors, taken from the appliance itself.

        The current value is appended if the appliance ever reports something
        outside its own advertised list. An enum sensor whose state is not in
        ``options`` raises and goes unknown, and this protocol was reverse
        engineered from a handful of appliances -- better to surface an
        unexpected value than to break the entity mid-cycle.
        """
        if self.entity_description.options_fn is None:
            return None
        advertised = self.entity_description.options_fn(
            self._operation, self._appliance, self._device
        )
        if not advertised:
            return None
        options = [slugify_state(option) for option in advertised]
        current = self.native_value
        if isinstance(current, str) and current not in options:
            options.append(current)
        return options

    @property
    def device_class(self) -> SensorDeviceClass | None:
        """Drop back to a plain sensor when the appliance advertises no vocabulary.

        ``device_class`` is fixed per description, but whether a vocabulary
        exists is per appliance -- an untested model may omit the
        ``supported*`` list entirely, and ENUM without options is invalid.
        """
        if self.entity_description.options_fn is not None and not self.options:
            return None
        return self.entity_description.device_class
