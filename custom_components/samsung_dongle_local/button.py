"""Explicitly opt-in start/resume and pause; no actuator calls on setup."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_ENABLE_CONTROLS, DOMAIN
from .coordinator import DongleCoordinator
from .entity import DongleEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: DongleCoordinator = hass.data[DOMAIN][entry.entry_id]
    if not entry.options.get(CONF_ENABLE_CONTROLS, False):
        return
    async_add_entities(
        DongleControl(coordinator, index, key, target)
        for index, device in (coordinator.data or {}).items()
        if device.get("type") in {"Washer", "Dryer"}
        for key, target in (("start_resume", "Run"), ("pause", "Pause"))
    )


class DongleControl(DongleEntity, ButtonEntity):
    """Cached availability is not permission to operate the appliance."""

    def __init__(
        self, coordinator: DongleCoordinator, index: str, key: str, target: str
    ) -> None:
        super().__init__(coordinator, key, index)
        self._attr_translation_key = key
        self._target = target

    async def async_press(self) -> None:
        await self.coordinator.async_control(self.index, self._target)
