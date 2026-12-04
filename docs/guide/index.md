# FranklinWH Direct Connect Bridge — User Guide

This is the guide to **the bridge**: its web UI, its scheduler, what it publishes to
Home Assistant, and which controls can actually write to your gateway.

The app's **User Guide** link (sidebar, or **More** on a phone) opens this guide. **Docs**
opens the site's home page. Both are also under **Settings → Admin → Help & documentation**,
and many cards have a small **Guide** link that opens this guide at that topic. For the wire protocol itself (the `cmdType` catalogue and frame
formats) see the [Direct Connect API](https://david2069.github.io/franklinwh-direct-connect-api/)
library's docs.

**Alerts on your phone, or using the bridge away from home?** See
[Your phone, notifications and access from away](phone-and-remote-access.md).

**Questions, ideas or problems?** Ask on
[GitHub Discussions](https://github.com/david2069/franklinwh-direct-connect-bridge/discussions).
Everyone is welcome; you don't need any technical knowledge.

Open the UI at `http://<bridge-host>:8101`. As a Home Assistant add-on, use the add-on's
**Open Web UI** button or the sidebar panel.

## Pages in this guide

| Section | Page | What it covers |
|---|---|---|
| Getting started | [The Bridge at a glance](../overview/index.md), [Bridge and FranklinWH app](../overview/compare-app.md) | Why the Bridge exists, the ways to install it, what each path to the aGate can do, and how it sits beside the FranklinWH app. |
| Getting started | [Use cases: "I want to…"](use-cases.md) | Pick what you want to do, from "I use Home Assistant OS" to "charge my car only on solar", with a short how-to and links to the pages below. |
| Getting started | [Quick install: pick your route](quick-install.md) | One visual page for three routes: the command line on a spare Windows, Mac or Linux computer (with how to get Python), a new Home Assistant OS, or an App in the Home Assistant OS you have. |
| Getting started | [Installing, in pictures](installing.md) | A screenshot for each step of the three installs: Home Assistant add-on, Docker, and Python. [`INSTALL.md`](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/INSTALL.md) has the full text. |
| Getting started | [Testing with the Gateway Emulator](testing-with-the-emulator.md) | A separate test bridge connected to the FranklinWH Gateway Emulator: Direct Connect, the Modbus client and force dispatch, several gateways, the HAOS virtual machine, and why the simulated cloud must wait. |
| Getting started | [Tour of the UI](tour.md) | The setup list and wizard, the sidebar and its groups, the top bar, what each tab is for, Settings by sub-tab, Logs, and the Integration Mapping **Probe**. |
| Control | [Control and write safety](control.md) | The Control tab, the gates between a click and your battery (`confirm` and provider availability; `allow_writes` no longer blocks), the command dialog and its results, the two battery-force paths, and the audit trail (under Logs). |
| Control | [Battery dispatch: best practices](battery-dispatch.md) | Leave the aGate in Self-Consumption or Emergency Backup and time charge and discharge with the Scheduler; how to tell a force is active, how to release it, and the known pitfalls. |
| Scheduler | [Scheduler](scheduler/index.md) | Thirteen pages: [concepts](scheduler/concepts.md), [triggers](scheduler/triggers.md), [conditions](scheduler/conditions.md), [actions](scheduler/actions.md), [targets](scheduler/targets.md), [exit and release](scheduler/exit-and-conflicts.md), [priorities](scheduler/priorities.md), [outcomes](scheduler/outcomes.md) and [restarts and the clock](scheduler/restarts-and-clock.md), plus the [FranklinWH TOU dispatch reference](scheduler/tou-dispatch-reference.md). Timeline, History, Run now / Stop / Pause, and using schedules from Home Assistant over REST. |
| Scheduler | [Dependencies and troubleshooting](scheduler/dependencies.md), [Examples](scheduler/examples.md) | What each condition and action needs, why a schedule did nothing, and worked recipes. |
| Devices | [Generator](generator.md) | The Generator tab (always there, as in the FranklinWH app): what the aGate reports, the SoC thresholds, operating windows and exercise run, and why the generator feature and mode are set by your installer, not here. |
| Home Assistant | [Home Assistant showcase](ha-showcase.md) | What the Bridge does with Home Assistant, on one page, with a link to each topic's details. |
| Home Assistant | [Home Assistant and MQTT](home-assistant.md) | The broker settings, MQTT topics, the published entities and groups, Republish and Unpublish, sharing a broker, and the Home Assistant tab. |
| Home Assistant | [Home Assistant entities](ha-entities.md) | Every entity the bridge publishes to Home Assistant: name, entity id, unit, where the value comes from and how often it is read. |
| Home Assistant | [Energy dashboard](ha-energy-dashboard.md) | Which bridge entity goes in each slot of Home Assistant's Energy dashboard, costs, the midnight reset, and not counting the same aGate twice. |
| Home Assistant | [Dashboard card](ha-dashboard-card.md) | The ready-made Home Assistant card: adding it, Grouped or Single card, what each part shows, and how it finds each entity. |
| Home Assistant | [Home Assistant setup and notifications](ha-setup-and-notifications.md) | Linking a Home Assistant instance (add-on or URL and token), the four setup checks, adding a phone as a notification device, which events notify you, alerts, notifications from schedules, and actionable notifications (buttons on your phone, and a schedule's Actionable notification). |
| Home Assistant | [Your phone, notifications and access from away](phone-and-remote-access.md) | Alerts on your phone through the Home Assistant Companion app, the Bridge on your home screen, and reaching it from away. |
| Security | [Security and access](security/index.md) | **In the bridge from 0.5.32 (#457).** Who gets in and as what, sign-in by install (add-on, Docker, pip) and by device (Companion app, browsers, API clients) at home and away, trusted networks, roles, TLS and certificates, API tokens, best practices. |
| Sites and data | [Multi-gateway and sites](multi-gateway.md) | Registering more than one aGate, the active gateway, All gateways, mock gateways, sites, utility services and meters. |
| Sites and data | [Health reports](health-report.md) | The daily health check (green, amber or red) and the weekly battery report on Health → Overview. |
| Sites and data | [History, costs and tariffs](energy-and-costs.md) | What the bridge stores and for how long, the energy and cost views, tariffs, and how far to trust the numbers. |
| Energy planning | [HEMS (energy planning)](hems/index.md) | Eleven pages on the Home Energy Management System (HEMS): getting started, the solar and load forecasts, battery wear, your loads, [Smart Dispatch](hems/smart-dispatch.md) (the 24-hour battery plan, its schedules and Auto), the [next 48 hours](hems/forecast-model.md) modelled from now, the Scheduler's HEMS values, Home Assistant, and troubleshooting. |
| Reference | [User Guide — moved](../USER_GUIDE.md) | The old single-file guide's address, kept so old links land somewhere useful. |

Writing code against the bridge? The [Developers Guide](../developers/index.md) covers the
REST API and its OpenAPI schema, how the web UI uses it, the MQTT topics, and how the
bridge reads Home Assistant.

To understand the aGate's own protocol, see the
[Direct Connect API](https://david2069.github.io/franklinwh-direct-connect-api/) library's docs.

---

## The one thing to understand first

![The Network tab's topology: the local, Modbus client and cloud paths from the bridge (mock bridge)](../images/readme/01-three-paths-1280.png)

The bridge reaches your system over **three different paths**, and they do not have the
same powers. Most of the surprises in this UI come from this split, so it is worth
reading once:

| Path | Transport | What it owns |
|---|---|---|
| **Local** (Direct Connect) | `sendMqtt` over TCP `:9000` to the aGate | Almost all reads; operating mode; smart-circuit on/off; off-grid; generator config; reboot |
| **Modbus client (this bridge)** | SunSpec, either direct to the Modbus TCP Server (aGate :502) or through an installed **Modbus Bridge** over REST | Battery **force** charge / discharge / standby, and the inverter's max charge/discharge ratings |
| **Cloud** | FranklinWH cloud API (needs your FranklinWH account) | **Reserve SoC**, the TOU schedule, and some authoritative status |

The bridge records, in code and in the UI, a short list of things that **cannot** be done
over the local path — not as an assumption but as a probe result. `GET /api/capabilities`
returns them; first measured on a running bridge on 2026-10-15, and read again
unchanged on 0.5.70 on 2026-12-04:

| Wanted | Why not locally |
|---|---|
| Reserve SoC | "1405/1725/1727 accept the write and discard it" |
| TOU schedule | "1407 accepts the write and discards it" |
| Smart-circuit schedule | "1409 accepts the schedule write and discards it" |
| Force charge/discharge | "no dispatchId/gridChargeMax field exists locally" |

Where a path is missing, the UI is meant to say so and disable the control rather than
offer one that silently does nothing. If you find a control that fails without
explaining itself, that is a defect worth reporting.

If you ever need to know *where* a number on screen actually came from, the bridge has a
tool for exactly that: **Settings → Integrations → Mapping** has a read-only **Probe**
that takes a field name, finds the frame itself, and shows you the live value and the
exact request it sent. See [Tour of the UI](tour.md#integration-mapping-and-the-probe).

---

## How this guide was checked

![Settings → Admin → Support info: version, build and a redacted summary](../images/readme/02-how-this-guide-was-checked.png)

Every statement here is taken either from the bridge's source in this repository or from a
running bridge. The pages were first written against bridge 0.2.0 on 2026-10-15, and
refreshed for **0.5.70** on **2026-12-04** (#980):

- **Read-only on a real aGate**: a test bridge on 0.5.70 that polls a real aGate and never
  writes to it. The Dashboard, System view, Control, Health and Security screenshots come
  from it. Serials, gateway ids, addresses and the location are masked in the screenshots.
- **Mock gateways**: a second test bridge with mock gateways only, for anything that
  writes, a dialog's result, a force in progress, the generator, several gateways and the
  Network tab. Those screenshots say *mock* in their caption.
- Pages that need daylight (solar, prices, a plan with solar) say so where a screenshot is
  still to come.

Where a behaviour depends on hardware this guide could not exercise (a generator, a
three-aPower stack, an actual grid outage), it says **unverified**. One site on one
firmware is a hypothesis, not a mapping.

Counts you see on your install (entities, scheduler sensors, triggers) depend on your
configuration, so the guide doesn't quote them as exact.
