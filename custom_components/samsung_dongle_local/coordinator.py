"""Polling coordinator for a single Samsung dongle appliance."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import DongleAuthError, DongleClient, DongleError, DongleUnreachable
from .const import DEFAULT_SCAN_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)


class DongleCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetch ``/devices/<index>`` on an interval."""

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
        # True while the appliance is unreachable and being reported as off --
        # see _async_update_data / _offline_payload.
        self.asleep = False

    # The idle value these appliances report in Operation.state when awake but
    # doing nothing (a member of const.IDLE_STATES). Reused for the synthesised
    # off payload so a sleeping appliance renders exactly like an idle one.
    _IDLE_STATE = "Ready"

    def _offline_payload(self) -> dict[str, Any]:
        """A minimal "the appliance is off" payload for when it is unreachable.

        These DONGLE_ appliances sleep their Wi-Fi radio a few minutes after
        they power themselves off, so they stop answering on the network until
        switched on again. Rather than flap every entity to ``unavailable`` for
        each idle spell, the appliance is reported as off: identity is carried
        from the last good poll, and ``Operation.state`` is set to the idle
        value the appliance itself reports when awake and idle. Every entity
        then renders as it would for a reachable, idle appliance -- running
        off, measurements and cook-only sensors blank -- instead of unavailable.
        """
        last = self.data or {}
        identity = {
            key: last[key]
            for key in ("uuid", "name", "type", "description")
            if last.get(key) is not None
        }
        return {**identity, "Operation": {"state": self._IDLE_STATE}}

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            device = await self.client.async_get_device(self.index)
        except DongleAuthError as err:
            # Tokens survive reboots and VLAN changes, so a rejection here
            # almost always means a factory/network reset wiped it. Re-pairing
            # needs physical access, so surface it as a reauth.
            raise ConfigEntryAuthFailed(str(err)) from err
        except DongleUnreachable as err:
            # The appliance is off and its radio has slept. Report it off
            # rather than unavailable -- but only once it has answered at least
            # once, so the entities have a stable identity to carry. With no
            # prior poll there is nothing to build from, so the first setup
            # still waits (ConfigEntryNotReady) for the appliance to answer; a
            # new appliance must be reachable to be added.
            if self.data is None:
                raise UpdateFailed(str(err)) from err
            if not self.asleep:
                _LOGGER.debug("%s unreachable; reporting off", self.client.host)
            self.asleep = True
            return self._offline_payload()
        except DongleError as err:
            # The appliance answered, but with an error status or garbage:
            # a genuine, usually transient, failure.
            raise UpdateFailed(str(err)) from err

        self.asleep = False
        if not self.information:
            try:
                self.information = await self.client.async_get_information(self.index)
            except DongleError:  # non-fatal: only used for device registry detail
                _LOGGER.debug("could not read /information for %s", self.client.host)

        return device
