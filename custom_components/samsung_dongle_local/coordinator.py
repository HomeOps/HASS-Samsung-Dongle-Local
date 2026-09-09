"""One serialized polling coordinator per dongle, not per compartment."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import DongleAuthError, DongleClient, DongleError
from .const import CONF_ENABLE_CONTROLS, DEFAULT_SCAN_INTERVAL, DOMAIN
from .push import LocalPush

_LOGGER = logging.getLogger(__name__)
_control_pause = asyncio.sleep


class DongleCoordinator(DataUpdateCoordinator[dict[str, dict[str, Any]]]):
    """Fetch all advertised device IDs with one GET /devices every 30 seconds."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: DongleClient,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} {client.host}",
            update_interval=DEFAULT_SCAN_INTERVAL,
            config_entry=entry,
        )
        self.client = client
        self.entry = entry
        self.information: dict[str, dict[str, Any]] = {}
        self.configuration: dict[str, dict[str, Any]] = {}
        self.identities: dict[str, str | None] = {}
        self._information_attempted: set[str] = set()
        self._operation_lock = asyncio.Lock()
        self.push: LocalPush | None = None
        self.push_status = "disabled"
        self._next_subscription_check = 0.0
        self._hint_task: asyncio.Task | None = None
        self._hint_pending = False

    def notification_received(self) -> None:
        """Coalesce bursts; only authenticated reads can update entity state."""
        self.push_status = "receiving"
        self.update_interval = timedelta(minutes=5)
        self._hint_pending = True
        if self._hint_task is None or self._hint_task.done():
            self._hint_task = self.hass.async_create_background_task(
                self._async_process_hints(), "Samsung local notification"
            )

    async def _async_process_hints(self) -> None:
        while self._hint_pending:
            self._hint_pending = False
            await asyncio.sleep(1)
            await self.async_request_refresh()

    async def async_shutdown_push(self) -> None:
        if self._hint_task:
            self._hint_task.cancel()
            await asyncio.gather(self._hint_task, return_exceptions=True)
        if self.push:
            await self.push.async_stop()
            self.push = None

    async def _async_reconcile_subscription(self) -> None:
        now = asyncio.get_running_loop().time()
        if not self.push or now < self._next_subscription_check:
            return
        self._next_subscription_check = now + 300
        try:
            await self.push.async_ensure_subscription()
        except DongleError:
            # A successful state read remains valid if the optional subscription
            # disappears or fails. Resume normal polling until a new hint arrives.
            self.push_status = "polling_fallback"
            self.update_interval = DEFAULT_SCAN_INTERVAL

    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        async with self._operation_lock:
            try:
                devices = await self.client.async_get_devices()
                for index, device in devices.items():
                    if (
                        index in self.identities
                        and device.get("uuid") != self.identities[index]
                    ):
                        raise DongleError(
                            "Compartment identity changed; reconfigure the integration"
                        )
                    self.identities.setdefault(index, device.get("uuid"))
                configuration = {}
                for index in devices:
                    try:
                        configuration[
                            index
                        ] = await self.client.async_get_configuration(int(index))
                    except DongleAuthError:
                        raise
                    except DongleError:
                        # Unknown consent is never cached as still enabled.
                        configuration[index] = {}
                    if index not in self._information_attempted:
                        self._information_attempted.add(index)
                        try:
                            self.information[
                                index
                            ] = await self.client.async_get_information(int(index))
                        except DongleAuthError:
                            raise
                        except DongleError:
                            _LOGGER.debug("Could not read compartment metadata")
                self.configuration = configuration
                await self._async_reconcile_subscription()
                return devices
            except DongleAuthError as err:
                raise ConfigEntryAuthFailed(str(err)) from err
            except DongleError as err:
                raise UpdateFailed(str(err)) from err

    async def async_control(self, index: str, target: str) -> None:
        """Explicit opt-in start/resume or pause, without optimistic success."""
        if not self.entry.options.get(CONF_ENABLE_CONTROLS, False):
            raise HomeAssistantError(
                "Enable experimental controls in integration options first"
            )
        if target not in {"Run", "Pause"} or index not in (self.data or {}):
            raise HomeAssistantError("Unsupported operation or compartment")
        async with self._operation_lock:
            try:
                current = await self.client.async_get_device(int(index))
                expected_uuid = self.data[index].get("uuid")
                if not expected_uuid or current.get("uuid") != expected_uuid:
                    raise HomeAssistantError(
                        "Appliance identity unavailable or changed; refusing control"
                    )
                config = await self.client.async_get_configuration(int(index))
                op = current.get("Operation", {}) or {}
                if config.get("remoteControlEnabled") is not True:
                    raise HomeAssistantError(
                        "Enable Smart Control on this compartment at the appliance"
                    )
                if current.get("connected") is not True or op.get("power") != "On":
                    raise HomeAssistantError(
                        "The compartment must be connected and powered on"
                    )
                if op.get("kidsLock") != "Ready":
                    raise HomeAssistantError(
                        "Child Lock must be confirmed off at the appliance"
                    )
                allowed = {"Ready", "Pause"} if target == "Run" else {"Run"}
                if op.get("state") not in allowed:
                    raise HomeAssistantError(
                        "This operation is not valid in the current state"
                    )
                if target == "Run" and current.get("Alarms") != []:
                    raise HomeAssistantError("Clear appliance alarms before starting")
                await self.client.async_set_operation_state(int(index), target)
                # Read back only: a delayed/ignored ACK must never retry Run.
                for _ in range(3):
                    await _control_pause(1)
                    reported = await self.client.async_get_device(int(index))
                    if (
                        reported.get("uuid") == expected_uuid
                        and (reported.get("Operation") or {}).get("state") == target
                    ):
                        break
                else:
                    raise HomeAssistantError(
                        "Command sent but transition not confirmed; check the appliance before retrying"
                    )
            except DongleError as err:
                raise HomeAssistantError(str(err)) from err
        await self.async_request_refresh()
