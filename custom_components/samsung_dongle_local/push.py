"""Experimental local change notifications; payloads are never trusted as state.

FlexDry firmware accepts /subscriptions but callback delivery still needs wider
hardware validation. An accepted hint schedules an authenticated state read.
No internet listener, external service, raw payload logging or actuator writes.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import ssl
from collections.abc import Callable

from .api import DongleClient, DongleError

MAX_BODY = 256 * 1024
MAX_HEADERS = 8192


async def read_notification(reader: asyncio.StreamReader) -> None:
    """Bounded, fragmentation-safe HTTP reader retaining malformed-header support."""
    head = await reader.readuntil(b"\r\n\r\n")
    if len(head) > MAX_HEADERS:
        raise ValueError("headers too large")
    lines = head.decode("ascii").split("\r\n")
    if (
        lines[0] != "POST /notifications HTTP/1.1"
        and lines[0] != "POST /notifications HTTP/1.0"
    ):
        raise ValueError("unexpected request")
    headers = {}
    for line in lines[1:]:
        if not line:
            continue
        name, sep, value = line.partition(":")
        key = name.strip().lower()
        if not sep or key in headers:
            raise ValueError("invalid or duplicate header")
        headers[key] = value.strip()
    length = headers.get("content-length", "")
    if "transfer-encoding" in headers or not length.isascii() or not length.isdigit():
        raise ValueError("Content-Length required; chunking unsupported")
    size = int(length)
    if not 0 < size <= MAX_BODY:
        raise ValueError("invalid body length")
    body = json.loads(await reader.readexactly(size))
    if not isinstance(body, dict) or not body:
        raise ValueError("notification must be a nonempty JSON object")


class LocalPush:
    """One listener and an explicitly owned subscription per config entry."""

    def __init__(
        self,
        client: DongleClient,
        owner: str,
        local_ip: str,
        peer_ip: str,
        port: int,
        ssl_context: ssl.SSLContext,
        on_notification: Callable[[], None],
    ) -> None:
        self.client = client
        self.owner = owner
        self.local_ip = local_ip
        self.peer_ip = peer_ip
        self.port = port
        self.ssl_context = ssl_context
        # This firmware normalizes all callback paths to /notifications.
        self.uri = f"https://{local_ip}:{port}/notifications"
        self.on_notification = on_notification
        self.server: asyncio.Server | None = None
        self._handlers: set[asyncio.Task] = set()
        self._subscription_lock = asyncio.Lock()
        self._stopping = False
        self.received = 0

    async def async_start(self) -> None:
        self.server = await asyncio.start_server(
            self._handle,
            self.local_ip,
            self.port,
            ssl=self.ssl_context,
            limit=MAX_HEADERS,
            ssl_handshake_timeout=5,
        )
        try:
            await self.async_ensure_subscription()
        except BaseException:
            await self.async_stop()
            raise

    async def async_ensure_subscription(self) -> None:
        """Reconcile only our owner UUID. Never delete Samsung/other subscriptions."""
        async with self._subscription_lock:
            if self._stopping:
                return
            subscriptions = await self.client.async_get_subscriptions()
            owned = [s for s in subscriptions if s.get("uuid") == self.owner]
            exact = [
                s
                for s in owned
                if s.get("notificationURI") == self.uri
                and s.get("resourceURIs") == ["/devices"]
            ]
            keep = exact[:1]
            for subscription in owned:
                if subscription not in keep:
                    await self.client.async_unsubscribe(str(subscription.get("id", "")))
            if not keep:
                # If a POST times out, the next reconciliation checks before retrying.
                await self.client.async_subscribe(self.owner, self.uri)
                subscriptions = await self.client.async_get_subscriptions()
                if not any(
                    s.get("uuid") == self.owner
                    and s.get("notificationURI") == self.uri
                    and s.get("resourceURIs") == ["/devices"]
                    for s in subscriptions
                ):
                    raise DongleError("subscription was not confirmed")

    async def async_stop(self) -> None:
        if self._stopping:
            return
        self._stopping = True
        if self.server:
            self.server.close()
            await self.server.wait_closed()
            self.server = None
        for task in tuple(self._handlers):
            task.cancel()
        if self._handlers:
            await asyncio.gather(*self._handlers, return_exceptions=True)
        async with self._subscription_lock:
            # Offline appliances may retain our entry until the next successful
            # enable/reload. Ownership is stable so it will be reused, not duplicated.
            with contextlib.suppress(DongleError):
                for subscription in await self.client.async_get_subscriptions():
                    if subscription.get("uuid") == self.owner:
                        await self.client.async_unsubscribe(
                            str(subscription.get("id", ""))
                        )

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        task = asyncio.current_task()
        if task:
            self._handlers.add(task)
        try:
            peer = writer.get_extra_info("peername")
            if (
                self._stopping
                or not peer
                or peer[0] != self.peer_ip
                or len(self._handlers) > 4
            ):
                return
            async with asyncio.timeout(5):
                await read_notification(reader)
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                )
                await writer.drain()
                self.received += 1
                self.on_notification()
        except (
            OSError,
            ValueError,
            UnicodeError,
            TimeoutError,
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
            RecursionError,
        ):
            pass  # No payloads/credentials in logs; rejected requests never change state.
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(writer.wait_closed(), timeout=1)
            if task:
                self._handlers.discard(task)
