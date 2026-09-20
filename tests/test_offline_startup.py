"""Real HA lifecycle coverage for sleeping appliances; all appliance I/O is mocked."""

from __future__ import annotations

from copy import deepcopy
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, STATE_UNAVAILABLE
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.samsung_dongle_local.api import DongleAuthError, DongleError
from custom_components.samsung_dongle_local.const import (
    CONF_CERT_PEM,
    CONF_ENABLE_CONTROLS,
    CONF_ENABLE_PUSH,
    CONF_KEY_PEM,
    CONF_TOKEN,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)

from .const import CERT_PEM, DRYER_HOST, DRYER_TOKEN, DRYER_UUID, KEY_PEM
from .test_flexdry import UPPER_UUID, dual, setup_dual


@pytest.fixture(autouse=True)
def no_appliance_commands(mock_client):
    """Startup, discovery, recovery and refused controls never actuate anything."""
    yield
    mock_client.set_operation.assert_not_awaited()


def _entry(hass, options=None):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=DRYER_UUID,
        data={
            CONF_HOST: DRYER_HOST,
            CONF_CERT_PEM: CERT_PEM,
            CONF_KEY_PEM: KEY_PEM,
            CONF_TOKEN: DRYER_TOKEN,
        },
        options=options or {},
    )
    entry.add_to_hass(hass)
    return entry


def _registered_entities(hass, entry):
    return {
        entity.unique_id: entity.entity_id
        for entity in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        )
    }


def _registered_device_ids(hass, entry):
    return {
        uuid: device.id
        for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
        for domain, uuid in device.identifiers
        if domain == DOMAIN
    }


def _legacy_registry(hass, entry, *, upper_url=None):
    """Seed only identities and actual old registry fields, without live values."""
    devices = dr.async_get(hass)
    entities = er.async_get(hass)
    for index, uuid, room in [("1", UPPER_UUID, "upper"), ("0", DRYER_UUID, "lower")]:
        device = devices.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, uuid)},
            # Renames and insertion order must not establish compartment identity.
            name=f"User renamed {room} appliance",
            manufacturer="Samsung Electronics",
            model="DONGLE_TEST",
            configuration_url=(
                upper_url
                if index == "1" and upper_url is not None
                else f"https://{DRYER_HOST}:8888/devices/{index}"
            ),
        )
        for domain, key in [
            ("sensor", "remaining_time"),
            ("sensor", "progress"),
            ("binary_sensor", "remote_control"),
            ("binary_sensor", "alarm"),
            ("button", "pause"),
            ("button", "start_resume"),
        ]:
            entities.async_get_or_create(
                domain,
                DOMAIN,
                f"{uuid}_{key}",
                config_entry=entry,
                device_id=device.id,
                suggested_object_id=f"laundry_{room}_{key}",
            )
    return _registered_entities(hass, entry)


async def _setup_entry(hass, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return hass.data[DOMAIN][entry.entry_id]


@pytest.mark.parametrize("progress,percentage", [("Drying", 64), ("Finish", 100)])
async def test_saved_discovery_loads_unavailable_and_recovers_same_entities(
    hass, hass_storage, mock_client, progress, percentage
):
    """A real saved discovery survives reload without replaying a cycle or grant."""
    entry = await setup_dual(hass, mock_client, {CONF_ENABLE_CONTROLS: True})
    coordinator = hass.data[DOMAIN][entry.entry_id]
    payload = dual()
    payload["0"]["Operation"].update(
        state="Run",
        progress=progress,
        progressPercentage=percentage,
        remainingTime="00:00:00" if progress == "Finish" else "00:23:00",
    )
    mock_client.get_devices.return_value = payload
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    ids = _registered_entities(hass, entry)
    device_ids = _registered_device_ids(hass, entry)
    assert set(device_ids) == {DRYER_UUID, UPPER_UUID}

    stored = hass_storage[f"{DOMAIN}.{entry.entry_id}.catalog"]["data"]
    assert set(stored) == {"0", "1"}
    allowed = {
        "uuid",
        "name",
        "type",
        "model",
        "manufacturer",
        "sw_version",
        "sensors",
        "binary_sensors",
        "options",
        "controls",
    }
    assert all(set(resource) == allowed for resource in stored.values())
    assert stored["0"]["uuid"] == DRYER_UUID
    assert stored["1"]["uuid"] == UPPER_UUID
    assert "remaining_time" in stored["0"]["sensors"]
    assert stored["0"]["controls"] is True  # Capability, never live consent.
    assert await hass.config_entries.async_unload(entry.entry_id)

    mock_client.get_devices.side_effect = DongleError("appliance asleep")
    mock_client.get_device.reset_mock()
    with patch(
        "custom_components.samsung_dongle_local.catalog.from_registries",
        return_value={},
    ) as registry_fallback:
        coordinator = await _setup_entry(hass, entry)
        registry_fallback.assert_not_called()

    assert not coordinator.last_update_success
    assert not coordinator.data
    assert coordinator.configuration == {}
    assert coordinator.update_interval == DEFAULT_SCAN_INTERVAL
    assert _registered_entities(hass, entry) == ids
    assert all(
        hass.states.get(entity_id).state == STATE_UNAVAILABLE
        for entity_id in ids.values()
    )
    with pytest.raises(HomeAssistantError):
        await coordinator.async_control("0", "Run")
    mock_client.get_device.assert_not_awaited()

    fresh = dual()
    fresh["0"]["Operation"].update(progress="Cooling", remainingTime="00:07:00")
    mock_client.get_devices.side_effect = None
    mock_client.get_devices.return_value = fresh
    # Failure to re-read Smart Control must not restore the previous True value.
    mock_client.get_configuration.side_effect = DongleError("configuration unavailable")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.last_update_success
    assert _registered_entities(hass, entry) == ids
    assert hass.states.get(ids[f"{DRYER_UUID}_remaining_time"]).state == "7"
    assert hass.states.get(ids[f"{UPPER_UUID}_remaining_time"]).state == "50"
    assert hass.states.get(ids[f"{DRYER_UUID}_remote_control"]).state == "unknown"
    assert coordinator.configuration == {"0": {}, "1": {}}
    assert _registered_device_ids(hass, entry) == device_ids
    with pytest.raises(HomeAssistantError):
        await coordinator.async_control("0", "Run")


async def test_legacy_registry_bootstraps_offline_then_adds_fresh_capabilities(
    hass, mock_client
):
    """First upgrade while asleep preserves exact resource UUIDs and renamed IDs."""
    entry = _entry(hass, {CONF_ENABLE_CONTROLS: True})
    old_ids = _legacy_registry(hass, entry)
    mock_client.get_devices.side_effect = DongleError("connection refused")
    coordinator = await _setup_entry(hass, entry)
    assert not coordinator.data
    assert not coordinator.last_update_success
    assert coordinator.catalog["0"]["uuid"] == DRYER_UUID
    assert coordinator.catalog["1"]["uuid"] == UPPER_UUID
    assert all(
        hass.states.get(entity_id).state == STATE_UNAVAILABLE
        for entity_id in old_ids.values()
    )

    mock_client.get_devices.side_effect = None
    mock_client.get_devices.return_value = dual()
    reads_before_recovery = mock_client.get_devices.await_count
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done()
    assert mock_client.get_devices.await_count == reads_before_recovery + 1
    assert coordinator.last_update_success
    new_ids = _registered_entities(hass, entry)
    assert all(new_ids[key] == value for key, value in old_ids.items())
    assert hass.states.get(old_ids[f"{DRYER_UUID}_remaining_time"]).state == "75"
    assert hass.states.get(old_ids[f"{UPPER_UUID}_remaining_time"]).state == "50"
    assert hass.states.get(new_ids[f"{DRYER_UUID}_dry_level"]).state == "normal"
    assert f"{UPPER_UUID}_dry_level" not in new_ids


@pytest.mark.parametrize(
    "upper_url",
    [
        "https://192.0.2.99:8888/devices/1",
        f"https://{DRYER_HOST}:8888/devices/unknown",
    ],
)
async def test_legacy_registry_never_guesses_an_ambiguous_resource(
    hass, mock_client, upper_url
):
    """Labels and sibling entries cannot justify a UUID-to-resource association."""
    entry = _entry(hass)
    _legacy_registry(hass, entry, upper_url=upper_url)
    mock_client.get_devices.side_effect = DongleError("offline")
    coordinator = await _setup_entry(hass, entry)
    assert set(coordinator.catalog) == {"0"}
    assert coordinator.catalog["0"]["uuid"] == DRYER_UUID
    assert not coordinator.data


async def test_no_discovery_still_requires_first_online_setup(hass, mock_client):
    """An offline appliance with no known identities remains a setup retry."""
    entry = _entry(hass)
    mock_client.get_devices.side_effect = DongleError("offline")
    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert entry.entry_id not in hass.data.get(DOMAIN, {})
    assert not _registered_entities(hass, entry)


async def test_cached_discovery_does_not_mask_rejected_authentication(
    hass, mock_client
):
    """A 401 still fails setup for reauthentication, even with complete metadata."""
    entry = await setup_dual(hass, mock_client)
    assert await hass.config_entries.async_unload(entry.entry_id)
    mock_client.get_devices.side_effect = DongleAuthError("token rejected")
    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert entry.entry_id not in hass.data.get(DOMAIN, {})


async def test_offline_push_is_deferred_retried_and_cleaned_up(hass, mock_client):
    """No listener before a fresh read; a failed start remains retryable."""
    entry = _entry(hass, {CONF_ENABLE_PUSH: True})
    _legacy_registry(hass, entry)
    mock_client.get_devices.side_effect = DongleError("offline")
    push = MagicMock(received=0)
    push.async_start = AsyncMock(side_effect=[DongleError("start failed"), None])
    push.async_stop = AsyncMock()
    push.async_ensure_subscription = AsyncMock()
    with (
        patch(
            "custom_components.samsung_dongle_local.coordinator.LocalPush",
            return_value=push,
        ) as factory,
        patch(
            "custom_components.samsung_dongle_local.coordinator.local_ip_towards",
            return_value="192.0.2.20",
        ),
        patch(
            "custom_components.samsung_dongle_local.coordinator.socket.gethostbyname",
            return_value="192.0.2.10",
        ),
    ):
        coordinator = await _setup_entry(hass, entry)
        factory.assert_not_called()
        assert coordinator.update_interval == DEFAULT_SCAN_INTERVAL
        mock_client.get_devices.side_effect = None
        mock_client.get_devices.return_value = dual()
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert coordinator.last_update_success
        push.async_start.assert_awaited_once()
        assert coordinator.push_status == "polling_fallback"
        assert coordinator.update_interval == DEFAULT_SCAN_INTERVAL

        coordinator._next_subscription_check = 0
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert push.async_start.await_count == 2
        assert coordinator.push_status == "waiting_for_callback"
        assert coordinator.update_interval == DEFAULT_SCAN_INTERVAL
        coordinator.notification_received()
        assert coordinator.update_interval == timedelta(minutes=5)
        stops_before_unload = push.async_stop.await_count
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert push.async_stop.await_count == stops_before_unload + 1
        assert coordinator._hint_task.done()
        assert coordinator.push is None
        assert not coordinator._listeners
        reads_before_unload = mock_client.get_devices.await_count
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=6))
        await hass.async_block_till_done()
        assert mock_client.get_devices.await_count == reads_before_unload


async def test_connection_loss_restores_recovery_poll_and_clears_live_grants(
    hass, mock_client
):
    """Once reachability is lost, recovery does not wait for the five-minute poll."""
    entry = await setup_dual(hass, mock_client)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    ids = _registered_entities(hass, entry)
    assert coordinator.configuration["0"]["remoteControlEnabled"] is True
    coordinator.push_status = "receiving"
    coordinator.update_interval = timedelta(minutes=5)
    mock_client.get_devices.side_effect = DongleError("powered off")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert not coordinator.last_update_success
    assert coordinator.update_interval == DEFAULT_SCAN_INTERVAL
    assert coordinator.configuration == {}
    assert all(
        hass.states.get(entity_id).state == STATE_UNAVAILABLE
        for entity_id in ids.values()
    )


@pytest.mark.parametrize("during_setup", [True, False])
async def test_cached_identity_mismatch_never_reassigns_entities(
    hass, mock_client, during_setup
):
    """A fresh resource with another UUID cannot inherit the former compartment."""
    entry = await setup_dual(hass, mock_client)
    ids = _registered_entities(hass, entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    changed = deepcopy(dual())
    changed["1"]["uuid"] = "DIFFERENT-APPLIANCE-UUID"
    if during_setup:
        mock_client.get_devices.return_value = changed
        assert not await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.SETUP_ERROR
        assert entry.entry_id not in hass.data.get(DOMAIN, {})
        assert _registered_entities(hass, entry) == ids
        return
    mock_client.get_devices.side_effect = DongleError("offline")
    coordinator = await _setup_entry(hass, entry)
    mock_client.get_devices.side_effect = None
    mock_client.get_devices.return_value = changed
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert not coordinator.last_update_success
    assert not coordinator.data
    assert _registered_entities(hass, entry) == ids
    assert coordinator.catalog["1"]["uuid"] == UPPER_UUID
