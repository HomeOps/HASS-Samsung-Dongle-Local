"""Samsung Dongle (Local) -- local control of older Samsung appliances."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.update_coordinator import UpdateFailed

from .api import DongleClient
from .const import (
    CONF_CERT_PEM,
    CONF_KEY_PEM,
    CONF_TOKEN,
    DOMAIN,
)
from .coordinator import DongleCoordinator
from .ssl_util import InvalidCertificate, build_contexts

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR, Platform.BUTTON]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up one appliance."""
    try:
        client_ctx, server_ctx = await hass.async_add_executor_job(
            build_contexts, entry.data[CONF_CERT_PEM], entry.data.get(CONF_KEY_PEM)
        )
    except InvalidCertificate as err:
        raise ConfigEntryNotReady(f"certificate material unusable: {err}") from err

    client = DongleClient(
        entry.data[CONF_HOST], client_ctx, token=entry.data[CONF_TOKEN]
    )
    coordinator = DongleCoordinator(hass, entry, client, server_ctx)
    await coordinator.async_load_catalog()
    try:
        await coordinator.async_config_entry_first_refresh()
    except ConfigEntryNotReady:
        # An established appliance can legitimately be powered off at HA startup.
        # Never disguise authentication, identity or programming errors as sleep.
        if not coordinator.catalog or not isinstance(
            coordinator.last_exception, UpdateFailed
        ):
            await coordinator.async_shutdown_push()
            raise
    except BaseException:
        await coordinator.async_shutdown_push()
        raise

    async def stop_push(_event):
        await coordinator.async_shutdown_push()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, stop_push)
    )

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        await coordinator.async_shutdown_push()
        hass.data[DOMAIN].pop(entry.entry_id, None)
        raise
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Tear one appliance down."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        coordinator = hass.data[DOMAIN].pop(entry.entry_id, None)
        if coordinator:
            await coordinator.async_shutdown_push()
        if not hass.data[DOMAIN]:
            hass.data.pop(DOMAIN, None)
    return unloaded
