"""Reauthentication keeps the existing appliance and never pairs automatically."""

from __future__ import annotations

from copy import deepcopy
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.const import CONF_HOST
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samsung_dongle_local.api import DongleAuthError, DongleError
from custom_components.samsung_dongle_local.const import (
    CONF_CERT_PEM,
    CONF_ENABLE_CONTROLS,
    CONF_ENABLE_PUSH,
    CONF_KEY_PEM,
    CONF_PUSH_PORT,
    CONF_TOKEN,
    DOMAIN,
)
from custom_components.samsung_dongle_local.ssl_util import InvalidCertificate

from .const import (
    CERT_PEM,
    KEY_PEM,
    SAMPLE_WASHER,
    WASHER_HOST,
    WASHER_TOKEN,
    WASHER_UUID,
)

NEW_TOKEN = "TESTREPLACEMENTTOKEN"


@pytest.fixture(autouse=True)
def no_appliance_controls(mock_client):
    yield
    mock_client.set_operation.assert_not_awaited()


@pytest.fixture(autouse=True)
def mock_pair():
    with patch(
        "custom_components.samsung_dongle_local.config_flow.async_pair",
        new_callable=AsyncMock,
        return_value=NEW_TOKEN,
    ) as pair:
        yield pair


@pytest.fixture
def mock_reload(hass):
    with patch.object(
        hass.config_entries, "async_reload", new_callable=AsyncMock, return_value=True
    ) as reload_entry:
        yield reload_entry


def _entry(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=WASHER_UUID,
        title="My existing washer",
        data={
            CONF_HOST: WASHER_HOST,
            CONF_CERT_PEM: CERT_PEM,
            CONF_KEY_PEM: KEY_PEM,
            CONF_TOKEN: WASHER_TOKEN,
            "future_data": "keep this value",
        },
        options={
            CONF_ENABLE_CONTROLS: True,
            CONF_ENABLE_PUSH: True,
            CONF_PUSH_PORT: 8891,
            "future_option": "keep this too",
        },
    )
    entry.add_to_hass(hass)
    return entry


async def _begin(hass, entry):
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": config_entries.SOURCE_REAUTH,
            "entry_id": entry.entry_id,
            "unique_id": entry.unique_id,
        },
        data=entry.data,
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"
    return result


def _assert_existing_entry(hass, entry, data, options):
    assert hass.config_entries.async_entries(DOMAIN) == [entry]
    assert entry.unique_id == WASHER_UUID
    assert entry.title == "My existing washer"
    assert dict(entry.data) == data
    assert dict(entry.options) == options


async def test_reauth_waits_for_user_without_network_or_pairing(
    hass, mock_client, mock_pair, mock_reload
):
    entry = _entry(hass)
    data, options = dict(entry.data), dict(entry.options)
    await _begin(hass, entry)
    mock_client.probe.assert_not_awaited()
    mock_client.get_device.assert_not_awaited()
    mock_client.get_devices.assert_not_awaited()
    mock_pair.assert_not_awaited()
    mock_reload.assert_not_awaited()
    _assert_existing_entry(hass, entry, data, options)


@pytest.mark.parametrize("verified_token", [NEW_TOKEN, WASHER_TOKEN])
async def test_verified_reauth_updates_only_existing_token(
    hass, mock_client, mock_pair, mock_reload, mock_ssl_contexts, verified_token
):
    entry = _entry(hass)
    data, options = dict(entry.data), dict(entry.options)
    result = await _begin(hass, entry)
    with patch(
        "custom_components.samsung_dongle_local.config_flow.build_contexts",
        return_value=mock_ssl_contexts,
    ) as build_contexts:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_TOKEN: f"  {verified_token}  "}
        )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    build_contexts.assert_called_once_with(CERT_PEM, KEY_PEM)
    mock_client.get_device.assert_awaited_once()
    mock_pair.assert_not_awaited()
    mock_reload.assert_awaited_once_with(entry.entry_id)
    _assert_existing_entry(hass, entry, {**data, CONF_TOKEN: verified_token}, options)


@pytest.mark.parametrize(
    "error,expected_error",
    [
        (DongleAuthError("rejected"), "invalid_token"),
        (DongleError("offline"), "cannot_connect"),
    ],
)
async def test_failed_token_verification_preserves_credentials_for_retry(
    hass, mock_client, mock_pair, mock_reload, error, expected_error
):
    entry = _entry(hass)
    data, options = dict(entry.data), dict(entry.options)
    result = await _begin(hass, entry)
    mock_client.get_device.side_effect = error
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TOKEN: NEW_TOKEN}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"
    assert result["errors"] == {"base": expected_error}
    _assert_existing_entry(hass, entry, data, options)
    mock_pair.assert_not_awaited()
    mock_reload.assert_not_awaited()

    # The same flow can recover after a fresh, authenticated identity read.
    mock_client.get_device.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TOKEN: NEW_TOKEN}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    _assert_existing_entry(hass, entry, {**data, CONF_TOKEN: NEW_TOKEN}, options)
    mock_pair.assert_not_awaited()
    mock_reload.assert_awaited_once_with(entry.entry_id)


@pytest.mark.parametrize(
    "uuid,reason",
    [("ANOTHER-APPLIANCE-UUID", "wrong_device"), (None, "cannot_verify_identity")],
)
async def test_reauth_refuses_wrong_or_missing_identity(
    hass, mock_client, mock_pair, mock_reload, uuid, reason
):
    entry = _entry(hass)
    data, options = dict(entry.data), dict(entry.options)
    result = await _begin(hass, entry)
    device = deepcopy(SAMPLE_WASHER)
    if uuid is None:
        device.pop("uuid")
    else:
        device["uuid"] = uuid
    mock_client.get_device.return_value = device
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TOKEN: NEW_TOKEN}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == reason
    _assert_existing_entry(hass, entry, data, options)
    mock_pair.assert_not_awaited()
    mock_reload.assert_not_awaited()


async def test_reauth_certificate_error_preserves_entry_without_appliance_io(
    hass, mock_client, mock_pair, mock_reload
):
    entry = _entry(hass)
    data, options = dict(entry.data), dict(entry.options)
    result = await _begin(hass, entry)
    with patch(
        "custom_components.samsung_dongle_local.config_flow.build_contexts",
        side_effect=InvalidCertificate("invalid stored material"),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_TOKEN: NEW_TOKEN}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"
    assert result["errors"] == {"base": "invalid_certificate"}
    _assert_existing_entry(hass, entry, data, options)
    mock_client.get_device.assert_not_awaited()
    mock_pair.assert_not_awaited()
    mock_reload.assert_not_awaited()


async def test_blank_token_requires_separate_pairing_confirmation(
    hass, mock_client, mock_pair, mock_reload
):
    entry = _entry(hass)
    data, options = dict(entry.data), dict(entry.options)
    result = await _begin(hass, entry)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_TOKEN: "   "}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "pair"
    mock_client.get_device.assert_not_awaited()
    mock_pair.assert_not_awaited()
    mock_reload.assert_not_awaited()
    _assert_existing_entry(hass, entry, data, options)

    # Only this explicit second submission authorizes the mocked pairing request.
    with patch(
        "custom_components.samsung_dongle_local.config_flow.local_ip_towards",
        return_value="192.0.2.20",
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    mock_pair.assert_awaited_once()
    mock_client.get_device.assert_awaited_once()
    mock_reload.assert_awaited_once_with(entry.entry_id)
    _assert_existing_entry(hass, entry, {**data, CONF_TOKEN: NEW_TOKEN}, options)
