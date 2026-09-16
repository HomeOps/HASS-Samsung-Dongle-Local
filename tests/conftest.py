"""Pytest fixtures for the Samsung Dongle (Local) integration tests."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.samsung_dongle_local.api import DongleError

from .const import SAMPLE_INFORMATION, SAMPLE_WASHER


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable loading of custom integrations in every test."""
    yield


@pytest.fixture(autouse=True)
def mock_ssl_contexts():
    """Skip real certificate loading."""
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
    """Patch the appliance client so no sockets are opened."""
    get_device = AsyncMock()
    get_device.return_value = SAMPLE_WASHER

    async def _get_device(index: int = 0):
        if index == 0:
            return get_device.return_value
        raise DongleError(f"GET /devices/{index} returned 404")

    get_device.side_effect = _get_device

    with (
        patch(
            "custom_components.samsung_dongle_local.api.DongleClient.async_probe",
            new=AsyncMock(return_value=True),
        ) as probe,
        patch(
            "custom_components.samsung_dongle_local.api.DongleClient.async_get_device",
            new=get_device,
        ),
        patch(
            "custom_components.samsung_dongle_local.api.DongleClient.async_get_information",
            new=AsyncMock(return_value=SAMPLE_INFORMATION),
        ) as get_info,
    ):
        yield MagicMock(
            probe=probe,
            get_device=get_device,
            get_information=get_info,
        )
