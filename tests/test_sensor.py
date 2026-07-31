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
    SAMPLE_DRYER,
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
    assert hass.states.get(soil).state == "Normal"

    spin = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{WASHER_UUID}_spin_level")
    assert hass.states.get(spin).state == "ExtraHigh"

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
    assert hass.states.get(dry_level).state == "Normal"

    wrinkle = ent_reg.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{DRYER_UUID}_wrinkle_prevent"
    )
    assert hass.states.get(wrinkle).state == "off"

    assert ent_reg.async_get_entity_id("sensor", DOMAIN, f"{DRYER_UUID}_soil_level") is None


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
