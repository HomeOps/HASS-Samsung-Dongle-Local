"""Tests for the Samsung Dongle (Local) config flow."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from homeassistant import config_entries
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samsung_dongle_local.api import (
    DongleAuthError,
    DonglePairingError,
)
from custom_components.samsung_dongle_local.const import (
    CONF_CERT_PEM,
    CONF_KEY_PEM,
    CONF_TOKEN,
    DOMAIN,
)
from custom_components.samsung_dongle_local.ssl_util import InvalidCertificate

from .const import (
    CERT_PEM,
    KEY_PEM,
    WASHER_HOST,
    WASHER_TOKEN,
    WASHER_UUID,
)

USER_INPUT = {
    CONF_HOST: WASHER_HOST,
    CONF_CERT_PEM: CERT_PEM,
    CONF_KEY_PEM: KEY_PEM,
    CONF_TOKEN: WASHER_TOKEN,
}


async def test_user_flow_with_known_token(hass: HomeAssistant, mock_client) -> None:
    """Supplying a token skips pairing and creates the entry."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_HOST] == WASHER_HOST
    assert result["data"][CONF_TOKEN] == WASHER_TOKEN
    # The appliance UUID is stable across IP and VLAN changes; the host is not.
    assert result["result"].unique_id == WASHER_UUID


async def test_user_flow_pairs_when_token_blank(
    hass: HomeAssistant, mock_client
) -> None:
    """A blank token routes through the pairing step."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_TOKEN: ""}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "pair"

    with (
        patch(
            "custom_components.samsung_dongle_local.config_flow.local_ip_towards",
            return_value="192.168.1.2",
        ),
        patch(
            "custom_components.samsung_dongle_local.config_flow.async_pair",
            new=AsyncMock(return_value="EXAMPLET0K"),
        ) as pair,
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_TOKEN] == "EXAMPLET0K"
    # The callback address must be the interface that can reach the appliance,
    # not an arbitrary local address -- HA is routinely multi-homed across VLANs.
    assert pair.call_args.args[3] == "192.168.1.2"


async def test_pairing_failure_shows_error(hass: HomeAssistant, mock_client) -> None:
    """A pairing timeout reports pairing_failed and stays on the step.

    In practice the usual cause is Child Lock, which disables Smart Control
    entirely while the panel still beeps on every press.
    """
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_TOKEN: ""}
    )

    with (
        patch(
            "custom_components.samsung_dongle_local.config_flow.local_ip_towards",
            return_value="192.168.1.2",
        ),
        patch(
            "custom_components.samsung_dongle_local.config_flow.async_pair",
            new=AsyncMock(side_effect=DonglePairingError("no token")),
        ),
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "pairing_failed"}


async def test_cannot_connect(hass: HomeAssistant, mock_client) -> None:
    """A host with no dongle API reports cannot_connect.

    The likeliest real cause is the newer CoAP-DTLS generation, which has 8888
    closed and needs LocalThings instead.
    """
    mock_client.probe.return_value = False

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_invalid_certificate(hass: HomeAssistant, mock_client) -> None:
    """Unloadable PEM material reports invalid_certificate."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with patch(
        "custom_components.samsung_dongle_local.config_flow.build_contexts",
        side_effect=InvalidCertificate("key values mismatch"),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], USER_INPUT
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_certificate"}


async def test_rejected_token(hass: HomeAssistant, mock_client) -> None:
    """A token the appliance refuses reports invalid_token."""
    mock_client.get_device.side_effect = DongleAuthError("nope")

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_token"}


async def test_duplicate_aborts(hass: HomeAssistant, mock_client) -> None:
    """Adding the same appliance twice aborts on the UUID."""
    MockConfigEntry(
        domain=DOMAIN, unique_id=WASHER_UUID, data={CONF_HOST: WASHER_HOST}
    ).add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
