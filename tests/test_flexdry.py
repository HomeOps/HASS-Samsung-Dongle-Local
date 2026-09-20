"""Synthetic dual-compartment fixtures; no real appliance or credentials."""

import json
from copy import deepcopy
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.samsung_dongle_local.binary_sensor import _is_running
from custom_components.samsung_dongle_local.const import CONF_ENABLE_CONTROLS, DOMAIN
from custom_components.samsung_dongle_local.diagnostics import (
    async_get_config_entry_diagnostics,
)

from .const import DRYER_HOST, DRYER_TOKEN, DRYER_UUID, SAMPLE_DRYER
from .test_sensor import _setup

UPPER_UUID = "AABBCCDD-2222-0000-0000-000000000001"


def dual():
    lower = deepcopy(SAMPLE_DRYER)
    upper = deepcopy(SAMPLE_DRYER)
    upper.update(id="1", uuid=UPPER_UUID)
    upper["Operation"].update(power="Off", remainingTime="00:50:00")
    upper["Washer"] = {"dryerType": "Electricity"}
    # Actual FlexDry order is upper first. Identity must NOT use array order.
    return {"1": upper, "0": lower}


async def setup_dual(hass, mock_client, options=None):
    mock_client.get_devices.side_effect = None
    mock_client.get_devices.return_value = dual()
    mock_client.get_device.return_value = deepcopy(SAMPLE_DRYER)
    mock_client.get_configuration.side_effect = lambda index=0: {
        "remoteControlEnabled": index == 0
    }
    return await _setup(hass, DRYER_HOST, DRYER_UUID, DRYER_TOKEN, options)


async def test_two_devices_stable_identity_and_sparse_fields(hass, mock_client):
    entry = await setup_dual(hass, mock_client)
    registry = er.async_get(hass)
    for uuid, minutes in [(DRYER_UUID, "75"), (UPPER_UUID, "50")]:
        entity = registry.async_get_entity_id(
            "sensor", DOMAIN, f"{uuid}_remaining_time"
        )
        assert hass.states.get(entity).state == minutes
        assert any(
            (DOMAIN, uuid) in device.identifiers
            for device in dr.async_entries_for_config_entry(
                dr.async_get(hass), entry.entry_id
            )
        )
    assert (
        registry.async_get_entity_id("sensor", DOMAIN, f"{UPPER_UUID}_dry_level")
        is None
    )
    lower = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{DRYER_UUID}_remaining_time"
    )
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert (
        registry.async_get_entity_id("sensor", DOMAIN, f"{DRYER_UUID}_remaining_time")
        == lower
    )
    devices = {
        e.device_id for e in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert len(devices) == 2
    mock_client.set_operation.assert_not_called()


async def test_remote_consent_per_unit_and_controls_default_off(hass, mock_client):
    await setup_dual(hass, mock_client)
    registry = er.async_get(hass)
    for uuid, state in [(DRYER_UUID, "on"), (UPPER_UUID, "off")]:
        entity = registry.async_get_entity_id(
            "binary_sensor", DOMAIN, f"{uuid}_remote_control"
        )
        assert hass.states.get(entity).state == state
        assert (
            registry.async_get_entity_id("button", DOMAIN, f"{uuid}_start_resume")
            is None
        )


async def test_missing_unit_unavailable_not_sibling_data(hass, mock_client):
    entry = await setup_dual(hass, mock_client)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.async_set_updated_data({"0": dual()["0"]})
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    upper = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{UPPER_UUID}_remaining_time"
    )
    lower = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{DRYER_UUID}_remaining_time"
    )
    assert hass.states.get(upper).state == "unavailable"
    assert hass.states.get(lower).state == "75"


async def test_options_flow_controls_are_explicit(hass, mock_client):
    entry = await setup_dual(hass, mock_client)
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        flow["flow_id"], {CONF_ENABLE_CONTROLS: True}
    )
    await hass.async_block_till_done()
    assert entry.options[CONF_ENABLE_CONTROLS] is True
    entity = er.async_get(hass).async_get_entity_id(
        "button", DOMAIN, f"{UPPER_UUID}_pause"
    )
    assert entity is not None
    mock_client.set_operation.assert_not_called()


@pytest.mark.parametrize(
    "operation,expected",
    [
        ({"state": "Run", "progress": "Drying", "power": "On"}, True),
        ({"state": "Pause", "progress": "Drying", "power": "On"}, False),
        ({"state": "Run", "progress": "Drying", "power": "Off"}, False),
        ({"state": "Ready", "progress": "Finish"}, False),
        ({"state": "UnexpectedState", "progress": "None"}, None),
        ({"progress": "None"}, None),
        ({"state": "Ready", "progress": "None", "remainingTime": "01:15:00"}, False),
    ],
)
def test_running_never_guesses_from_time_or_unknown_state(operation, expected):
    assert _is_running(operation, {}) is expected


async def test_diagnostics_omit_all_identity_and_credentials(hass, mock_client):
    entry = await setup_dual(hass, mock_client)
    result = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(result)
    for secret in [DRYER_HOST, DRYER_UUID, UPPER_UUID, DRYER_TOKEN, "BEGIN", "modelID"]:
        assert secret not in text
    assert len(result["compartments"]) == 2


async def test_disabled_controls_refuse_before_any_io(hass, mock_client):
    entry = await setup_dual(hass, mock_client)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    mock_client.get_device.reset_mock()
    with pytest.raises(HomeAssistantError, match="Enable experimental"):
        await coordinator.async_control("0", "Run")
    mock_client.get_device.assert_not_called()
    mock_client.set_operation.assert_not_called()


@pytest.mark.parametrize(
    "change,remote,target",
    [
        ({}, False, "Run"),
        ({}, None, "Run"),
        ({"Operation": {"kidsLock": "Lock"}}, True, "Run"),
        ({"Operation": {"kidsLock": None}}, True, "Run"),
        ({"Operation": {"power": "Off"}}, True, "Run"),
        ({"Operation": {"state": "Run"}}, True, "Run"),
        ({"Operation": {"state": "Ready"}}, True, "Pause"),
        ({"Alarms": [{"code": "EXAMPLE"}]}, True, "Run"),
        ({"connected": False}, True, "Run"),
        ({"uuid": "DIFFERENT"}, True, "Run"),
    ],
)
async def test_controls_fresh_guards_send_nothing(
    hass, mock_client, change, remote, target
):
    entry = await setup_dual(hass, mock_client, {CONF_ENABLE_CONTROLS: True})
    coordinator = hass.data[DOMAIN][entry.entry_id]
    current = deepcopy(SAMPLE_DRYER)
    if "Operation" in change:
        current["Operation"].update(change["Operation"])
    else:
        current.update(change)
    mock_client.get_device.return_value = current
    mock_client.get_configuration.side_effect = None
    mock_client.get_configuration.return_value = {"remoteControlEnabled": remote}
    with pytest.raises(HomeAssistantError):
        await coordinator.async_control("0", target)
    mock_client.set_operation.assert_not_called()


async def test_verified_upper_command_and_no_retry_on_ignored_ack(hass, mock_client):
    entry = await setup_dual(hass, mock_client, {CONF_ENABLE_CONTROLS: True})
    coordinator = hass.data[DOMAIN][entry.entry_id]
    current = dual()["1"]
    current["Operation"]["power"] = "On"
    mock_client.get_configuration.side_effect = None
    mock_client.get_configuration.return_value = {"remoteControlEnabled": True}
    reported = deepcopy(current)
    reported["Operation"]["state"] = "Run"
    with (
        patch(
            "custom_components.samsung_dongle_local.coordinator._control_pause",
            new=AsyncMock(),
        ),
        patch.object(coordinator, "async_request_refresh", new=AsyncMock()),
    ):
        mock_client.get_device.side_effect = [current, reported]
        await coordinator.async_control("1", "Run")
        mock_client.set_operation.assert_awaited_once_with(1, "Run")
        mock_client.set_operation.reset_mock()
        mock_client.get_device.side_effect = None
        mock_client.get_device.return_value = current
        with pytest.raises(HomeAssistantError, match="not confirmed"):
            await coordinator.async_control("1", "Run")
        mock_client.set_operation.assert_awaited_once_with(1, "Run")
