"""Shared sample data for the Samsung Dongle (Local) tests.

Every payload here was captured from live appliances -- a WF50K7500AV washer
and a DV50K7500E dryer -- so the tests exercise the real schema rather than an
idealised one. Note that Samsung labels the appliance-specific block ``Washer``
on *both* machines, populating different halves of it.
"""

from __future__ import annotations

WASHER_HOST = "192.168.1.10"
WASHER_UUID = "AABBCCDD-1111-0000-0000-000000000000"
WASHER_TOKEN = "TESTW4SH3R"

DRYER_HOST = "192.168.1.11"
DRYER_UUID = "AABBCCDD-2222-0000-0000-000000000000"
DRYER_TOKEN = "TESTDRY3R0"

# Any PEM-shaped strings work: the SSL context construction is patched out in
# the tests, since a real context needs the (public but unshipped) AC14K_M CA.
CERT_PEM = "-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----"
KEY_PEM = "-----BEGIN PRIVATE KEY-----\nTEST\n-----END PRIVATE KEY-----"

SAMPLE_WASHER = {
    "Alarms": [],
    "Diagnosis": {"diagnosisStart": "Ready"},
    "Mode": {"options": ["Course_01", "DeviceType_0154"]},
    "Operation": {
        "kidsLock": "Ready",
        "power": "On",
        "progress": "None",
        "progressPercentage": 1,
        "remainingTime": "00:46:00",
        "state": "Ready",
        "supportedProgress": [
            "None",
            "Weightsensing",
            "Wash",
            "Rinse",
            "Spin",
            "Finish",
        ],
    },
    "Washer": {
        "soilLevel": "Normal",
        "spinLevel": "ExtraHigh",
        "waterTemperature": "Warm",
        "supportedSoilLevel": ["None", "Light", "Down", "Normal", "Up", "Heavy"],
        "supportedSpinLevel": [
            "RinseHold",
            "NoSpin",
            "Low",
            "Medium",
            "High",
            "ExtraHigh",
        ],
        "supportedWaterTemperature": [
            "None",
            "TapCold",
            "Cold",
            "Warm",
            "Hot",
            "ExtraHot",
        ],
    },
    "connected": True,
    "description": "DONGLE_WF7500(AABBCCDD1111)",
    "id": "0",
    "name": "Washer",
    "type": "Washer",
    "uuid": WASHER_UUID,
}

SAMPLE_DRYER = {
    "Alarms": [],
    "Diagnosis": {"diagnosisStart": "Ready"},
    "Mode": {"options": ["Course_01", "DeviceType_0152"]},
    "Operation": {
        "kidsLock": "Ready",
        "power": "On",
        "progress": "None",
        "progressPercentage": 1,
        "remainingTime": "01:15:00",
        "state": "Ready",
        "supportedProgress": ["None", "Drying", "Cooling", "Finish"],
    },
    "Washer": {
        "dryLevel": "Normal",
        "dryTime": "00:00:00",
        "dryerType": "Electricity",
        "waterTemperature": "Medium",
        "wrinklePrevent": "Off",
        "supportedDryLevel": ["None", "Damp", "Less", "Normal", "More", "Very"],
        "supportedWaterTemperature": [
            "None",
            "ExtraLow",
            "Low",
            "MediumLow",
            "Medium",
            "High",
        ],
    },
    "connected": True,
    "description": "DONGLE_DV50K7500Ex(AABBCCDD2222)",
    "id": "0",
    "name": "Dryer",
    "type": "Dryer",
    "uuid": DRYER_UUID,
}

# A washer mid-cycle: progress is a running phase and state has left Ready.
SAMPLE_WASHER_RUNNING = {
    **SAMPLE_WASHER,
    "Operation": {
        **SAMPLE_WASHER["Operation"],
        "progress": "Rinse",
        "progressPercentage": 62,
        "remainingTime": "00:18:00",
        "state": "Run",
    },
}

SAMPLE_INFORMATION = {
    "Versions": [
        {
            "id": "0",
            "newVersionAvailable": False,
            "number": "01764A200317",
            "type": "Software",
        },
        {
            "id": "1",
            "newVersionAvailable": False,
            "number": "00000003,00000005",
            "type": "Firmware",
        },
    ],
    "description": "DONGLE_WM",
    "manufacturer": "Samsung Electronics",
    "modelID": "DONGLE_WF7500|00185441|",
}

# --- raw wire captures -------------------------------------------------------
# The appliance emits "X-API-Version : v1.0.0" -- a space before the colon.
# Python's email parser (behind both http.client and http.server) reads that as
# a missing header/body separator: it drops every header after it, including
# Content-Length, and moves the remainder into the message payload. On the
# request side that loses the pairing token entirely. These captures are the
# regression tests for the tolerant parser.

RAW_DEVICE_RESPONSE = (
    b"HTTP/1.1 200 OK\r\n"
    b"Server: nginx/1.2.7\r\n"
    b"Content-Type: application/json\r\n"
    b"Connection: close\r\n"
    b"X-API-Version : v1.0.0\r\n"
    b"\r\n"
    b'{"Device":{"type":"Washer"}}'
)

RAW_UNAUTHORIZED_RESPONSE = (
    b"HTTP/1.1 401 Unauthorized\r\n"
    b"Server: nginx/1.2.7\r\n"
    b"Content-Type: application/json\r\n"
    b"X-API-Version : v1.0.0\r\n"
    b'WWW-Authenticate: Bearer error="invalid_token"\r\n'
    b"\r\n"
    b'{"errorCode":"0","errorDescription":"Token is not valid"}'
)

# The pairing callback the appliance POSTs to our listener on :8889.
RAW_TOKEN_CALLBACK = (
    b"POST /devicetoken/response HTTP/1.1\r\n"
    b"Host: 192.168.1.2:8889\r\n"
    b"Accept: */*\r\n"
    b"X-API-Version : v1.0.0\r\n"
    b"Content-Type: application/json\r\n"
    b"Content-Length: 28\r\n"
    b"\r\n"
    b'{"DeviceToken":"EXAMPLET0K"}'
)
