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
        "supportedProgress": ["None", "Weightsensing", "Wash", "Rinse", "Spin", "Finish"],
    },
    "Washer": {
        "soilLevel": "Normal",
        "spinLevel": "ExtraHigh",
        "waterTemperature": "Warm",
        "supportedSoilLevel": ["None", "Light", "Down", "Normal", "Up", "Heavy"],
        "supportedSpinLevel": ["RinseHold", "NoSpin", "Low", "Medium", "High", "ExtraHigh"],
        "supportedWaterTemperature": ["None", "TapCold", "Cold", "Warm", "Hot", "ExtraHot"],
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

OVEN_HOST = "192.168.1.12"
OVEN_UUID = "88571D38-197F-0000-0000-000000000000"
OVEN_TOKEN = "TEST0V3N00"

# Captured from a live NV9900J (firmware KS_NV9900J_EU_A1_0264). The oven uses
# different blocks from a washer/dryer: Temperatures is a top-level list, and
# the oven-specific fields live under ``Oven``/``Mode`` rather than ``Washer``.
# ``Doors`` is empty while the door is shut.
SAMPLE_OVEN = {
    "Alarms": [],
    "Doors": [],
    "EnergyConsumption": {"saveLocation": "/files/energy_consumption.db"},
    "Mode": {
        "modes": ["Convection"],
        "options": ["DeviceType_07A0", "Popup_Off", "meatprobe_disconnected"],
        "supportedModes": [
            "AutoCook",
            "Convection",
            "Conventional",
            "LargeGrill",
            "FanGrill",
            "BottomHeat",
            "TopHeatPluseConvection",
            "EcoConvection",
            "KeepWarm",
            "Defrost",
            "PizzaCook",
            "SlowCook",
            "CleanAirPyro",
            "SteamClean",
            "Descale",
        ],
    },
    "Operation": {
        "operationTime": "00:00:00",
        "power": "On",
        "remainingTime": "00:00:00",
        "state": "Ready",
    },
    "Oven": {
        "powerLevel": "0",
        "state": "Ready",
        "steamLevel": "0",
        "supportedPowerLevels": ["0"],
        "supportedSteamLevels": ["0", "1", "2", "3"],
    },
    "Temperatures": [{"current": 29.0, "desired": 0.0, "id": "0", "unit": "Celsius"}],
    "connected": True,
    "description": "Oven",
    "id": "0",
    "name": "Oven",
    "type": "Oven",
    "uuid": OVEN_UUID,
}

# The same oven mid-cycle: a Convection bake running, cavity at 107 C.
SAMPLE_OVEN_RUNNING = {
    **SAMPLE_OVEN,
    "Operation": {
        "operationTime": "00:30:00",
        "power": "On",
        "progressPercentage": 52,
        "remainingTime": "00:15:00",
        "state": "Run",
    },
    "Oven": {**SAMPLE_OVEN["Oven"], "state": "Cooking"},
    "Temperatures": [{"current": 107.0, "desired": 40.0, "id": "0", "unit": "Celsius"}],
}

# The oven with its door open. The open-state shape is read tolerantly, since it
# could not be captured on the reference unit without physical access at the time.
SAMPLE_OVEN_DOOR_OPEN = {
    **SAMPLE_OVEN,
    "Doors": [{"id": "0", "state": "Open"}],
}

# The oven running a probe program (AutoCook roast), meat probe plugged in:
# a second Temperatures entry (id "1") carries the probe's current/target core
# temperature, and Mode.options flips to meatprobe_connected.
SAMPLE_OVEN_PROBE = {
    **SAMPLE_OVEN,
    "Mode": {
        **SAMPLE_OVEN["Mode"],
        "modes": ["AutoCook"],
        "options": [
            "DeviceType_07A0",
            "fastpreheat_off",
            "crispy_off",
            "meatprobe_connected",
            "Popup_Off",
        ],
    },
    "Oven": {**SAMPLE_OVEN["Oven"], "state": "Cooking", "recipe": "46.1.5"},
    "Operation": {
        "operationTime": "02:50:00",
        "power": "On",
        "progressPercentage": 1,
        "remainingTime": "02:47:00",
        "state": "Run",
    },
    "Temperatures": [
        {"current": 86.0, "desired": 40.0, "id": "0", "unit": "Celsius"},
        {"current": 26.0, "desired": 55.0, "id": "1", "unit": "Celsius"},
    ],
}

SAMPLE_OVEN_INFORMATION = {
    "Versions": [
        {
            "id": "0",
            "newVersionAvailable": False,
            "number": "KS_NV9900J_EU_A1_0264",
            "type": "Software",
        },
    ],
    "description": "Oven0",
    "manufacturer": "Samsung Electronics",
    "modelID": "NV9900J",
}

SAMPLE_INFORMATION = {
    "Versions": [
        {"id": "0", "newVersionAvailable": False, "number": "01764A200317", "type": "Software"},
        {"id": "1", "newVersionAvailable": False, "number": "00000003,00000005", "type": "Firmware"},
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
