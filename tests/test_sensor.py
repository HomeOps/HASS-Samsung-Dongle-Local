"""End-to-end setup: config entry -> device + entity states."""

from __future__ import annotations

from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samsung_dongle_local.const import (
    CONF_CERT_PEM,
    CONF_KEY_PEM,
    CONF_TOKEN,
    DOMAIN,
)

from .const import (
    CERT_PEM,
    DRYER_HOST,
    DRYER_TOKEN,
    DRYER_UUID,
    KEY_PEM,
    OVEN_HOST,
    OVEN_TOKEN,
    OVEN_UUID,
    SAMPLE_DRYER,
    SAMPLE_OVEN,
    SAMPLE_OVEN_DOOR_OPEN,
    SAMPLE_OVEN_INFORMATION,
    SAMPLE_OVEN_PROBE,
    SAMPLE_OVEN_RUNNING,
    SAMPLE_WASHER,
    SAMPLE_WASHER_RUNNING,
    WASHER_HOST,
    WASHER_TOKEN,
    WASHER_UUID,
)


async def _setup(
    hass: HomeAssistant, host: str, uuid: str, token: str
) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=uuid,
        data={
            CONF_HOST: host,
            CONF_CERT_PEM: CERT_PEM,
            CONF_KEY_PEM: KEY_PEM,
            CONF_TOKEN: token,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_washer_entities(hass: HomeAssistant, mock_client) -> None:
    """A washer exposes its own fields and none of the dryer's."""
    await _setup(hass, WASHER_HOST, WASHER_UUID, WASHER_TOKEN)
    ent_reg = er.async_get(hass)

    soil = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{WASHER_UUID}_soil_level")
    assert soil is not None
    assert hass.states.get(soil).state == "normal"

    spin = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{WASHER_UUID}_spin_level")
    assert hass.states.get(spin).state == "extra_high"

    # remainingTime "00:46:00" is surfaced as minutes.
    remaining = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"{WASHER_UUID}_remaining_time"
    )
    assert hass.states.get(remaining).state == "46"

    # Dryer-only fields must not be invented for a washer.
    assert ent_reg.async_get_entity_id("sensor", DOMAIN, f"{WASHER_UUID}_dry_level") is None
    assert ent_reg.async_get_entity_id("sensor", DOMAIN, f"{WASHER_UUID}_dry_time") is None


async def test_dryer_entities(hass: HomeAssistant, mock_client) -> None:
    """A dryer exposes dry fields from the same 'Washer' block.

    Samsung reuses the ``Washer`` key on dryers, so entity creation keys off
    field presence rather than device type.
    """
    mock_client.get_device.return_value = SAMPLE_DRYER
    await _setup(hass, DRYER_HOST, DRYER_UUID, DRYER_TOKEN)
    ent_reg = er.async_get(hass)

    dry_level = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{DRYER_UUID}_dry_level")
    assert dry_level is not None
    assert hass.states.get(dry_level).state == "normal"

    wrinkle = ent_reg.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{DRYER_UUID}_wrinkle_prevent"
    )
    assert hass.states.get(wrinkle).state == "off"

    assert ent_reg.async_get_entity_id("sensor", DOMAIN, f"{DRYER_UUID}_soil_level") is None


async def test_oven_temperature(hass: HomeAssistant, mock_client) -> None:
    """The oven surfaces its live cavity temperature.

    ``Temperatures`` is a top-level list, reached through the widened accessor
    rather than the washer/dryer ``Operation``/``Washer`` blocks.
    """
    mock_client.get_device.return_value = SAMPLE_OVEN_RUNNING
    mock_client.get_information.return_value = SAMPLE_OVEN_INFORMATION
    await _setup(hass, OVEN_HOST, OVEN_UUID, OVEN_TOKEN)
    ent_reg = er.async_get(hass)

    temp_id = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{OVEN_UUID}_temperature")
    assert temp_id is not None
    temp = hass.states.get(temp_id)
    assert temp.state == "107.0"
    assert temp.attributes["device_class"] == "temperature"
    assert temp.attributes["unit_of_measurement"] == "°C"

    target_id = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"{OVEN_UUID}_target_temperature"
    )
    assert hass.states.get(target_id).state == "40.0"


async def test_oven_mode_and_levels(hass: HomeAssistant, mock_client) -> None:
    """The oven's mode and level enums come from its own supported* lists."""
    mock_client.get_device.return_value = SAMPLE_OVEN_RUNNING
    mock_client.get_information.return_value = SAMPLE_OVEN_INFORMATION
    await _setup(hass, OVEN_HOST, OVEN_UUID, OVEN_TOKEN)
    ent_reg = er.async_get(hass)

    mode_id = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{OVEN_UUID}_mode")
    mode = hass.states.get(mode_id)
    assert mode.state == "convection"
    assert mode.attributes["device_class"] == "enum"
    # Slugified from the appliance's supportedModes, incl. Samsung's "Pluse".
    assert "top_heat_pluse_convection" in mode.attributes["options"]

    steam_id = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{OVEN_UUID}_steam_level")
    assert hass.states.get(steam_id).attributes["options"] == ["0", "1", "2", "3"]

    # power_level advertises only ["0"] on this oven -- a single-value level is
    # noise, so the sensor is not created. steam_level (4 values) is.
    assert (
        ent_reg.async_get_entity_id("sensor", DOMAIN, f"{OVEN_UUID}_power_level") is None
    )

    # operation_time (total selected duration) is an oven field, in minutes.
    optime_id = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"{OVEN_UUID}_operation_time"
    )
    assert hass.states.get(optime_id).state == "30"

    # cooking_state is the oven's own phase, distinct from Operation.state.
    cook_id = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{OVEN_UUID}_cooking_state")
    assert hass.states.get(cook_id).state == "Cooking"
    state_id = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{OVEN_UUID}_state")
    assert hass.states.get(state_id).state == "Run"

    # Washer/dryer fields must not be invented for an oven.
    assert ent_reg.async_get_entity_id("sensor", DOMAIN, f"{OVEN_UUID}_soil_level") is None
    assert ent_reg.async_get_entity_id("sensor", DOMAIN, f"{OVEN_UUID}_dry_level") is None


async def test_oven_door_and_alarm(hass: HomeAssistant, mock_client) -> None:
    """The door sensor exists only when the appliance reports a door entry.

    The NV9900J never populates ``Doors`` (empty whether open or shut), so the
    sensor is not created for it -- a sensor stuck reading "closed" would
    mislead. An appliance that does report a door entry gets the sensor, which
    reads open from it. ``alarm`` is always created and defaults to off.
    """
    mock_client.get_device.return_value = SAMPLE_OVEN
    mock_client.get_information.return_value = SAMPLE_OVEN_INFORMATION
    await _setup(hass, OVEN_HOST, OVEN_UUID, OVEN_TOKEN)
    ent_reg = er.async_get(hass)

    # Doors is empty -> no door sensor.
    assert ent_reg.async_get_entity_id("binary_sensor", DOMAIN, f"{OVEN_UUID}_door") is None
    alarm_id = ent_reg.async_get_entity_id("binary_sensor", DOMAIN, f"{OVEN_UUID}_alarm")
    assert hass.states.get(alarm_id).state == "off"

    # An appliance that reports a door entry -> sensor created, reads open.
    mock_client.get_device.return_value = SAMPLE_OVEN_DOOR_OPEN
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    door_id = ent_reg.async_get_entity_id("binary_sensor", DOMAIN, f"{OVEN_UUID}_door")
    assert door_id is not None
    assert hass.states.get(door_id).state == "on"


async def test_oven_probe(hass: HomeAssistant, mock_client) -> None:
    """The meat probe surfaces only once the oven reports it connected.

    Disconnected: the `probe` connectivity sensor reads off and no probe
    temperature exists. Connected: the sensor flips on and the probe's
    current/target core temperature appear from the second Temperatures entry.
    """
    mock_client.get_device.return_value = SAMPLE_OVEN
    mock_client.get_information.return_value = SAMPLE_OVEN_INFORMATION
    await _setup(hass, OVEN_HOST, OVEN_UUID, OVEN_TOKEN)
    ent_reg = er.async_get(hass)

    probe = ent_reg.async_get_entity_id("binary_sensor", DOMAIN, f"{OVEN_UUID}_probe")
    assert probe is not None
    assert hass.states.get(probe).state == "off"
    assert (
        ent_reg.async_get_entity_id("sensor", DOMAIN, f"{OVEN_UUID}_probe_temperature")
        is None
    )

    mock_client.get_device.return_value = SAMPLE_OVEN_PROBE
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(probe).state == "on"
    pt = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{OVEN_UUID}_probe_temperature")
    assert hass.states.get(pt).state == "26.0"
    ptt = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"{OVEN_UUID}_probe_target_temperature"
    )
    assert hass.states.get(ptt).state == "55.0"

    # The auto-cook program is surfaced as Samsung's recipe code.
    recipe_id = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{OVEN_UUID}_recipe")
    assert hass.states.get(recipe_id).state == "46.1.5"


async def test_oven_recipe_and_target_blank_when_idle(
    hass: HomeAssistant, mock_client
) -> None:
    """Recipe code and probe target are sticky on the oven -- clear them idle.

    After a program is stopped the oven keeps Oven.recipe and the probe's
    desired setpoint at their last values while Operation.state returns to
    Ready. Those should read as no active program: the recipe falls back to
    ``off`` (no program running), the probe target blanks, and the live probe
    temperature (a real measurement) must still show.
    """
    stopped = {
        **SAMPLE_OVEN_PROBE,
        "Operation": {**SAMPLE_OVEN_PROBE["Operation"], "state": "Ready"},
    }
    mock_client.get_device.return_value = stopped
    mock_client.get_information.return_value = SAMPLE_OVEN_INFORMATION
    await _setup(hass, OVEN_HOST, OVEN_UUID, OVEN_TOKEN)
    ent_reg = er.async_get(hass)

    recipe_id = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{OVEN_UUID}_recipe")
    assert hass.states.get(recipe_id).state == "off"
    ptt_id = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"{OVEN_UUID}_probe_target_temperature"
    )
    assert hass.states.get(ptt_id).state == "unknown"

    # The live probe reading is unaffected.
    pt_id = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{OVEN_UUID}_probe_temperature")
    assert hass.states.get(pt_id).state == "26.0"


async def test_oven_recipe_off_for_non_recipe_program(
    hass: HomeAssistant, mock_client
) -> None:
    """A running program with no recipe (Convection, Grill, …) reads ``off``.

    The oven only reports a recipe code for AutoCook programs; a manual
    program leaves Oven.recipe empty. The sensor reads ``off`` there rather
    than an empty ``unknown`` -- the recipe code is reserved for AutoCook.
    """
    mock_client.get_device.return_value = SAMPLE_OVEN_RUNNING  # running Convection
    mock_client.get_information.return_value = SAMPLE_OVEN_INFORMATION
    await _setup(hass, OVEN_HOST, OVEN_UUID, OVEN_TOKEN)
    ent_reg = er.async_get(hass)

    recipe_id = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{OVEN_UUID}_recipe")
    assert hass.states.get(recipe_id).state == "off"
    # It is genuinely running, just without a recipe.
    running_id = ent_reg.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{OVEN_UUID}_running"
    )
    assert hass.states.get(running_id).state == "on"


async def test_oven_running_derived(hass: HomeAssistant, mock_client) -> None:
    """`running` is off for an idle oven and on mid-bake."""
    mock_client.get_device.return_value = SAMPLE_OVEN
    mock_client.get_information.return_value = SAMPLE_OVEN_INFORMATION
    await _setup(hass, OVEN_HOST, OVEN_UUID, OVEN_TOKEN)
    ent_reg = er.async_get(hass)
    running = ent_reg.async_get_entity_id("binary_sensor", DOMAIN, f"{OVEN_UUID}_running")
    assert hass.states.get(running).state == "off"

    mock_client.get_device.return_value = SAMPLE_OVEN_RUNNING
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(running).state == "on"


async def test_oven_device_info(hass: HomeAssistant, mock_client) -> None:
    """The oven registers as one device carrying its model and firmware."""
    mock_client.get_device.return_value = SAMPLE_OVEN
    mock_client.get_information.return_value = SAMPLE_OVEN_INFORMATION
    entry = await _setup(hass, OVEN_HOST, OVEN_UUID, OVEN_TOKEN)
    dev_reg = dr.async_get(hass)

    device = dev_reg.async_get_device(identifiers={(DOMAIN, OVEN_UUID)})
    assert device is not None
    assert device.model == "NV9900J"
    assert device.sw_version == "KS_NV9900J_EU_A1_0264"

    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert len({e.device_id for e in entities}) == 1


async def test_running_derived_from_state_and_progress(
    hass: HomeAssistant, mock_client
) -> None:
    """`running` is off when idle and on mid-cycle.

    Neither field is sufficient alone: `progress` reads "None" while idle *and*
    briefly at cycle start, and `state` reads "Ready" on an idle machine that
    merely has a cycle selected with a non-zero remainingTime.
    """
    await _setup(hass, WASHER_HOST, WASHER_UUID, WASHER_TOKEN)
    ent_reg = er.async_get(hass)
    running = ent_reg.async_get_entity_id("binary_sensor", DOMAIN, f"{WASHER_UUID}_running")
    assert hass.states.get(running).state == "off"

    mock_client.get_device.return_value = SAMPLE_WASHER_RUNNING
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    running = ent_reg.async_get_entity_id("binary_sensor", DOMAIN, f"{WASHER_UUID}_running")
    assert hass.states.get(running).state == "on"


async def test_enum_options_come_from_the_appliance(
    hass: HomeAssistant, mock_client
) -> None:
    """Enum vocabularies are read from the appliance's own supported* lists.

    That is what makes untested appliance classes work without code changes --
    nothing here hardcodes what a washer or dryer can report.
    """
    await _setup(hass, WASHER_HOST, WASHER_UUID, WASHER_TOKEN)
    ent_reg = er.async_get(hass)

    progress_id = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{WASHER_UUID}_progress")
    progress = hass.states.get(progress_id)
    assert progress.attributes["device_class"] == "enum"
    # Slugified: hassfest rejects translation keys that are not [a-z0-9-_]+,
    # so enum states cannot keep Samsung's CamelCase.
    assert progress.attributes["options"] == [
        "none",
        "weightsensing",
        "wash",
        "rinse",
        "spin",
        "finish",
    ]

    spin_id = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{WASHER_UUID}_spin_level")
    assert hass.states.get(spin_id).attributes["options"] == [
        "rinse_hold",
        "no_spin",
        "low",
        "medium",
        "high",
        "extra_high",
    ]

    # state has no advertised vocabulary, so it must stay a plain sensor --
    # an enum meeting an unlisted value would break the entity mid-cycle.
    state_id = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{WASHER_UUID}_state")
    assert "options" not in hass.states.get(state_id).attributes


async def test_unadvertised_value_does_not_break_the_entity(
    hass: HomeAssistant, mock_client
) -> None:
    """A value outside the appliance's own list is surfaced, not dropped.

    An enum sensor whose state is missing from ``options`` raises and goes
    unknown. This protocol was reverse engineered from two appliances, so an
    unexpected value must degrade gracefully.
    """
    payload = {
        **SAMPLE_WASHER,
        "Washer": {**SAMPLE_WASHER["Washer"], "spinLevel": "SomethingNewInFirmware"},
    }
    mock_client.get_device.return_value = payload
    await _setup(hass, WASHER_HOST, WASHER_UUID, WASHER_TOKEN)

    ent_reg = er.async_get(hass)
    spin_id = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{WASHER_UUID}_spin_level")
    spin = hass.states.get(spin_id)

    assert spin.state == "something_new_in_firmware"
    assert "something_new_in_firmware" in spin.attributes["options"]


async def test_child_lock_reported(hass: HomeAssistant, mock_client) -> None:
    """`kidsLock: Ready` means unlocked.

    Worth surfacing because an engaged Child Lock silently disables Smart
    Control, which is the most common cause of pairing failing.
    """
    await _setup(hass, WASHER_HOST, WASHER_UUID, WASHER_TOKEN)
    ent_reg = er.async_get(hass)
    lock = ent_reg.async_get_entity_id("binary_sensor", DOMAIN, f"{WASHER_UUID}_child_lock")
    assert hass.states.get(lock).state == "off"


async def test_single_device(hass: HomeAssistant, mock_client) -> None:
    """Every entity is grouped under one device keyed by appliance UUID."""
    entry = await _setup(hass, WASHER_HOST, WASHER_UUID, WASHER_TOKEN)
    dev_reg = dr.async_get(hass)

    device = dev_reg.async_get_device(identifiers={(DOMAIN, WASHER_UUID)})
    assert device is not None
    assert device.manufacturer == "Samsung Electronics"
    assert device.model == "DONGLE_WF7500"  # the "|00185441|" tail is stripped

    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert entities
    assert len({e.device_id for e in entities}) == 1


async def test_unload(hass: HomeAssistant, mock_client) -> None:
    """The entry unloads cleanly."""
    entry = await _setup(hass, WASHER_HOST, WASHER_UUID, WASHER_TOKEN)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert DOMAIN not in hass.data or entry.entry_id not in hass.data.get(DOMAIN, {})
