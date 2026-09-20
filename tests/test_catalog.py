"""Only discovery metadata may survive a restart, never appliance state."""

import json
from copy import deepcopy

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samsung_dongle_local.catalog import (
    DiscoveryCatalog,
    discover,
    from_registries,
    validate_catalog,
)
from custom_components.samsung_dongle_local.const import DOMAIN

from .const import DRYER_HOST, DRYER_UUID, SAMPLE_DRYER, SAMPLE_INFORMATION


def entry():
    return MockConfigEntry(
        domain=DOMAIN, unique_id=DRYER_UUID, data={"host": DRYER_HOST}
    )


def catalog():
    return discover(
        entry(), {"0": deepcopy(SAMPLE_DRYER)}, {"0": SAMPLE_INFORMATION}, {}
    )


def test_discovery_never_persists_telemetry_or_permissions():
    device = deepcopy(SAMPLE_DRYER)
    device["Operation"].update(state="Run", progress="Finish", remainingTime="00:00:00")
    device["Alarms"] = [{"code": "SECRET_FAULT"}]
    result = discover(entry(), {"0": device}, {"0": SAMPLE_INFORMATION}, {})
    assert result["0"]["uuid"] == DRYER_UUID
    assert result["0"]["controls"] is True  # Capability, not permission.
    text = json.dumps(result)
    for forbidden in (
        "Operation",
        "Alarms",
        "SECRET_FAULT",
        "remoteControlEnabled",
        "Run",
        "00:00:00",
    ):
        assert forbidden not in text
    assert result["0"]["sensors"] == catalog()["0"]["sensors"]


@pytest.mark.parametrize(
    "change",
    [
        {"uuid": ""},
        {"sensors": ["token"]},
        {"sensors": [None]},
        {"options": {"progress": [None]}},
        {"controls": "true"},
        {"Operation": {"state": "Run"}},
        {"name": None},
    ],
)
def test_invalid_catalog_is_rejected(change):
    saved = catalog()
    saved["0"].update(change)
    assert validate_catalog(saved) == {}


def test_duplicate_identity_rejected():
    saved = catalog()
    saved["1"] = deepcopy(saved["0"])
    assert validate_catalog(saved) == {}


def test_discovery_keeps_missing_compartment_and_supported_fields():
    previous = catalog()
    sparse = deepcopy(SAMPLE_DRYER)
    sparse["Washer"] = {}
    next_catalog = discover(entry(), {"0": sparse}, {}, previous)
    assert next_catalog["0"]["sensors"] == previous["0"]["sensors"]
    assert discover(entry(), {}, {}, previous) == previous


async def test_saved_catalog_must_match_paired_root_identity(hass, hass_storage):
    paired = entry()
    paired.add_to_hass(hass)
    saved = catalog()
    saved["0"]["uuid"] = "ANOTHER-APPLIANCE"
    hass_storage[f"{DOMAIN}.{paired.entry_id}.catalog"] = {
        "version": 1,
        "minor_version": 1,
        "key": f"{DOMAIN}.{paired.entry_id}.catalog",
        "data": saved,
    }
    assert await DiscoveryCatalog(hass, paired).async_load() == {}


async def test_registry_bootstrap_requires_exact_entry_device_and_resource(hass):
    paired = entry()
    paired.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=paired.entry_id,
        identifiers={(DOMAIN, DRYER_UUID)},
        configuration_url=f"https://{DRYER_HOST}:8888/devices/0",
        name="Dryer",
    )
    er.async_get(hass).async_get_or_create(
        "sensor",
        DOMAIN,
        f"{DRYER_UUID}_remaining_time",
        config_entry=paired,
        device_id=device.id,
        suggested_object_id="dryer_remaining_time",
    )
    restored = from_registries(hass, paired)
    assert restored["0"]["sensors"] == ["remaining_time"]
    assert restored["0"]["controls"] is False
    dr.async_get(hass).async_update_device(
        device.id, configuration_url="https://other.invalid:8888/devices/0"
    )
    assert from_registries(hass, paired) == {}
