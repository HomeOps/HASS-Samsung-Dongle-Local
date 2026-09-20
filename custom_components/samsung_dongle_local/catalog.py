"""Persist discovery, never telemetry, so sleeping appliances can load offline."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store

from .const import DOMAIN

SENSOR_FIELDS = {
    "state": ("Operation", "state"),
    "progress": ("Operation", "progress"),
    "progress_percentage": ("Operation", "progressPercentage"),
    "remaining_time": ("Operation", "remainingTime"),
    "dry_level": ("Washer", "dryLevel"),
    "dry_time": ("Washer", "dryTime"),
    "soil_level": ("Washer", "soilLevel"),
    "spin_level": ("Washer", "spinLevel"),
    "water_temperature": ("Washer", "waterTemperature"),
}
BINARY_FIELDS = {
    "running": ("Operation", "state"),
    "power": ("Operation", "power"),
    "child_lock": ("Operation", "kidsLock"),
    "wrinkle_prevent": ("Washer", "wrinklePrevent"),
}
OPTION_FIELDS = {
    "progress": ("Operation", "supportedProgress"),
    "dry_level": ("Washer", "supportedDryLevel"),
    "soil_level": ("Washer", "supportedSoilLevel"),
    "spin_level": ("Washer", "supportedSpinLevel"),
    "water_temperature": ("Washer", "supportedWaterTemperature"),
}
_BINARY_KEYS = set(BINARY_FIELDS) | {"remote_control", "alarm"}
_TEXT_KEYS = {"uuid", "name", "type", "model", "manufacturer", "sw_version"}
_KEYS = _TEXT_KEYS | {"sensors", "binary_sensors", "options", "controls"}


def validate_catalog(value: Any) -> dict[str, dict[str, Any]]:
    """Reject incomplete/ambiguous cache records instead of inventing identities."""
    if not isinstance(value, dict) or not value:
        return {}
    uuids = set()
    for index, item in value.items():
        if (
            not isinstance(index, str)
            or not re.fullmatch(r"0|[1-9][0-9]*", index)
            or not isinstance(item, dict)
            or set(item) != _KEYS
            or any(not isinstance(item[key], str) for key in _TEXT_KEYS)
            or not item["uuid"]
            or item["uuid"] in uuids
            or type(item["controls"]) is not bool
        ):
            return {}
        uuids.add(item["uuid"])
        for key, allowed in (
            ("sensors", set(SENSOR_FIELDS)),
            ("binary_sensors", _BINARY_KEYS),
        ):
            fields = item[key]
            if (
                not isinstance(fields, list)
                or any(
                    not isinstance(field, str) or field not in allowed
                    for field in fields
                )
                or len(fields) != len(set(fields))
            ):
                return {}
        options = item["options"]
        if not isinstance(options, dict) or any(
            key not in OPTION_FIELDS
            or not isinstance(values, list)
            or any(not isinstance(option, str) for option in values)
            for key, values in options.items()
        ):
            return {}
    return value


def device_identity(entry, index: str, device: dict) -> str:
    root = entry.unique_id or entry.data["host"]
    return device.get("uuid") or (root if index == "0" else f"{root}_{index}")


def discover(entry, devices: dict, information: dict, previous: dict) -> dict:
    """Allowlist names, identities and supported fields; no live values escape."""
    result = dict(previous)
    for index, device in devices.items():
        old = previous.get(index, {})
        info = information.get(index, {})
        name = device.get("name") or device.get("type") or "Samsung appliance"
        if index != "0":
            name = f"{name} (unit {index})"
        sensors = set(old.get("sensors", []))
        binary = set(old.get("binary_sensors", [])) | {"remote_control", "alarm"}
        for key, (block, field) in SENSOR_FIELDS.items():
            if field in (device.get(block) or {}):
                sensors.add(key)
        for key, (block, field) in BINARY_FIELDS.items():
            if field in (device.get(block) or {}) or (
                key == "running" and "progress" in (device.get("Operation") or {})
            ):
                binary.add(key)
        options = dict(old.get("options", {}))
        for key, (block, field) in OPTION_FIELDS.items():
            values = (device.get(block) or {}).get(field)
            if isinstance(values, list) and all(isinstance(v, str) for v in values):
                options[key] = values
        version = next(
            (
                v.get("number")
                for v in info.get("Versions", [])
                if v.get("type") == "Software"
            ),
            old.get("sw_version", ""),
        )
        result[index] = {
            "uuid": device_identity(entry, index, device),
            "name": name,
            "type": device.get("type") or old.get("type", ""),
            "model": (
                info.get("modelID")
                or old.get("model")
                or device.get("description")
                or "Samsung appliance"
            ).split("|")[0],
            "manufacturer": info.get("manufacturer")
            or old.get("manufacturer")
            or "Samsung Electronics",
            "sw_version": version or "",
            "sensors": sorted(sensors),
            "binary_sensors": sorted(binary),
            "options": options,
            "controls": device.get("type") in {"Washer", "Dryer"},
        }
    if not validate_catalog(result):
        raise ValueError("Invalid appliance discovery metadata")
    return result


def from_registries(hass, entry) -> dict:
    """Bootstrap old installations using their existing, entry-scoped identities."""
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    result = {}
    for device in devices:
        ids = [value for domain, value in device.identifiers if domain == DOMAIN]
        if len(ids) != 1 or not device.configuration_url:
            continue
        try:
            url = urlsplit(device.configuration_url)
            match = re.fullmatch(r"/devices/(0|[1-9][0-9]*)", url.path)
            valid_url = (
                url.scheme == "https"
                and url.hostname == entry.data["host"]
                and url.port == 8888
                and not url.query
                and not url.fragment
                and url.username is None
                and url.password is None
            )
        except ValueError:
            continue
        if not valid_url or not match:
            continue
        index, uuid = match[1], ids[0]
        if index in result:
            return {}
        if index == "0" and entry.unique_id and uuid != entry.unique_id:
            return {}
        sensors, binary, options = set(), set(), {}
        controls = False
        appliance_type = ""
        for entity in entities:
            if entity.device_id != device.id or not entity.unique_id.startswith(
                uuid + "_"
            ):
                continue
            key = entity.unique_id[len(uuid) + 1 :]
            domain = entity.entity_id.split(".", 1)[0]
            if domain == "sensor" and key in SENSOR_FIELDS:
                sensors.add(key)
                values = (entity.capabilities or {}).get("options")
                if (
                    key in OPTION_FIELDS
                    and isinstance(values, list)
                    and all(isinstance(v, str) for v in values)
                ):
                    options[key] = values
                if entity.translation_key == "drying_temperature":
                    appliance_type = "Dryer"
            elif domain == "binary_sensor" and key in _BINARY_KEYS:
                binary.add(key)
            elif domain == "button" and key in {"start_resume", "pause"}:
                controls = True
        if not sensors and not binary:
            continue
        result[index] = {
            "uuid": uuid,
            "name": device.name or "Samsung appliance",
            "type": appliance_type,
            "model": device.model or "Samsung appliance",
            "manufacturer": device.manufacturer or "Samsung Electronics",
            "sw_version": device.sw_version or "",
            "sensors": sorted(sensors),
            "binary_sensors": sorted(binary),
            "options": options,
            "controls": controls,
        }
    return validate_catalog(result)


class DiscoveryCatalog:
    """One versioned discovery store per entry; no credentials or operation data."""

    def __init__(self, hass, entry) -> None:
        self.hass = hass
        self.entry = entry
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.catalog")

    async def async_load(self) -> dict:
        saved = validate_catalog(await self.store.async_load())
        if (
            saved
            and "0" in saved
            and self.entry.unique_id
            and saved["0"]["uuid"] != self.entry.unique_id
        ):
            saved = {}
        if saved:
            return saved
        saved = from_registries(self.hass, self.entry)
        if saved:
            await self.store.async_save(saved)
        return saved

    async def async_save(self, catalog: dict) -> None:
        await self.store.async_save(catalog)
