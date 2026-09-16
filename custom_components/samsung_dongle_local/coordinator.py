"""Polling coordinator for Samsung dongle appliances."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import DongleAuthError, DongleClient, DongleError
from .const import DEFAULT_SCAN_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)

# FlexWash/FlexDry expose the upper compartment as /devices/1. Ordinary
# single-compartment appliances return an error for this index, so probing it
# is harmless and lets a sleeping upper compartment be discovered later.
SECONDARY_DEVICE_INDEX = 1


class DongleCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetch the primary appliance and an optional secondary compartment."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: DongleClient,
        index: int = 0,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} {client.host}",
            update_interval=DEFAULT_SCAN_INTERVAL,
            config_entry=entry,
        )
        self.client = client
        self.index = index
        self.information: dict[str, Any] = {}
        self.secondary_data: dict[str, Any] = {}

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            device = await self.client.async_get_device(self.index)
        except DongleAuthError as err:
            # Tokens survive reboots and VLAN changes, so a rejection here
            # almost always means a factory/network reset wiped it. Re-pairing
            # needs physical access, so surface it as a reauth.
            raise ConfigEntryAuthFailed(str(err)) from err
        except DongleError as err:
            raise UpdateFailed(str(err)) from err

        # FlexWash/FlexDry expose their upper compartment as /devices/1, but
        # that endpoint may disappear while the compartment is asleep. Keep
        # the primary poll authoritative and treat the secondary as optional.
        try:
            self.secondary_data = await self.client.async_get_device(
                SECONDARY_DEVICE_INDEX
            )
        except DongleError:
            self.secondary_data = {}

        if not self.information:
            try:
                self.information = await self.client.async_get_information(self.index)
            except DongleError:  # non-fatal: only used for device registry detail
                _LOGGER.debug("could not read /information for %s", self.client.host)

        return device
