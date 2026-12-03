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
    DongleUnreachable,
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

    assert data == SAMPLE_WASHER
    assert data["Operation"]["state"] == "Ready"
    # /information is fetched once and cached for the device registry.
    assert coordinator.information["modelID"].startswith("DONGLE_WF7500")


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


async def test_bad_response_is_update_failed(
    hass: HomeAssistant, mock_client, mock_ssl_contexts
) -> None:
    """An appliance that answers with an error status or garbage is a
    transient UpdateFailed -- distinct from being unreachable (see below)."""
    mock_client.get_device.side_effect = DongleError("GET /devices/0 returned 500")
    coordinator = _coordinator(hass, mock_ssl_contexts[0])

    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()


async def test_unreachable_before_first_poll_waits(
    hass: HomeAssistant, mock_client, mock_ssl_contexts
) -> None:
    """With no prior poll there is no identity to build entities from, so an
    unreachable appliance still fails (ConfigEntryNotReady via UpdateFailed)
    rather than inventing an off device. A new appliance must be reachable."""
    mock_client.get_device.side_effect = DongleUnreachable("timeout")
    coordinator = _coordinator(hass, mock_ssl_contexts[0])

    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()
    assert not coordinator.asleep


async def test_unreachable_after_known_reports_off(
    hass: HomeAssistant, mock_client, mock_ssl_contexts
) -> None:
    """Once the appliance has answered, a later unreachable poll reports it
    off instead of flapping every entity to unavailable.

    These DONGLE_ appliances sleep their Wi-Fi radio minutes after powering
    themselves off, so a poll then times out; the coordinator returns an idle
    'off' payload that carries the appliance's identity."""
    coordinator = _coordinator(hass, mock_ssl_contexts[0])
    # Stand in for a first good poll having populated the cache.
    coordinator.data = SAMPLE_WASHER
    mock_client.get_device.side_effect = DongleUnreachable("timeout")

    data = await coordinator._async_update_data()

    assert coordinator.asleep
    assert data["Operation"]["state"] == "Ready"
    assert data["uuid"] == SAMPLE_WASHER["uuid"]
    # No live blocks: cook/measurement sensors go blank, not stale.
    assert "Washer" not in data and "Oven" not in data


async def test_recovers_from_off_when_appliance_answers(
    hass: HomeAssistant, mock_client, mock_ssl_contexts
) -> None:
    """When the appliance answers again the off state clears and the live
    payload flows through."""
    coordinator = _coordinator(hass, mock_ssl_contexts[0])
    coordinator.data = SAMPLE_WASHER
    mock_client.get_device.side_effect = DongleUnreachable("timeout")
    await coordinator._async_update_data()
    assert coordinator.asleep

    mock_client.get_device.side_effect = None
    mock_client.get_device.return_value = SAMPLE_WASHER
    data = await coordinator._async_update_data()

    assert not coordinator.asleep
    assert data == SAMPLE_WASHER


async def test_information_failure_is_non_fatal(
    hass: HomeAssistant, mock_client, mock_ssl_contexts
) -> None:
    """Losing /information degrades device metadata but not the poll."""
    mock_client.get_information.side_effect = DongleError("nope")
    coordinator = _coordinator(hass, mock_ssl_contexts[0])

    data = await coordinator._async_update_data()

    assert data == SAMPLE_WASHER
    assert coordinator.information == {}
