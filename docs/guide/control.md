# Control and write safety

[Back to the guide index](index.md)

This page is about changing things, and about the gates that stand between a click and
your battery. As of 0.5.2 only two of the three still act: `confirm` and provider
availability. Checked against 0.5.70 on 2026-12-04.

---

## The Control tab

![The Control tab: Operating Mode with Reserve SoC, then Battery Control](../images/control/01-control-tab-1280.png)
![The Control tab on a phone](../images/control/01-control-tab-390.png){ width="260" }

One page per gateway, scoped to the active gateway (the one the top-bar selector names). The cards
are in this order (#928): Operating Mode with Reserve SoC, Battery Control, Gateway (only
with Advanced tools on), Off-grid. The sidebar's Control entry opens to each of them.

**Sub-tabs.** <span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">From 0.5.90</span>
Control has one sub-tab for each way the bridge commands the battery (#1167). Your choice is
remembered in this browser.

- **Operating mode** holds Operating Mode with Reserve SoC, Gateway and Off-grid.
- **Modbus SunSpec** holds Battery Control, unchanged. It shows only while the Modbus client
  (this bridge) is switched on.
- **Modbus extensions** holds the same Battery Control card, sending through the FranklinWH
  extension registers instead (see
  [Modbus extensions](#modbus-extensions-registers-1702217027)). It shows only when the Modbus
  client is on and the aGate's firmware is V12R02B60D00 or newer.

The sidebar's Battery Control link opens Modbus SunSpec, and its other links open Operating mode.

- **Operating Mode** — Self-Consumption, Time-of-Use, Emergency Backup. Tap a card, then
  confirm.
- **Reserve SoC** — inside the Operating Mode card: the per-mode reserve floor.
  Cloud-owned: editable only when cloud credentials have been *validated*, not merely
  entered.
- **Battery Control** — Force Charge / Force Discharge / Force Standby / Release. Power
  is given either in **watts** or as a **percentage** of the rated rate (one segmented
  toggle; the two are mutually exclusive and last-set-wins). A **duration** (`hh:mm:ss`;
  zero means "until released") and an optional **Target SoC**. Each of the three is one
  row: its slider, its value and its presets side by side. Choosing a Force command asks
  for confirmation first, because it moves the real battery. When the Modbus client (this
  bridge) isn't ready, the card's **Set up** link opens its settings in **Settings →
  Integrations**.
- **Gateway** — **Reboot gateway**. An advanced tool: the card shows only when **Advanced
  tools** is on. <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.79</span>
  After **OK** the dialog stays open: **Sent to the aGate**, then **aGate offline** while it
  restarts, **aGate online again** and **Reboot complete**, with the time it took (up to 10
  minutes; "Not back after 10 min" otherwise). A link that drops as the restart begins counts
  as sent. There is no **Try again**: a reboot is never sent twice by the dialog. **Hide** or
  **Close** at any time; the reboot is in the Audit trail either way.
- **Off-grid** — island the gateway or reconnect it. **Reconnect SoC**: an off-grid you
  request returns to the grid when the battery reaches it (default 5%); it is not a floor the
  battery holds, and an outage does not use it. While the aGate switches (it can take over a
  minute) the dialog says it is waiting, shows the aGate going offline and coming back, and,
  when the off-grid notification is on, says a notification follows so you can close it.
- **Operating mode** — switching the mode from the top bar, Control or the Dashboard asks
  you to confirm, then the dialog stays open until the aGate reports the new mode (up to
  60 s), refuses it (with the reason) or the time runs out. The header shows the time so
  far against the maximum, for example "12 s of max 60 s". The **Operating mode changed**
  notification is on by default from 0.5.69, so your phone hears of a change made anywhere.
- **Smart Energy Dispatch** — when the aGate lists it (the FranklinWH app calls it Energy
  Optimiser), Control and the Dashboard show it with its reserve and, when active, the
  tick. It carries the **Cloud** marker Reserve SoC has (*needs Cloud* until the Cloud API
  is set up), here, on the Dashboard and in the top bar's mode menu: only the Cloud API
  switches to it. <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.86</span> With the FranklinWH Cloud API signed in for the gateway, tap it to switch:
  the bridge first checks with the FranklinWH cloud that the gateway is enrolled and the
  mode can be turned on, sends the switch through the cloud, then waits for the aGate to
  report it. If the aGate is offline, the cloud queues the switch and it applies when the
  aGate is back. Without the Cloud API the card says *Needs the FranklinWH Cloud API:
  Direct Connect has no way to switch to it.* All other modes are still switched locally
  (#1145). <span class="fwh-pill fwh-pill--added">Added</span>
  <span class="fwh-pill fwh-pill--version">0.5.81</span> Its **reserve** can be set here,
  through the FranklinWH cloud, like the Self-Consumption and Time-of-Use reserves: the
  bridge first checks that the gateway is enrolled, that the cloud allows changing it, and
  that the value is within its minimum and maximum, and writes nothing otherwise. It is confirmed from the FranklinWH cloud (**the FranklinWH cloud confirms it**), not from the aGate, whose copy of the SED reserve didn't follow a change while SED wasn't the active mode (#1111).
- **Smart circuits and the generator** — switching a circuit, saving its schedule, and
  saving a generator window, exercise run or start/stop SoC use the same dialog (#847). It
  waits for the aGate to read the value back (up to 60 s) and shows the result: *Done: the
  aGate reads back the new value*, *Sent, but the aGate still reads back the old value*, or
  the refusal. It stays open until you close it.
- **Sent, no reply** — when the aGate doesn't answer a write, the bridge sends it once and
  doesn't resend it (0.5.70). The result says *sent, no reply; not resent*: the write may or
  may not have applied, and the dialog's read-back shows which.
- **Try again** — after a refusal or a timeout, these dialogs offer **Try
  again**, which sends the command once more. The bridge never re-sends a command on its
  own: while it waits it only reads the aGate back.

![The command dialog after a mode change, waiting for the aGate to report the new mode: the time so far against the maximum (mock bridge)](../images/control/11-command-dialog-result-1280.png)
- **Reserve SoC** — the reserve is written through the FranklinWH cloud. It counts as set
  only when the cloud's reply says success (code 200); otherwise the dialog shows the
  cloud's reason. The bridge then reads the reserve back from the aGate for up to 10 s:
  **the aGate confirms it**, or **Not yet confirmed** with the value the aGate shows, and
  **Try again**. The dialog shows the time against the maximum (40 s). HA and the
  scheduler log *"accepted by the cloud, not yet confirmed by the aGate"* (#846).
- **The OFF-GRID pill** in the top bar opens the Off-grid dialog: each off-grid gateway, why
  (user requested / grid outage), how long it has been off-grid, SoC, stored kWh and time
  left at the current usage, and **Go on-grid (reconnect)** for an off-grid you requested.
  **Details** expands mode, SoC, battery (charging / discharging), grid, solar, home, the
  smart circuits (on/off and watts), and the generator (state, kW, kWh today) and V2L
  (on/off, kW) when installed. Installed is what **System Setup** says: what the gateway
  reported, or your answer there. Opening Details reads the circuits (and generator) from
  the aGate; a read that fails is shown, and the rest still appears.

![Control → Off-grid: Reconnect SoC and the off-grid switch](../images/control/12-control-offgrid-1280.png)
- The go-off-grid and reconnect dialogs name the aGate, and each switch is saved in the
  Audit Trail with the same snapshot (from the last poll; nothing extra is read before the
  write).

The **Modbus client (this bridge)** is set up under **Settings → Integrations → Modbus
client**, not on Control (#928): turn it on or off, override the host and port, set the
**Unit id** for each gateway (0.5.67), and **Test** it. The host override applies only to
the default gateway; other gateways always use their own address.

### Pause the Modbus client (this bridge)

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.73</span>

The aGate's Modbus TCP Server (aGate :502) takes one client at a time. To free it for a
while, for example for a live test with another client, press **Pause for…** on the same
card (admins only) and choose **15 min**, **30 min**, **1 h** or **Until a time** (on the
gateway's clock), with an optional reason (#1024).

- **While paused** this bridge opens no connection to the Modbus TCP Server (aGate :502):
  no force, release, ratings read, status check or **Test**. Battery Control and the
  Scheduler say why (*"Modbus client (this bridge) paused until 14:30 (live test)"*), and
  ratings use the max-power constant, as when the client is off.
- **It resumes by itself** at the time. **Resume now** ends it sooner. The card shows
  *Paused until HH:MM (reason)* and who paused it.
- **A restart stays paused** until the time: the pause is stored (`modbus_pause_until`,
  `modbus_pause_reason`, `modbus_pause_by`).
- **While a force is running** the pause is refused: *"A force is running on &lt;gateway&gt;:
  Release it first"*. The dialog then offers **Release and pause**, which sends the same
  Release as the Battery tab, then pauses. If the Release fails, nothing is paused and the
  dialog says why.
- **Scheduled forces** that come due during a pause are not sent. The run is recorded as
  *missed* with the reason *"Modbus client paused until HH:MM (reason)"*, and Resume does
  not run it late.
- Each pause and resume, including one that ran out, is in the **Audit trail**
  (`modbus_client_pause`, `modbus_client_resume`).
- With more than one gateway the dialog has a **Gateway** list: **All gateways**, or one
  gateway, which pauses only that aGate's connection.
- The switch keeps its meaning: **Off** is permanent, until you switch it on.

The same is in the REST API, shared with the Modbus Bridge:

| Request | Does |
|---|---|
| `GET /api/modbus/client` | `{state, until, reason, by}`: `on`, `paused` or `off`; `until` in epoch seconds |
| `POST /api/modbus/client/pause` | `{minutes}` (1 to 1440) or `{until}` (epoch seconds, or `HH:MM` on the gateway's clock), `reason`, `release_force` |
| `POST /api/modbus/client/resume` | ends every pause now |
| `GET /api/gateways/{id}/modbus/client`, `POST …/pause`, `POST …/resume` | the same for one gateway |

A pause refused because a force is running answers 409 with the message and the forces.

![Logs → Audit trail: each consequential action and its result (mock bridge)](../images/control/06-which-gate-applies-1280.png)

Every consequential control is recorded **twice**: once as a structured row in the
**Audit trail** (Logs → Audit trail: each action and its result, newest first, in
bridge-host time), and once as a line in **Logs → Bridge log**, so there is a single place to look even
when the action came from the scheduler rather than from you. That includes switching the
aGate Modbus TCP Server (:502) on or off (`der_comms`) and an operating-mode change from the
Home Assistant select (`set_mode`, source `ha`) (#130).

Every Home Assistant command is recorded too (source `ha`): smart circuits
(`smart_circuit`), Go Off-Grid (`go_off_grid`, `reconnect_grid`), the reserves
(`set_reserve`) and Battery Command (`battery_command`), and a command a
[Control Lock](ha-entities.md#control-locks) refused. So are the scheduler's commands to the
aGate (source `scheduler`, the schedule named in the detail). These rows are also Home
Assistant's **Last Command** and **Last Command Result**.

A change in Settings is recorded too (`settings_change`), one row per setting: **Push
notifications** and **Log level** show old → new (e.g. *Log level: info → warning*), as does
`allow_writes` when it is set through the REST API; the Home Assistant token shows only
*changed*, never its value (#842).

When the bridge stops, the Audit trail records whether the scheduler stopped
(`scheduler_stop`: *stopped*, or *still running after 5 s; its action in flight was not
waited for*) and each force it released (`release`, source `shutdown`): *released
(confirmed by read-back)*, *release sent; not confirmed*, or *not released* with the error
(#778). The aGate's own revert timer does nothing on this firmware, so this release is the
only thing that ends a force. If the bridge is killed before it can release, the next start
finds the dispatch still open and handles it as
[after a bridge restart mid-dispatch](#after-a-bridge-restart-mid-dispatch) says.

Billing & Utilities changes are recorded the same way: adding, editing and deleting a site
(`site_add`, `site_edit`, `site_delete`), meter (`meter_*`), retailer (`retailer_*`) or
tariff (`tariff_*`), importing a tariff (`tariff_import`) and a bill's **Recalculate**
(`bill_recalculate`). The detail names it and its meter, and for an edit the fields it
changed.

---

## The three gates

These are separate mechanisms with separate failure messages. Knowing which one stopped
you saves a lot of guessing.

### 1. `allow_writes` — no longer blocks writes

![The Health tab's connection panel, including whether writes are enabled](../images/control/10-read-only-default-1280.png)

**As of 0.5.2, `allow_writes` does not stop anything.** The global write gate was dropped:
the bridge always reports writes as enabled, and reversible writes (a force command, a
smart circuit, a schedule) go through whatever the setting says. The switch that
was under **Settings → Automation → Control** was removed; the `allow_writes` option is still
accepted, so older setups keep working, but has no effect. The physically consequential actions are guarded by `confirm` instead
(below).

**Settings → Automation → Control** still shows a **Read only** chip. It reflects an old
setting and blocks nothing.

So there is no read-only mode today. If you need the bridge not to write, do not give it
a path: leave the Modbus client (this bridge) off, and do not enter cloud credentials.
The local Direct Connect path is always available for mode, smart-circuit and off-grid
writes, each of which asks for confirmation.

### 2. `confirm` — the consequential-action gate

![Choosing a mode asks for confirmation first (mock bridge)](../images/control/03-confirm-gate-1280.png)

A handful of actions are physically consequential enough that they require an explicit
confirmation flag regardless of anything else, and refuse with **428** without it. This
is not cosmetic: a direct API call without `confirm` is rejected, not just a mis-click in
the UI.

### 3. Provider availability — can the path be reached at all

![Settings → Integrations → Modbus client (this bridge): the path the force controls need](../images/control/04-provider-availability-1280.png)

Separate again. A control whose path is missing refuses with a reason: **503** when no
provider is configured, **501** when a path is detected but deliberately not wired,
**502** when the provider is unreachable.

### Which gate applies to what

Read from `app.py` on this repository's `main`. Since `allow_writes` no longer blocks
anything, `confirm` is the only gate that a request can fail on, apart from provider
availability.

| Action | Endpoint | `confirm` |
|---|---|---|
| Set operating mode (local, and the cloud variant) | `POST /api/mode`, `POST /api/cloud/set-mode` | **yes** (428) |
| Go off-grid / reconnect | `POST /api/offgrid` | **yes** (428) |
| Set grid import/export limits | `POST /api/grid/limits` | **yes** (428, unless `dry_run`) |
| Battery force / release (widget) | `POST /api/battery/command` | UI confirms; API does not require it |
| Battery dispatch (provider path) | `POST /api/dispatch` | no |
| Reserve SoC | `POST /api/cloud/reserve` | no |
| Smart circuit on/off | `POST /api/circuits/{n}/power` | no |
| Reboot the aGate | `POST /api/reboot` | **yes** (400) |
| Arbitrary `cmdType` write | `POST /api/raw` | **yes** (428) |
| Restore a database backup | `POST /api/admin/backup/{name}/restore` | **yes** (428) |
| Create/edit gateways, sites, meters, tariffs, schedules, HA instances | various | no |

`POST /api/raw` deserves a note. It decides read-versus-write by comparing your payload's
`opt` against the command's *documented read* `opt` — so `1725`, which reads with
`opt:1`, is correctly treated as a read. A write through the raw console returns a 428
that names the command, both `opt` values, and any known danger text for that `cmdType`.

---

## Battery force: two paths, and which one you are on

![Control → Battery Control: Command, power, duration and target SoC, marked NEEDS MODBUS while the Modbus client (this bridge) is off](../images/control/05-battery-force-two-paths-1280.png)
![Battery Control on a phone](../images/control/05-battery-force-two-paths-390.png){ width="260" }

This is the part of the bridge with the most moving parts, so it is worth being precise.

**Battery Control (the Control tab) and the Scheduler's `force` action** use this bridge's
**Modbus client**. It writes SunSpec `WSet` to the **Modbus TCP Server (aGate :502)**.
The Modbus client carries its own watchdog: it enforces the duration *and* the target SoC
(charge stops at SoC ≥ target, discharge at SoC ≤ target, read from the gateway's last
poll), and releases when a newer command replaces it. What happens to a dispatch that a
restart interrupted is a separate setting; see below.

**The Modbus client starts off on a new install.** Turn it on under **Settings → Integrations →
Modbus client (this bridge)**. Until then Battery Control and the Scheduler say why force is
unavailable (*"This bridge's Modbus client is off"*) rather than hiding it. Switching it
off affects this bridge only: the aGate's Modbus TCP Server, and other clients of it, are
unaffected. An install that already had gateways before 0.5.9 keeps it on.

**`POST /api/dispatch`** is a separate API route for scripts. It hands the force to an
installed **Modbus Bridge** over its REST API, with credentials that have its `control`
capability, and that bridge's own watchdog runs it. Without a Modbus Bridge it returns
501: the `franklinwh-modbus` library on its own has no watchdog, so it is not used to
dispatch. Battery Control and the Scheduler do not depend on the Modbus Bridge.

`GET /api/capabilities` lists `force_charge_discharge` under **cloud**, keyed to the
FranklinWH cloud sign-in. That flag describes the cloud API; it is not the route Battery
Control or the Scheduler take, and it doesn't gate them.

### Modbus extensions (registers 17022–17027)

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">From 0.5.90</span>
**Control → Modbus extensions** sends Force Charge and Force Discharge through the battery
dispatch registers 17022–17027, using franklinwh-modbus's `backend='17000'` (#1167).
**FranklinWH does not document these registers.** The source is franklinwh-modbus
`docs/BATTERY_DISPATCH_17000.md` and its `firmware_quirks.json` behaviour
`disp_battery_dispatch`. There they are measured on V12R02B60D00 (2026-11-25) and
V12R02B65D00 (2026-12-04), at one site with one aPower. On those firmware versions,
Model 704 refuses a charge (franklinwh-modbus #92), so this is the only charge path found.

- **Which aGates offer it:** firmware V12R02B60D00 or newer, comparing V, R, B and D as
  numbers. The floor is the lowest firmware the library records. The bridge keeps no list
  of its own. Firmware that hasn't been read yet gets no sub-tab.
- **Power** is sent in watts. A percentage is converted to watts of the rating first, as on
  SunSpec.
- **The aGate stops at the target, and holds.** The Target SoC is written to the aGate
  (17027). With none set, the library's default applies: maximum SoC for a charge, reserve
  plus a margin for a discharge. The target must be beyond the current SoC, or the library
  refuses the command. The **Duration** is written as the aGate's own timeout. With no
  Duration, the aGate ends the force after 10 minutes (the library's default). The longest
  timeout is 24 hours. The bridge's watchdog runs to the same end, as on SunSpec, and
  releases the force at the Target SoC.
  <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">From 0.5.92</span>
  Measured on the reference aGate (V12R02B65D00, one run, 2026-12-14), with the bridge
  stopped: the aGate stopped charging at exactly the target (89.0 %). It then held the
  battery at about 0 W, with the dispatch still on (17022 = 1), until the device timeout,
  and only then went back to the Operating mode. So if this bridge is not running when the
  target is reached, the battery sits idle until the Duration ends. Earlier text said the
  aGate ends the force at the target; it doesn't.
- **Every write is read back.** If the read-back does not match, the library releases the
  dispatch and the command fails. **Release** clears both paths, and is reported as done only
  when WSetEna and 17022 both read off.
- **Not offered on this path:** Force Standby (0 W here releases the dispatch rather than
  holding the battery; it is on Modbus SunSpec). It is also refused while **Smart Energy
  Dispatch** is the Operating mode: over Modbus that mode reads as Self-Consumption
  (franklinwh-modbus #164), so switch it off first.
- **After a bridge restart,** a force sent this way is released if its time has ended, or
  its auto-release is re-armed. It is never re-sent, even with the `resume` policy, because
  the aGate keeps running it until its own timeout.
- **API:** `POST /api/battery/command` with `{"slug": "battery_command", "value": "Force
  Charge", "backend": "17000"}`. The default backend is `sunspec`. The Scheduler, Home
  Assistant and notifications use SunSpec.

### Registers

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">From 0.5.90</span>
Under the Battery Control card on both Modbus sub-tabs, **Registers** shows what the aGate
holds for that path, raw and decoded (#1209). It helps when a force does not do what you
expected.

- **Modbus SunSpec:** Model 704 WSetEna, WSetMod, WSet, WSetPct and WSetRvrtRem.
- **Modbus extensions:** 17022–17027 (enable, mode, power, device timeout, target SoC),
  17010 battery power, 17013 battery SoC, 17014 battery state, and 15016 operating status.
- **Solar, on both:** <span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">From 0.5.91</span>
  15502 total solar power, and 15503–15505 (proximal, remote 1 and 2) when they read
  above zero. Solar changes what a force does at the grid.
- **When it reads:** once when you open the section, on **Refresh**, and when you change
  gateway or sub-tab. It is never polled, so it does not hold the Modbus TCP Server
  (aGate :502). <span class="fwh-pill fwh-pill--version">0.5.90</span> re-read it every 10 s
  while open (#1213). A read that waits more than 45 s gives up and says why. It reads only, and is
  refused, with the reason, while the Modbus client (this bridge) is off or paused.
- **Names and decoding** come from franklinwh-modbus. FranklinWH documents none of the
  extension registers. Values the library marks as inferred say so, such as 15016 = 6
  "Dispatch (inferred)".
- **What to expect after the device timeout:** 17022 goes to 0 and 17023–17027 keep the
  last command. This was read on V12R02B65D00, one site, 2026-12-14. A Release from the
  bridge puts the whole block back at rest.
- **API:** `GET /api/battery/registers?backend=sunspec|17000` returns
  `{"ok", "backend", "read_at", "rows": [{"addr", "name", "raw", "value"}]}`, or
  `{"ok": false, "reason"}`.

### Stopping a force

![A scheduled force runs for its window and auto-releases at the end](../images/control/07-stopping-a-force.png)

The **Release** button appears in the top bar on every tab while a dispatch is running.
A scheduled force also auto-releases at the end of its window. The window's closing edge
sends a release only if that schedule still holds the force: not if it never fired, or if
another schedule or Battery Control has replaced its force since.

### After a bridge restart mid-dispatch

![Settings → Automation → Battery dispatch: the interrupted-dispatch policy](../images/control/08-after-restart-mid-dispatch-1280.png)

Controlled by `dispatch_interrupt_policy`, which defaults to **`release`**: on boot, and
only when the Modbus path is actually available, the bridge reconciles dispatches the
database still marks active. `release` releases a force whose window has ended, and re-arms
the auto-release for one whose window is still open. It acts only on a force this bridge
recorded and never released, so another Modbus client's force is left alone. `notify`
alerts you **without touching the battery**. The other settings are `none` and `resume`.
A policy you saved before `release` became the default is kept.

A Modbus extensions force may already have been ended by the aGate's own timeout, which
clears 17022 and leaves 17023–17027 holding the last command. The bridge reads 17022
before it reports one whose window has ended. Its message then says the force was still on,
that the aGate's timeout had already ended it, or that this could not be read. The Release is sent in every
case, because it puts the block back at rest. *From 0.5.93.*

The reconcile is why a persisted dispatch row exists at all: both a widget force and a
scheduled one are written to the database when they start, with their direction, power,
power mode, target SoC and window end, so a restart mid-window has something to reconcile
against rather than guessing.

---

## Grid & Inverter limits are unverified

![The Grid & Inverter tab](../images/control/09-grid-inverter-unverified-1280.png)

The **Grid & Inverter** tab writes the `1701` grid power-plane fields (import/export
enables, soft and hard limits). The code marks this write **UNVERIFIED** and says so in
the endpoint's own documentation: it is a full-block read-modify-write with a
self-verifying read-back, `dry_run` previews the exact frame, and a real write needs
`confirm`. When cloud credentials exist the response also returns the cloud's global caps
as an independent witness.

What is known, from one site (aGate X-01-AU): with Debug Mode on, on firmware
V12R02B60D00, the write is stored and reads back. With Debug Mode off, earlier firmware
acknowledged it but did not store it. Whether the aGate enforces a stored limit is not yet
tested. The limits are in watts in `1701`; the tab shows and takes them in kW.

Treat it accordingly. The read-back is the only safety net, and the boolean fields in
that block can stop export or discharge.

---

## There is no read-only mode today

As of 0.5.2 there is no read-only mode: `allow_writes` does nothing (see
[the first gate](#1-allow_writes-no-longer-blocks-writes)).

What decides who can change the gateway is **Security** (from 0.5.32): with it on, each
account's role does, and a **viewer** account, or a read-only Home Assistant user, can only
look. With it off (an upgraded install keeps it off), anyone who can open the UI or reach
the HTTP API from a trusted network can change the gateway, within the `confirm` and
provider gates above. See [Security and access](security/index.md).

If you are setting the bridge up for the first time, or pointing it at a system you do
not own, leave the Modbus client (this bridge) off and do not enter cloud credentials.
