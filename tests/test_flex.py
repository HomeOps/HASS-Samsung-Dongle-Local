"""FlexWash/FlexDry multi-compartment behavior."""

from __future__ import annotations

from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samsung_dongle_local.api import DongleError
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
    SAMPLE_WASHER,
    WASHER_HOST,
    WASHER_TOKEN,
    WASHER_UUID,
)

FLEX_WASHER_UPPER = {
    "Operation": {
        "kidsLock": "Ready",
        "power": "On",
        "progress": "Wash",
        "progressPercentage": 45,
        "remainingTime": "00:36:00",
        "state": "Run",
        "supportedProgress": ["None", "Wash", "Rinse", "Spin", "Finish"],
    },
    "Washer": {},
    "id": "1",
    "name": "Washer",
    "type": "Washer",
}

FLEX_DRYER_UPPER = {
    "Operation": {
        "kidsLock": "Ready",
        "power": "On",
        "progress": "Drying",
        "progressPercentage": 18,
        "remainingTime": "00:41:00",
        "state": "Run",
        "supportedProgress": ["None", "Drying", "Cooling", "Finish"],
    },
    "Washer": {},
    "id": "1",
    "name": "Dryer",
    "type": "Dryer",
}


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


def _flex_side_effect(primary: dict, secondary: dict):
    async def _get_device(index: int = 0):
        if index == 0:
            return primary
        if index == 1:
            return secondary
        raise DongleError(f"GET /devices/{index} returned 404")

    return _get_device


async def test_flexwash_upper_entities(hass: HomeAssistant, mock_client) -> None:
    """FlexWash /devices/1 creates independently updating upper entities."""
    mock_client.get_device.side_effect = _flex_side_effect(
        SAMPLE_WASHER, FLEX_WASHER_UPPER
    )
    await _setup(hass, WASHER_HOST, WASHER_UUID, WASHER_TOKEN)
    ent_reg = er.async_get(hass)

    progress_id = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"{WASHER_UUID}_upper_progress"
    )
    remaining_id = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"{WASHER_UUID}_upper_remaining_time"
    )
    running_id = ent_reg.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{WASHER_UUID}_upper_running"
    )

    assert progress_id is not None
    assert hass.states.get(progress_id).state == "wash"
    assert hass.states.get(remaining_id).state == "36"
    assert hass.states.get(running_id).state == "on"


async def test_flexdry_upper_entities(hass: HomeAssistant, mock_client) -> None:
    """FlexDry /devices/1 exposes the upper dryer's operation fields."""
    mock_client.get_device.side_effect = _flex_side_effect(
        SAMPLE_DRYER, FLEX_DRYER_UPPER
    )
    await _setup(hass, DRYER_HOST, DRYER_UUID, DRYER_TOKEN)
    ent_reg = er.async_get(hass)

    progress_id = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"{DRYER_UUID}_upper_progress"
    )
    percent_id = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"{DRYER_UUID}_upper_progress_percentage"
    )
    remaining_id = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"{DRYER_UUID}_upper_remaining_time"
    )
    state_id = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"{DRYER_UUID}_upper_state"
    )
    running_id = ent_reg.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{DRYER_UUID}_upper_running"
    )

    assert hass.states.get(progress_id).state == "drying"
    assert hass.states.get(percent_id).state == "18"
    assert hass.states.get(remaining_id).state == "41"
    assert hass.states.get(state_id).state == "Run"
    assert hass.states.get(running_id).state == "on"

    assert (
        ent_reg.async_get_entity_id(
            "sensor", DOMAIN, f"{DRYER_UUID}_upper_dry_level"
        )
        is None
    )
    assert (
        ent_reg.async_get_entity_id(
            "binary_sensor", DOMAIN, f"{DRYER_UUID}_upper_wrinkle_prevent"
        )
        is None
    )


async def test_secondary_is_discovered_without_reload(
    hass: HomeAssistant, mock_client
) -> None:
    """A sleeping upper compartment is added when it later becomes available."""
    entry = await _setup(hass, WASHER_HOST, WASHER_UUID, WASHER_TOKEN)
    ent_reg = er.async_get(hass)

    assert (
        ent_reg.async_get_entity_id(
            "sensor", DOMAIN, f"{WASHER_UUID}_upper_progress"
        )
        is None
    )

    mock_client.get_device.side_effect = _flex_side_effect(
        SAMPLE_WASHER, FLEX_WASHER_UPPER
    )
    coordinator = hass.data[DOMAIN][entry.entry_id]
    await coordinator.async_request_refresh()
    await hass.async_block_till_done()

    progress_id = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"{WASHER_UUID}_upper_progress"
    )
    assert progress_id is not None
    assert hass.states.get(progress_id).state == "wash"


async def test_secondary_becomes_unavailable_and_recovers(
    hass: HomeAssistant, mock_client
) -> None:
    """Existing upper entities survive sleep and recover on the next wake."""
    mock_client.get_device.side_effect = _flex_side_effect(
        SAMPLE_DRYER, FLEX_DRYER_UPPER
    )
    entry = await _setup(hass, DRYER_HOST, DRYER_UUID, DRYER_TOKEN)
    ent_reg = er.async_get(hass)
    progress_id = ent_reg.async_get_entity_id(
        "sensor", DOMAIN, f"{DRYER_UUID}_upper_progress"
    )
    assert hass.states.get(progress_id).state == "drying"

    async def _primary_only(index: int = 0):
        if index == 0:
            return SAMPLE_DRYER
        raise DongleError(f"GET /devices/{index} returned 404")

    mock_client.get_device.side_effect = _primary_only
    coordinator = hass.data[DOMAIN][entry.entry_id]
    await coordinator.async_request_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(progress_id).state == "unavailable"

    mock_client.get_device.side_effect = _flex_side_effect(
        SAMPLE_DRYER, FLEX_DRYER_UPPER
    )
    await coordinator.async_request_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(progress_id).state == "drying"
