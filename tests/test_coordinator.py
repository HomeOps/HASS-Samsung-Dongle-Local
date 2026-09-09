"""Tests for the polling coordinator."""

from __future__ import annotations

import pytest
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import UpdateFailed
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samsung_dongle_local.api import (
    DongleAuthError,
    DongleClient,
    DongleError,
)
from custom_components.samsung_dongle_local.const import DOMAIN
from custom_components.samsung_dongle_local.coordinator import DongleCoordinator

from .const import SAMPLE_WASHER, WASHER_HOST, WASHER_TOKEN, WASHER_UUID


def _coordinator(hass: HomeAssistant, ssl_ctx) -> DongleCoordinator:
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=WASHER_UUID, data={CONF_HOST: WASHER_HOST}
    )
    entry.add_to_hass(hass)
    client = DongleClient(WASHER_HOST, ssl_ctx, token=WASHER_TOKEN)
    return DongleCoordinator(hass, entry, client)


async def test_update_returns_device(
    hass: HomeAssistant, mock_client, mock_ssl_contexts
) -> None:
    """A good poll returns the Device block verbatim."""
    coordinator = _coordinator(hass, mock_ssl_contexts[0])
    data = await coordinator._async_update_data()

    assert data == {"0": SAMPLE_WASHER}
    assert data["0"]["Operation"]["state"] == "Ready"
    # /information is fetched once and cached for the device registry.
    assert coordinator.information["0"]["modelID"].startswith("DONGLE_WF7500")


async def test_auth_error_triggers_reauth(
    hass: HomeAssistant, mock_client, mock_ssl_contexts
) -> None:
    """A rejected token raises ConfigEntryAuthFailed, not UpdateFailed.

    Tokens survive reboots and VLAN moves, so a rejection means the appliance
    was reset -- and recovering needs a physical button press, which is a
    reauth flow rather than a retry.
    """
    mock_client.get_device.side_effect = DongleAuthError("token rejected")
    coordinator = _coordinator(hass, mock_ssl_contexts[0])

    with pytest.raises(ConfigEntryAuthFailed):
        await coordinator._async_update_data()


async def test_transport_error_is_update_failed(
    hass: HomeAssistant, mock_client, mock_ssl_contexts
) -> None:
    """An unreachable appliance is a transient UpdateFailed."""
    mock_client.get_device.side_effect = DongleError("connection refused")
    coordinator = _coordinator(hass, mock_ssl_contexts[0])

    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()


async def test_information_failure_is_non_fatal(
    hass: HomeAssistant, mock_client, mock_ssl_contexts
) -> None:
    """Losing /information degrades device metadata but not the poll."""
    mock_client.get_information.side_effect = DongleError("nope")
    coordinator = _coordinator(hass, mock_ssl_contexts[0])

    data = await coordinator._async_update_data()

    assert data == {"0": SAMPLE_WASHER}
    assert coordinator.information == {}
