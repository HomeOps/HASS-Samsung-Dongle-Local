# HASS-Samsung-Dongle-Local — project directives

HACS-compatible Home Assistant integration for **older Samsung appliances fitted with a
`DONGLE_` Wi-Fi module** (roughly 2016–2018). They expose a certificate-authenticated REST
API on **TCP 8888** — the generation that [LocalThings](https://github.com/mbillow/localthings)
explicitly excludes, since that project targets newer CoAP-DTLS units on UDP 49152–49160.

## Layout
- `custom_components/samsung_dongle_local/` — the integration (domain `samsung_dongle_local`).
  - `api.py` — hand-rolled async client + the pairing handshake.
  - `ssl_util.py` — PEM text → `SSLContext` via short-lived temp files.
  - `coordinator.py` — serialized all-compartment `DataUpdateCoordinator`; 30 s default polling.
  - `push.py` — opt-in subscription/listener; callbacks request authenticated reads.
  - `config_flow.py` — host + CA material; performs pairing in-flow.
  - `sensor.py` / `binary_sensor.py` — declarative descriptions; one device per UUID/resource.
  - `button.py` — explicitly opted-in, freshly guarded Run/Pause commands only.
  - `entity.py` — shared `DeviceInfo` base and `HH:MM:SS` parsing.
- **No external Python `requirements`** — stdlib `asyncio` + `ssl` only.

## Protocol facts that must not be regressed

These each cost hours to find and every one fails *silently*:

1. **Never use a stdlib/email HTTP parser on appliance traffic.** The appliance emits
   `X-API-Version : v1.0.0` — a space before the colon. Python's email parser (behind both
   `http.client` and `http.server`) reads it as a missing header/body separator: it drops
   **every header after it, including `Content-Length`**, and moves the rest into the payload.
   On the request side that is fatal — no Content-Length means the body is never read and the
   pairing token is silently lost. This is why the client is hand-rolled and `_parse_http` is
   deliberately tolerant. Both the workaround and the stdlib failure are pinned by
   `tests/test_api.py`.
2. **TLS 1.0 only**, with `set_ciphers("ALL:@SECLEVEL=0")`. TLS 1.1/1.2 are refused outright.
   The docker smoke test asserts the runtime can still *select* TLS 1.0 — distros are
   removing it, which would break the integration while unit tests stay green.
3. **Mutual TLS** with Samsung's public AC14K_M CA is mandatory. Without it nginx answers
   `400 No required SSL certificate was sent` before any routing.
4. **One pairing POST per ~63 s window.** A second POST while one is pending returns `403`
   and tells you nothing. Do not "retry harder" — wait the window out.
5. **The token is delivered by callback**, not in the HTTP response: the appliance connects
   back to the `ip:port` given in the request's `Host` header and POSTs `/devicetoken/response`.
   On a multi-homed HA, that address must be the interface that can reach the appliance —
   hence `local_ip_towards()`.
6. **Child Lock disables Smart Control entirely.** Pairing then fails while the panel still
   beeps on every press, so a locked machine is indistinguishable from a working one that is
   ignoring you. Surfaced in the pairing UI, the error strings, and as a binary sensor.

## Schema quirk

Samsung labels the appliance-specific block **`Washer` on both washers and dryers** — the dryer
just puts `dryLevel`/`dryTime` where the washer puts `soilLevel`/`spinLevel`. Entity creation
therefore keys off **field presence, not device type**, which is also why untested appliance
classes (oven, fridge, AC) should work without code changes.

## Token semantics
- Not bound to a source IP — a token obtained from any host works from any other.
- Survives reboots and VLAN changes; it identifies the paired *client*, not the appliance address.
- Re-pairing is **idempotent**: repeated pairings return the same token rather than rotating it.
- A rejected token means a factory/network reset, and recovery needs physical access — so the
  coordinator raises `ConfigEntryAuthFailed`, not `UpdateFailed`.

## Branch policy

**Never commit directly to `main`.** Feature branch -> PR -> green CI -> merge. Every time,
including one-line fixes and doc changes.

This was violated during the initial build and it caused exactly the failure the rule prevents: a
hassfest error landed on `main`, and a second commit was pushed on top before CI reported it. On a
branch it would never have reached `main` at all.

release-please opening a release PR does **not** satisfy this. That PR publishes what is already on
`main`; it is not review of the change.

Wait for CI to go green before pushing anything further. Do not stack commits on an unverified base.

## Conventions- **Conventional Commits** (release-please): `feat:`, `fix:`, `docs:`, `chore:`, `ci:`, …
  PR titles drive the changelog and version bump.
- **Versioning:** release-please bumps `custom_components/samsung_dongle_local/manifest.json`
  `version` via `extra-files` (jsonpath `$.version`) and `.release-please-manifest.json`.
  Do not hand-edit the version — let the release PR do it.
- 0.1.0 was cut with a one-shot `release-as` pin, since release-please jumps straight to `1.0.0`
  from a `0.0.0` bootstrap. That key has been removed; versions now compute normally from
  Conventional Commits. Do not re-add it.
- **CI:** `validate.yml` (hassfest + HACS), `tests.yml` (pytest + docker smoke). Keep all green.
- Tests stub `build_contexts` and the `DongleClient` methods — the AC14K_M certificate is public
  but deliberately **not vendored**, so no test may require real certificate material.

## Scope
Read-only **by default**. Experimental controls and push are explicit options. Never send a
physical test command without an attended operator's approval. Preserve per-compartment Smart
Control/Child Lock/identity checks, readback verification and the no-write-retry rule. Never
delete a subscription not owned by this config entry. Lower FlexDry HTTPS push delivery was
verified using the actual API/listener on HA's appliance-facing interface and subsequently
through an installed HA cycle. Upper running telemetry/push and attended HA-button Pause/resume
are also hardware-verified, with physical confirmation of both control actions. Upper actual
Drying → Cooling → Finish/100%/zero completion was captured in HA history with push enabled
and confirmed by the operator. Finish was brief before Ready/off reset the selected estimate;
do not mistake retained progress labels or idle estimates for a new cycle. A fresh upper
start from Ready, lower heated Drying and other models still require
hardware acceptance; report those limits honestly. Resume from Pause is not proof of cold start.

---
*Last garbage-collected: 2026-07-30*
