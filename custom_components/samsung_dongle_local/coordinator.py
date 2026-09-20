"""One serialized polling coordinator per dongle, not per compartment."""

from __future__ import annotations

import asyncio
import logging
import socket
import ssl
from datetime import timedelta
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryError,
    HomeAssistantError,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import DongleAuthError, DongleClient, DongleError, local_ip_towards
from .catalog import DiscoveryCatalog, device_identity, discover
from .const import (
    CONF_ENABLE_CONTROLS,
    CONF_ENABLE_PUSH,
    CONF_PUSH_PORT,
    DEFAULT_PUSH_PORT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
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
        server_ctx: ssl.SSLContext | None = None,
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
        self.catalog: dict[str, dict[str, Any]] = {}
        self._catalog_store = DiscoveryCatalog(hass, entry)
        self._server_ctx = server_ctx
        self._stopping = False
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

    async def async_load_catalog(self) -> None:
        self.catalog = await self._catalog_store.async_load()
        self.identities = {index: item["uuid"] for index, item in self.catalog.items()}

    def _offline(self) -> None:
        self.configuration = {}
        self.update_interval = DEFAULT_SCAN_INTERVAL
        self._next_subscription_check = 0
        if self.entry.options.get(CONF_ENABLE_PUSH, False):
            self.push_status = "waiting_for_appliance"

    def notification_received(self) -> None:
        """Coalesce bursts; only authenticated reads can update entity state."""
        if self._stopping:
            return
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
        self._stopping = True
        if self._hint_task:
            self._hint_task.cancel()
            await asyncio.gather(self._hint_task, return_exceptions=True)
        async with self._operation_lock:
            if self.push:
                await self.push.async_stop()
                self.push = None

    async def _async_reconcile_subscription(self) -> None:
        now = asyncio.get_running_loop().time()
        if (
            self._stopping
            or (not self.push and not self.entry.options.get(CONF_ENABLE_PUSH, False))
            or now < self._next_subscription_check
        ):
            return
        self._next_subscription_check = now + 300
        try:
            if self.push:
                await self.push.async_ensure_subscription()
                if self.push_status != "receiving":
                    self.push_status = "waiting_for_callback"
            else:
                local_ip = await self.hass.async_add_executor_job(
                    local_ip_towards, self.client.host
                )
                peer_ip = await self.hass.async_add_executor_job(
                    socket.gethostbyname, self.client.host
                )
                push = LocalPush(
                    self.client,
                    str(
                        uuid5(NAMESPACE_URL, f"{DOMAIN}/{self.entry.entry_id}")
                    ).upper(),
                    local_ip,
                    peer_ip,
                    self.entry.options.get(CONF_PUSH_PORT, DEFAULT_PUSH_PORT),
                    self._server_ctx,
                    self.notification_received,
                )
                await push.async_start()
                self.push = push
                self.push_status = "waiting_for_callback"
        except (DongleError, OSError):
            # A successful state read remains valid if the optional subscription
            # disappears or fails. Resume normal polling until a new hint arrives.
            self.push_status = "polling_fallback"
            self.update_interval = DEFAULT_SCAN_INTERVAL
            self._next_subscription_check = now + DEFAULT_SCAN_INTERVAL.total_seconds()

    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        async with self._operation_lock:
            try:
                devices = await self.client.async_get_devices()
                for index, device in devices.items():
                    identity = device_identity(self.entry, index, device)
                    if index in self.identities and identity != self.identities[index]:
                        raise ConfigEntryError(
                            "Compartment identity changed; reconfigure the integration"
                        )
                    self.identities.setdefault(index, identity)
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
                catalog = discover(self.entry, devices, self.information, self.catalog)
                if catalog != self.catalog:
                    await self._catalog_store.async_save(catalog)
                    self.catalog = catalog
                await self._async_reconcile_subscription()
                return devices
            except DongleAuthError as err:
                self._offline()
                raise ConfigEntryAuthFailed(str(err)) from err
            except DongleError as err:
                self._offline()
                raise UpdateFailed(str(err)) from err
            except ConfigEntryError:
                self._offline()
                raise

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
