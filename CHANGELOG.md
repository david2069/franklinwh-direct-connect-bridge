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

- **Solar export value** on Solar → Overview ([#967](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/967)): today's solar sent to the grid, what it's worth and the feed-in price now, and in the forecast chart's hover text each hour's feed-in price and, so far, its export and value. The price comes from the same place as the Prices tab: your billing plan, else the FranklinWH TOU rates, else the Dynamic tariff source. The card shows only when exporting is allowed (the export limit isn't 0) and a feed-in price is known.
- **Solar** in three sub-tabs, with a sidebar group like Network's ([#967](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/967)): **Overview** (the live figures and the Solar Forecast), **Inputs** (built-in AC PV and remote solar) and **Relays & limits** (system relays, export and protection). No card was removed.
- **Settings → General → Start page** ([#926](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/926)): Dashboard or System view. The same preference as System view's **Start on System view**.
- **Sidebar groups** ([#926](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/926)). Dashboard, Settings, Scheduler and Control open into their parts, each one click away: Dashboard ▸ System view; Settings ▸ its eight sub-tabs; Scheduler ▸ Schedules, Timeline, History, FranklinWH TOU; Control ▸ Operating mode, Reserve SoC, Off-grid, Gateway. The page you open opens its group, open groups are remembered in the browser, and a collapsed sidebar lists a group's parts on hover. The bottom bar on phones is unchanged.
- Scheduler: date and time values for conditions and messages: `time.hhmm`, `time.hour`, `date.weekday`, `date.weekday_name`, `date.day`, `date.month`, `date.month_name`, `date.month_full`, `date.year`, `date.iso`, `date.season`, `site.tz` and `site.utc_offset`, on the site time zone (the one Billing uses; UTC when none is set). Times compare as `HH:MM`, and `between` can run past midnight; weekday names work with `in`. See [Conditions → Date & time](https://david2069.github.io/franklinwh-direct-connect-bridge/guide/scheduler/conditions/#date-time) (#958).
- Health: a **timeline** of the daily reports on each card, a cell per day for the last 30 days on **Daily report** and a cell per week for the last 12 weeks on **Weekly battery report** (the worst day's colour, with the count of each on hover); a cell opens its report. When a daily report's failing check is likely the network (the gateway unreachable now, or 5 % or more of its polls failed), the report says so and a **Network** button opens that gateway's Network tab. New `GET /api/health/timeline?kind=daily|weekly` ([#968](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/968)).
- Docker and standalone: the bridge can be added to a phone or tablet's home screen and opens full screen, with its own icon; when the bridge can't be reached it says so. Nothing is cached, so values are never stale. Not on the Home Assistant add-on, where the Companion app is the phone app ([#888](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/888))
- **Prices** tab: the prices now, and Today and Tomorrow cards with a 48-hour chart laid out like the Solar forecast ([#893](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/893)). The prices come from the first source that has them, and the tab names it: your billing plan (Billing & Utilities), else the FranklinWH TOU schedule's rates, else the Dynamic tariff source. The tab shows whenever one of them has prices
- **"aGate still on 4G" alert, and 4G-only sites** ([#944](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/944)). The FranklinWH app keeps no history of the aGate's retries, so there was no way to tell whether it was still trying Wi-Fi.
  - A new warning fires when the aGate stays on 4G past a threshold. The threshold defaults to 30 min and is set per gateway in Network → Link history. The message says whether Wi-Fi or Ethernet is available, and the Wi-Fi signal.
  - **This site uses 4G only**, also per gateway, turns both 4G alerts off. On such a site, 4G not being active is critical (`AGATE_4G_DOWN`). The bridge suggests the setting when Wi-Fi is off or down and there's no Ethernet, but you confirm it.
  - Link history shows "On 4G since HH:MM (N min)".
- **Network, uptime and health as Scheduler values** ([#944](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/944)). New **Network** group: `net.in_use`, `net.cloud_via`, `net.wifi`, `net.4g`, `net.eth0`, `net.eth1`, `net.wifi_signal`, `net.4g_signal`, `net.cloud` (the aGate's network read every 10 minutes, the same as the Home Assistant diagnostic entities) and `net.on_4g_min`. New **Bridge & health** group: `bridge.uptime_min`, `gateway.online`, `gateway.last_poll_age_s`, `alerts.open`, `alerts.critical` and `health.status`. They work in conditions and messages; a value not read yet is no value.
- Docs: **Home Assistant showcase**, one page with a diagram of the bridge, Home Assistant, the MQTT broker, your devices, your Home Assistant integrations and the outside services, and cards for the Home Assistant app, notifications, MQTT entities, the Mosquitto broker and your Home Assistant instances, each linking to its guide page. Also which Home Assistant integrations feed the bridge (solar, weather, prices) and what uses its entities (automations, EMHASS, HAEO). A remote-access comparison for the Companion app away from home (Home Assistant Link, Tailscale, Cloudflare Tunnel), from Your phone, notifications and access from away. Linked from the docs home and Home Assistant and MQTT
- Guide: **Testing with the Gateway Emulator** ([page](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docs/guide/testing-with-the-emulator.md)): a separate test bridge connected to the FranklinWH Gateway Emulator over Direct Connect and Modbus TCP, force dispatch, several emulated gateways, the HAOS virtual machine, and why a bridge on franklinwh-cloud 0.6.5 must not use the emulator's simulated cloud. Linked from Installing, Multi-gateway and the guide index
- **Modbus unit id per gateway** ([#937](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/937)). It used to be fixed at 2. Control → Modbus client now has a **Unit id** field next to Host override and Port, from 1 to 247, with blank meaning 2. It is saved for the gateway you're on. Every Modbus client connection to that gateway uses it, including ratings, forces, releases and **Test**. The connection line says "unit 3 (set)" or "unit 2 (default)" instead of implying it was detected.
- **Health → Firmware: a tree with CSV and JSON export** ([#931](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/931)). With **Advanced tools** on (Settings → Display, off by default), Health has **Overview** and **Firmware** sub-tabs; with it off, Health shows Overview only and the aGate's firmware isn't read. Firmware shows the aGate, then each aPower, and each part opens and closes; one aPower opens by itself. The lists the aGate reports (e.g. FPGA, BMS and serials) stay under the aGate, as the order isn't confirmed to match the aPowers. **CSV** and **JSON** export every value with its device, field and API name.
- Scheduler → FranklinWH TOU: **edit the TOU schedule** (admins, with writes on), through franklinwh-cloud:
  - one season's weekdays, weekends or every day at a time, each block with its dispatch and tariff period;
  - **Create one…** when the aGate has no TOU schedule;
  - a backup of the schedule as it was before every save, a read-back that is compared with what was saved, **Restore** for any backup, and every save and restore in the Audit Trail.
  Saving doesn't change the operating mode. On a wide screen, **FranklinWH TOU** under Scheduler in the sidebar opens it in one click. A new guide page lists the six dispatch codes, the tariff periods and the block settings, with where each fact comes from ([#421](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/421))
- Billing & Utilities: a **Dynamic (live)** plan's prices are recorded per meter as the bridge reads them, a row only when the buy or sell price changes, so any interval works (5, 15, 30, 60 minutes, daily). **Bill detail**, closed bills and **Recalculate** now price each five minutes of usage from that record; time with no recorded price (before this release, or while the bridge was stopped or the source unreachable for over 15 minutes) stays *with no price* instead of borrowing one ([#910](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/910))

### Changed

- **Network in three sub-tabs, with clearer Topology** ([#943](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/943), [#941](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/941)). **Overview** (Topology and one **Status** card), **Interfaces** (interfaces, latency test, link history) and **Cloud** (AWS IoT, CloudFront edge); also under **Network** in the sidebar. The Connectivity and Reachability cards are now that one Status card, with the same rows. In Topology:
  - Links are named by protocol, not port, and coloured by state: green connected, red set up but not connected, orange connection lost, grey and dashed not configured or not measured.
  - The bridge's box reads **Direct Connect Bridge (this integration)** and shows its real web UI port (it always said 8101).
  - MQTT, Home Assistant and the Cloud API say **[Not configured]** when they aren't set up.
  - The "published" count shows only while MQTT is connected (it could show "75 published" with MQTT off).
  - Home Assistant has one arrow per direction (notifications and service calls; button taps), labelled for the add-on (via the Supervisor) or standalone (over the network).
- **Settings → Integrations has one tab per card** ([#934](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/934)): **Modbus client**, **MQTT**, **Notifications**, **FranklinWH Cloud API** and **Mapping**. **Mapping** (Protocols and Field mappings) has its own tab, instead of sitting inside the FranklinWH Cloud API card, because it covers every protocol. The last tab is remembered in this browser. Links from other pages open the right tab, for example Control → Battery Control → **Set up** opens **Modbus client**. Every setting and where it's stored is unchanged.
- **The Device tab is an advanced tool** ([#932](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/932)). It shows in the sidebar, the bottom bar and More only with **Advanced tools** on (off by default). Turning Advanced tools off while on Device returns to the Dashboard, and a remembered Device tab opens the Dashboard instead. Its **Readings** groups now open expanded each time you open the tab.
- **Advanced tools and Show raw keys / cmdTypes moved to Settings → Admin**, from General → Display. Same settings, still remembered in the browser.
- **Control re-organised (#928).** Operating Mode comes first, with Reserve SoC inside it. Battery Control is next and more compact: power, duration and target SoC are one row each, with the presets beside the slider. The Gateway card (Reboot) shows only when Advanced tools is on, instead of an empty card with a hint. Off-grid is last. The **Modbus client (this bridge)** settings move to **Settings → Integrations**, because they're setup rather than control; Battery Control links there with **Set up**. The sidebar's Control entry follows the new order and adds Battery Control. Messages that said *Control → Modbus client* now say *Settings → Integrations → Modbus client*.
- Docs home, **Related FranklinWH projects**: each package links to PyPI with its current version badge (the Modbus Bridge is not on PyPI), and the table lists the other FranklinWH packages the bridge uses: `franklinwh-system-view`, `franklinwh-ha-notify`, `franklinwh-ha-cloud-analytics` and `hems`; the gateway emulator, now on PyPI, gets its PyPI link
- **Labels name the protocol, not the port** ([#936](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/936)). Labels such as "aGate :9000" (the System Status dialog), "aGate Modbus TCP Server :502" (Health, Network), "sendMqtt :9000", ":9000 Local API", ":8883 IoT" and ":8101" (Network → Topology), and "Gateway port 502 reachable" (Control) now say **Direct Connect**, **Modbus TCP Server**, **AWS IoT** and **Web UI**, because ports can be changed. The actual port still shows as a detail: in the Topology legend, tooltips, addresses and settings. A test fails on any label that is a bare port.
- **"Retailer" in Australia and New Zealand, "utility" elsewhere** ([#930](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/930)). The dynamic price source's labels and Plans & meters now use the word for the site's country, taken from the gateway's model country or the site's time zone. The fee editor's "Levied by" choices still list Retailer and Utility / network separately, because those are two different parties.
- **The "aGate is using 4G" alert in plain words.** It now names the aGate and says it answers locally, reaches the internet over 4G for now, and needs some time to reconnect over its usual Wi-Fi or Ethernet. It points to Network in the sidebar. The text is the same whether the aGate or the FranklinWH cloud reported it.
- **Settings → Gateways opens on the Gateways card.** It's now the first card in the sub-tab, above System Setup, battery warranty and HEMS, instead of the last.
- **FranklinWH sign-in: a password you type is always tried** ([#922](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/922)). After FranklinWH rejects a password, the hold now stops only the bridge's own sign-ins with the stored password. **Save & test** in Settings and **Check it works** in the setup wizard send what you typed, show FranklinWH's reply with its chances left, and lift the hold when the password works. You no longer have to clear the hold in Settings first. **Removed** (owner-approved): refusing a typed password while the hold is on.
- Billing & Utilities → Summary: a **Your plan** card shows the plan in force for the meter shown and its rate type (Dynamic (live) and its source, Time-of-Use with the band and rate now, Tiered, Flat rate); **More** opens that type's details only: today's Time-of-Use bands with the current one marked, the flat rate, or, for a Dynamic (live) plan, the **Prices** (now and forecast). Smart Dispatch shows the same **Your plan** card for its gateway's meter, in place of its own **Prices** card, with dynamic prices only inside it for a Dynamic (live) plan, and says so when the meter has no plan. The **Prices** card no longer shows on its own on Summary or Smart Dispatch; the **Dynamic tariff** source still feeds the scheduler's price signal ([#912](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/912))

### Fixed

- **Price entity pickers say when Home Assistant can't be reached** ([#930](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/930)). They showed bare entity ids, with no reason given. Now a line says Home Assistant isn't reachable, so only entity ids are shown.
- **Solar forecast: a failing fetch no longer floods the log** ([#927](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/927)). While Open-Meteo was unreachable, every page and the scheduler fetched again at once and logged a warning, 40+ in two minutes. Now a failure is remembered, and the bridge waits before trying again: 1 minute, doubling to 15. Meanwhile it serves the last forecast marked stale. One fetch runs at a time per site. Only the first failure and the recovery are logged. **Refresh** still tries straight away.
- **A real aGate wins over a mock** ([#924](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/924)). Adding a real gateway while a mock was the default left the mock active, listed first and shown on every tab. Now the real one becomes the default, and the page moves to it. Real gateways are listed before mocks everywhere. A mock is still created only when you pick "Explore with a mock gateway".
- **Critical alerts: OK says what it's waiting for** ([#919](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/919)). With several alerts, OK stayed grey while an "I understand" box out of view was unticked, and nothing said why. The line next to OK now shows how many are left ("1 left to tick: show"), and clicking it scrolls to the first one. OK still needs every box ticked.
- **JSON answers say `charset=utf-8`** ([#918](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/918)). Safari, opening one directly (for example the "network not trusted" refusal), read it as Latin-1 and showed "â†’" for "→".
- **Scheduler: a finished one-off shows Done, not On** ([#920](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/920)). A "Once on" schedule whose date has passed showed a green **On** and "Next: —", so it looked armed. It now shows **Done** and "Next: done" in Cards, Compact and Table, dimmed like an off schedule. Its on/off switch is left as it is.
- **Scheduler → Explain shows a force's power in its own unit** ([#921](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/921)). A schedule saved in kW, as Smart Dispatch makes them, was explained as "0.004900000000000001 kW" instead of "4.9 kW". Watts are converted to kW, and the result is rounded to two decimals. Display only: the schedule always ran at the right power.
- **Device → Raw command console: the cmdType list shows every name, and says read or write** ([#939](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/939)). In Safari the list cut every name but the shortest ("1103 —"). It is now the bridge's own list, as wide as the console. Each line shows the code, the name and **read**, **read · write**, **read · write (discarded)** or **read · dangerous write**, with the highlighted command's description below. Type a code or a name to filter; arrow keys, Enter and Escape work.
- **Setup wizard: the FranklinWH password can be shown.** Its box now has **Show**/**Hide**, like Settings, and is no longer a password field, so Safari can't autofill or generate a password into it. Each wrong password counts toward FranklinWH's account lockout.
- Prices card: with no retailer names set, the labels read "BUY · BUY" and "SELL · SELL"; they now read "Buy" and "Sell". Price descriptors and tariff band names show in Sentence case ("Very low", "Shoulder"), not as raw values (`very_low`) ([#912](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/912))
- **Sidebar groups** ([#926](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/926)). Dashboard, Settings, Scheduler and Control open into their parts, each one click away: Dashboard ▸ System view; Settings ▸ its eight sub-tabs; Scheduler ▸ Schedules, Timeline, History, FranklinWH TOU; Control ▸ Operating mode, Reserve SoC, Off-grid, Gateway. The page you open opens its group, open groups are remembered in the browser, and a collapsed sidebar lists a group's parts on hover. The bottom bar on phones is unchanged.
- **Settings → General → Start page** ([#926](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/926)): Dashboard or System view. The same preference as System view's **Start on System view**.

## Releases

Full notes for each release are on the [docs site](https://david2069.github.io/franklinwh-direct-connect-bridge) and in [`docs/changelog/`](https://github.com/david2069/franklinwh-direct-connect-bridge/tree/main/docs/changelog). One entry per release below: counts, then highlights.

## 2026-12-03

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
