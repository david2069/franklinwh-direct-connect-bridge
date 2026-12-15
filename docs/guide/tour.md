# Tour of the UI

[Back to the guide index](index.md)

---

## First run: the setup wizard

![The setup wizard's first step: Connect my FranklinWH aGate, Explore with a mock gateway, or I'll set it up myself (mock bridge)](../images/tour/01-first-run-wizard-1280.png)
![The first step on a phone (mock bridge)](../images/tour/01-first-run-wizard-390.png){ width="260" }

The first time you open a bridge with nothing configured, a modal walks you through the
essentials. It waits for the legal disclaimer, and you can close it at any point — closing
records "skipped", which stops the prompt and disables nothing.

1. **What would you like to do?** — **Connect my FranklinWH aGate**, **Explore with a mock
   gateway**, or **I'll set it up myself**.
2. **How much hardware** — how many aGates and aPowers you have. Both default to 1. This is
   what the bridge expects to find; it changes nothing on your system, and the Setup page
   later reports what was found against what you declared.
3. **Where the site is** — one timezone for the whole site, defaulting to your browser's.
   Schedules run on the site's clock, not the container's. Mock gateways are created on
   this clock; a real aGate's clock is set on the device, and Setup names any gateway whose
   offset differs rather than pretending to correct it.
4. **Find it** — **Search** scans the **Subnet(s) to search** for aGates on the Direct
   Connect port (TCP 9000, where every aGate listens), or you enter the address. The
   **Ports** box takes a port, list or range to find emulators; a gateway on any other port
   is labelled **Emulator**.
   On the mock path, one mock per declared aGate is created, numbered, each with the aPower
   count you gave.
5. **Confirm** — what the gateway reports, one line per fact (gateway model, batteries,
   grid, modes, solar, generator, Smart Circuits, V2L) marked **Confirmed** or **To check**.
   Tap a line to see where it was read from and confirm it; one line is open at a time.
   Anything wrong is correctable in Settings.

Everything optional — Home Assistant, notifications, tariffs — is deferred and says so.

### The setup list

When those steps are done, the wizard opens on a **setup list**: everything else worth
setting up, each marked **Done** or **To do**. Reopening the wizard on a bridge that already
has a gateway (Settings → Setup → **Run the wizard**, or the dashboard banner) goes straight
to it, and closing it is not declining setup.

![The setup list: Automatic, Mock and Custom, then the Essentials and Advanced tasks (mock bridge)](../images/tour/09-setup-list-1280.png)
![The setup list on a phone (mock bridge)](../images/tour/09-setup-list-390.png){ width="260" }

Three cards head the list (#741):

- **Automatic** runs the guided path for one aGate and its aPower. A step that is already
  done is passed over, and every question has a **Skip**:
  1. **Where the site is**, if the timezone is not set yet.
  2. **Find it**: Discover, or enter the address (passed over when an aGate is connected).
  3. **Confirm** what the aGate reports.
  4. **Link Home Assistant**: its address and a long-lived access token, with **Test** and
     **Save**. It is asked early so the bridge can check Home Assistant before publishing.
  5. **Existing Home Assistant entities**: see
     [below](#existing-home-assistant-entities). Always shown; it changes nothing by itself.
  6. **FranklinWH cloud** sign-in.
  7. **Modbus client** (this bridge): where it reaches the aGate's Modbus TCP Server. It
     shows *Modbus client (this bridge): On / Off* with a separate **Turn on / Turn off**,
     and *Modbus TCP Server (aGate :502): On / Off* from the aGate's own SunSpec Modbus
     setting (read over Direct Connect, never by opening :502), or *Unknown until Test*
     (#843). When the Modbus Bridge already publishes this aGate, it warns that two Modbus
     writers can work against each other; skip it unless the other one's writes are off.
  8. **Publish to Home Assistant** (MQTT). When another integration already publishes this
     aGate, **No** is suggested, so the same battery is not shown twice.
  9. **Summary**: each part marked **Done** or **Skipped**, and **Custom setup** for the
     rest. More aPowers than one are all read through the aGate; more than one aGate found
     is said, and the others are added from Custom.
- **Mock** runs the mock path: a simulated gateway to look around, never published to Home
  Assistant.
- **Custom** (advanced) is the list itself: set up each part yourself.

- **Essentials**: Connect to FranklinWH Cloud · Publish to Home Assistant (MQTT) · Connect
  to Home Assistant · Electricity utility, pricing & billing · Default operating mode ·
  Automatic scheduling.
- **Advanced**: HA notifications & devices · Security · User & API accounts · System View ·
  Energy planning (HEMS) · Connect to FranklinWH Gateway Emulator · Modbus TCP · Existing
  Home Assistant entities.

**Set up** answers it in the wizard (the cloud sign-in, publishing, the default mode,
Energy planning (HEMS), the Gateway Emulator, Modbus TCP and the existing Home Assistant
entities; see [HEMS → Getting started](hems/getting-started.md)),
then **Done** brings you back to the list. **Open** takes you to the Settings card, tab or
overlay that already does it. **Start again from the first steps** re-runs the steps above.

**Connect to FranklinWH Gateway Emulator** adds an emulator as a gateway: its address and
Direct Connect port (the bridge's `fwh_port` to start with). **Modbus TCP** turns this
bridge's Modbus client on or off and sets where it connects: blank uses the active
gateway's address with the Modbus TCP Server port (`modbus_port`, or a port typed here). A
gateway added as `address:port` uses that port for Direct Connect only; its Modbus TCP
Server is still reached on the Modbus port. **Test** connects to it now.

Every change made here, and every Test, writes a line to **Logs** and a row to the
**Audit trail** (Logs → Audit trail), saying whether it worked. None of them needs a restart.

**Settings → Setup** is the same content, reachable for ever: every step reports whether it
is already satisfied, so a second pass shows current state rather than blank fields.
Below the install steps it lists everything worth setting up after install, as the wizard's
list does: **Essentials** (FranklinWH Cloud, MQTT, Home Assistant, utility and billing,
default mode, automatic scheduling) and **Advanced** (notifications, security, accounts,
System View, energy planning, emulator, Modbus TCP, existing entities). Each shows **Done** once set up; **Set up** / **Open** goes
straight to where it is set up, or opens that step of the wizard.

---

### Existing Home Assistant entities

Before anything is published, the bridge lists the FranklinWH entities Home Assistant
already has (#741), read from two places:

- **The MQTT broker**'s retained discovery messages: the broker publishing uses or, as a
  Home Assistant add-on, Home Assistant's own broker before publishing is on.
- **Home Assistant**, once it is linked: its FranklinWH MQTT devices on any broker, and
  entity ids ending in `_2` whose original still exists.

Each row says whose they are and what to do:

- **This bridge (removed gateways)**: entities left by a gateway that is gone. Home
  Assistant re-creates them on every restart. **Remove** clears exactly the count shown,
  after a second click to confirm. It needs publishing on; until then, use the MQTT tab later.
- **Another integration** (the Modbus Bridge, FWHAI, another Direct Connect bridge):
  reported only, never changed. When it publishes the same aGate, keep one, or turn off
  its publishing.
- **`_2` duplicates**: an older entity holds the name. Remove the old one in Home
  Assistant → Settings → Entities, then rename the `_2`.

Integrations that are not MQTT are not listed, except the one below.

### The FranklinWH integration (richo)

When Home Assistant has richo's FranklinWH integration (`franklin_wh`) loaded (set up and
running; a disabled integration is not loaded), the check says so, with how many entities
it has and when it last updated (for example "last updated 2 minutes ago"). The bridge
publishes its own entities, so while both run you have two sets. Turn it off when you're
ready: it is set up in YAML (version 2026.3.0 has no setup from the UI), so in
`configuration.yaml` remove, or comment out with `#`, its `platform: franklin_wh` entries
under `sensor:` and `switch:`, then restart Home Assistant. Its history stays; put the
entries back to turn it on again. The bridge never
takes over or changes that integration or its entities. **Keep both** hides the note for
good.

What the bridge adds over that integration (version 2026.3.0, which polls the FranklinWH
cloud and has whole-system power and energy sensors and Smart Circuit switches):

- Reads the aGate on your own network; the FranklinWH cloud is optional.
- Operating mode, reserve and battery dispatch controls in Home Assistant.
- The scheduler, with actionable notifications on your phone.
- Alerts when the aGate can't be reached, its data stops, or a command or schedule fails.
- Each aPower's charge, health and state in the bridge.

## Getting around

![Customise → Navbar: show, hide and reorder tabs](../images/tour/03-getting-around-1280.png)
![Customise → Navbar on a phone](../images/tour/03-getting-around-390.png){ width="260" }

The bridge has one navigation registry and renders it two ways. On a wide screen you get
the **sidebar**; below roughly 768 px you get a **bottom bar** that fits as many tabs as
the width allows (about one per 64 px, minimum four) and puts the rest under **More**.
Both show the same tabs in the same order — they are generated from the same list, so
they cannot drift apart.

You can change all of this:

- **Settings → General → Display → Navigation** — `Auto (by screen width)`, `Sidebar only
  (no bottom bar)`, or `Bottom bar only`.
- **Topbar cog → Customise → Navbar** — show/hide tabs and reorder them (see
  [Customise](#customise) below). **Dashboard** is pinned
  first everywhere and cannot be hidden; **Settings** cannot be hidden either and is
  hoisted to second place in the sidebar (in the bottom bar it floats, because bar slots
  are scarce). A tab you hide is still reachable under **More**.
- Clicking the logo collapses the sidebar to an icon rail with hover labels.
- **Groups in the sidebar.** Dashboard, Settings, Scheduler, Network, Solar and Control
  have a ▸ that opens their parts, each one click away:
    - **Dashboard**: System view.
    - **Settings**: Setup, General, Gateways, Automation, Billing & Utilities, Location &
      Prices, Integrations, Admin.
    - **Scheduler**: Schedules, Timeline, History, FranklinWH TOU.
    - **Network**: Overview, Interfaces, Cloud.
    - **Solar**: Overview, Inputs, Relays & limits.
    - **Control**: Operating mode, Reserve SoC, Battery Control, Gateway (only with Advanced tools on), Off-grid (jumps to that card).

  The page you open opens its own group; ▾ closes it again. Open groups are remembered in
  this browser. With the sidebar collapsed, hovering a group lists its parts. The bottom
  bar on a phone is unchanged.
- **Settings → General → Display → Start page**: `Dashboard`, or `System view` over it. It is the
  same preference as **Start on System view** in System view's Options, and takes effect
  the next time the page loads.

Preferences are stored in your browser (`localStorage`), so they are per-device and not
shared between phone and desktop.


### Customise

**Topbar cog → Customise top bar, navbar and cards…** opens one dialog with three tabs:
**Top bar**, **Navbar** and **Dashboard cards** (#585). The Dashboard's **Cards** button
opens it on **Dashboard cards**. Each row has:

- a **drag handle** (≡): drag the row to its new place, with a mouse or a finger;
- **up / down arrows**, to move it one place (also from the keyboard);
- a **switch** to show or hide it.

Changes are saved as you make them. **Undo** steps back one change at a time, and
**Reset** puts the tab you're on back to its defaults. **Done** closes it. Theme and
accent stay in the cog.

## The top bar

![The top bar with the gateway selector open on a bridge with two mock gateways (mock bridge)](../images/tour/04-the-top-bar-1280.png)
![The top bar on a phone, gateway selector open (mock bridge)](../images/tour/04-the-top-bar-390.png){ width="260" }

Everything here except the connection chip and the cog can be turned on or off, and
reordered, from **Topbar cog → Customise → Top bar** (Centre indicators / Right buttons).

| Item | What it tells you |
|---|---|
| **Gateway selector** | The active gateway: the one every tab shows and controls. Always shown, even with one gateway. Pick another gateway here, or **All gateways…** for every gateway at a glance (see [Multi-gateway](multi-gateway.md)). |
| **Connection** | The active gateway's link: **Starting up**, **Online**, **Reconnecting**, **Offline** or **Paused**. Hover for each connection; click for the Status dialog. See [Connection and Status](#connection-and-status). |
| **Clock** | The gateway's time with its zone (`23:48 AEDT`) and, when your browser is in another zone, yours too (`your time 01:48 NZDT`). Before the gateway has said its zone: your time only, said as such. Charts' time axes say the same zone, as `Time (AEDT)`. |
| **Operating mode** | The active mode. Tap to switch. <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.81</span> The bridge reads it from the aGate every 5 minutes, straight after a change the bridge makes, and after a drop-out. If a read fails it keeps the last mode and shows its age, e.g. **Self-Consumption · 7 min**. <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.86</span> The menu lists the aGate's own modes, in the FranklinWH app's order, as Control and Home Assistant do. **Smart Energy Dispatch** can be picked when the FranklinWH Cloud API is signed in for the gateway: the switch goes through the cloud (#1145). Without it, it's listed with *Needs the FranklinWH Cloud API: Direct Connect has no way to switch to it.* It's marked when active. Until the first mode list is read, the menu says *Waiting for the aGate's mode list.* |
| **OFF-GRID** | Islanded. Distinguishes `OFF-GRID · OUTAGE` (the grid went) from `OFF-GRID · SIMULATED` (someone asked for it). Tap it for the Off-grid dialog: why, how long, time left, and Reconnect. |
| **Alerts** | The badge counts open alerts; a grid outage is one (`OFF_GRID_OUTAGE`), an off-grid you requested is not. Tap it for **Open alerts**, which ends with **Recent notifications**: what was sent in the last 24 hours, not counted in the badge. See [Alerts](ha-setup-and-notifications.md#alerts). |
| **FORCE** | This bridge is holding a force (Battery force or a schedule). <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">From 0.5.91</span> It names the path, **FORCE · SunSpec** (Model 704 WSet) or **FORCE · Extensions** (registers 17022–17027), and tapping it opens the Release confirmation for that force. <span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">From 0.5.92</span> A force **another controller** set in the aGate's registers shows the same way, with "sent by another controller" in the hover text. The bridge finds it with one short read through the Modbus client (this bridge), at most once a minute and only while Direct Connect reports programme 9, which a force and a VPP both show. Without the Modbus client it stays **VPP**. |
| **VPP** | Another remote controller has the aGate: its programme id (1707) is 9 and this bridge holds no force. With the Cloud API the tooltip also names the programme. |
| **DEBUG MODE** | Run status 8. |
| **Run status / SoC / latency** | Charging / discharging / standby, state of charge, round-trip time to the aGate. While the aGate is offline, the run status reads **Unknown (offline)** and the SoC is greyed; hover for when it was last read. |
| **Cards** | On the Dashboard only: opens Customise on **Dashboard cards**. |
| **System view** | Opens the System view page (below). |
| **`</>`** | Raw-key toggle — reveals the underlying `cmdType` behind each displayed value. |
| **Release** | Appears *only while a force dispatch is active*, on every tab, so you can stop it from anywhere (unless you switched it off under **Customise → Top bar**). |
| **Signed-in user** | Who is signed in. Click it for the role and **Sign out**. Shown only when someone is signed in: Security on, or Home Assistant's sidebar (which shows the HA user, without Sign out). |
| **Refresh · theme · cog** | Re-poll, light/dark, and the cog: theme, accent and **Customise**. |

### Connection and Status

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.75</span>

![The connection chip reading Reconnecting in the top bar (mock bridge, state simulated)](../images/tour/11-connection-pill-1280.png)
![The connection chip on a phone, reading Reconnecting (mock bridge, state simulated)](../images/tour/11-connection-pill-390.png){ width="260" }

The connection chip is always shown and can't be moved. It names the active gateway's link,
as the bridge works it out from its own polls (`link_state` in `GET /api/status`):

| Chip | Colour | When |
|---|---|---|
| **Starting up** | Amber | The bridge has just started and has no good reading yet, or the aGate is answering with all zeros (its start-up frame, after a reboot or reconnect). |
| **Online** | Green | The last poll read the aGate. With the link it's using <span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">From 0.5.89</span>: **Online · Wi-Fi**, **Online · Ethernet** or **Online · 4G**, from the aGate's own report. While a Wi-Fi change is still being checked it reads **Online · Wi-Fi · joining**. <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">From 0.5.91</span> The Wi-Fi network's name is in the pill's hover text and in the Status dialog's aGate row, not in the pill: a name can be long. |
| **Reconnecting** | Amber | Polls are failing after a good one, but fewer than 3 in a row. |
| **Offline** | Red | 3 failed polls in a row (the link is down), or the gateway was stopped because its aGate isn't the one it was set up with. The Dashboard keeps the last readings, greyed, with when they were read. |
| **Paused** | Amber | The gateway is disabled in Settings → Gateways, so nothing polls it. |

**Hover** the chip (on a computer) for one line per connection: the aGate (state, round-trip
time and last good poll), the aGate's active transport (Wi-Fi, 4G or Ethernet, from its own
report), Direct Connect, the Modbus client (this bridge), the Cloud API, MQTT and Home
Assistant, each with when it was last OK where the bridge knows. Times are the gateway's.

**Click** (or tap) the chip for the **Status** dialog: the same rows with detail, and an
**Open** button on each that goes to the page that holds it: Network → Overview (aGate,
Direct Connect), Network → Interfaces (active transport), Control → Battery Control (Modbus
client), Settings → Integrations → FranklinWH Cloud API, MQTT and Home Assistant.

![The Status dialog on a mock bridge](../images/tour/12-status-dialog-1280.png)
![The Status dialog on a phone (mock bridge)](../images/tour/12-status-dialog-390.png){ width="260" }

The dialog only shows what the bridge already has (`GET /api/status/connections`): opening
it sends nothing to the aGate, the broker, Home Assistant or the cloud. Network's probes
still run only from the Network tab.

#### "Session ended"

<span class="fwh-pill fwh-pill--fixed">Fixed</span> <span class="fwh-pill fwh-pill--version">0.5.76</span>

When the bridge's page can't reach the bridge it shows **Connection Lost — Reconnecting** and
retries. An answer of HTTP 401 is different: the bridge is fine, but this browser's session
ended, and retrying can't bring it back. After two 401s in a row the page stops retrying,
the bar turns amber and reads **Session ended**, and the System Status dialog says why, with
one button:

| Where you opened the bridge | Why the session ended | Press |
|---|---|---|
| Home Assistant sidebar (add-on) | Home Assistant's session for the app lapses 15 minutes after the last request. The page stops polling while its tab is in the background, so a tab or device left asleep comes back to a 401. | **Reload**: reloads the Home Assistant page, which starts a new session. |
| The add-on's page opened in its own tab | As above, and nothing in that tab can start a new session. | Open the app from the Home Assistant sidebar, then reload the tab. |
| The HTTPS port with Security on | Your sign-in ended. | **Sign in**: the sign-in page, then back to where you were. |

In the Home Assistant sidebar, if the page comes back from the background and the session has
already ended, it reloads the Home Assistant page by itself, at most once a minute.
**Dismiss** closes the dialog and leaves the page as it is.

**System view** <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.79</span>
(its top-bar button, System view in the sidebar, Dashboard ▸ System view, or **More** on a phone)
is a page under Dashboard, like the other pages: the sidebar and the phone's bottom bar stay,
Back leaves it, and `#system` at the end of the bridge's address opens it. **Full screen**
(top right; the ⛶ icon on a phone) fills the whole window with the diagram, as it opened
before 0.5.79, for a wall tablet; **Exit full screen** or Esc returns to the page. It draws a
picture of the site: grid, aGate,
home, solar, batteries and circuits, with the power flowing between them. **Options** is a
drop-down over the diagram (zoom, Customise diagram, the switches below and Start on System
view); a click outside it or Esc closes it. Five extras each have their own switch, off until
you turn them on and remembered in that browser: **Voltage & frequency** under the grid, **Today's energy** in kWh under each
picture (grid in and out, solar, home, battery charged and discharged), **Power on wires**
(the kW on each wire, with an arrow the way it goes), **Alarms** (a count on the device;
tap it to list them) and **Solar forecast & actual**. That last one is a box on the diagram's
left (above it on a phone) with today's solar forecast, the actual so far and what the
forecast says is still to come, with a bar of actual against forecast. The forecast is the
Solar tab's, for the gateway's site; without a site location and PV size there is no box.

**Zoom:** − / Fit / + under Options, pinch, or Ctrl+wheel. A site's diagram on a phone opens
as wide as the screen and scrolls down; **Fit** (or − from there) shows all of it, and +
goes back to full width.

**Smart circuits** is the other way round: shown until you switch it off, and the diagram is
laid out again without them.

Smart circuits show the names saved on the aGate (set in the FranklinWH app), as the Smart
Circuits tab does. **Options → Customise diagram** changes a name or picks a picture for
the diagram only; with several gateways, its **Gateway** picker shows one gateway at a time,
starting on the one shown.

**Several aPowers on one gateway** are one battery, labelled *Batteries ×4* (the count the
aGate reports), with the aGate's charge and power. Hover over it (or tap it) for each aPower
on its own line: aP1, aP2 … with its charge, current and BMS state, as on the Battery tab;
its details add each one's state of health. The bridge reads each aPower once a minute
(#703).

**A site with several gateways** is one diagram. Gateways whose meters belong to the same
site (Billing & Utilities → Plans & meters; see `docs/guide/multi-gateway.md`) are drawn
together: the grid and the site's service meter on the left, then one row per aGate with
its batteries, solar, smart circuits and home. The gateway chosen in the top-bar picker is
highlighted; tap another aGate to choose that gateway instead. A gateway alone on its site,
or with no meter, is drawn on its own as before.

**Alarms** come from four places, each shown only once it has been read:

- **The FranklinWH app's active alarms**, when the bridge is signed in to the FranklinWH
  cloud: read with the cloud status pass (every 5 minutes) and shown on the aGate as a
  count ("2 active alarms in the FranklinWH app"); open the app for what they are.
- **An aPower's alarm level**: each aPower reports one with its cell readings; anything but
  0 shows on that battery ("aPower 2: alarm level 3"). Read every 5 minutes.
- **The aGate's event log**: only how many events it holds can be read locally, so more
  than none shows on the aGate as a count. Read every 15 minutes.
- **The bridge's own alerts that matter now**, on the aGate: a condition still active
  ("aGate unreachable (since 15 Nov 14:34)") and an event not yet acknowledged ("Command
  refused (15 Nov 09:02)"). A condition that has cleared stays in the alert list until it is
  acknowledged, but isn't shown on the diagram, which is the system now.

## The tabs

![The Dashboard tab with the sidebar listing every tab](../images/tour/05-the-tabs.png)

Nineteen tabs, from the registry in `static/js/app.js`. Three of them show only when they
apply: **Solar** (when the gateway has solar), **Prices** (once a price is known) and
**Device** (with **Advanced tools** on). Three entries in the sidebar are not tabs at all:
**Terminal** (with Advanced tools on) opens a console drawer, **Docs** opens this site's
home page and **User Guide** opens this guide.

| Tab | For |
|---|---|
| **Dashboard** | The at-a-glance view, built from ten cards you can individually hide and reorder: State of Charge, Power Flow (each source with what it is doing — Charging, Exporting — and a **Now / Today** toggle for today's kWh), Battery, Energy, Energy Flow (the Sankey), Operating Mode (the modes in the FranklinWH app's order, with the per-mode reserves and a **Set** button), Diagnostics, Solar Forecast, Power History and Live Points. Diagnostics says whose each value is: **Modbus client (this bridge)** leads with this bridge's Modbus client On / Off, then the aGate's :502 as this bridge last reached it (Up / Down / Not probed) and ping; **Modbus TCP Server (aGate setting)** is the aGate's own setting. One never implies the other. While the aGate is offline, the State of Charge, Power Flow and Battery cards keep the last values read, greyed, with **Last reading HH:MM (N min ago)**, and the battery state reads **Unknown (offline)**. Cards fit their width: when a card is narrow (three across from a 1024 px window with the sidebar open), State of Charge puts its values under the ring and Energy goes to one column, so nothing is cut off; on a phone the cards stack one per row. |
| **Battery** | Per-aPower BMS detail — cell voltages, temperatures, pack SoC/SoH, electrical and state readings. **Record** on the live trend keeps it on the bridge from then on (at least every 5 s, up to a day, or until Stop). **Recording** starts a recording by hand, and **Scheduled recordings** start one at a time of day on the days you tick, on the site's clock. **Charts** lists the recordings and charts cells over time; the list folds away (on a phone, once you pick one) so the chart has the width, and on a phone what to chart (Voltage, Temperature, Comparison; All cells, Average, Median) is a drop-down. A read the aGate takes over a minute to answer says so, with **Try again**; it says it is showing the last good reading only when there is one. A failed read (the aGate dropped off) doesn't use up a planned sample, so a recording carries on once the aGate is back; it gives up after an hour with no good read. Each recording shows why it ended (completed, stopped by whom, or the aGate unreachable), and the Logs show who started and stopped it. |
| **Solar** | Solar production detail, in three sub-tabs: Overview, Inputs, and Relays & limits (see [Solar tab](energy-and-costs.md#solar-tab)). On Overview, the Solar export value card when exporting is allowed and a feed-in price is known, and under the live figures the Solar Forecast card, the same as the Dashboard's (see [History and costs](energy-and-costs.md)). Hidden, with the Dashboard's Solar Forecast card, when there is no solar: the gateway reports no AC PV ports and no remote solar, or **System Setup** says none (DC solar is set there). Until the gateway has been read it stays. |
| **Smart Circuits** | The aGate's controllable circuits: state now, and on/off control. |
| **Generator** | Generator status, metrics and configuration. Always there, as in the FranklinWH app; its metrics show only when the generator feature is on, so a site without one doesn't show a permanent 0 W. See [Generator](generator.md). |
| **Analytics** | Longer-horizon charts from the bridge's own SQLite history. |
| **Billing & Utilities** | Billing: setup steps, this period so far, the bill's lines, closed periods, and your sites, meters, retailers and tariffs (Plans & meters). See [Billing & Utilities](energy-and-costs.md#billing-utilities). |
| **Prices** | The price now, today and tomorrow, with the cheapest and dearest times and the forecast, from your billing plan, else the FranklinWH TOU rates, else the Dynamic tariff source. Shown only once a price is known. |
| **Smart Dispatch** | A 24-hour battery plan for your target and your utility's limits, with the action now and why. On a **Dynamic (live)** plan it is priced from the live prices. **Create schedules** adds the plan to the Scheduler as one-off tasks, and **Auto** can do it every hour (Shadow first); the tab itself never controls the battery. See [Smart Dispatch](hems/smart-dispatch.md). |
| **Scheduler** | Time-based automation. See [Scheduler](scheduler/index.md). |
| **Control** | Everything you can *do* to the selected gateway, in one place. Its audit trail is under Logs. See [Control](control.md). |
| **Grid & Inverter** | The grid power-plane limits (import/export enables, soft and hard limits). Advanced, and the write is **unverified** — see [Control](control.md). |
| **Home Assistant** | Three views: **Instances** (add, edit, disable and remove the Home Assistants the bridge talks to, with their notification devices), **Browse entities** (which HA entities to expose to the scheduler) and **Published by bridge**; plus a **Dashboard card** YAML generator. In the sidebar it opens into **Instances**, **Browse entities**, **Published by bridge** and **Dashboard card**: [In the sidebar](home-assistant.md#in-the-sidebar). |
| **MQTT** | What the bridge publishes, which entity groups are enabled, and the **MQTT actions** menu: Detect broker, Scan conflicts (other FranklinWH publishers on the same broker), Republish, Unpublish and **QoS**, each in a dialog that says what it does and shows the result. The broker itself, including TLS, is set under **Settings → Integrations → MQTT**. |
| **Network** | The connection picture end to end, in four sub-tabs (also under **Network** in the sidebar). **Overview**: the **Topology** diagram and one **Status** card. Topology names each link by its protocol (Direct Connect, Modbus TCP Server, AWS IoT, Cloud API, MQTT, Web UI) and colours it by state: green connected, red set up but not connected, orange connection lost (it was connected earlier), grey and dashed not configured or not measured. A box for MQTT, Home Assistant or the Cloud API that isn't set up says **[Not configured]**, and the "published" count shows only while MQTT is connected. The bridge's box is **Direct Connect Bridge (this integration)**, with its real web UI address. Home Assistant has one arrow per direction: the bridge sends it notifications and service calls (REST), and receives button taps over a WebSocket the bridge opens; on the add-on this goes via the Supervisor, standalone over the network. The Modbus TCP Server link shows the Modbus client's (this bridge) last real connection (green only if it succeeded since the aGate's link last came up; grey and dashed "unknown · last OK HH:MM" when older or while the link is down; the bridge never probes it). **Status** has Router / LAN, Internet, FranklinWH cloud (AWS IoT), Ping, Direct Connect and Modbus TCP Server in one row of dots. FranklinWH cloud (AWS IoT) follows the aGate's interface report (1118), which reads connected while the cloud works; the aGate's other status report (1114) has read 0 at the same moment, so on its own it shows *unknown*, not *not connected* (#981). The page names the aGate it shows. **Interfaces**: the aGate's Wi-Fi, Ethernet and 4G with signal and write safety; the **Latency test** (**Ping aGate** sends 5 Direct Connect round-trips; **Watch** pings once a second until **Stop**, stopping by itself after 15 minutes or when you leave the page, one run per gateway at a time, with running min / avg / max / loss and each drop-out's start and length); **Drop-outs in the last 24 h** from the bridge's own polls (after 3 failed polls in a row), with their length and error, sending nothing extra to the aGate; and **Link history** (missed polls, consecutive failures, outages), with at its top "On 4G since HH:MM (N min)" while the aGate is on 4G, **This site uses 4G only** (no 4G alerts; 4G down is critical; suggested, never set, when Wi-Fi is off or down and there's no Ethernet) and the still-on-4G alert's threshold (default 30 min). **Gateway to cloud** <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.79</span> (was **Wi-Fi**): the link the aGate is using (aGate → Wi-Fi, Ethernet or 4G → Internet, a tick or cross for each side), Ethernet, Wi-Fi and 4G in the same four states as the Topology, and the saved network; admins can reconnect it or choose another network over your LAN, and **Reconnect automatically** retries while it is still on 4G, with back-off (see [Getting the aGate back on Wi-Fi](ha-setup-and-notifications.md#getting-the-agate-back-on-wi-fi)). **Cloud info** (was **Cloud**): **Gateway IoT service** (the aGate's telemetry uplink to the FranklinWH cloud, AWS IoT) and **FranklinWH Cloud API** (FleetView: the CloudFront edge the bridge's cloud calls reach) (per period: Today, 7 days, 30 days or all kept; the PoP each request went to, how long it stayed on each, the cloud calls by HTTP verb, and errors and retries by type; **Map** shows each PoP at its city, with online map tiles from OpenStreetMap; your browser sends them this page's address, as OpenStreetMap's tile usage policy requires). None of it touches the Modbus TCP Server. Labels name the protocol, not a port, because ports can be changed; the legend under the topology gives each one's port. The first place to look when something feels slow. |
| **Device** | Device identity and raw readings — model, firmware, serial — and a browser for individual `cmdType` reads. An advanced tool: shown only with **Advanced tools** on (Settings → Admin; off by default). Its Readings open expanded. Its **Raw command console** lists every known `cmdType` with its name and whether it reads, writes, or is a dangerous write; type a code or a name to find one. |
| **Health** | <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.82</span> Sub-tabs, listed under Health in the sidebar and remembered: **Overview** (the daily report summary and Connection), **Reports** (daily and weekly), **Connection** (Connection, Link & load and Connections to the aGate) and, with Advanced tools on, **Firmware**. Earlier: **Overview**: the **Daily report** (07:00 each day, green, amber or red with the reason) and the **Weekly battery report** (Mondays 07:00), each with a timeline you can click (see [Health reports](health-report.md)), then a per-gateway **Connection** panel: host, online/offline, round-trip latency, **Modbus TCP Server** as Up / Down / **Not probed** (from the Modbus client's last real connection; nothing probes the aGate's Modbus TCP Server to show it), ping, whether the host was rediscovered, MQTT, and writes. With **Advanced tools** on (Settings → Admin; off by default), a **Firmware** sub-tab shows firmware and serials as a tree: **aGate** (with the lists it reports, which aren't attributed to an aPower because their order isn't confirmed), then each **aPower** from its own reading. One aPower opens by itself; with several, each shows a one-line summary until opened. **CSV** and **JSON** export every value with its device and API name. **Connections to the aGate** <span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.80</span>: this bridge's own connections to the gateway's aGate (Direct Connect :9000, the Modbus TCP Server (aGate :502), the Health check's probe): open now, by the part that opened them (Poller, Web UI / API, BMS recording, Scheduler, System Setup, Wi-Fi reconnect, …), the longest open, the most open at once in the last hour and day, and how many opened in the last hour, with a line of the last hour. <span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.81</span> **Problems in the last hour**: failed attempts, timeouts, late replies discarded and re-logins. Recorded in the bridge as it opens them, including reconnects inside a read, <span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.82</span> **Direct Connect (:9000) and Modbus TCP (:502) side by side** (open now, most at once, opened, failed attempts, timeouts, late replies, re-logins, typical time open; "—" = not measured), **by part**, the web UI **by page request**, and **Drop-outs recorded (black box)**: the 15 minutes before each drop-out to its recovery, with the aGate's last network state, kept across restarts (last 20) and downloadable as JSON. <span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.83</span> Direct Connect sessions take turns, one at a time per aGate: **Waited for its turn**, **Longest wait** and **Gave up waiting** (after 30 s) show how much they queue. <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.87</span> When a poll's connection fails, the rest of that poll's reads are skipped rather than each retrying, and a failed read of the aGate's clock waits a minute before it is tried again, so an aGate that has stopped answering gets fewer connection attempts. The Modbus client (this bridge) makes one connection per operation, and its users take turns on each aGate: a force checks and sends on one connection. <span class="fwh-pill fwh-pill--fixed">Fixed</span> <span class="fwh-pill fwh-pill--version">0.5.93</span> Measured on the reference aGate, that was not so: each read inside an operation opened its own connection, 5 to 9 per operation. From 0.5.93 the reads share one connection, closed when the operation ends; an operation makes 3 connections in all, every one of them from the library's connect (its model scan). <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.94</span> One connection per operation (franklinwh-modbus 0.20.1), measured on the reference aGate. so nothing is opened to show it. Other clients (the FranklinWH app, another integration) aren't visible here. |
| **Logs** | Four sub-tabs: **Bridge log** (the bridge's own log, stored in SQLite: searchable, filterable by level and source, with a **Live** follow mode and an export), **Audit trail**, **Notifications** and **FranklinWH app messages**. Control actions, cloud calls and connection events all land here. |
| **Settings** | The configuration hub. Sub-tabs: **Setup**, **General**, **Gateways**, **Automation**, **Billing & Utilities**, **Location & Prices**, **Integrations**, **Admin**. |

### Terminal

![The Terminal drawer, shown once Advanced tools is on](../images/tour/06-terminal-1280.png)

A command console in the browser, for the bridge's CLI-style operations. It is behind the
**advanced tools** gate (Settings → **Admin**), which is **off by default** and remembered per browser; with the
gate off, the Terminal entry does not appear and the drawer cannot be opened. Commands
get an implicit `--host`, and anything that writes requires `--yes`.

### Logs

![Logs → Bridge log: the level tiles, filters and the newest lines (mock bridge)](../images/tour/10-logs-1280.png)
![Logs on a phone (mock bridge)](../images/tour/10-logs-390.png){ width="260" }

The **Logs** tab has four sub-tabs. **Bridge log** shows the bridge's own log lines, newest
first, in bridge-host time, and refreshes every 10 seconds. <span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.86</span> A day row (e.g. *Sunday, December 6, 2026*) goes before the first line and wherever the day changes, so lines either side of midnight don't read as one day. **Audit trail** lists every
consequential control (off-grid, reconnect, reboot, mode and Modbus changes, cloud sign-ins,
setup) with its source, detail and result; see [Control](control.md). <span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">From 0.5.89</span>
It also lists a person stepping in on the battery: a Battery command from the web UI (Force or
Release, the top bar's Release included), a schedule's **Stop**, and deleting a schedule while
its force runs, each with who did it and whether it worked. **Notifications**
lists every notification the bridge sent, newest first, with its gateway, the device it
went to and whether it was **sent** or **failed**; **Settings → Integrations →
Notifications** shows only the latest few. **FranklinWH app messages**
<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.74</span>
lists the FranklinWH app's own messages for the gateway picked in the top bar, newest first,
times on the aGate's clock (<span class="fwh-pill fwh-pill--fixed">Fixed</span> <span class="fwh-pill fwh-pill--version">0.5.76</span>),
each with the app's category (<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.76</span>; see
[Message categories](ha-setup-and-notifications.md#message-categories)),
read from the FranklinWH cloud while it is signed in (read-only; see
[FranklinWH app messages and Storm Hedge](ha-setup-and-notifications.md#franklinwh-app-messages-and-storm-hedge)).

- **Level tiles** — DEBUG, INFO, WARNING, ERROR and CRITICAL, each with its count. Click a
  tile to show only that level; click it again to clear it.
- **Search messages…** — filters on the message, source and level.
- **All sources** and **All levels** — pick one source (logger) or one level.
- **Time range** — Last 1h, Last 6h, Last 24h (the default), Last 7 days or All time. The
  box shows the range that is loaded. It used to show "Last 1h" while it loaded the default
  24 hours, so lines from hours earlier appeared under "Last 1h" (#614).
- **Live** / **Paused** — click to stop the 10-second refresh, so the view holds still
  while you read. Click again to resume.
- **Export** — downloads the lines currently shown, with your filters, as a `.log` file.
  <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.86</span> It's a menu: **Text (.log)** as before, **CSV** or **JSON**.

The footer says how many lines are shown, and when the range holds more than were loaded.
<span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.86</span> Lines come in pages of 100, with **Newer** and **Older** in the footer.

**One layout on every sub-tab** <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.86</span> (#1104). Audit trail, Notifications and FranklinWH app
messages use the Bridge log's table: **Time · Result · Source · Message**, a day row where
the day changes, pages of 100, a search box and an **Export** menu (**CSV** or **JSON** of
exactly what's shown, every page, each time in host time with its UTC offset). Each has its
own filters:

- **Audit trail:** result (ok, failed, sent) and source. It loads the latest 500 actions
  (it was 50). Account emails are shown, and exported, masked.
- **Notifications:** result, event and device. <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.86</span> One row per send, listing the devices
  it went to; it was one row per device, so the same text repeated.
- **FranklinWH app messages:** category. Times stay on the aGate's clock; the export says so
  (`time_zone`: *aGate clock*) and adds when the bridge first saw each one (`seen`).

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.86</span> The sidebar lists the four sub-tabs under **Logs**, as it does for Network. What each sub-tab holds is behind the **(?)** next to the Logs title: hover over it on a
desktop, tap it on a phone.
To find a scheduler decision, the Scheduler's **History** view is usually quicker; see
[Scheduler → Outcomes and audit](scheduler/outcomes.md#activity-log-results).

### Sign-in and users

Accounts, roles and sign-in are under **Settings → Admin → Security** (from 0.5.32). New
installs have it on; an upgraded install keeps it off until you turn it on. See
[Security and access](security/index.md).

### Settings, by sub-tab

![Settings → General, with the other sub-tabs along the top](../images/tour/07-settings-by-sub-tab-1280.png)
![Settings → General on a phone](../images/tour/07-settings-by-sub-tab-390.png){ width="260" }

- **Setup** — the setup checklist, and **Run the wizard** (see [above](#the-setup-list)).
- **General** — **Environment** (runtime: add-on or standalone), **Connection** (active and
  configured host, port, timeout, retries, subnet, poll interval) and **Display** (theme,
  power and temperature units, navigation, Start page, accent colour).
- **Gateways** — the **Gateways** card comes first: add, edit, enable, remove; **Discover
  gateways** on a subnet; add an in-app **mock** gateway. See [Multi-gateway](multi-gateway.md).
  Then **System Setup**, the install profile: **Generator input** and **Vehicle-to-Load
  (V2L)** start from the aGate's own switches (`genEn`; `v2LModeEnable` on newer firmware,
  else the Smart Circuits car switch) or real use (generator power, 1 kWh or more through
  the car switch); a stored generator model or rating alone doesn't count. Switch either
  one here when that's wrong for your site (#838). **aPower model** <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.76</span>: with the
  FranklinWH cloud signed in, the cloud's aPower table names it from the gateway's model
  code, with its capacity and charge and discharge limits (*from the FranklinWH cloud*).
  Without the cloud, this field is the source: it is pre-filled from the gateway's model
  code and marked **Please confirm** until you **Confirm** it or pick another. Your choice
  wins over both. Then **Battery warranty & wear** and
  **HEMS setup** (see [HEMS](hems/index.md)).
- **Automation** — **Automation Constants** (min discharge SoC, max charge SoC,
  demand-charge min SoC, battery capacity, default operating mode). Under battery capacity,
  **Derive from aPower** starts on the aPower model and count read from the gateway on
  screen, and names it (*read from House*); **Fill** multiplies them. The constants themselves are *not* read
  from the aGate; you set them here and they become `const.*` sensors in the Scheduler.
  Also **Control** (Read only, and the log level) and **Battery dispatch** (see
  [Control](control.md)).
- **Billing & Utilities** — sites, meters, retailers and tariffs: the same editors as the
  **Billing & Utilities** page's **Plans & meters**.
- **Location & Prices** — the site's **Location & Solar** (forecast location and array), and
  a link to **Billing & Utilities → Dynamic tariff**, where the price signal for automation
  and the price events (spike, demand window) are set (#850).
- **Integrations** — one tab per card (#934): **Modbus client** (this bridge, #928), **MQTT** (the broker),
  **Notifications**, **FranklinWH Cloud API** (the credentials) and **Mapping** (Protocols and Field mappings,
  below; its own tab because it covers every protocol, not only the cloud). The tab you used last is remembered
  in this browser; links from other pages open the right tab. Battery dispatch is under
  **Automation**. On **FranklinWH Cloud API**: if FranklinWH rejects a password, the bridge
  stops signing in on its own (an **on hold** notice shows FranklinWH's reply). A password
  you enter and **Save & test** is always tried; when it works, the hold is lifted. **Show**
  lets you check it first: FranklinWH locks the account after a few wrong ones.
- **Admin** — **Advanced tools** (the Device tab, Health → Firmware, the Terminal and Reboot
  gateway) and **Show raw keys / cmdTypes**, both remembered per browser; **Help &
  documentation** (the **Docs** and **User Guide** links); the **Support info** bundle;
  **Local history**; **Security** (see [below](#sign-in-and-users)); and **Storage & Admin**
  (storage, vacuum, database backup / restore / download).

**Support info** is worth knowing about before you file a bug: it produces a deliberately
redacted snapshot — models, firmware, counts, settings, and explicitly no serials, host,
location or credentials — as text, JSON or CSV, to paste into an issue.
Its **install** line says which installation sent it: a random install id made on the
first start, how the bridge was installed (Home Assistant add-on on HAOS or Supervised,
Docker, Podman, pip, or a source checkout), the OS and CPU, the Python version, the Home
Assistant version on an add-on, the install date with the version first installed, and
the version now. The id never leaves the bridge unless you paste the support info.
<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">From 0.5.89</span>
Each aGate's **identity** line says how it was found (by a scan, by its address, or
discovered by Home Assistant) and, for Home Assistant's discovery, what Home Assistant saw:
the network name and service type (#1189). It never includes the serial. A gateway added
before 0.5.89 says "how it was found was not recorded". The **Bridge log** has one line per
aGate each time its poller starts: "aGate identity: &lt;model&gt;, firmware &lt;version&gt;,
serial …1234, found by a scan", with the serial's last 4 digits only.
<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">From 0.5.92</span>
Each aGate also has a **nameplate**: the SunSpec Model 1 manufacturer, model, version and
options. It is read once, when the Modbus client (this bridge) connects for its own check,
never on a connection of its own. Until then Support info says "not read". The serial in
Model 1 is not kept. The Bridge log has one "aGate nameplate (SunSpec Model 1)" line
when it is first read.

### Integration → Mapping, and the Probe

![Settings → Integrations → Mapping: the Probe, read-only](../images/tour/08-integration-mapping-probe-1280.png)

Under **Settings → Integrations**. A *mapping* is a name this bridge uses paired with
**where the value comes from**. Three things live here:

**Protocols** — the transports a mapping can name, each with an honest `implemented`
flag. Implemented today: Direct Connect (TCP 9000), SunSpec / Modbus TCP, Modbus Bridge
REST, and the FranklinWH Cloud API. Listed as visible placeholders marked "To be
implemented": MQTT, Home Assistant WebSocket and generic REST. A placeholder shows the
intended shape, and the API **refuses to save** one — so it can never become a stored
configuration that fails at runtime.

The SunSpec entry carries a caveat worth repeating: **this aGate's register map starts at
offset 0, not 40000**, so a `4xxxx` address from a document has to be converted first.

**Field mappings** — rows of name, protocol, raw field and unit, enabled or not.

**Probe** — the useful part, and read-only by construction. Type a raw field name
(`ibgRunStatus`, say), and the bridge finds the frame itself and returns:

- the live value, and its **decoded meaning** where an enum exists, so a bare `9` is not
  left for you to interpret;
- the `cmdType` it came from, with that command's description;
- the field's label, unit and group where the schema knows them;
- **the exact request that was sent** — the frame itself, not a reconstruction.

Only read methods are reachable, so a probe cannot write. If the field is in no read
frame you get a 404 that lists which frames were tried and suggests why (another channel,
a different name on the wire, or a field that only appears in some states).

This exists because "which frame carries this field" kept being inferred from field names
and neighbouring code, and the inferences were wrong: VPP was declared absent from the
local API when it is `1707 ibgRunStatus` rather than `1301 run_status`; `gridLineVol` was
cited from 1708 when it is 1707; `isThreePhaseInstall` was read as grid topology when it
is a solar field. Each would have been a two-second probe. If you are about to write down
what a field means, probe it first.
