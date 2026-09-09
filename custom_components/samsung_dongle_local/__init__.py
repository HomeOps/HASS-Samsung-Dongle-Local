"""Samsung Dongle (Local) -- local control of older Samsung appliances."""

from __future__ import annotations

import logging
import socket
from uuid import NAMESPACE_URL, uuid5

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .api import DongleClient, DongleError, local_ip_towards
from .const import (
    CONF_CERT_PEM,
    CONF_ENABLE_PUSH,
    CONF_KEY_PEM,
    CONF_PUSH_PORT,
    CONF_TOKEN,
    DEFAULT_PUSH_PORT,
    DOMAIN,
)
from .coordinator import DongleCoordinator
from .push import LocalPush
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
    coordinator = DongleCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()

    if entry.options.get(CONF_ENABLE_PUSH, False):
        try:
            local_ip = await hass.async_add_executor_job(local_ip_towards, client.host)
            peer_ip = await hass.async_add_executor_job(
                socket.gethostbyname, client.host
            )
            push = LocalPush(
                client,
                str(uuid5(NAMESPACE_URL, f"{DOMAIN}/{entry.entry_id}")).upper(),
                local_ip,
                peer_ip,
                entry.options.get(CONF_PUSH_PORT, DEFAULT_PUSH_PORT),
                server_ctx,
                coordinator.notification_received,
            )
            await push.async_start()
            coordinator.push = push
            coordinator.push_status = "waiting_for_callback"
        except (OSError, DongleError):
            coordinator.push_status = "polling_fallback"
            _LOGGER.warning("Local subscription unavailable; retaining normal polling")

    async def stop_push(_event):
        await coordinator.async_shutdown_push()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, stop_push)
    )

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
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
