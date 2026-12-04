# Changelog

All notable changes to `franklinwh-direct-connect-bridge` are documented here.
Format loosely follows [Keep a Changelog](https://keepachangelog.com/); this project uses
[Semantic Versioning](https://semver.org/).

> **This file starts on 2026-10-15.** It did not exist before then, so earlier releases are
> not reconstructed here — inventing entries from git history would put unverified claims in
> a public file. `git log` and the merged pull requests remain the record for anything
> before this point. Everything from 2026-10-14 onward is recorded because it is first-hand.

## [Unreleased]

### Added

- Home Assistant device hierarchy **Bridge → aGate → aPower**: each gateway's device is connected via the bridge's own device, and each aPower has its own device, **aPower <last 4 of its serial>** (1105 `devSN`; **aPower <n>** while unknown), with the aPower model from System Setup when known, connected via its gateway's device. The #1030 per-aPower entities move onto it; their unique ids are unchanged, and the gateway's device keeps its identifiers, name and entity ids. An aPower that leaves the gateway's list is removed with its entities. The [dashboard card](docs/guide/ha-dashboard-card.md) lists only the aPowers the gateway reports, found on their own devices, so a one-aPower site no longer shows aPower 2–15 as not found. See [Home Assistant entities → Each aPower's device](docs/guide/ha-entities.md#each-apowers-device).
- Smart Dispatch → **Next 48 h** (#1039 phase 1), a sub-tab beside **Plan** and in the sidebar. It shows the next 48 hours from now, hour by hour: solar, home load, battery (+ charge / − discharge) and SoC, grid (+ import / − export), and cost and credit.
  - **Inputs:** the gateway's reading now for this hour, the solar forecast with its temperature and cloud cover, the load forecast, the Prices tab's prices, and the battery and the active mode's Reserve SoC.
  - **Modes:** Self-Consumption, Time-of-Use (the blocks of the FranklinWH TOU copy) or Emergency Backup; the Smart Dispatch plan when Auto is On.
  - **The page:** a chart laid out as the Prices tab's, the totals over the 48 hours, and an **Assumptions** list (what it used, what was missing, whether pvlib ran).
  - **Read-only:** it writes nothing and schedules nothing.
  - **Model the next 48 h** on Prices and on Solar opens it.
  - API: `GET /api/smart-dispatch/model`.
  - hems 0.3.4 → 0.4.0 (`hems.model`, `hems.solar_pv`; Open-Meteo's forecast now carries the cloud cover). The solar forecast's hourly rows gain `cloud_pct`.
  - New optional extra `pv` (`hems[pv]`, pvlib): with it, the solar forecast is adjusted for the weather. pip users can add `[pv]`; the Docker image and the Home Assistant add-on leave it out for now (it adds about 360 MB).

  See [Next 48 hours](docs/guide/hems/forecast-model.md)
- Docs: HEMS is spelled out as Home Energy Management System (HEMS) at the top of every HEMS page and in the glossary. See [HEMS](docs/guide/hems/index.md)
- Settings → Admin → Security: **Two-step sign-in** with an authenticator app (#1037), for accounts that sign in on the HTTPS port. Per account: **Password only** (the default), **Password and code**, or **Code only** (username and code, accepted only from your trusted networks; with every network trusted, only the private ranges and loopback). **Set up** shows a QR code and the key, a code turns it on, and ten one-time recovery codes are shown once with **Copy** and **Download .txt**. The sign-in page asks for the code after the password, with **Use a recovery code** and **Sign in with a code only**. Wrong codes count towards the lockout; on Code only, 5 lock the account for an hour; each code works once. Admins: **Require two-step sign-in for admins** (an admin without it sets it up at the next sign-in, before anything else) and **Reset two-step sign-in** on an account, both in the sign-in activity; `reset-password` also turns it off. The secret is kept encrypted (key `DATA_DIR/two_step.key`) and never shown after setup. Home Assistant sidebar users and API tokens are unchanged. API: `GET /api/auth/two-step`, `POST /api/auth/two-step/setup`, `/confirm`, `/mode`, `PUT /api/security/two-step`, `POST /api/security/users/{id}/two-step/reset`; `POST /api/auth/login` takes `code`. New dependency: `segno` 1.6.6 (QR code, pure Python). See [Two-step sign-in](docs/guide/security/sign-in-by-device.md#two-step-sign-in)
- Home Assistant: read-only sensors Direct Connect can add (#1030). **Emergency Backup Reserve SoC** (1726) and **Off-grid Reconnect SoC** (1723), every poll. **Grid Soft Limit**, **Grid Hard Limit**, **Grid Import Limit** (only on firmware that reports it), *Unlimited* for -1, and the binary sensors **Grid Export Enabled**, **PCS Discharge Enabled** (1701) and **Generator Relay** (1709), read every 10 minutes, not every poll. **Serial Number** and **aPower Count** (1101). Per aPower, by its 1105 id: **SoH**, **Max Cell Temperature**, **Min Cell Temperature**, **Voltage** and **Current** (1705), from the 60-second device read, published only for the aPowers the gateway lists, on the aPower's own device (above). While the Modbus client (this bridge) is on: **Max Charge Power** and **Max Discharge Power** (its SunSpec 702 ratings), and **Battery Command Result**, **Elapsed** and **Setpoint** (the force this bridge holds). See [Home Assistant entities](docs/guide/ha-entities.md#sensors)
- Scheduler → new values for conditions and messages. **Identity**: `gateway.label`, `gateway.serial`, `gateway.serial_short`, `site.name`, `bridge.name`, `bridge.version`, `agate.firmware`, `apower.count`. **Gateway**: `reserve.soc_pct` (the current mode's Reserve SoC) and `vpp.programme`. **Bridge & health**: `cloud.connected` (1/0). **This schedule**, for messages: `schedule.name`, `schedule.started_at`, `schedule.ends_at` (HH:MM on the gateway's clock) and `schedule.reason` (a Smart Dispatch plan's why, else the entry conditions that hold). Text values get no numeric operator in the condition picker. See [Identity](docs/guide/scheduler/conditions.md#identity) and [This schedule](docs/guide/scheduler/conditions.md#this-schedule)
- Scheduler messages: **formats**, `%id|fmt%`: `|0`, `|1`, `|2` decimals, `|kw` (W → kW), `|kwh`, `|pct`, on Home Assistant values too; an unknown format leaves the value as it is. Without a format a number prints with its unit's usual decimals (% and W none, kW and kWh one), and the editor's condition row and {x} picker show live values the same way; conditions compare the unrounded value. See [Placeholders in notifications](docs/guide/scheduler/actions.md#placeholders-in-notifications)
- Settings → Integrations → Modbus client (this bridge): **Pause for…** 15 min, 30 min, 1 h or until a time, with a reason, and **Resume now** (#1024). While paused nothing connects to the Modbus TCP Server (aGate :502); it resumes by itself at the time, and a restart stays paused. Refused while a force is running, with **Release and pause**. Scheduled forces that come due are recorded as missed, not run later. Each pause and resume is in the Audit trail. API: `GET /api/modbus/client`, `POST /api/modbus/client/pause`, `POST /api/modbus/client/resume`, and the same under `/api/gateways/{id}/`. See [Pause the Modbus client](docs/guide/control.md#pause-the-modbus-client-this-bridge)
- Scheduler → a notify action or Actionable notification: **On tap, open**. **Default (Scheduler)** as before, **A bridge tab** (on This Home Assistant only), **A Home Assistant page** (a relative path such as `/energy` or `/lovelace/0`, on every Home Assistant instance and with any install) or **None**, and **Add an Open button** (**Open &lt;tab&gt;**, or **Open in Home Assistant** for a page). Schedules saved without it behave as before; Export and Import carry it. A Home Assistant page that is not a relative path (an address, `//…`, spaces, `javascript:`, over 200 characters) is refused on save, with the reason in the editor. franklinwh-ha-notify 0.3.0 → 0.4.0. See [A schedule's notification: On tap, open](docs/guide/ha-setup-and-notifications.md#a-schedules-notification-on-tap-open)

### Changed

- Docs: Energy dashboard how-to, Home Assistant entities reference and Dashboard card pages. See [Energy dashboard](docs/guide/ha-energy-dashboard.md), [Home Assistant entities](docs/guide/ha-entities.md) and [Dashboard card](docs/guide/ha-dashboard-card.md)
- Settings → Admin → Security in the sidebar (#1036): under **Settings → Admin**, a **Security** group with **Accounts**, **Custom roles** (standalone), **API tokens**, **Trusted networks** and **HTTPS port**; each opens Admin at its card. Docs: Security is now a **Security and access** section: Overview and model (with a diagram of who gets in and as what), Sign-in by install, Sign-in by device, TLS and certificates, API access and Best practices. Old links to the Security page still land on the right section. See [Security and access](docs/guide/security/index.md)
- Notifications: tap targets and link buttons open the bridge, never a tab. Home Assistant loads an add-on at its start page whatever follows `/app/<slug>` (`#tab`, `/tab/…`, `?tab=`), so the tab never reached the bridge (measured on 2026-12-04). Every **Open &lt;tab&gt;** button (Open Network, Open Control, Open Scheduler, Open Settings, Open Logs, Open Audit trail, Open MQTT, Open Health, Open Dashboard, Troubleshoot) is now **Open bridge**, to `/app/<slug>`; a schedule's **Add an Open button** gives **Open bridge** for the bridge and keeps **Open in Home Assistant** for a Home Assistant page, and **On tap, open → A bridge tab** says in the editor that the tab is not passed on. A notification with answer buttons no longer has a tap target: the Companion app's **Show actions when tapped** (iOS) shows the buttons on a tap only when there is none; on a schedule's Actionable notification the editor now says so. The guide recommends that setting, and Settings → Integrations → Notifications check says so too. See [Opening the bridge from a notification](docs/guide/ha-setup-and-notifications.md#opening-the-bridge-from-a-notification)
- Sidebar → **Home Assistant** opens into its parts, like Settings, Scheduler and Control: **Instances**, **Browse entities**, **Published by bridge** and **Dashboard card** (opens Published by bridge at the card). Each one opens that part of the Home Assistant tab; the open one is marked. The Home Assistant guide has a short section for each, and says what exposing an entity gives the Scheduler (conditions, {x} values, entity actions). See [In the sidebar](docs/guide/home-assistant.md#in-the-sidebar)
- Docs: notification support matrix. Each notification the bridge sends against what it carries (push, Home Assistant notification, answer buttons, text reply, tap target, **Open &lt;tab&gt;**, critical), and where each feature works (Companion iOS and Android, other `notify.*` services, Home Assistant notifications, add-on or pip / Docker), marked tested on a phone, supported but not phone-tested, or not supported. See [What works where](docs/guide/ha-setup-and-notifications.md#what-works-where-support-matrix)
- Scheduler → the condition fields (entry, exit and guard rows), the {x} **Insert a value** dialog and the **+ entity** action share one picker made for long lists: **filter chips** for the source (**Bridge** or a Home Assistant instance), the kind (**Number**, **On-off**, **Text**; **On-off** and **Control** in the action list), the group and **Used in this schedule**; **Recent** (the last 10 picked) and **Favourites** (a star on each row) first, kept in this browser; search on the name, id and current value; only the rows near the screen drawn, so 3,000 values scroll smoothly. With no Home Assistant values exposed, the chips and the action list's note link to the Home Assistant tab. API: an exposed Home Assistant value's row in `GET /api/schedules` names its `instance_id` and `domain`. See [Finding a value in the picker](docs/guide/scheduler/conditions.md#finding-a-value-in-the-picker)
- Docs: **version and kind pills** (#1044) under the headline sections of this release (Added, Changed, Fixed, with the version) and in its changelog page, in GitHub-label colours: Breaking red, Added green, Changed blue, Fixed amber, Removed grey. Used only where a reader must not miss a change. See [Pills](docs/dev/pills.md)

### Fixed

- Home Assistant → Dashboard card: entities whose id Home Assistant or the user changed were left out (the **Operating Mode** select, **Black Start Relay**, **Grid Relay 2**, **Ambient Temperature**, **Battery Charged Today**, **Battery Discharged Today**, **Firmware Version**, **Grid Frequency**), **Command Power %** pointed at Command Power, and **Bridge problem** was missing. The card now finds each entity in Home Assistant's entity registry by the unique id the bridge publishes; when the registry can't be read it matches by name as before, and two names that read the same no longer share one entity. Bridge problem is in the Diagnostics part (#1028). See [Dashboard card](docs/guide/home-assistant.md#dashboard-card)
- The bridge's tap target and **Open &lt;tab&gt;** button reached phones on other Home Assistant instances, where they lead nowhere: the bridge's page exists only on the Home Assistant the add-on runs in. They now go only to phones on **This Home Assistant**; phones on other instances get the rest of the notification. See [Opening the bridge from a notification](docs/guide/ha-setup-and-notifications.md#opening-the-bridge-from-a-notification)
- Settings → Admin → Security → **Accounts** let you add and change accounts while Security was off, when nobody signs in and accounts do nothing. Now the card says "Security is off: accounts aren't used. Anyone on a trusted network gets in without signing in.", existing accounts stay listed read-only (nothing is deleted), and every add, role, expiry, disable, reset-password and delete control is greyed out. The bridge refuses those changes too (409). The one exception is the first admin while none exists, the first step to turn Security on: **+ Add admin**, role fixed to admin. `ADMIN_USERNAME`/`ADMIN_PASSWORD`, `setup` and `reset-password` are unchanged. See [Accounts while Security is off](docs/guide/security/sign-in-by-install.md#accounts-while-security-is-off)
- Home Assistant: **aPower N SoH** showed every digit a real aGate reports (94.699997 %). It now shows one decimal, like State of Charge; the other % sensors are unchanged. See [Home Assistant entities](docs/guide/ha-entities.md#sensors)
- Settings → Admin → Security → **HTTPS port** said "No sign-in yet; trusted networks apply." even with Security on, when the port asks for a sign-in or an API token (#1041). It now follows the Security switch: "Sign in with an account or send an API token; trusted networks apply." with Security on, "No sign-in while Security is off; trusted networks apply." with it off. See [Trusted networks](docs/guide/security/index.md#trusted-networks)

## Releases

Full notes for each release are on the [docs site](https://david2069.github.io/franklinwh-direct-connect-bridge) and in [`docs/changelog/`](https://github.com/david2069/franklinwh-direct-connect-bridge/tree/main/docs/changelog). One entry per release below: counts, then highlights.

## 2026-12-04

### [0.5.72](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.72.md)

Added 4

- Network → **Wi-Fi** (#999)
- Network → Wi-Fi → **Reconnect automatically** (#999), on for each real gateway
- Open the bridge from a notification
- Troubleshoot → Reconnect to Wi-Fi shows its **Route**

### [0.5.71](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.71.md)

Changed 4 · Fixed 3

- Scheduler
- Control → Operating mode left out Smart Energy Dispatch (the app's Energy…
- Mock gateways stopped after upgrading to 0.5.70 with "locked to aGate MOCK……
- Docs
- Docs
- Docs tooling

### [0.5.70](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.70.md)

Changed 1

- Dependencies

### [0.5.69](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.69.md)

Added 2 · Changed 1 · Fixed 7

- MQTT
- Docs
- Network
- The aGate's DER-comms switches (1205
- aGate firmware updates went unnoticed when they happened while the bridge was…
- Scheduler → **Import**

### [0.5.68](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.68.md)

Changed 1

- `franklinwh-direct-connect-api` 0.6.2 → 0.7.0, under the library update policy…

## 2026-12-03

### [0.5.67](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.67.md)

Added 16 · Changed 12 · Fixed 12

- Solar export value
- Solar
- Settings → General → Start page
- Sidebar groups
- Scheduler
- Health

### [0.5.66](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.66.md)

Changed 1

- `franklinwh-modbus` 0.13.0 → 0.15.0, under the library update policy ([upgrade…

## 2026-12-02

### [0.5.65](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.65.md)

Added 3 · Changed 8 · Fixed 9 · Breaking 1

- `fwh-dcb`
- Notification devices
- MQTT tab
- Setup wizard, Modbus step
- Settings → Notifications still said "No HA instances yet" after an instance was…
- Analytics → Flow drew the nodes but no links for the current period (today…

## 2026-12-01

### [0.5.64](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.64.md)

Added 1 · Changed 1 · Known issues 1

- Prices
- Dynamic tariff
- When `franklinwh-direct-connect-api` 0.7.0 is released, saving a generator time…

## 2026-11-30

### [0.5.63](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.63.md)

Added 1

- Smart Dispatch tasks check their basis

### [0.5.62](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.62.md)

Added 1 · Changed 4 · Fixed 4 · Removed 1

- Reserve SoC: counts as set only when the cloud accepts it, then checks the aGate (#846)
- Generator: the tab shows installed / not installed / V2L
- Analytics: Explain compares a period still under way fairly (#852)
- Billing & Utilities: prices on their own **Dynamic tariff** sub-tab, with friendly names…
- Home Assistant: short row names on the dashboard card (#851)

## 2026-11-29

### [0.5.61](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.61.md)

Added 4 · Fixed 4

- Operating mode: the switch dialog now waits for the aGate to report the new mode, shows…
- Smart Dispatch: a Plan inputs card
- HEMS setup: heavy loads can run on chosen days, and they feed the load forecast
- Solar tab: the Solar Forecast card

## 2026-11-28

### [0.5.60](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.60.md)

Changed 1 · Fixed 1

- Installs that never ran 0.5.59: keep the original ids
- Installs that 0.5.59 already moved: stay on `fwh_dc`
- The move: goes to a field-test pre-release, run only after a Home Assistant backup and…

### [0.5.59](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.59.md)

Changed 1

- Home Assistant: the gateway devices move to the `fwh_dc` ids (#252, #92)

## 2026-11-25

### [0.5.58](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.58.md)

Added 2 · Fixed 1

- Smart Dispatch: Create schedules always answers (#831)

### [0.5.57](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.57.md)

Added 5 · Changed 3 · Fixed 10

- Smart Dispatch: the 24-hour plan, draft schedules, Create schedules and Auto (Shadow…
- Scheduler: where each schedule came from, smaller cards with Compact and Table views, and…
- Clocks: billing and schedules on the gateway's clock
- Setup: the Home Assistant step installs Mosquitto first
- Settings: the Allow writes switch is gone, and no screen asks for it
- Network: the PoPs map's tiles follow OpenStreetMap's tile policy

## 2026-11-23

### [0.5.56](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.56.md)

Changed 2 · Fixed 1

- Install: PyPI is the install and update route in the docs
- Notifications: the Push notifications switch follows Home Assistant (off until an HA…
- Dashboard: the operating modes in the FranklinWH app's order

## 2026-11-20

### [0.5.55](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.55.md)

Added 4 · Changed 7 · Fixed 1

- Install and sign-in (Docker and pip): a guided `setup` command with checks and a startup…
- Home Assistant: richo's FranklinWH integration is detected, with when it last updated and…
- Wording: Standby for a resting battery, VPP Mode, status words with a capital
- API: an api token can read the API schema

### [0.5.54](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.54.md)

Added 2 · Fixed 7

- Install and security: `SECURITY=off` quick start for Docker and pip
- Scheduler: a force runs until its window closes
- Home Assistant: a failed poll no longer publishes empty values
- Generator: no "Running / ON" with no generator connected
- Packaging: ready to publish on PyPI

## 2026-11-19

### [0.5.53](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.53.md)

Added 6 · Changed 7 · Fixed 17

- Notifications: operating mode changed, aGate on 4G and off-grid reminders, Send to a…
- Scheduler: Set reserve SoC sets the reserve
- Setup and HEMS: Automatic, Mock and Custom at the top of the setup list, existing Home…
- Network: a live Watch ping with drop-outs of the last 24 h, cloud requests and a…
- System view: Solar forecast & actual, and a blank band and Fit fixed on an iPhone in Home…
- Fixes: each gateway's own port used

## 2026-11-18

### [0.5.52](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.52.md)

Added 11 · Changed 5 · Fixed 3

- Energy planning (hems 0.2.0): a solar forecast that learns from your system, a Home…
- FranklinWH TOU and tariffs: buy and sell rates per day type, Import from FranklinWH into…
- Home Assistant: Battery Command controls, Bridge Version, VPP, off-grid, smart circuit…
- System view: several aPowers show as one battery with the count, each aPower in the hover…
- Fixes: the setup wizard's Yes no longer errors on a mock

## 2026-11-17

### [0.5.50](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.50.md)

Added 2 · Changed 3 · Fixed 5

- Scheduler: Smart Circuits, Generator and V2L sensor groups (on/off, power, energy…
- Home Assistant: the Dashboard card uses Home Assistant's real entity ids
- Dashboard: the State of Charge and Energy cards reflow instead of cutting text off
- All gateways: the site SoC is weighted by battery capacity
- Troubleshoot: Reconnect to Wi-Fi runs when pressed

## 2026-11-16

### [0.5.49](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.49.md)

Added 2 · Changed 1 · Fixed 2

- Scheduler: schedules run again on a gateway whose meter has a tariff (every tick had…
- Prices: generic dynamic-pricing attributes (forecasts, descriptors, renewables, spike…
- Solar Forecast: the Energipays Bridge layout with actual solar and temperature, and a…
- FranklinWH TOU: a clash is only a Force that contradicts the TOU block, shown as a table

### [0.5.48](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.48.md)

Added 2 · Fixed 3

- Scheduler: a FranklinWH TOU view: a dated copy of the TOU schedule from the cloud, the…
- Location & Solar: each site has its own location and solar array
- Settings: the Billing & Utilities sub-tab is back
- Analytics: Line and Area can be picked again
- Reliability: a shutdown just after a gateway edit no longer floods the log and stops the…

### [0.5.47](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.47.md)

Added 4 · Changed 2 · Fixed 8

- Billing & Utilities: new tariffs can be entered again (+ Add tariff was all disabled…
- Health: a weekly battery report (SoH, efficiency, cycles, the week's energy) and…
- System view: one diagram for all gateways of a site
- Reliability: shutdown survives a cancelled poller and aborts the right one
- Changelog: each release links to its notes on GitHub

### [0.5.46](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.46.md)

Added 1 · Changed 5 · Fixed 4

- Health: a daily health report at 07:00: green, amber or red with the reason, on Health →…
- Analytics: Explain reads clearly, links to Billing & Utilities and gives the grid effect…
- Billing & Utilities: Import tariff says what it added and has Done
- Changelog and README: the release index has its own heading in HA's update dialog

## 2026-11-15

### [0.5.45](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.45.md)

Added 4 · Changed 4 · Fixed 10

- Billing & Utilities: a page of its own (Summary, Bill detail, History, Plans & meters)…
- Battery: a slow BMS read waits 60 s and says so
- Alerts: the open-alerts list is lines, not columns, with a short time
- Setup: Settings → Setup is the one setup list, and every task opens where it is set up
- Gateways: search takes a port, list or range (Emulator labelled)
- Prices and dates: the price Filter searches all of Home Assistant

### [0.5.44](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.44.md)

Added 1 · Fixed 5

- Billing: two gateways on one meter share one bill (one set of fixed charges, demand from…
- Retailers: Provider from / until dates and the export note save
- Date boxes: an empty date box stays blank in Safari and the HA app
- Explain: points to Settings → Sites & Billing → your meter → + Add tariff
- Battery recordings: survive the aGate dropping off, and show why they ended and who…

## 2026-11-14

### [0.5.43](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.43.md)

Added 3 · Changed 3 · Fixed 5

- Connectivity: Troubleshoot for an unreachable aGate or one on 4G, with Health check and…
- Offline values: Dashboard and top bar grey out last-good values while the aGate is offline
- Network tab: the :502 line is no longer green on a result older than the link
- Watchdog: cloud-status back-off no longer raises `WORKER_STALLED`
- Tariffs and billing: tariffs live on the meter, billing by date, retired tariffs locked…
- Logs: the time range shows the range in use

## 2026-11-13

### [0.5.42](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.42.md)

Added 18 · Changed 13 · Fixed 6

- Off-grid: the notification gives stored kWh and time left at the current usage
- Scheduler: All gateways for rules that move no battery
- Prices, tariffs and solar: prices in one place under Sites & Billing (price spike, HA
- Analytics: more cards on Local and Cloud, and Explain (trends and what to change)
- Setup and support: the setup list (FranklinWH Gateway Emulator, Modbus TCP), confirm
- Battery: Record on the live trend, scheduled recordings, recordings purged after 90

### [0.5.41](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.41.md)

Changed 1 · Fixed 3

- Ask before continuing names who it asks, and doesn't clash with notify actions
- System view: smart circuits by their aGate names, and Customise one gateway at a time
- Analytics: Local's SoC on Lifetime, and "Home load" on both sources
- The Audit trail moved to Logs, and is easier to read

## 2026-11-12

### [0.5.40](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.40.md)

Added 2

- System view: voltage & frequency, today's energy, power on wires and alarms
- System view → Alarms from the devices

## 2026-11-11

### [0.5.39](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.39.md)

Added 10 · Changed 10 · Fixed 3

- Local history: how long it is kept, and an off switch, in Settings
- Local history keeps full resolution for 10 days, then 5-minute rows
- Analytics → Cloud
- Analytics → Local steps through history
- Energy flow: hover or tap a flow to see what it carried
- Analytics: a time in the date picker on the Day views

## 2026-11-10

### [0.5.38](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.38.md)

Added 1 · Changed 1

- Notifications when the bridge starts, restarts or stops
- The off-grid notification says why

## 2026-11-09

### [0.5.36](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.36.md)

Changed 1 · Fixed 2

- Metrics export leaves mock gateways out
- The metrics export says which gateway each row is from
- Every number each poll reads is kept, not just the chart values

## 2026-11-08

### [0.5.35](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.35.md)

Changed 4 · Fixed 11

- An empty gap could sit between the top bar and System view when it opened while…
- `POST /api/reboot` description no longer says it is gated by `allow_writes`
- Control and Circuits no longer say "Set ALLOW_WRITES=true"
- Each tab sets itself up once, not twice
- Health → Rediscovered is per gateway
- Generator → Operating windows looks unavailable while the generator feature is off

### [0.5.34](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.34.md)

Changed 1 · Fixed 8

- A late Release tap no longer releases a different force
- Release on a VPP found at start-up checks the VPP
- A restart just after a schedule asks no longer sends the question twice
- The notifications' own database connection is closed when the bridge stops…
- Notifications guide corrections
- Version reported from a source checkout matches pyproject.toml

## 2026-11-07

### [0.5.33](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.33.md)

Changed 2 · Fixed 6 · Docs 3

- The aPower model is read from the gateway
- History counts as evidence
- Support info lists what's installed
- A site without solar no longer counts as having solar
- Saving System Setup keeps the gateway's readings
- Remote solar size matches the Solar tab

## 2026-11-05

### [0.5.32](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.32.md)

Added 6 · Fixed 2

- API tokens and the api role
- Home Assistant users get the role of their HA group
- Accounts, sign-in, roles and the Security switch
- The HTTPS port
- Trusted networks
- Guide: Security

## 2026-11-04

### [0.5.30](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.30.md)

Changed 2

- Send to → Chosen devices is a drop-down
- Guide: Home Assistant setup and notifications brought up to date

### [0.5.29](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.29.md)

Added 5 · Changed 1 · Fixed 6

- Notifications check and Test critical alert
- Send to for critical alerts and Release / Keep
- Ask templates and two off-grid sensors
- Send to: all enabled devices or the devices you choose
- Schedule editor: a {x} button to insert values
- Critical alerts reach Home Assistant and phones on Docker and pip

### [0.5.28](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.28.md)

Added 2 · Fixed 3

- Ask before continuing: your own buttons, a text reply, and the answer passed on
- **Schedule conditions
- The Ask before continuing question now fills in `%sensor.id%` values, like…
- Logs on a phone
- Companion devices on a phone or a narrow iPad

## 2026-11-03

### [0.5.27](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.27.md)

Added 7 · Changed 5 · Fixed 3

- Notification targets
- Buttons on notifications
- Schedules can ask before they run
- Groundwork for notifications with buttons
- Home Assistant: Run Status Description
- Home Assistant: Cloud Connection Via

### [0.5.26](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.26.md)

Changed 1 · Fixed 1

- Demo mode's mock aGates start again
- franklinwh-modbus 0.10.1 → 0.13.0

### [0.5.25](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.25.md)

Fixed 1

- A dispatch naming a gateway the Modbus Bridge cannot address is refused

## 2026-11-02

### [0.5.24](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.24.md)

Fixed 5

- System view and the top bar's gateway picker show the same gateway
- System view is in the phone's More sheet, by name
- When the top bar wraps to two rows, the sidebar's logo row grows with it
- `franklinwh-system-view` 0.2.3 (was 0.2.0)
- On a phone, tapping an object in System view left its hover box over the details

## 2026-11-01

### [0.5.23](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.23.md)

Added 1 · Fixed 1

- System view: Customise diagram, place name and weather
- System view

### [0.5.22](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.22.md)

Added 1 · Fixed 1 · Testing 1

- System view
- A pip install starts again
- Every PR now installs the bridge the two standalone ways INSTALL.md offers

## 2026-10-31

### [0.5.21](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.21.md)

Added 2

- Home Assistant gets Grid Voltage and Grid Frequency
- Reserve SoC in Home Assistant

### [0.5.20](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.20.md)

Added 1 · Security 1 · Docs 1

- **Home Assistant gets Grid Status, Active Reserve SOC, Firmware Version and…
- Home Assistant controls stop working when the Controls group is off
- Up to two releases a day

### [0.5.19](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.19.md)

Breaking 2 · Docs 1

- Every schedule names its gateway
- No call falls back to the default gateway's address
- The README no longer credits the library with the force watchdog

## 2026-10-30

### [0.5.18](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.18.md)

Added 1 · Changed 5 · Fixed 27 · Breaking 2

- Scheduler Monitor
- The VPP monitor watches every gateway
- Each gateway is locked to one aGate serial
- Re-discovery adopts only this gateway's own aGate
- Site view no longer writes to the default gateway
- The reserve SoC is written to the gateway on screen

## 2026-10-27

### [0.5.17](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.17.md)

Fixed 2

- Dashboard Run status shows the state that matters
- After a reconnect, the aGate's all-zero answers no longer show or record as 0 W

## 2026-10-26

### [0.5.16](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.16.md)

Added 1 · Fixed 6

- User guide: shorter names in Home Assistant
- Network tab: missing link data reads "not reported"
- Grid & Inverter: the limits are shown and entered in kW
- The worker-restart guard for an active force works
- The Battery tab's charts refresh again
- **Battery Control forces through the Modbus client (this bridge) use…

## 2026-10-24

### [0.5.15](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.15.md)

Added 1 · Changed 1 · Fixed 1 · Security 1

- Guide opens the page for the tab you're on
- The unofficial-software disclaimer is asked once per installation
- The battery dispatch (VPP) log lines and notifications say what the site was doing
- franklinwh-cloud is pinned to 0.6.4

## 2026-10-23

### [0.5.14](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.14.md)

Added 9 · Changed 3 · Fixed 19 · Security 1

- A bridge-wide "Bridge problem" sensor in Home Assistant
- The terminal has a Copy button,
- Alerts are stored records
- Alert API
- What raises an alert
- Critical alerts reach Home Assistant even with no phone set up

## 2026-10-21

### [0.5.13](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.13.md)

Changed 1 · Fixed 6

- Settings → Integrations → Save mappings works
- The FranklinWH Cloud API card can save your credentials
- One rejected cloud sign-in now stops all of them
- Every cloud sign-in is in the Audit Trail
- The cloud card's fields are left-aligned
- The cloud status check no longer signs in every 5 minutes

### [0.5.12](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.12.md)

Changed 2

- The add-on now installs a prebuilt image instead of building on your machine
- Supported architectures are now aarch64 and amd64 only

## 2026-10-20

### [0.5.11](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.11.md)

Added 1 · Fixed 3

- A **Generator** page in the user guide
- The Generator tab is always available, as in the FranklinWH app
- The generator mode can no longer be changed from the bridge
- No more Bad Gateway errors from the Generator before a gateway is set up

## 2026-10-19

### [0.5.10](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.10.md)

Changed 1

- The franklinwh-modbus library is pinned to 0.9.6

## 2026-10-18

### [0.5.9](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.9.md)

Changed 1 · Fixed 3

- **The bridge no longer connects to the aGate's Modbus TCP Server (:502) just to…
- A mock gateway is never contacted over Modbus
- Release reports what the aGate says
- The Modbus client (this bridge) is off by default on a new install

## 2026-10-17

### [0.5.8](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.8.md)

Fixed 1

- Connecting to the aGate over Modbus no longer writes its operating mode and reserves

### [0.5.7](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.7.md)

Fixed 5

- Analytics shows the selected gateway's time, not another gateway's
- The Analytics chart is drawn on a real time axis
- Custom range takes a date and a time, in the gateway's zone
- The caption says what the chart shows
- Export CSV/JSON exports the range on screen,

### [0.5.6](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.6.md)

Fixed 1

- **A Force Charge above the battery's rated power no longer discharges it (and a…

### [0.5.5](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.5.md)

Fixed 1

- **A schedule set to turn a smart circuit Off no longer turns it On, and…

### [0.5.4](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.4.md)

Fixed 1

- **A Home Assistant sensor that is unavailable or unknown no longer counts as 0…

### [0.5.3](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.3.md)

Added 1 · Fixed 3

- Link & load diagnostics
- The bridge no longer sweeps your whole network every time the aGate is slow to answer
- The search no longer probes the aGate Modbus TCP Server (:502),
- "aGate moved" is announced only when the address actually changed

## 2026-10-16

### [0.5.2](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.2.md)

Fixed 1

- Turning a schedule on or off no longer wipes its settings

### [0.5.1](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.1.md)

Added 2 · Changed 2 · Fixed 1

- Unpublish that stays unpublished
- aGate network state in Home Assistant
- A gateway with publishing off no longer appears in Home Assistant
- The HA Device info reads like the Modbus Bridge's
- Diagnostic sensors are on the Diagnostic card

### [0.5.0](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.5.0.md)

Fixed 1

- Editing a gateway no longer stops it for good

### [0.4.10](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.4.10.md)

Fixed 1

- Power History and the other charts fill again on add-on installs

### [0.4.9](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.4.9.md)

Fixed 1

- No more false "worker_failed" entries

### [0.4.8](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.4.8.md)

Changed 1

- "Modbus" is always qualified in the UI

### [0.4.7](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.4.7.md)

Fixed 2

- State of Charge shows one decimal in Home Assistant
- "Connection Lost" no longer flashes after one slow answer

### [0.4.6](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.4.6.md)

Security 1

- Taking the site off-grid always needs a confirmation

### [0.4.5](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.4.5.md)

Fixed 1

- Smart Circuit switches in Home Assistant show on or off

### [0.4.4](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.4.4.md)

Fixed 1

- The add-on keeps its link to Home Assistant after an update

### [0.4.3](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.4.3.md)

Fixed 1

- Eight Home Assistant sensors show values instead of "Unknown"

### [0.4.2](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.4.2.md)

Fixed 2

- "Bridge entities in Home Assistant" counts the right entities
- "MQTT broker connected" no longer fails when nothing is publishing yet

### [0.4.1](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.4.1.md)

Fixed 1

- A fresh add-on install can add a gateway again

## 2026-10-15

### [0.4.0](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.4.0.md)

Changed 1 · Fixed 1

- "Set up" opens the wizard
- Each gateway is its own Home Assistant device, named after its serial

### [0.3.3](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.3.3.md)

Added 3 · Changed 1 · Fixed 4

- Picking a notification target is a picker, not a search of 3804 entities
- A Home Assistant instance can be disabled without deleting it
- The add-on's own Home Assistant now reads as **"This Home Assistant…
- Turning publishing on takes effect immediately
- The broker is configured even while publishing is off
- The Guide no longer shows `{"detail":"Not Found"}`

### [0.3.2](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.3.2.md)

Added 2 · Fixed 1

- The setup wizard ends on Home Assistant, with live checks and one question
- Discover says where its subnet came from
- Adding a mock gateway no longer fails with "Internal Server Error"

### [0.3.1](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.3.1.md)

Added 2 · Fixed 5

- The PV array size can come from the gateway
- The add-on configures what the Supervisor already knows
- The schedule editor no longer throws your work away
- Confirmation dialogs are the app's, not the browser's
- The dashboard comes to life when a gateway appears
- No more blank gateway row

### [0.3.0](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/changelog/0.3.0.md)

Added 12 · Changed 5 · Fixed 13 · Documentation 2

- Battery dispatch is gated on a CONFIRMED Modbus path, in four states
- The setup wizard offers the FranklinWH app account, optionally, and says why
- A mock gateway no longer publishes to Home Assistant by default
- The gateway switcher shows each gateway's operating mode and battery direction
- The wizard's last step reports every gateway, not one
- The setup wizard asks where the site is, and every gateway uses that one zone
