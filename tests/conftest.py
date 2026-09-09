"""Pytest fixtures for the Samsung Dongle (Local) integration tests."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from .const import SAMPLE_INFORMATION, SAMPLE_WASHER


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable loading of custom integrations in every test."""
    yield


@pytest.fixture(autouse=True)
def mock_ssl_contexts():
    """Skip real certificate loading.

    ``build_contexts`` writes the PEMs to disk and calls ``load_cert_chain``,
    which needs the genuine AC14K_M material. That certificate is public but
    deliberately not vendored here, so the contexts are stubbed everywhere they
    are used.
    """
    contexts = (MagicMock(name="client_ctx"), MagicMock(name="server_ctx"))
    with (
        patch(
            "custom_components.samsung_dongle_local.build_contexts",
            return_value=contexts,
        ),
        patch(
            "custom_components.samsung_dongle_local.config_flow.build_contexts",
            return_value=contexts,
        ),
    ):
        yield contexts


@pytest.fixture
def mock_client():
    """Patch the appliance client so no sockets are opened.

    Tests override ``async_get_device.return_value`` to switch between a washer
    and a dryer payload.
    """
    with (
        patch(
            "custom_components.samsung_dongle_local.api.DongleClient.async_probe",
            new=AsyncMock(return_value=True),
        ) as probe,
        patch(
            "custom_components.samsung_dongle_local.api.DongleClient.async_get_device",
            new=AsyncMock(return_value=SAMPLE_WASHER),
        ) as get_device,
        patch(
            "custom_components.samsung_dongle_local.api.DongleClient.async_get_information",
            new=AsyncMock(return_value=SAMPLE_INFORMATION),
        ) as get_info,
        patch(
            "custom_components.samsung_dongle_local.api.DongleClient.async_get_devices",
            new_callable=AsyncMock,
        ) as get_devices,
        patch(
            "custom_components.samsung_dongle_local.api.DongleClient.async_get_configuration",
            new=AsyncMock(return_value={"remoteControlEnabled": True}),
        ) as get_configuration,
        patch(
            "custom_components.samsung_dongle_local.api.DongleClient.async_set_operation_state",
            new_callable=AsyncMock,
        ) as set_operation,
    ):

        async def devices():
            device = await get_device()
            return {str(device.get("id", "0")): device}

        get_devices.side_effect = devices
        yield MagicMock(
            probe=probe,
            get_device=get_device,
            get_information=get_info,
            get_devices=get_devices,
            get_configuration=get_configuration,
            set_operation=set_operation,
        )
