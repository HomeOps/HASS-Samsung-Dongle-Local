# Samsung Dongle (Local)

Local, no-cloud Home Assistant / HACS integration for **older Samsung appliances fitted with a
`DONGLE_` Wi-Fi module** — the pre-RT-OCF generation (roughly 2016–2018) that speaks a
certificate-authenticated REST API on TCP **8888**.

No SmartThings account, no Samsung servers, no API fees. The appliances work with their internet
access removed entirely.

> **Not the same as [LocalThings](https://github.com/mbillow/localthings).** That integration
> covers *newer* Samsung appliances speaking CoAP over DTLS on UDP 49152–49160. This one covers the
> older hardware those projects explicitly exclude. The two are complementary — see
> [Which integration do I need?](#which-integration-do-i-need) below.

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
| FlexDry | `DVE60M9900/A3` | lower and upper devices in HA; push-assisted lower Cooling → Finish and upper Drying → Cooling → Finish verified; see acceptance limits below |

### FlexDry hardware acceptance

Tested on one `DVE60M9900/A3` with appliance firmware `02096A200307(F217)` and
Home Assistant Core **2026.9.0**. These observations do not establish compatibility
with every FlexDry variant or firmware. No other new models have been verified.

| Capability | Hardware result |
|---|---|
| Discovery / identities | One entry creates two devices: resource 0 is lower, resource 1 upper, even though the API lists upper first. Existing main entity IDs/history survive the upgrade. |
| Lower status and local push | Installed integration received changing percent/minutes approximately every 30 seconds, then genuine `Run` / `Finish`, 100%, zero minutes during an operator-started cycle. |
| Upper status and local push | Installed integration captured `Drying` → `Cooling` → `Finish`, 100%, zero minutes, with changing percent/minutes about every 30 seconds. Accepted callbacks continued during the cycle; lower remained `Ready` / powered off. The operator confirmed completion. |
| Power-on recovery | After a post-cycle unavailable period, powering on for the upper cycle restored live readings/callbacks without re-pairing, an integration reload, or an HA restart. |
| Lower Start/resume / Pause | One-shot commands and readback passed an attended no-heat test; the operator physically confirmed the first Pause. Production trial controls remain disabled. |
| Upper Pause / resume | Tested through the installed HA button entities with an attended operator: Pause readback in ~2.6 s, Resume in ~2.4 s; the operator physically confirmed both. The selected running cycle continued unchanged. Cold-start from Ready is not hardware-verified. |

The installed trial preserves the original eleven entities and adds upper status,
remote-control and alarm entities (22 total on this appliance). Other appliances may
expose different fields. Lower heated Drying-stage operation,
upper cold-start from Ready and other models still need acceptance; do not infer
them from successful idle discovery or a pause/resume test.

Upper `Finish` was visible for about 20 seconds before the appliance returned to
`Ready`, reset its selected-cycle estimate to 50 minutes/1%, and reported power off;
it became unavailable about 10 seconds later. A retained `Drying` progress label
with `Ready` / power off is **not** a new running cycle. Capture the genuine finish
transition rather than relying on a later snapshot or treating an idle estimate as
remaining run time. Controls remained disabled after the attended pause/resume test.

The payload schema is shared across appliance types, and entities are created from the fields your
appliance actually reports — so ovens, fridges and air conditioners on the same firmware family
should surface whatever they expose without code changes. Reports of other models are welcome.

## Installation

HACS → ⋮ → Custom repositories → add this repo as an **Integration**, install, restart Home
Assistant. Or copy `custom_components/samsung_dongle_local/` into your config directory.

Then **Settings → Devices & Services → Add Integration → Samsung Dongle (Local)**.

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

**Sensors** — state, progress, progress percentage, remaining time, dry level, dry time,
soil level, spin level, water temperature (or **drying temperature** on a dryer)

**Binary sensors** — running, power, child lock, wrinkle prevent, remote control enabled,
appliance alarm (raw alarms in attributes; unknown is not treated as clear)

All resources advertised by `/devices` receive separate HA devices, identified by their UUID,
not list order. This exposes both FlexDry compartments through one entry and one state fetch.
The original main-device IDs and history are preserved. Additional resources have a `(unit N)`
suffix; on the tested FlexDry, unit 1 is the upper dryer. Rename that HA device if desired.
Newly advertised resources and supported fields are added after a successful update;
an integration reload is not required.
Devices without the list endpoint fall back to `/devices/0` on HTTP 404/405 only.

### Powered off during Home Assistant startup

An already configured appliance may legitimately be unreachable while powered off.
The integration remembers its discovered compartment identities and supported entities,
so a Home Assistant restart can load those entities as **unavailable** instead of leaving
the integration in setup retry. Existing installations can recover this discovery catalog
from their entry-scoped device/entity registry records when those records identify the
compartments unambiguously. First-time setup still requires an online appliance; missing
or invalid discovery records fall back to Home Assistant's normal setup retry.

Only identity and capability metadata is remembered. Cycle state, remaining time, alarms
and Smart Control permission are **not** restored as current readings. A fresh authenticated
read is required before an entity becomes available. While unreachable, local recovery
polling uses the normal **30-second interval**; request duration and scheduling can add
latency. With push enabled, listener/subscription setup is retried automatically after
authenticated recovery, without re-pairing or sending a Start/Pause command. Rejected
authentication and changed compartment identities are not treated as normal power-off.
If authentication really is rejected, HA offers a reauthentication form for that
existing entry. A replacement token is saved only after verifying the same appliance
UUID. Leaving the token blank opens the existing pairing instructions; it does not
start pairing until you explicitly submit that next screen.

Offline startup and recovery have automated regression coverage. A real appliance wake
after installing this change remains a separate hardware acceptance check; the earlier
power-on result above tested recovery of an already-loaded integration.

`Running` is derived from `state` *and* `progress` together, because neither is reliable alone:
`progress` reads `None` both while idle and briefly at cycle start, and `state` reads `Ready` on an
idle machine that merely has a cycle selected.

`Remaining time` while idle is the **estimate for the selected cycle**, not a countdown. It only
counts down once a cycle is running.

Remaining time is expressed in **minutes**; progress percentage is **percent**, not elapsed
minutes. Both tested FlexDry compartments report completion as `state=Run`, `progress=Finish`,
100%, and zero minutes: `Run` alone does not mean the drum is still running. For a
completion automation, track an actual cycle and a fresh change of Progress from
Drying/Cooling to Finish. Neither zero estimated time, 100% alone, power-off, nor a
restored/unavailable → Finish update proves a new completion. Selected idle values
(including a nonzero percentage) must not start a progress notification.

Home Assistant phone Live Activities/Live Updates can be built on these native entities.
An informational lower-dryer automation has been tested with simulated previews on both
Android and iPhone; it is a separate HA automation, **not** a notifier included in this
integration. Appliance callbacks update HA; Companion App notifications are a second step.

### Optional controls (experimental)

Integration **Configure** offers an explicit opt-in to **Start/resume** and **Pause** buttons
for each washer/dryer compartment. Upgrades remain read-only by default. These buttons operate
the currently selected cycle; no programme, temperature, power or cancel command is exposed.

Before every command the integration re-reads the compartment identity, power, Child Lock,
current operation and its own `remoteControlEnabled` flag. Enable Smart Control physically on
the intended compartment. Starting also requires an explicitly empty alarm list. A successful
HTTP acknowledgement is not considered success until the requested state is read back. Writes
are never retried automatically. If confirmation fails, inspect the appliance before retrying.

Lower FlexDry Pause was tested with an attended no-heat cycle: the API reported Pause after two
seconds and the operator confirmed the drum stopped. A subsequent one-shot resume reported Run
after two seconds, followed by Pause readback after one second; no settings were changed.
An attended upper test then used the installed HA Pause and Start/resume buttons: Pause
readback took approximately 2.6 seconds and Resume 2.4 seconds, and the operator physically
confirmed both. The running cycle, programme and temperature were not changed; the lower
compartment remained idle/off. Experimental controls were disabled again after the test.
This proves upper **resume from Pause**, not a fresh start from Ready. State guards and routing
also have synthetic regression tests. Do not rely on this integration for unattended appliance safety.

### Optional local change notifications (experimental)

Some firmware **does have `/subscriptions`**. On a DVE60M9900/A3 FlexDry, authenticated
subscription listing, creation (201), readback and deletion (204) were confirmed without
changing Samsung's existing cloud subscriptions. Real HTTPS events were then received by this
branch's `LocalPush` listener running on HA's appliance-facing network interface. Event-driven
authenticated reads confirmed changing cycle progress and remaining time, then a genuine
`Run`/`Finish`, 100%, zero-minute completion. Eleven accepted callbacks were observed through
that completion; shutdown removed the owned subscription and preserved the exact original list.
That initial test ran in isolation. The same development integration was then installed into
HA Core 2026.9.0 with push enabled and controls disabled. A second, operator-started lower cycle
also passed: actual HA diagnostics showed changing readings and new callbacks through
Cooling → Finish. The upper subsequently passed Drying → Cooling → Finish/100%/zero as
recorded in HA history, with about 30-second progress changes and continued accepted callbacks;
the operator confirmed completion. Automatic recovery after power-on has also been observed.
Other models still need acceptance; HA lifecycle behavior is additionally covered by the
automated harness.

Initial listeners on a development PC on a different subnet received nothing, despite successful
subscription registration and a local TLS handshake. Registration alone does **not** prove that
the appliance can reach the callback address. The working FlexDry sends partial
`Notification.Events[].Operation` deltas, including percentage-only updates, approximately every
30 seconds during the observed cycle; the listener treats them as hints, not full Device objects.

To help test, enable local change notifications in Configure. The appliance must reach HA on
the chosen **TCP port (default 8890)**. The listener binds only the local interface used to reach
the appliance, uses the existing certificate, and advertises `/notifications` (firmware normalizes
other callback paths). Allocate a different callback port per dongle. Do not forward it from
the internet; legacy TLS/public certificates are not appropriate for a public listener.

Only bounded, valid JSON POSTs from the appliance's resolved IP are accepted. Callback data is
never applied as state: bursts request a fresh authenticated read. Until the first accepted
callback, normal 30-second polling remains. After that, callbacks drive refreshes with a
**five-minute health/reconciliation poll** retained for missed events, availability and appliance
reboots. Subscription failure restores normal polling. Thus this is **push-assisted**, not
zero-polling. If events are lost silently, updates may lag until the health poll; disable this
option to restore the regular interval. Diagnostics show the mode and accepted-callback count.
Once a state read detects an unreachable appliance, recovery polling returns to 30 seconds.
Failure to start the optional listener is retryable rather than requiring an integration reload.

One stable owner UUID identifies only this entry's subscription. Reloads reuse/reconcile it;
unload/HA shutdown removes only owned entries. If the appliance is unreachable during cleanup,
an owned stale subscription can remain until push is enabled again. Samsung/other clients'
subscriptions are never removed. No token, certificate, address or UUID is included in the new
allowlisted diagnostics.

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

## Limitations

- **Read-only by default.** Only explicit opt-in adds guarded Start/resume and Pause controls.
  Capability lists do not prove support for arbitrary writes. Upper Pause/resume passed an
  attended test; upper cold-start from Ready and controls on other models remain unverified.
- **Polling remains the supported default.** Experimental push-assisted refreshes retain a
  health poll. Lower and upper progress/completion were captured with push-assisted updates
  on one FlexDry; other models still need hardware validation. These events do not themselves
  send phone notifications.
- **Idle auto-power-off can make the appliance unavailable.** In testing a post-cycle read
  returned HTTP 403, and later power-on recovered without replacing the token. A 403 is not
  by itself proof of a lost token or of a particular cause; also check power/Smart Control and
  competing sessions. HTTP 401 is handled separately as rejected authentication.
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
pairing dance into a config flow.

## License

MIT
