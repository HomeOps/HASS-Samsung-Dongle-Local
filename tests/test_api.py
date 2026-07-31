"""Tests for the wire-level client.

These are the highest-value tests in the suite. The protocol quirks they pin
down are the ones that cost real debugging time, and every one of them fails
silently rather than raising -- which is exactly how they burn hours.
"""

from __future__ import annotations

import pytest

from custom_components.samsung_dongle_local.api import (
    _TOKEN_RE,
    _parse_http,
    DongleError,
)
from custom_components.samsung_dongle_local.entity import parse_hhmmss

from .const import (
    RAW_DEVICE_RESPONSE,
    RAW_TOKEN_CALLBACK,
    RAW_UNAUTHORIZED_RESPONSE,
)


def test_malformed_header_does_not_lose_later_headers() -> None:
    """``X-API-Version : v1.0.0`` must not swallow the headers that follow it.

    This is the whole reason the client is hand-rolled -- see
    ``test_email_parser_drops_headers_after_malformed_line`` below for the
    failure this avoids.
    """
    status, headers, body = _parse_http(RAW_DEVICE_RESPONSE)

    assert status == 200
    assert body == '{"Device":{"type":"Washer"}}'
    # The malformed header itself is parsed, with its name stripped.
    assert headers["x-api-version"] == "v1.0.0"
    # Headers before it survive...
    assert headers["server"] == "nginx/1.2.7"
    # ...and so do the ones after it, which is the part stdlib parsing loses.
    assert headers["connection"] == "close"


def test_email_parser_drops_headers_after_malformed_line() -> None:
    """Pin the stdlib behaviour this client exists to work around.

    Python's email parser -- used by both ``http.client`` and ``http.server``
    -- reads ``X-API-Version : v1.0.0`` as a missing header/body separator. It
    discards *every* header after it, ``Content-Length`` included, and moves
    the remainder into the message payload.

    On the request side that is fatal: ``http.server`` has no Content-Length,
    so it never reads the body and the pairing token is silently lost. The
    appliance answered correctly the whole time.

    If a future Python fixes this, the workaround stays valid -- but this test
    will start failing, which is the signal to revisit the comments.
    """
    import email.parser

    raw = (
        "Host: 192.168.1.2:8889\r\n"
        "Accept: */*\r\n"
        "X-API-Version : v1.0.0\r\n"
        "Content-Type: application/json\r\n"
        "Content-Length: 28\r\n"
        "\r\n"
    )
    message = email.parser.Parser().parsestr(raw)

    assert list(message.keys()) == ["Host", "Accept"]
    assert message.get("Content-Length") is None
    assert "X-API-Version" in message.get_payload()


def test_unauthorized_response_parsed() -> None:
    """A 401 keeps its JSON body, despite the same malformed header."""
    status, headers, body = _parse_http(RAW_UNAUTHORIZED_RESPONSE)

    assert status == 401
    assert "Token is not valid" in body
    assert headers["www-authenticate"] == 'Bearer error="invalid_token"'


def test_token_extracted_from_raw_callback() -> None:
    """The pairing token is recovered from the raw callback bytes.

    The callback carries the same malformed header, so it is matched against
    raw text rather than parsed as HTTP.
    """
    match = _TOKEN_RE.search(RAW_TOKEN_CALLBACK.decode())
    assert match is not None
    assert match.group(1) == "EXAMPLET0K"


@pytest.mark.parametrize(
    "raw",
    [b"", b"garbage without a status line\r\n\r\n"],
)
def test_unparseable_responses_raise(raw: bytes) -> None:
    """Junk raises DongleError rather than returning nonsense."""
    with pytest.raises(DongleError):
        _parse_http(raw)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("RinseHold", "rinse_hold"),
        ("ExtraHigh", "extra_high"),
        ("None", "none"),
        ("Normal", "normal"),
        ("Weightsensing", "weightsensing"),
        ("TapCold", "tap_cold"),
    ],
)
def test_slugify_state(value: str, expected: str) -> None:
    """Samsung's CamelCase becomes a valid HA enum slug.

    Not cosmetic: hassfest rejects translation keys outside [a-z0-9-_]+, so an
    enum keeping the vendor casing cannot have translated state names at all.
    """
    from custom_components.samsung_dongle_local.sensor import slugify_state

    assert slugify_state(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("01:15:00", 75),
        ("00:46:00", 46),
        ("00:00:00", 0),
        ("00:00:45", 1),  # seconds >= 30 round up
        ("00:00:29", 0),
        ("bogus", None),
        ("1:2", None),
        (None, None),
        (123, None),
    ],
)
def test_parse_hhmmss(value: object, expected: int | None) -> None:
    """remainingTime arrives as HH:MM:SS and is exposed as minutes."""
    assert parse_hhmmss(value) == expected
