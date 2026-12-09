# The Bridge and the FranklinWH app

The FranklinWH app and the Direct Connect Bridge do different jobs, and they work side by
side on the same aGate.

- The **FranklinWH app** is FranklinWH's own app. It works through the FranklinWH cloud,
  from anywhere. Your installer sets the system up with it, firmware updates arrive through
  it, and it has FranklinWH's own features, such as the **Energy Optimiser**
  (Smart Energy Dispatch, below).
- The **Bridge** is local first. It talks to the aGate on your own network over its
  Direct Connect API, so it keeps working when the internet or the FranklinWH cloud is down.
  The FranklinWH cloud is optional: sign in and the Bridge adds what only the cloud has.
  On top of that it gives you scheduling, notifications, Home Assistant, an API, health
  checks and diagnostics that you set up yourself.

!!! note "How this page was checked"
    The Bridge column was checked against the Bridge's code and this guide (0.5.67, with
    the 0.5.68 changes marked). The app column comes from the FranklinWH cloud API the app
    uses (as mapped by `franklinwh-cloud`) and from screenshots of the app on an
    Australian site, December 2026. FranklinWH changes its app; where we haven't seen a
    feature on screen, the table says so.

## Side by side

| | FranklinWH app | Direct Connect Bridge |
|---|---|---|
| **How it reaches the aGate** | The FranklinWH cloud, from anywhere | Your own network (Direct Connect); FranklinWH cloud optional |
| **Without internet** | No | Yes: live data, control, schedules and history keep working on your network (Reserve SoC and the TOU schedule need the cloud) |
| **Where it runs** | iPhone and Android app | Your own server: Home Assistant add-on, Docker, or pip (Python 3.11+). A web page for phone, tablet and desktop |
| **Layout** | Phone app | Follows the screen width (bottom bar on phones, sidebar on wider screens); light or dark theme |
| **Customise the screen** | No | Show, hide and reorder top-bar items, sidebar tabs and the Dashboard cards; choose the start page |
| **Home-screen app** | Yes (it is an app) | Docker and pip: install from the browser (Add to Home Screen / Install app). Add-on: use the Home Assistant Companion app |
| **Several aGates** | Several sites under one account | Several aGates on one Bridge, picked from the top bar |
| **Users** | Your FranklinWH account; installers through FleetView | Accounts with roles: admin, user, viewer, api; custom roles on Docker and pip |
| **Installer setup, firmware updates** | Yes | No: the Bridge never changes installer settings. It tells you when the aGate's firmware changed (alert from 0.5.68) |

### Operating modes and the battery

| | FranklinWH app | Direct Connect Bridge |
|---|---|---|
| Self-Consumption, Time-of-Use, Emergency Backup | Yes | Yes |
| **Energy Optimiser** (Smart Energy Dispatch) | Yes: switch it on, see its plan and savings | Shows the mode by the aGate's name; switches to it through the FranklinWH Cloud API from 0.5.86 (see below) |
| Reserve SoC | Yes | Yes, through the FranklinWH cloud (the aGate ignores a local write) |
| TOU schedule | Edit it; utility tariff lists | Edit it (admins, with writes on), with a backup before every save, a read-back check and Restore |
| Force charge / discharge at a set power | No | Yes, through the aGate's Modbus TCP Server (SunSpec Model 704); off until you turn the Modbus client on |
| Off-grid (simulated) and back | Yes | Yes |
| Smart circuits, generator, V2L | Yes | Smart circuits and generator settings; V2L shown as the aGate reports it |
| Storm preparation and VPP programmes | Yes (FranklinWH cloud features) | Shows a running VPP dispatch and its programme name (with the cloud); with the cloud from 0.5.74, the app's messages (Logs → FranklinWH app messages, notifications) and **Storm Hedge Active** in Home Assistant; without it, an alert when the battery charges from the grid in Self-Consumption unexplained; no storm settings |

### Planning and automation

| | FranklinWH app | Direct Connect Bridge |
|---|---|---|
| Automatic optimisation | **Energy Optimiser**: FranklinWH plans charge, discharge and export from your tariff | **Smart Dispatch**: plans 24 hours from your tariff, live prices, solar and load forecasts, and creates schedules you can review; it never writes to the battery by itself |
| Your own rules | No | **Scheduler**: recurring windows, one-off, daily, weekly, every N minutes, monthly, cron or "always" (sensor-driven); entry and exit conditions (battery, power, prices, weather, solar forecast, date and time, Home Assistant entities); actions to set mode or reserve, force charge or discharge, switch smart circuits, go off-grid, call a Home Assistant service, or notify |
| Ask before acting | No | **Actionable notifications**: the rule asks on your phone (for example *Discharge* / *Not today*) and waits for the answer |
| Tariffs and bills | The tariff the app's dispatch uses | Billing & Utilities: your own plans (flat, tiered, time-of-use, dynamic), bills, history, import and export of plans |
| Live prices | Your tariff's prices | Prices tab: your billing plan, else the FranklinWH TOU rates, else a dynamic source (Amber via Home Assistant, or AEMO in Australia) |
| Solar forecast | — | Yes (Open-Meteo, from your array's size, tilt and azimuth) |

### Notifications, alerts and health

| | FranklinWH app | Direct Connect Bridge |
|---|---|---|
| Phone notifications | FranklinWH's own alarms and notices | Through the Home Assistant Companion app: aGate offline/online, off-grid, battery dispatch, SoC thresholds, operating mode changed (on by default from 0.5.68), 4G, daily health report, solar won't fill the battery, scheduler runs; each with its own switch and Send to (all devices, chosen devices, or a role) |
| Alerts | The app's alarm list | Built-in alerts with codes; a critical alert stays on screen until acknowledged and is also a Home Assistant notification |
| Health | — | A daily health report (green/amber/red) and a weekly battery report; connection, link and load panels; aGate and aPower firmware |
| Network | Wi-Fi / 4G setup (installer) | Network tab: topology by protocol, latency test and watch, drop-outs, link history, the aGate's interfaces, and the FranklinWH cloud's edge locations on a map |
| Battery detail | SoC and power | Per-cell voltages and temperatures, with recordings |
| History and analytics | Day, week, month, year; savings | Local history kept on your server (1 year by default, up to forever), Analytics, energy flow diagram, CSV and JSON export; cloud history too when signed in |

### Integrations and security

| | FranklinWH app | Direct Connect Bridge |
|---|---|---|
| Home Assistant | — (community integrations use the cloud) | Optional: entities through MQTT Discovery, a Home Assistant add-on, HA entities in Scheduler conditions, HA service calls as actions |
| REST API | No public API | Yes, with an OpenAPI description (`/openapi.json`, browsable at `/docs` and `/redoc`) and expiring API tokens |
| MQTT | No | Publishes every value with Home Assistant MQTT Discovery; uses a username and password when you set them (the add-on gets them from Mosquitto). MQTT over TLS and a client certificate (mutual TLS) when you set them |
| Security | FranklinWH account sign-in | New installs: sign-in, HTTPS and trusted networks on by default. An upgraded install keeps open access until you turn Security on |

## The Energy Optimiser (Smart Energy Dispatch)

The **Energy Optimiser** is the app's name for FranklinWH's **Smart Energy Dispatch** mode.
FranklinWH plans when the battery charges, discharges and exports, from your tariff, and
runs that plan on the aGate.

What the app shows on its Energy Optimiser screen:

- **Saved**: yesterday, last 7 days, last 30 days, compared with no battery.
- **Today's plan**: solar, grid, load, aPower power and SoC, as measured so far and as
  planned for the rest of the day, with the tariff's buy and sell prices below. On the
  site we checked, it planned to discharge about 4.9 kW and export about 4.1 kW in the last
  hour of the evening peak, then hold the battery.
- **An explanation of the plan** in time blocks (for example *aPower powers home and
  exports*), which the app marks as AI-generated.
- **Battery status, SoC and Backup Reserve.**

What the Bridge does with it today:

- The top bar and Dashboard show the mode by the aGate's own name, *Smart Energy Dispatch*,
  and the live figures match the app.
- In the Scheduler, `mode.name` reads *Smart Energy Dispatch*, so a condition or a message
  can use it.
- **Operating mode changed** tells you when the aGate moves in or out of it (on by default
  from 0.5.68).
- <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.86</span> The Bridge **switches to it through the FranklinWH Cloud API** when that is
  signed in for the gateway
  ([#1145](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/1145)).
  Direct Connect has no way to switch to it. The Bridge doesn't show the plan or savings
  yet ([#988](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/988)).

!!! warning "Don't run a forced dispatch alongside it"
    A **Force charge** or **Force discharge** from the Bridge (or from another Modbus
    controller) overrides the aGate while it runs, so it overrides the Energy Optimiser's
    plan too. If you use the Energy Optimiser, leave your own export rules switched off.

## Which to use for what

| You want to… | Use |
|---|---|
| Set the system up, update firmware, get support | The FranklinWH app (and your installer) |
| Let FranklinWH plan the battery from your tariff | The app's Energy Optimiser |
| See and control the system with no internet | The Bridge |
| Your own rules, with conditions, Home Assistant and questions on your phone | The Bridge's Scheduler |
| Home Assistant, an API or MQTT | The Bridge |
| Know when something is wrong (offline, 4G, firmware, a failed schedule) | The Bridge's notifications and alerts |
| Several aGates, several users with roles | The Bridge |

See also: [At a glance](index.md) · [Use cases](../guide/use-cases.md) ·
[Quick install](../guide/quick-install.md)
