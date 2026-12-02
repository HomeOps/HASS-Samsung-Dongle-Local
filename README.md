# Samsung Local (legacy appliances)

<p><img src="brand/logo.png" alt="Samsung Local — legacy appliances · local control over port 8888" height="72"></p>

> ⚠️ **Modern appliance? [Use LocalThings instead](https://github.com/mbillow/localthings).** This
> integration is **only for older Samsung gear that LocalThings can't reach** — if your appliance
> already works in LocalThings, you do not need this one. Not sure which you have? See
> [Which integration do I need?](#which-integration-do-i-need) right below.

Local, no-cloud Home Assistant / HACS integration for **older Samsung appliances that can't use
LocalThings** — the pre-RT-OCF generation, whether via a plug-in `DONGLE_` Wi-Fi module or built-in
Wi-Fi like the NV9900J oven, speaking the certificate-authenticated REST API on TCP **8888**.

No SmartThings account, no Samsung servers, no API fees. The appliances work with their internet
access removed entirely.

> **Fork.** This is a fork of [HomeOps/HASS-Samsung-Dongle-Local](https://github.com/HomeOps/HASS-Samsung-Dongle-Local)
> (by [@ocalvo](https://github.com/ocalvo)) that adds **oven support**, tested against a live
> Samsung NV9900J. Everything else is upstream's work. Washer/dryer behaviour is unchanged.

## Which integration do I need?

Scan the appliance:

```bash
nmap -Pn -p 8888 <ip>            # TCP
nmap -Pn -sU -p 49152-49160 <ip> # UDP (needs root)
```

| Result | Use |
|---|---|
| **8888/tcp open**, no DTLS ports | **This integration** |
| 8888 closed, **49153–49155 responding** | [LocalThings](https://github.com/mbillow/localthings) |

**If LocalThings just times out with no error, that is the tell.** LocalThings speaks CoAP over
DTLS; on this older generation those UDP ports are closed (a DTLS packet gets an ICMP
port-unreachable), so the add silently hangs rather than failing cleanly. A device that times out in
LocalThings but has **8888 open** is this generation — use this integration. This is the exact dead
end this project exists to solve: an older Samsung "smart" appliance that no local integration would
talk to.

A quicker tell: read the TLS certificate on 8888. If it says `CN=DA_SET, O=Samsung Electronics`,
you are in the right place.

```bash
openssl s_client -tls1 -cipher 'ALL:@SECLEVEL=0' -connect <ip>:8888 </dev/null 2>/dev/null \
  | openssl x509 -noout -subject
```

Note the `-tls1` and `@SECLEVEL=0` — these appliances negotiate **TLS 1.0 only**, and a modern
OpenSSL refuses them by default.

## Supported

Confirmed working:

| Appliance | Model | Reports |
|---|---|---|
| Washer | `WF50K7500AV` (`DONGLE_WF7500`) | state, progress, remaining time, soil level, spin level, water temperature, child lock |
| Dryer | `DV50K7500E` (`DONGLE_DV50K7500Ex`) | state, progress, remaining time, dry level, dry time, wrinkle prevent, child lock |
| Oven | `NV9900J` (firmware `KS_NV9900J_EU_A1_0264`) | cavity temperature, target temperature, meat-probe temperature + target + connected, mode (+ full list), cooking state, operation time, remaining time, power/steam level, running, power, door, alarm |

The payload schema is shared across appliance types, and entities are created from the fields your
appliance actually reports — so fridges and air conditioners on the same firmware family should
surface whatever they expose without code changes. Ovens expose their own blocks
(`Temperatures`, `Mode`, `Oven`, `Doors`, `Alarms`) and are mapped explicitly — see
[Ovens](#ovens) below. Reports of other models are welcome.

## Installation

HACS → ⋮ → Custom repositories → add this repo as an **Integration**, install, restart Home
Assistant. Or copy `custom_components/samsung_dongle_local/` into your config directory.

Then **Settings → Devices & Services → Add Integration → Samsung Local (legacy appliances)**.

## Setup

You need two things: the **AC14K_M CA certificate and key**, and a **device token** per appliance.

### The certificate

This repo does not ship it. It is Samsung's `AC14K_M` intermediate CA — public for years and
present in every SmartThings client. Obtain it the same way
[LocalThings](https://github.com/mbillow/localthings) documents, via the `smartthings-local`
project's [`setup_cert.py`](https://github.com/QuiteYellow/SmartThings-Local/blob/main/setup_cert.py).

Paste the certificate and private key into the config flow. **Only the first appliance needs
this** — subsequent ones reuse the stored material automatically.

### The token

Leave the token field blank and the integration will pair for you. That handshake is fiddly enough
by hand that automating it is most of this project's value:

1. Home Assistant opens a TLS listener on port **8889**
2. It POSTs `/devicetoken/request` with a `Host:` header naming *itself*, which is how the
   appliance learns where to deliver the token
3. You press the confirmation button on the appliance
4. The appliance connects back and POSTs `/devicetoken/response` carrying the token

**Before pairing, turn Child Lock OFF.** Samsung disables Smart Control entirely while it is
engaged. The panel still beeps on every press, so a locked machine is indistinguishable from a
working one that is ignoring you. This is the single most likely reason pairing fails.

When prompted, press **Smart Control** once. On some washers it must first be *held* about three
seconds to light its indicator — but do not keep holding: if `AP` appears on the display the
appliance has entered onboarding mode and left your Wi-Fi.

Home Assistant must be able to reach the appliance on port 8888, and the appliance must be able to
reach Home Assistant on 8889. On a segmented network, put HA on the appliance's VLAN or open those
ports between them.

#### Getting the token yourself

If you would rather hold the token, or Home Assistant cannot reach the appliance from where it
runs, `tools/get_token.py` performs the same handshake standalone. It imports the integration's
own client, so there is one implementation of the protocol rather than two that can drift.

```bash
python tools/get_token.py --host 192.168.1.50 --cert ca.crt --key ca.key --verify
```

It probes first and tells you if the appliance is actually the newer CoAP-DTLS generation, works
out which of your interfaces can reach it for the callback (override with `--callback-ip` on a
multi-homed host), and on failure ranks the likely causes rather than just reporting no token.

Paste the result into the **Device token** field and the config flow skips pairing entirely.

> Re-pairing appears to be **idempotent** — repeated pairings returned the same token in testing,
> rather than rotating it and invalidating the old one. That was observed twice on one appliance,
> so treat it as likely rather than guaranteed, and keep a copy of a token that works.

> `tools/get_token.py` has **not been run end to end** against an appliance. The protocol code it
> calls is the same code the integration uses in production, but the CLI wrapper itself is
> untested. Reports welcome.

## Entities

Created only when the appliance reports the underlying field.

**Sensors** — state, progress, progress percentage, remaining time, operation time, dry level,
dry time, soil level, spin level, water temperature, temperature, target temperature, probe
temperature, probe target temperature, mode, cooking state, power level, steam level

**Binary sensors** — running, power, child lock, wrinkle prevent, door, alarm, probe

`Running` is derived from `state` *and* `progress` together, because neither is reliable alone:
`progress` reads `None` both while idle and briefly at cycle start, and `state` reads `Ready` on an
idle machine that merely has a cycle selected.

`Remaining time` while idle is the **estimate for the selected cycle**, not a countdown. It only
counts down once a cycle is running. `Operation time` is the total duration selected for the cycle.

### When an appliance sleeps

Many of these DONGLE_ appliances power themselves off a few minutes after a cycle ends and then
**drop off Wi-Fi entirely** — an NV9900J oven, for example, leaves the network roughly five minutes
after a cook and does not answer again until it is switched on at the panel. Rather than flap every
entity to `unavailable` for each of these idle spells, the integration reports the appliance as
**off**: `Running` reads off, `State` reads its idle value, and the measurement and cycle-only
sensors go blank (not frozen on their last reading). The entities recover to live values the moment
the appliance answers again, with no action from you.

This means an appliance that is **genuinely** unreachable — wrong IP after a DHCP change, Wi-Fi
down, a failed dongle — also shows **off** rather than `unavailable`, exactly as one that has simply
switched itself off. The trade-off is deliberate: for hardware that spends most of its life asleep,
"off" is almost always the truth, and a constant `unavailable` would be noise. One exception: an
appliance that has **never** answered since Home Assistant started (for example unreachable right
through a restart) is not shown at all until it first responds — there is no last-known identity to
build its entities from yet.

### Ovens

Ovens report different blocks from a washer/dryer, so they are mapped explicitly rather than falling
out of the shared `Washer` block:

- **Temperature** / **Target temperature** come from the top-level `Temperatures` list (`current`
  and `desired`, in °C). Only the first (cavity) reading is surfaced today; a meat probe, where
  fitted, would appear as a further list entry and is not split out yet.
- **Mode** is an enum whose options are the oven's own `supportedModes` (Convection, Pyrolytic
  clean, Steam convection, …). **Cooking state** is the oven's own phase (`Ready`/`Cooking`),
  distinct from the machine-level **State** (`Ready`/`Run`).
- **Power level** and **Steam level** are enums from the oven's `supportedPowerLevels` /
  `supportedSteamLevels`.
- **Meat probe**: a `Probe` connectivity sensor tracks the `meatprobe_connected` /
  `meatprobe_disconnected` flag in `Mode.options` (hardware detection of the cavity jack). When a
  probe is connected the oven adds a second `Temperatures` entry (`id` `"1"`), surfaced as **Probe
  temperature** (the food's core temperature) and **Probe target temperature** (what the program is
  cooking to). Both stay absent until a probe is plugged in, and the recipe and probe target read
  only while a cycle is running (the oven keeps the last values sticky after a stop). Verified live
  against an NV9900J roast program.

  Note: the oven updates the **probe target** a beat late — for the first minute or two of a program
  the API can still report the *previous* program's target before it syncs the new one, so the
  sensor may briefly show a stale value at the start of a cook.
- **Door** reads the top-level `Doors` list, and is created **only when the appliance actually
  reports a door entry**. The NV9900J never populates `Doors` — a full-payload diff across an
  open/close showed it stays empty with the door wide open — so no door sensor is created for it (a
  sensor stuck reading "closed" would mislead). On an appliance that does report door state, the
  sensor is created and reads it tolerantly (an entry whose state reads open-ish counts as open).
  **Alarm** (a problem sensor) is on whenever the `Alarms` list is non-empty.

Reference unit: a **Samsung NV9900J** built-in oven, firmware `KS_NV9900J_EU_A1_0264`, reporting
`modelID NV9900J` / `CN=DA_SET, oven15k@samsung.com` — the `15_OVEN` (pre-RT-OCF) platform. This is
exactly the hardware stranded by Samsung's **SmartThings cloud API becoming paid on 2026-12-15**:
the cloud `smartthings` integration stops, but the local 8888 API keeps working with no account at
all.

## How the protocol works

Authentication is two independent gates:

1. **The client certificate** opens the channel. It identifies nobody — it ships in every
   SmartThings install. Without it nginx answers `400 No required SSL certificate was sent`.
2. **The bearer token** is the real credential, issued only after a physical button press.

That is a defensible design given a public certificate: the actual authorization gate is put
somewhere the network cannot reach. Anyone on your LAN can request a token all day and gets
nothing without standing at the machine.

The token is **not bound to a source IP** — one obtained from any host works from any other — and
survives reboots and VLAN changes, because it identifies the paired *client*, not the appliance's
address. Re-pairing is idempotent: repeated pairings return the same token rather than rotating it.

### Implementation notes

The client is hand-rolled rather than aiohttp, for three reasons:

1. **TLS 1.0 only.** TLS 1.1 and 1.2 are refused; a default `SSLContext` cannot connect at all.
2. **Mutual TLS** with the AC14K_M certificate is mandatory.
3. **The appliance emits a malformed header** — `X-API-Version : v1.0.0`, with a space before the
   colon. Python's email-based parsers (behind both `http.client` and `http.server`) read that as
   a missing header/body separator: they discard **every header after it, `Content-Length`
   included**, and move the remainder into the message payload. On the request side that is fatal —
   `http.server` has no `Content-Length`, never reads the body, and the pairing token is silently
   lost while the appliance is answering perfectly. The parser here is deliberately tolerant.

A pairing request stays pending for about **63 seconds** then expires, and only one POST per window
is meaningful — a second POST while one is pending returns `403` and tells you nothing.

## Talking to a device from scratch

**This is the full method, step by step** — what to do when you have an older Samsung appliance that
LocalThings will not talk to. The config flow automates most of it, but the walkthrough below is the
whole path done by hand, so you can see exactly what happens, confirm a device, debug, or pair from a
host other than Home Assistant. It needs only `curl` and `openssl`. Replace `<ip>` with the
appliance's address throughout.

### 1. Confirm it is the 8888 generation

```bash
nmap -Pn -p 8888 <ip>      # expect 8888/tcp open
openssl s_client -tls1 -cipher 'ALL:@SECLEVEL=0' -connect <ip>:8888 </dev/null 2>/dev/null \
  | openssl x509 -noout -subject
```

A subject of `CN=DA_SET, O=Samsung Electronics` (ovens report `emailAddress=oven15k@samsung.com`)
confirms the pre-RT-OCF API. If 8888 is closed and UDP 49152–49160 answers instead, this is the
newer CoAP-DTLS generation — use [LocalThings](https://github.com/mbillow/localthings).

### 2. Get the AC14K_M certificate and key

This is Samsung's **public client CA**, identical in every SmartThings install (`CN=AC14K_M`). It is
not shipped here by choice, but it is not a secret — it has circulated for years. Two ways to obtain
`cert.pem` (the certificate chain) and `key.pem` (the private key):

- Extract it from a SmartThings client with the SmartThings-Local project's
  [`setup_cert.py`](https://github.com/QuiteYellow/SmartThings-Local/blob/main/setup_cert.py).
- Or take the published PEM from the Samsung air-conditioner community, e.g.
  [`samsung-aircon-8888-get-token`](https://github.com/hmmferreira/samsung-aircon-8888-get-token)
  (ships the `AC14K_M` chain and key as a single PEM — split it into `cert.pem` / `key.pem`).

### 3. Open the channel (no token yet)

```bash
curl --tlsv1.0 --tls-max 1.0 --cert cert.pem --key key.pem -k https://<ip>:8888/devices
```

A `401 {"errorDescription":"Token is not valid"}` is **success**: the certificate opened the channel
and the REST endpoint answered — only the per-device token is missing. A `400 No required SSL
certificate was sent` means the client certificate did not load. (On some systems `curl` must be
linked against an OpenSSL that still allows TLS 1.0; macOS and most distros are fine with the flags
above.)

### 4. Pair to get the token (physical button)

The token is issued only after someone presses a button on the appliance, and it is delivered by a
**callback** — the appliance connects back to whatever `ip:port` you advertise, on TCP **8889**.

- **Turn Child Lock OFF first** — it disables Smart Control entirely, and the panel still beeps on
  every press, so a locked appliance looks exactly like a working one ignoring you.
- Easiest path: the Home Assistant config flow (enter IP + cert, leave the token blank, submit, then
  press **Smart Control** on the appliance within ~3 minutes).
- Standalone: `python tools/get_token.py --host <ip> --cert cert.pem --key key.pem --verify`.

Unlike the steps above, pairing is **not** a `curl` one-liner, and cannot be: it needs a TLS 1.0
*listener* on 8889 to catch the appliance's callback, plus the tolerant HTTP parser that survives the
malformed `X-API-Version :` header. `tools/get_token.py` is that logic (it imports the integration's
own `api.py`, so there is one implementation, not two that drift). It probes first, auto-detects the
callback interface, waits for the button, and prints the token (`--verify` then reads back state).

The appliance must be able to **reach the listener host on 8889**. On a segmented network (e.g. the
appliance on an IoT VLAN, Home Assistant elsewhere) that reverse connection is a *new* inbound
connection, not an established reply, so the VLAN firewall will drop it. Either run the listener on
the appliance's VLAN, or open a **temporary** rule `<ip> → <listener>:8889` for the ~2-minute pairing
window and remove it afterwards — the token is portable, so once captured it works from Home
Assistant on its normal VLAN with no further callback. The reference NV9900J was paired exactly this
way: a short-lived firewall rule to a laptop on the appliance VLAN, token captured, rule removed.

### 5. Read live state with the token

```bash
curl --tlsv1.0 --tls-max 1.0 --cert cert.pem --key key.pem \
  -H "Authorization: Bearer <token>" -k https://<ip>:8888/devices/0
```

Returns the full device payload. Treat `cert.pem`, `key.pem` and the token as credentials — the
token in particular is the real access key.

### 6. Hand it to Home Assistant

**Settings → Devices & Services → Add Integration → Samsung Local (legacy appliances)**, then enter the IP, the
certificate and key (first appliance only — later ones reuse them), and the token. Leave the token
blank to pair in-flow instead.

## Limitations

- **Read-only.** The API exposes `supported*` value lists implying writes are possible, but no
  control has been implemented or tested. Actuating a real appliance deserves deliberate work.
- **No push.** The appliance offers no subscription mechanism, so this polls every 30 seconds.
- **One session at a time** on some firmware — if the SmartThings app is actively talking to the
  appliance, local requests may be refused.
- Losing the token requires **physical access** to re-pair. That is by design.

## Credits

The AC14K_M certificate chain and the `/devicetoken/request` → `:8889` callback flow were worked
out by the Samsung air-conditioner community long before this integration existed —
[samsungrac](https://github.com/SebuZet/samsungrac),
[samsung-appliance-token](https://github.com/brayStorm/samsung-appliance-token) and
[samsung-aircon-8888-get-token](https://github.com/hmmferreira/samsung-aircon-8888-get-token).
This project applies that protocol to laundry appliances, which nothing else covered, and folds the
pairing dance into a config flow. Oven support was added in this fork against a live NV9900J, for
owners hit by the 2026-12-15 SmartThings cloud cutoff.

## License

MIT
