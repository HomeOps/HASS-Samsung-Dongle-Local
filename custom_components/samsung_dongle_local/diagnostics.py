"""Allowlisted diagnostics: never export token, certificate, IP or device UUID."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_ENABLE_CONTROLS, DOMAIN


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    return {
        "update_success": coordinator.last_update_success,
        "controls_enabled": entry.options.get(CONF_ENABLE_CONTROLS, False),
        "push_status": coordinator.push_status,
        "callbacks_received": coordinator.push.received if coordinator.push else 0,
        "compartments": [
            {
                "index": index,
                "type": device.get("type"),
                "connected": device.get("connected"),
                "operation": {
                    key: (device.get("Operation") or {}).get(key)
                    for key in (
                        "state",
                        "progress",
                        "progressPercentage",
                        "remainingTime",
                        "power",
                        "kidsLock",
                    )
                },
                "remote_control": coordinator.configuration.get(index, {}).get(
                    "remoteControlEnabled"
                ),
                "alarm_count": len(device["Alarms"])
                if isinstance(device.get("Alarms"), list)
                else None,
            }
            for index, device in (coordinator.data or {}).items()
        ],
    }
