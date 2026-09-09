"""Wire and subscription tests with synthetic data; never contact an appliance."""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.samsung_dongle_local.api import (
    DongleAuthError,
    DongleClient,
    DongleError,
)
from custom_components.samsung_dongle_local.push import (
    MAX_BODY,
    LocalPush,
    read_notification,
)


def client():
    return DongleClient("192.0.2.10", MagicMock(), "EXAMPLE_ONLY")


@pytest.mark.parametrize(
    "devices",
    [
        None,
        [],
        {},
        [None],
        [{"id": "../0"}],
        [{"id": True}],
        [{"id": "00"}],
        [{"id": "0"}, {"id": 0}],
        [{"id": 0, "uuid": "same"}, {"id": 1, "uuid": "same"}],
    ],
)
async def test_reject_malformed_device_list(devices):
    api = client()
    with (
        patch.object(
            api,
            "_request",
            new=AsyncMock(return_value=(200, {}, json.dumps({"Devices": devices}))),
        ),
        pytest.raises(DongleError),
    ):
        await api.async_get_devices()


async def test_device_order_and_legacy_fallback():
    api = client()
    with patch.object(
        api,
        "_request",
        new=AsyncMock(return_value=(200, {}, '{"Devices":[{"id":"1"},{"id":"0"}]}')),
    ) as request:
        assert list(await api.async_get_devices()) == ["1", "0"]
        request.assert_awaited_once_with("GET", "/devices")
        request.side_effect = [
            (404, {}, ""),
            (200, {}, '{"Device":{"id":"0"}}'),
            (200, {}, '{"Device":{"id":"0"}}'),
        ]
        assert await api.async_get_devices() == {"0": {"id": "0"}}
        assert await api.async_get_devices() == {"0": {"id": "0"}}
        assert request.call_args.args == ("GET", "/devices/0")


async def test_auth_failure_never_falls_back():
    api = client()
    with patch.object(
        api, "_request", new=AsyncMock(side_effect=DongleAuthError("invalid"))
    ) as request:
        with pytest.raises(DongleAuthError):
            await api.async_get_devices()
        assert request.await_count == 1


@pytest.mark.parametrize(
    "index,state", [(-1, "Run"), (True, "Run"), ("1", "Run"), (1, "Stop"), (0, "Ready")]
)
async def test_invalid_write_sends_nothing(index, state):
    api = client()
    with patch.object(api, "_request", new_callable=AsyncMock) as request:
        with pytest.raises(DongleError):
            await api.async_set_operation_state(index, state)
        request.assert_not_called()


async def test_write_routes_upper_exactly_once():
    api = client()
    with patch.object(
        api, "_request", new=AsyncMock(return_value=(204, {}, ""))
    ) as request:
        await api.async_set_operation_state(1, "Pause")
        request.assert_awaited_once_with(
            "PUT", "/devices/1/operation", body='{"Operation": {"state": "Pause"}}'
        )
        request.reset_mock()
        request.side_effect = DongleError("timeout")
        with pytest.raises(DongleError):
            await api.async_set_operation_state(1, "Run")
        assert request.await_count == 1


def packet(body=b'{"Notification":{"resourceURI":"/devices/1"}}', extra=b""):
    return (
        b"POST /notifications HTTP/1.1\r\nX-API-Version : v1.0.0\r\n"
        + extra
        + f"Content-Length: {len(body)}\r\n\r\n".encode()
        + body
    )


async def test_fragmented_callback_keeps_malformed_header():
    reader = asyncio.StreamReader()
    task = asyncio.create_task(read_notification(reader))
    for part in packet().split(b"\r\n"):
        reader.feed_data(part + b"\r\n")
        await asyncio.sleep(0)
    await task


@pytest.mark.parametrize(
    "operation",
    [
        {"progressPercentage": 40, "remainingTime": "00:12:00"},
        {"progressPercentage": 43},
        {"progress": "Finish", "remainingTime": "00:00:00"},
    ],
)
async def test_flexdry_partial_event_is_only_a_refresh_hint(operation):
    """Synthetic copy of the observed envelope, not a full Device state."""
    body = json.dumps(
        {
            "Notification": {
                "Events": [
                    {
                        "Operation": operation,
                        "event": "Notified",
                        "eventTime": "2026-01-01T12:00:00",
                        "resourceURI": "/devices/0/operation",
                        "uuid": "EXAMPLE_EVENT_ONLY",
                    }
                ],
                "subscriptionURI": "/subscriptions/7",
            }
        }
    ).encode()
    hint = MagicMock()
    push = listener(callback=hint)
    reader = asyncio.StreamReader()
    reader.feed_data(packet(body))
    reader.feed_eof()
    writer = MagicMock()
    writer.get_extra_info.return_value = ("192.0.2.10", 12345)
    writer.drain = AsyncMock()
    writer.wait_closed = AsyncMock()
    await push._handle(reader, writer)
    hint.assert_called_once_with()  # incomplete vendor deltas are never HA state
    assert push.received == 1
    assert writer.write.call_args.args[0].startswith(b"HTTP/1.1 200 OK")


@pytest.mark.parametrize(
    "raw",
    [
        packet().replace(b"POST ", b"GET "),
        packet().replace(b"/notifications ", b"/devicetoken/response "),
        packet(extra=b"Content-Length: 1\r\n"),
        packet(extra=b"Transfer-Encoding: chunked\r\n"),
        packet(b"{}"),
        packet(b"[]"),
        packet(b"not json"),
        b"POST /notifications HTTP/1.1\r\nContent-Length: -1\r\n\r\n",
        b"POST /notifications HTTP/1.1\r\nContent-Length: "
        + str(MAX_BODY + 1).encode()
        + b"\r\n\r\n",
    ],
)
async def test_invalid_callback_rejected(raw):
    reader = asyncio.StreamReader()
    reader.feed_data(raw)
    reader.feed_eof()
    with pytest.raises((ValueError, asyncio.IncompleteReadError)):
        await read_notification(reader)


def listener(api=None, callback=None):
    return LocalPush(
        api or client(),
        "EXAMPLE_OWNER",
        "192.0.2.20",
        "192.0.2.10",
        8890,
        MagicMock(),
        callback or MagicMock(),
    )


async def test_ownership_reuses_ours_preserves_foreign_and_cleans_only_ours():
    api = client()
    push = listener(api)
    foreign = {
        "id": "0",
        "uuid": "SAMSUNG",
        "notificationURI": "scs://example/notifications",
    }
    ours = {
        "id": "1",
        "uuid": push.owner,
        "notificationURI": push.uri,
        "resourceURIs": ["/devices"],
    }
    stale = {
        **ours,
        "id": "2",
        "notificationURI": "https://192.0.2.21:8890/notifications",
    }
    with (
        patch.object(
            api,
            "async_get_subscriptions",
            new=AsyncMock(side_effect=[[foreign, ours, stale], [foreign, ours]]),
        ),
        patch.object(api, "async_subscribe", new_callable=AsyncMock) as create,
        patch.object(api, "async_unsubscribe", new_callable=AsyncMock) as delete,
    ):
        await push.async_ensure_subscription()
        delete.assert_awaited_once_with("2")
        create.assert_not_called()
        await push.async_stop()
        assert [call.args for call in delete.await_args_list] == [("2",), ("1",)]
        await push.async_stop()  # idempotent cleanup
        assert delete.await_count == 2


async def test_subscription_requires_readback_not_just_ack():
    api = client()
    push = listener(api)
    with (
        patch.object(api, "async_get_subscriptions", new=AsyncMock(return_value=[])),
        patch.object(api, "async_subscribe", new_callable=AsyncMock) as create,
    ):
        with pytest.raises(DongleError, match="not confirmed"):
            await push.async_ensure_subscription()
        create.assert_awaited_once_with(push.owner, push.uri)


@pytest.mark.parametrize(
    "peer,raw,accepted",
    [
        ("192.0.2.10", packet(), True),
        ("192.0.2.99", packet(), False),
        ("192.0.2.10", packet(b"not json"), False),
    ],
)
async def test_listener_checks_source_and_never_applies_payload(peer, raw, accepted):
    hint = MagicMock()
    push = listener(callback=hint)
    reader = asyncio.StreamReader()
    reader.feed_data(raw)
    reader.feed_eof()
    writer = MagicMock()
    writer.get_extra_info.return_value = (peer, 12345)
    writer.drain = AsyncMock()
    writer.wait_closed = AsyncMock()
    await push._handle(reader, writer)
    assert hint.call_count == int(accepted)
    if accepted:
        hint.assert_called_once_with()  # no vendor state/credentials passed to HA
    writer.close.assert_called_once()


async def test_serialized_transport_and_utf8_byte_length():
    api = client()
    reader = MagicMock()
    reader.read = AsyncMock(return_value=b"HTTP/1.1 204 OK\r\n\r\n")
    writer = MagicMock()
    writer.drain = AsyncMock()
    writer.wait_closed = AsyncMock()
    with patch("asyncio.open_connection", new=AsyncMock(return_value=(reader, writer))):
        await api._request("POST", "/example", body='{"name":"é"}')
    sent = b"".join(c.args[0] for c in writer.write.call_args_list)
    head, body = sent.split(b"\r\n\r\n")
    assert f"Content-Length: {len(body)}".encode() in head
