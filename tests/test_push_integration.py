"""HA lifecycle and fallback behavior for opt-in local notifications."""

from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.samsung_dongle_local.api import DongleError
from custom_components.samsung_dongle_local.const import (
    CONF_ENABLE_PUSH,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)

from .const import WASHER_HOST, WASHER_TOKEN, WASHER_UUID
from .test_sensor import _setup


async def test_default_does_not_open_listener(hass, mock_client):
    with patch("custom_components.samsung_dongle_local.coordinator.LocalPush") as push:
        await _setup(hass, WASHER_HOST, WASHER_UUID, WASHER_TOKEN)
        push.assert_not_called()


async def test_push_starts_in_polling_and_unloads_cleanly(hass, mock_client):
    push = MagicMock(received=0)
    push.async_start = AsyncMock()
    push.async_stop = AsyncMock()
    push.async_ensure_subscription = AsyncMock()
    with (
        patch(
            "custom_components.samsung_dongle_local.coordinator.LocalPush",
            return_value=push,
        ),
        patch(
            "custom_components.samsung_dongle_local.coordinator.local_ip_towards",
            return_value="192.0.2.20",
        ),
        patch(
            "custom_components.samsung_dongle_local.coordinator.socket.gethostbyname",
            return_value="192.0.2.10",
        ),
    ):
        entry = await _setup(
            hass, WASHER_HOST, WASHER_UUID, WASHER_TOKEN, {CONF_ENABLE_PUSH: True}
        )
        coordinator = hass.data[DOMAIN][entry.entry_id]
        assert coordinator.push_status == "waiting_for_callback"
        assert coordinator.update_interval == DEFAULT_SCAN_INTERVAL
        push.async_start.assert_awaited_once()
        # A real callback is only a hint; it must request an authenticated refresh.
        coordinator.notification_received()
        assert coordinator.update_interval == timedelta(minutes=5)
        assert coordinator.push_status == "receiving"
        await hass.config_entries.async_unload(entry.entry_id)
        push.async_stop.assert_awaited_once()
        assert coordinator._hint_task.done()


async def test_push_failure_keeps_working_sensors(hass, mock_client):
    push = MagicMock()
    push.async_start = AsyncMock(side_effect=DongleError("unsupported"))
    with (
        patch(
            "custom_components.samsung_dongle_local.coordinator.LocalPush",
            return_value=push,
        ),
        patch(
            "custom_components.samsung_dongle_local.coordinator.local_ip_towards",
            return_value="192.0.2.20",
        ),
        patch(
            "custom_components.samsung_dongle_local.coordinator.socket.gethostbyname",
            return_value="192.0.2.10",
        ),
    ):
        entry = await _setup(
            hass, WASHER_HOST, WASHER_UUID, WASHER_TOKEN, {CONF_ENABLE_PUSH: True}
        )
        coordinator = hass.data[DOMAIN][entry.entry_id]
        assert coordinator.last_update_success
        assert coordinator.push_status == "polling_fallback"
        assert coordinator.update_interval == DEFAULT_SCAN_INTERVAL


async def test_lost_subscription_restores_normal_polling(hass, mock_client):
    entry = await _setup(hass, WASHER_HOST, WASHER_UUID, WASHER_TOKEN)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.push = MagicMock()
    coordinator.push.async_ensure_subscription = AsyncMock(
        side_effect=DongleError("unavailable")
    )
    coordinator.push.async_stop = AsyncMock()
    coordinator.update_interval = timedelta(minutes=5)
    await coordinator._async_update_data()
    assert coordinator.update_interval == DEFAULT_SCAN_INTERVAL
    assert coordinator.push_status == "polling_fallback"
