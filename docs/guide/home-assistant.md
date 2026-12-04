# Home Assistant and MQTT

[Back to the guide index](index.md) · [Home Assistant showcase](ha-showcase.md): everything
the bridge does with Home Assistant, on one page

The bridge publishes your aGate to Home Assistant over **MQTT discovery**, so the gateway
arrives as a native HA device with sensors and a few controls. There is no custom
integration to install.

The screenshots on this page were taken on 2026-12-04 with release 0.5.70 in the Home
Assistant add-on, on a test Home Assistant OS, with an emulated aGate (the FranklinWH
Gateway Emulator) so that no real serial number shows. The local history screenshot is
from a bridge reading a real aGate.

Two tabs are involved, and they point in opposite directions:

- **MQTT** — what *this bridge publishes outward*: the broker connection, the entity list
  with live values and topics, which groups are enabled, and a scan for other FranklinWH
  publishers on the same broker.
- **Home Assistant** — what the bridge *reads inward from HA*, in three views:
  **Instances** (your Home Assistants), **Browse entities** (which HA entities to expose to
  the Scheduler) and **Published by bridge** (what this bridge publishes, and a
  dashboard-card generator).

Your notification devices are in **Settings → Integrations → Notifications**.

---

## Setting up the broker

![Settings → Integrations → MQTT: the broker settings, read-only, with the TLS row and the Connected chip](../images/home-assistant/01-broker-settings.png)

The broker settings are **not live-editable**. They come from the environment (or the
add-on's options) and need a restart to change, unlike the log level.
Settings → Integrations → MQTT shows them read-only, with a Connected chip.

| Setting | Default |
|---|---|
| `MQTT_ENABLED` | `false` |
| `MQTT_HOST` | `core-mosquitto` |
| `MQTT_PORT` | `1883` |
| `MQTT_USERNAME` / `MQTT_PASSWORD` | empty |
| `MQTT_TLS` | `false` |
| `MQTT_CA_CERTFILE` | empty (the system's certificate authorities) |
| `MQTT_CERTFILE` / `MQTT_KEYFILE` | empty |
| `MQTT_TLS_INSECURE` | `false` |
| `MQTT_PREFIX` | `franklinwh-local` (`fwh_dc` on an install 0.5.59 moved, #855) |
| `HA_DISCOVERY_PREFIX` | `homeassistant` |

As a Home Assistant add-on, set these in the add-on's configuration; the default host
assumes the official Mosquitto add-on.

### MQTT over TLS

Set `MQTT_TLS` to `true` and `MQTT_PORT` to the broker's TLS port (usually `8883`). The
bridge then checks the broker's certificate:

- **A broker with a public certificate:** nothing else to set.
- **A broker with its own or a self-signed certificate:** set `MQTT_CA_CERTFILE` to the
  certificate authority (PEM) that signed it.
- **A broker that asks for a client certificate (mutual TLS):** also set
  `MQTT_CERTFILE` and `MQTT_KEYFILE` (PEM). Set both or neither.
- `MQTT_TLS_INSECURE=true` skips the certificate check. The link is still encrypted, but
  anyone in the middle could pose as the broker; use it only to get started.

As an add-on, a bare file name such as `ca.pem` is looked up in Home Assistant's `/ssl`
folder. When the bridge takes its broker from the Mosquitto add-on, it turns TLS on when
Mosquitto reports it. Settings → Integrations → MQTT shows **TLS** with what is in use.

### One side effect worth knowing

![Settings → Admin → Local history: Record local history on, and how long it is kept](../images/home-assistant/02-local-history-auto.png)

The bridge's own SQLite history is **on** unless you turn it off, add-on or not, MQTT
or not. It used to switch itself off for an add-on with MQTT enabled, on the reasoning
that Home Assistant's recorder keeps the published entities. But the bridge's own
charts read only the local store, so they went empty; since #136 an unset value means on
(`metrics_active()` in `config.py`). Set `METRICS_ENABLED=false` to opt out.

---

## Topics

![The MQTT tab with an entity's topics expanded](../images/home-assistant/03-topics.png)

The bridge uses one JSON state topic per device. With the defaults, and writing `<node>`
for the node id (an install that 0.5.59 moved uses `fwh_dc/` and `fwh_dc_<node>` instead; see
[below](#the-fwh_dc-ids-252)):

| Purpose | Topic |
|---|---|
| State (all values, one JSON object) | `franklinwh-local/<node>/state` |
| Availability | `franklinwh-local/<node>/availability` |
| TOU entities (#421) | `franklinwh-local/<node>/tou` |
| Commands in | `franklinwh-local/<node>/control/<key>/set` |
| Discovery configs | `homeassistant/<sensor\|binary_sensor\|select\|switch>/franklinwh_<node>/<key>/config` |

**The node id is your gateway's serial number, lower-cased.** Each discovery config pulls
its own field out of the shared state JSON with a `value_template`, and availability is a
separate topic driven by the health round-trip and the MQTT last-will, so an offline
gateway shows as unavailable in HA rather than as stale numbers. A failed poll publishes
only *offline*, never a state: the last good values stay retained until a poll
succeeds (#176).

In Home Assistant the device appears as **"FranklinWH Direct &lt;last 8 characters of the
serial&gt;"**, so several gateways are told apart (`device_name()` in
`publish/entities.py`). The name is only a label. The device's identity is its
`identifiers`, `franklinwh_<node>` (`fwh_dc_<node>` once moved); changing those would create a
second device and orphan every entity already discovered (the move below is the one planned change). `sw_version` reads "Direct Connect Bridge v" and
this bridge's version, and that prefix is how the bridge recognises its *own* entities
on a broker shared with other FranklinWH publishers. The aGate's firmware is shown as
the hardware version when known. Developer detail:
[Sending data to Home Assistant over MQTT](../developers/mqtt.md#identity).


### The `fwh_dc` ids (#252)

!!! warning "Field test only (#855)"
    **This release keeps the original ids** (`franklinwh_<node>`, `franklinwh-local/`) and never
    moves on its own. 0.5.59 moved existing installs automatically on their first start; it
    has been withdrawn, and an install it already moved **stays on `fwh_dc`** (moving back
    would break it again). The move described here is being field-tested in a separate
    pre-release, run only after a Home Assistant backup and your confirmation.

The `fwh_dc` ids are device `fwh_dc_<node>`, entities `fwh_dc_<node>_<key>` and topics under
`fwh_dc/`, replacing `franklinwh_<node>` and `franklinwh-local/`, names the Modbus Bridge and
FWHAI use too. **Entity ids and device names don't change.**

Where the move runs (0.5.59, or the field-test build), it runs once per gateway:

1. The new entities are published on the **same device** (it carries both identifiers
   while it moves), so Home Assistant adds them with `_2` ids.
2. The old discovery configs are removed (QoS 1, read back), and Home Assistant drops the
   old entities.
3. Each new entity is renamed into the old entity's id, and what you set on it is copied
   across: name, icon, area, labels, aliases, hidden or disabled by you, and its display
   options. History and long-term statistics follow the entity id.
4. The old retained topics under `franklinwh-local/` are removed.

The **MQTT** tab shows the ids and what the move did (entities moved, how many kept your
settings, and any problem). The values published while the move runs (about a minute)
land under the `_2` ids, not in the main history.

**Automations that pick an entity through its device** (a *Device* trigger, condition or
action, which names the entity by its registry row) don't follow: the rows are new, and
Home Assistant turns those automations off on its next restart ("Unknown entity").
The MQTT tab and the log name each one; open it and choose the entity again. Automations
that use the entity id (*Entity* or *State* triggers, templates) keep working.

It needs Home Assistant's API to rename entities: the add-on has it; in Docker, add your
Home Assistant under **Home Assistant → Instances** with an administrator's token. **Without
it, or while another bridge still publishes the old topics, nothing moves**: the old ids
stay, the MQTT tab says why, and the move is tried again on the next start.

On a moved install, if you read the topics yourself (Node-RED, your own MQTT automations),
change `franklinwh-local/` to `fwh_dc/`. A prefix you set yourself (`MQTT_PREFIX`) is kept.

---

## The entities

![The MQTT tab: the Home Assistant ids, the filters, the published groups and the entity list](../images/home-assistant/04-entities.png)

The tables below list every entity the bridge can publish. Which ones appear depends on
the [entity groups](#entity-groups) that are on and on each entity's [Source](#source).

### Sensors

![The MQTT tab filtered to sensors](../images/home-assistant/05-sensors.png)

| Key | Name | Unit | Group | Source |
|---|---|---|---|---|
| `soc` | State of Charge | % | core | local |
| `mode` | Operating Mode | — | core | local |
| `grid_w` | Grid Power | W | power | local |
| `solar_w` | Solar Power | W | power | local |
| `battery_w` | Battery Power | W | power | local |
| `load_w` | Load Power | W | power | local |
| `load_forecast` | Load Forecast (this hour; the next 48 hours as a `forecast` attribute) | kW | power | local |
| `tou_schedule` | TOU Schedule: the FranklinWH TOU schedule's name. Attributes: utility, last changed in the app, last checked, rate unit, and today's blocks with their buy and sell rates | — | core | cloud |
| `tou_dispatch_now`, `tou_dispatch_next` | TOU Dispatch Now / Next: what the TOU block has the battery do, and the next change. Attributes: start, end | — | core | cloud |
| `tou_tariff_now`, `tou_tariff_next` | TOU Tariff Now / Next: the price band (Off-peak, Mid-peak, On-peak, Super off-peak), and the next change. Attributes: buy, sell, start (and end for now), rate unit | — | core | cloud |
| `generator_w` | Generator Power | W | power | local |
| `battery_status` | Battery State (Charging / Discharging / Standby; lower case before #770) | — | power | local |
| `grid_voltage_v` | Grid Voltage | V | power | local |
| `grid_frequency_hz` | Grid Frequency | Hz | power | local |
| `solar_today_kwh` | Solar Today | kWh | energy | local |
| `grid_import_today_kwh` | Grid Import Today | kWh | energy | local |
| `grid_export_today_kwh` | Grid Export Today | kWh | energy | local |
| `battery_charge_today_kwh` | Battery Charged Today | kWh | energy | local |
| `battery_discharge_today_kwh` | Battery Discharged Today | kWh | energy | local |
| `load_today_kwh` | Home Load Today | kWh | energy | local |
| `ambient_temp_c` | Ambient Temperature | °C | diagnostic | local |
| `run_status` | Run Status | — | diagnostic | local |
| `run_status_desc` | Run Status Description | — | diagnostic | local |
| `latency_ms` | Round-trip Latency | ms | diagnostic | local |
| `net_in_use`, `net_available`, `net_write_safety`, `net_fallback` | Network In Use, Networks Available, Network Write Safety (Redundant / Single path), Network Fallback (the aGate's network, read every few minutes; None when empty) | — | diagnostic | local |
| `net_wifi_signal`, `net_4g_signal` | WiFi Signal, 4G Signal | %, — | diagnostic | local |
| `net_if_eth0`, `net_if_eth1`, `net_if_wifi`, `net_if_4g` | Ethernet 0, Ethernet 1, WiFi Link, 4G Link (Active / Available / Off / Down) | — | diagnostic | local |
| `net_cloud`, `net_cloud_endpoint`, `net_cloud_via` | Cloud Connection (Connected / Not connected), Cloud Endpoint, Cloud Connection Via (the aGate's own link to the FranklinWH cloud) | — | diagnostic | local |
| `status_grid_status` | Grid Status (Connected / SimulatedOffGrid / Outage / OffGrid) | — | core | local |
| `active_reserve_pct` | Active Reserve SOC | % | core | local |
| `device_firmware` | Firmware Version | — | diagnostic | local |
| `relay_main1`, `relay_main2`, `relay_grid2`, `relay_black_start` | Main Relay 1, Main Relay 2, Grid Relay 2, Black Start Relay (binary sensors) | — | diagnostic | local |
| `status_vpp` | VPP Active (binary sensor) | — | core | local |
| `offgrid_reason` | Off-Grid Reason (user requested / grid outage / unknown) | — | core | local |
| `offgrid_min` | Off-Grid Duration | min | core | local |
| `circuit_1_power_w` … `circuit_3_power_w` | Smart Circuit 1–3 Power | W | power | local |
| `circuit_1_today_kwh` … `circuit_3_today_kwh` | Smart Circuit 1–3 Energy Today | kWh | energy | local |
| `v2l_power_w` | V2L Power | W | power | local |
| `v2l_export_kwh`, `v2l_import_kwh` | V2L Export Energy, V2L Import Energy (lifetime) | kWh | energy | local |
| `generator_state` | Generator State (Standby / OFF, Running / ON, Cooldown, Fault; *genStat 1 (unconfirmed)* with no generator model or rating, #245) | — | power | local |
| `generator_enabled` | Generator Enabled (binary sensor) | — | diagnostic | local |
| `generator_today_kwh` | Generator Today | kWh | energy | local |
| `active_alarms` | Active Alarms | — | diagnostic | local |
| `reserve_backup_pct` | Emergency Backup Reserve SoC | % | core | local |
| `offgrid_reconnect_soc` | Off-grid Reconnect SoC | % | core | local |
| `grid_soft_limit`, `grid_hard_limit` | Grid Soft Limit, Grid Hard Limit (*Unlimited*, or kW) | — | diagnostic | local |
| `grid_import_limit` | Grid Import Limit (*Unlimited*, or kW; only on firmware that reports it) | — | diagnostic | local |
| `grid_export_enabled`, `pcs_discharge_enabled` | Grid Export Enabled, PCS Discharge Enabled (binary sensors) | — | diagnostic | local |
| `relay_generator` | Generator Relay (binary sensor) | — | diagnostic | local |
| `serial_number` | Serial Number | — | diagnostic | local |
| `apower_count` | aPower Count | — | diagnostic | local |
| `apower_1_soh_pct` … `apower_15_soh_pct` | aPower 1–15 SoH | % | diagnostic | local |
| `apower_1_temp_max_c` … `apower_15_temp_max_c`, `apower_1_temp_min_c` … `apower_15_temp_min_c` | aPower 1–15 Max Cell Temperature, Min Cell Temperature | °C | diagnostic | local |
| `apower_1_voltage_v` … `apower_15_voltage_v` | aPower 1–15 Voltage | V | diagnostic | local |
| `apower_1_current_a` … `apower_15_current_a` | aPower 1–15 Current | A | diagnostic | local |
| `max_charge_w`, `max_discharge_w` | Max Charge Power, Max Discharge Power | W | diagnostic | modbus |
| `force_result` | Battery Command Result | — | core | modbus |
| `force_elapsed_s` | Battery Command Elapsed | s | core | modbus |
| `force_setpoint_w` | Battery Command Setpoint | W | core | modbus |

**Load Forecast** (#713) is the home load the bridge expects this hour, in kW, with the next
48 hours in its `forecast` attribute for HAEO and similar optimisers. How it is learnt, its
attributes and how to keep it out of the recorder are in
[HEMS → Load forecast](hems/load-forecast.md).

The six daily `kWh` counters are published as `total_increasing` with the `energy` device
class, which is what the **Home Assistant Energy dashboard** needs. They come out of the
same payload the bridge already polls, so they cost nothing extra.

`battery_status` is derived from the sign of battery power: negative is charging,
positive is discharging, zero is standby.

**Grid Status** is *SimulatedOffGrid* when the aGate is off grid because someone asked it
to be, and *Outage* when it is off grid with no request the bridge knows about. A real
outage has not been measured yet, so *Outage* means "not requested", not a confirmed
outage. *OffGrid* means off grid with the cause unknown. **Active Reserve SOC** is the
reserve of the operating mode in use. **Grid Voltage** is the aGate's service voltage (1707 `gridLineVol`), and **Grid
Frequency** the grid frequency (1707 `gridFreq`). A relay is on when it conducts. Mock gateways don't
publish the relays, because the emulator doesn't model them.

**VPP Active** is on while a VPP programme (1707 programme 9) controls the aGate.
**Off-Grid Reason** and **Off-Grid Duration** have a value only while the aGate is off
grid, and are unknown on the grid; the duration counts from the first poll that saw it off
grid, so after a bridge restart it starts again. **Smart Circuit 1–3 Power and Energy
Today**, **V2L Power and Energy**, and **Generator State and Enabled** come from the
smart-circuit meter and generator read every 60 seconds (the same read as the scheduler's
sensors); a circuit or V2L port that isn't read stays unknown, and mock gateways don't
publish the meter ones, because the emulator reports no meter. A circuit's energy today
counts from its first reading of the day. **Active Alarms** counts the alarms System view
lists for the gateway: the devices' own and the bridge's open alerts for it.

All of these read-only sensors (#1030) come from the aGate's Direct Connect API unless
the Source says `modbus`; none of them is a control:

- **Emergency Backup Reserve SoC** is that mode's reserve from the mode list (1726) every
  poll reads. **Off-grid Reconnect SoC** is the 1723 `offgridSoc` every poll reads: the
  **Reconnect SoC** of Control → Off-grid. The **Go Off-Grid** switch shows only whether
  off-grid was requested.
- **Grid Soft Limit**, **Grid Hard Limit**, **Grid Import Limit**, **Grid Export
  Enabled** and **PCS Discharge Enabled** are the 1701 installer limits, the same values
  as the Grid tab (where the soft limit is shown as the import cap and the hard limit as
  the export limit). A limit of -1 shows as *Unlimited*, any other as kW. Grid Import
  Limit appears only on firmware that reports `gridImportLimit` (present on V12R02B60D00,
  absent on V12R02B30D06).
- **Generator Relay** is 1709 `genRelayOpen`: on for 1, as for the other relays (FranklinWH's
  "open"). Mock gateways don't publish it.
- The 1701 limits and the 1709 relay change rarely, so they are read every 10 minutes,
  not every poll, and again after the gateway reconnects.
- **Serial Number** and **aPower Count** come from the login every poll makes (1101
  `IBG_SN`, `FHP_NUM`).
- **aPower N SoH, Max Cell Temperature, Min Cell Temperature, Voltage and Current** are
  each aPower's 1705 battery read (`batSoh`, the hottest and coolest of `batTemp`,
  `batTotalVolt`, `currGrp`) in the 60-second device read, named by its id in the aGate's
  device list (1105), as the Battery tab names it. They are published only for the aPowers
  the gateway lists, and appear after its first device read. **Current** is the current's
  size, as System view shows it: which way it flows is not established from its sign.
- **Max Charge Power** and **Max Discharge Power** are the ratings the Modbus client
  (this bridge) reads (SunSpec 702, kept for an hour), the same as the Grid tab's
  inverter maximums. They are published only while the Modbus client is on, and are
  unknown when it can't reach the Modbus TCP Server (aGate :502).
- **Battery Command Result**, **Elapsed** and **Setpoint** are the force this bridge
  holds: the last Battery Command's result, and while a force runs, the seconds since it
  started and its power in W (positive charges, negative discharges). Published only while
  the Modbus client is on.

### Controls (writable)

![The MQTT tab filtered to writable entities](../images/home-assistant/06-controls.png)

| Key | HA type | Options | Source |
|---|---|---|---|
| `operating_mode` | `select` | Time-of-Use · Self-Consumption · Emergency Backup | local |
| `smart_circuit_1` | `switch` | ON / OFF | local |
| `smart_circuit_2` | `switch` | ON / OFF | local |
| `smart_circuit_3` | `switch` | ON / OFF | local |
| `off_grid` | `switch` | ON / OFF, Go Off-Grid | local |
| `reserve_soc_tou` | `number` | 0–100 %, TOU Reserve SOC | cloud |
| `reserve_soc_self` | `number` | 0–100 %, Self-Consumption Reserve SOC | cloud |
| `battery_command` | `select` | Not Active · Force Charge · Force Discharge · Force Standby · Release | modbus |
| `battery_command_power` | `number` | 0–5000 W in steps of 100, Command Power | modbus |
| `battery_command_power_pct` | `number` | 0–100 % in steps of 5, Command Power % | modbus |
| `battery_command_duration` | `number` | 0–7200 s in steps of 60, Command Duration | modbus |
| `battery_command_target_soc` | `number` | 0–100 % in steps of 5, Target SoC | modbus |

The publisher subscribes to `…/control/+/set` and routes by the key in the topic.

**Reserve SoC goes through the FranklinWH cloud.** The aGate discards a reserve written
over the local API, so the two reserve numbers write through the cloud, as the bridge's
own Control page does. Emergency Backup has no number: its reserve is fixed at 100 %. They appear only when your FranklinWH cloud credentials are set in
Settings and they are for this gateway's aGate, and leave Home Assistant when they no
longer are (see *Source* below). Mock gateways never have them. Each number
shows the reserve the aGate reports locally every poll, so a change made in the app shows
up too. The result of each change is in the bridge's log.

**Battery Command** is **Control → Battery Control**, with the Modbus Bridge's entity
names and ranges. Set **Command Power** (watts) or **Command Power %** (of the aGate's
rating; the last one set wins), and optionally **Command Duration** and **Target SoC**,
then choose *Force Charge*, *Force Discharge* or *Force Standby* in **Battery Command**;
*Release* (or *Not Active*) ends the force. The numbers are the same staged values
Battery Control shows, and the force runs the same way: over the Modbus TCP Server (aGate
:502), with the bridge's watchdog ending it at the duration or target, recorded like a
force from Battery Control. The controls are published only while the Modbus client is
switched on in Settings → Integrations → Modbus client (see *Source* below); a refusal is in the bridge's log. **Battery Command** shows the
force this bridge holds on the gateway. Mock gateways don't have these controls: they
have no Modbus TCP Server.

**Smart-circuit schedules are not published**: the gateway discards that write, and an
HA control that silently does nothing is worse than no control.

### Source

The **Source** column says where each entity's value comes from, or where a control
writes (#711):

| Source | What it is | Published |
|---|---|---|
| `local` | The aGate's Direct Connect API, which the bridge polls | Always |
| `cloud` | The FranklinWH cloud | Only while your FranklinWH cloud credentials are set and are for this gateway's aGate |
| `modbus` | This bridge's Modbus client, to the aGate's Modbus TCP Server (:502) | Only while the Modbus client is on (Settings → Integrations → Modbus client) |

The TOU entities are worked out once a minute from the bridge's latest copy of the
TOU schedule (Scheduler → FranklinWH TOU), so they cost no cloud read. The copy is read
at start-up, when TOU mode is set, once a day and on **Sync now**. The cloud gives the
rates without a unit; they're taken as your currency per kWh, so please check them
against the FranklinWH app.

The bridge checks every poll. When a source turns on, its entities appear in Home
Assistant; when it turns off, they are removed (not left *unavailable*). Mock gateways are
never published to Home Assistant; the setup wizard's **Yes** to publishing turns it on for
real gateways only.

### Entity groups

![The published-groups switches at the top of the MQTT tab](../images/home-assistant/07-entity-groups.png)

Publishing is opt-in per group, from the MQTT tab. All five were enabled on the bridge
read live, and all five are on by default:

| Group | Label |
|---|---|
| `core` | Core (SoC / mode) |
| `power` | Power flows |
| `energy` | Energy (today, kWh) |
| `diagnostic` | Diagnostic |
| `controls` | Controls (writable) |

Turning a group off reduces both MQTT traffic and the number of HA entities. Each change is
a line in the app log (**Logs**) with the groups switched on and off and who changed them.

### The bridge's own device

A separate device, **FranklinWH Direct Connect Bridge**, holds what belongs to the bridge
rather than to a gateway. Its entities are diagnostic and don't depend on the groups
above:

| Key | Name | HA type | State |
|---|---|---|---|
| `heartbeat` | Bridge heartbeat | `sensor` (timestamp) | Sent every minute while MQTT is connected |
| `bridge_problem` | Bridge problem | `binary_sensor` (problem) | On while any alert is open |
| `bridge_version` | Bridge Version | `sensor` | This bridge's version, e.g. `0.5.50` (#706) |

![Bridge Version in Home Assistant: Details, with its attributes](../images/home-assistant/22-bridge-version-entity.png)

**Bridge Version**'s attributes say how this bridge runs:

| Attribute | What it holds |
|---|---|
| `install_type` | `ha_addon_haos`, `ha_addon_supervised`, `docker`, `podman`, `pip` or `dev` |
| `home_assistant` | The Home Assistant version, for the add-on; else empty |
| `platform` | `os`, `arch` (CPU) and `python` |
| `integrations` | `local` (on, number of gateways), `cloud` (signed in, sign-in state), `modbus` (this bridge's Modbus client on), `mqtt` (on), `ha_instances` (enabled Home Assistant instances) |
| `libraries` | The installed version of each FranklinWH and shared library the bridge depends on, e.g. `franklinwh-direct-connect-api`, `franklinwh-cloud`, `hems`; empty when one isn't installed |

It is sent when the bridge connects, with every heartbeat, and as soon as an integration
changes (a gateway added, the cloud signed in, the Modbus client switched on). It holds
counts and versions only: no serial, address, account or install id.

### MQTT actions

![The MQTT actions menu on the MQTT tab](../images/home-assistant/08-republish-clear-ha.png)

**Detect broker**, **Scan conflicts**, **Republish**, **Unpublish** and **QoS** are in the
**MQTT actions** menu on the MQTT tab; **Refresh** stays beside it. Each one opens a dialog
that says what it does, when you need it, its impact, and its downsides and warnings, with a
button to run it. The result stays in the dialog.

Each run is a line in the app log (**Logs**) with who ran it and the result; Republish,
Unpublish and the QoS also go in **Logs → Audit trail**.

### Republish and Unpublish

Both act on the **gateway selected at the top**, not on every gateway.

| Action | What it does |
|---|---|
| **Republish** | Sends this gateway's discovery configs again, using the groups that are switched on. If the gateway was unpublished, it turns publishing **back on** (saved) and its entities return within a poll. |
| **Unpublish** | Removes this gateway from Home Assistant **and keeps it removed**. It turns the gateway's publishing off (saved, so it survives restarts) and waits for its poller to stop. It then removes every retained topic this bridge can publish for it: discovery configs of all groups, state and availability. Finally it reads the broker back and reports how many topics were removed, and any it could not remove. Before you confirm, it shows how many topics it will remove. History already in Home Assistant stays. The gateway keeps polling, and recording if history is on. |

Nothing outside this bridge is touched. The topic list comes from the bridge's own entities
for that gateway, never from a wildcard, so other gateways and other FranklinWH software
(Modbus Bridge, FWHAI) are left alone. Every Unpublish is recorded in **Logs → Audit trail**.

Disabling or removing a gateway in Settings → Gateways removes its entities the same way
([Multiple gateways](multi-gateway.md)).

### QoS

![MQTT actions → QoS: the three levels with their pros and cons](../images/home-assistant/21-mqtt-qos.png){ width="480" }

**MQTT actions → QoS** (or the **QoS** chip beside the menu) sets the MQTT delivery level
for everything this bridge publishes (values, discovery, availability, alerts, the bridge's
own device) and for the Home Assistant commands it receives, on every gateway. It starts at
**0**. Home Assistant is told the level in each entity's discovery, so it subscribes at it
too.

| QoS | Pros | Cons |
|---|---|---|
| **0**, at most once | The lightest: one packet per message. Values are retained and sent again every poll, so a lost one is replaced at the next poll | A message can be lost, including a command from Home Assistant (the switch flips back) |
| **1**, at least once | Every message is acknowledged and sent again until it arrives: commands are not lost | A message can arrive twice (a command then sets the same value twice); about twice the packets |
| **2**, exactly once | Never lost, never duplicated | Four packets per message: the slowest and the most broker load |

Try **1** when commands from Home Assistant get lost, for example on Wi-Fi or with the
broker on another network.

Switching saves the level; each gateway's publisher then reconnects and sends everything
again at it, so its entities are unavailable for a few seconds. A broker set to a lower
maximum QoS delivers at its own maximum. The change is a line in the app log, with the old
and new level and who changed it.

### Why Operating Mode appears twice

![Searching the MQTT tab for Operating Mode: one sensor and one select](../images/home-assistant/09-operating-mode-twice.png)

There is an **Operating Mode** sensor (read-only) and an **Operating Mode** select (the control).
Both show the same value. The sensor is redundant. Removing it removes a Home Assistant entity,
so it will go with the planned clean-up work, not in a quick fix.

---

## Sharing a broker with other FranklinWH software

![MQTT actions → Scan conflicts: what it does, when you need it and its impact, before Scan](../images/home-assistant/10-sharing-a-broker.png)

If you also run the FranklinWH Modbus Bridge or FWHAI against the same aGate and the same
broker, each publishes the gateway under **its own node id** — so the same physical device
shows up in Home Assistant as *duplicate devices*. That is the real failure mode, and it
is not a topic collision.

**MQTT actions → Scan conflicts** fills the MQTT tab's **Broker producers** panel: it scans the broker (a read-only sniff of a couple
of seconds) and lists any other FranklinWH publishers it finds, saying plainly "No other
FranklinWH producers on this broker — clean" when there are none. There is also an
**orphans** purge for discovery configs left behind by a node this bridge no longer
publishes; it is computed against *every* registered gateway, so on a multi-gateway
install one gateway's purge cannot delete another's entities.

---

## Shorter names in Home Assistant

![Before: every history row starts with the full device name](../images/home-assistant/17-names-history-before.png)

Home Assistant builds each entity's friendly name from **the device name + the entity
name**: *FranklinWH Direct 0A1B2C3D* + *Battery State*. On a phone, or in a history graph
with many rows, the device part fills the space. Every row is cut to the same
"FranklinWH Dir…", and you can't tell the rows apart.

You can shorten the device name in Home Assistant yourself. It takes a minute, and
nothing else changes.

**Steps**

1. In Home Assistant, open **Settings → Devices & services → Devices** and select the
   bridge's device (*FranklinWH Direct …*).
2. Select the **pencil** (Edit settings) at the top right.

   ![The device's Edit settings dialog in Home Assistant](../images/home-assistant/18-names-edit-device.png)

3. Type a short **Name**. Keep part of the serial (for example the last 4 characters,
   `aGate 2C3D`) so that two aGates never share a name.
4. Select **Update**.

   ![The device after renaming: the page title shows the new name, aGate 2C3D](../images/home-assistant/19-names-device-renamed.png)

Every entity's friendly name now starts with the new name:

![After: the history rows read "aGate 2C3D ▸ Battery State"](../images/home-assistant/20-names-history-after.png)

**What stays the same**

- **Entity IDs** (`sensor.franklinwh_direct_…`), so automations, dashboards and scripts
  keep working.
- **History and long-term statistics**, which follow the entity ID.
- **Your name survives republishing.** When the bridge republishes its devices (for
  example **Republish** on the MQTT tab), Home Assistant keeps a name you set yourself.
  The bridge's own name doesn't override it. To go back, open the dialog again and clear
  the name.

If Home Assistant offers to rename the **entity IDs** as well, choose **no**, unless you're
ready to update every automation and dashboard that uses them.

A setting in the bridge to choose this name before publishing, with a preview, is planned
([#320](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/320)).

---

## Reinstalling, and keeping your history

![Home Assistant's Settings → Entities page, where an entity id is changed](../images/home-assistant/11-reinstalling-entity-ids.png)

An **upgrade** keeps your entities. A **remove-and-reinstall** is the case that costs
people history: Home Assistant still holds the old entity under its id, the newly
discovered one lands as `_2`, and its history starts at zero — usually noticed weeks later
in the Energy dashboard.

The fix is Home Assistant's own and copies no data: free the old entity id, then rename the
new entity to it. History and long-term statistics follow the id.

- [INSTALL.md → Reinstalling](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/INSTALL.md#reinstalling-read-this-before-you-remove-anything)
  — the steps.
- [HA_HISTORY.md](../HA_HISTORY.md) — the whole question, including why merging an old
  series into a new one by hand is **discouraged**, and what has to match before two series
  may be joined at all. The trap: this bridge's energy sensors are **daily** counters, so
  matching units do not make them the same series as a lifetime counter.

---

## The Home Assistant tab

![The Home Assistant tab: Instances, Browse entities and Published by bridge](../images/home-assistant/12-ha-tab.png)

![The Home Assistant tab on a phone](../images/home-assistant/12-ha-tab-390.png){ width="320" }

### In the sidebar

**Home Assistant** in the sidebar opens into the tab's parts, one click each, like
Settings, Scheduler, Network, Solar and Control. Click the arrow beside it to open or close
the list; with the sidebar collapsed, hover the icon. A phone has no sidebar: open
**More** → **HA**, then use the tabs at the top of the page.

| Sidebar entry | What it does | Use it when |
|---|---|---|
| **Instances** | The Home Assistants the bridge reads from and sends notifications through. | You add a Home Assistant, change its token, or one stops answering. [Instances](#instances) |
| **Browse entities** | Lists a Home Assistant's entities, and exposes the ones the Scheduler may use. | A schedule should read or control a Home Assistant entity. [Exposing entities](#exposing-entities) |
| **Published by bridge** | What the bridge publishes into Home Assistant over MQTT, with the Dashboard card on top. | You want to see which entities the bridge sends, and under which prefix. [Published by bridge](#published-by-bridge) |
| **Dashboard card** | Opens **Published by bridge** at the Dashboard card. | You want a ready-made Home Assistant card for this gateway. [Dashboard card](#dashboard-card) |

![Sidebar: Home Assistant opened into Instances, Browse entities, Published by bridge and Dashboard card (mock gateway)](../images/home-assistant/17-sidebar-group.png)

![On a phone: More, then HA (mock gateway)](../images/home-assistant/17-sidebar-group-390.png){ width="320" }

Which notifications work on which phone and Home Assistant setup:
[What works where](ha-setup-and-notifications.md#what-works-where-support-matrix).

### Instances

![Add instance: Name, Base URL, Long-lived token, Default and Enabled, with Test](../images/home-assistant/13-instances.png)

**Add instance** adds a Home Assistant with a name, a base URL and a long-lived token.
Tick **Default** for the one the bridge uses first, and **Enabled** to use it. **Test**
checks the connection before you **Save**. Each instance card has **Edit**, **Disable**
(or **Enable**) and **Remove**. **Disable** keeps the instance, its notification device aliases and its
delivery history, and stops using it until you enable it again. In the HA add-on the
Supervisor provides the token and URL automatically, so notifications work without
configuring anything.

Use it first: Browse entities, the Scheduler's Home Assistant values and actions, the
Dashboard card and notifications all need an enabled instance.

When that Home Assistant also runs richo's FranklinWH integration (`franklin_wh`), the
setup wizard's Home Assistant check says so and how to turn it off when you're ready:
[The FranklinWH integration (richo)](tour.md#the-franklinwh-integration-richo).

### Exposing entities

![Browse entities, with sun.sun exposed to the scheduler](../images/home-assistant/14-exposing-entities.png)

Browse an instance's entities (filterable by instance and domain) and **expose** the ones
you want. Exposing is what makes an entity available to the Scheduler as
`ha:<instance>:<entity_id>` — see
[Scheduler → Conditions](scheduler/conditions.md#home-assistant-entities). Only exposed
entities are offered and evaluated. (Each scheduler tick still fetches the instance's state
list and keeps the exposed ones.)

Sidebar: **Home Assistant → Browse entities**. What exposing an entity gives the Scheduler:

- **Conditions:** the entity is a value in the condition picker (entry, exit and **Only
  if** guard rows), in a group named after the instance. See
  [Home Assistant entities](scheduler/conditions.md#home-assistant-entities).
- **{x} values in messages:** the **Insert a value** dialog offers it, as
  `%ha:<instance>:<entity_id>%`, with the same formats as the bridge's values. See
  [Placeholders in notifications](scheduler/actions.md#placeholders-in-notifications).
- **Entity actions:** **+ entity** lists the exposed entities that can be controlled
  (switch, input_boolean, light, select, input_select, number, input_number, button,
  scene, script). See [Home Assistant actions](scheduler/actions.md#home-assistant-actions).

An entity that isn't exposed is in none of these pickers. With nothing exposed, the
pickers link here.

### Notification devices

![Settings → Integrations → Notifications: Push notifications, the Notifications check and the triggers](../images/home-assistant/15-notification-devices.png)

Notification devices are not on the Home Assistant tab: they are in
**Settings → Integrations → Notifications**. Register notification targets, test one, or broadcast to all of them. These are what a
schedule's notify rows and the bridge's own alerts (an interrupted dispatch, for
instance) send to.

A separate set of **notification triggers** — the bridge's own standing alerts, as
opposed to a schedule's notify action — lives under
**Settings → Integrations → Notifications**, with a test button and its own log.

Step by step, with what each event sends and what is not yet available:
[Home Assistant setup and notifications](ha-setup-and-notifications.md).

### Published by bridge

Sidebar: **Home Assistant → Published by bridge**. The entities this bridge publishes into
Home Assistant over MQTT: each one's name, key and unit, and whether MQTT is on, with its
prefix and discovery prefix. The [Dashboard card](#dashboard-card) is at the top. Use it to
check what the bridge sends before you look for an entity in Home Assistant. Turning
publishing and entity groups on or off is on the **MQTT** tab:
[Entity groups](#entity-groups).

### Dashboard card

![Published by bridge → Dashboard card, after Build](../images/home-assistant/16-dashboard-card.png)

Sidebar: **Home Assistant → Dashboard card**: opens **Published by bridge** at this card.

A ready-made Home Assistant card with this gateway's entities. The bridge finds each entity
in Home Assistant's entity registry by the unique id it publishes, so the card has the
entity id Home Assistant gave it, even when it was renamed or changed by hand (#1028). If
the registry can't be read, the bridge matches the entities by name instead; then an
entity whose id was changed by hand is listed as not found. **Bridge problem** is in the
**Diagnostics** part. Choose **Grouped** or **Single card**, and whether to include
the **Diagnostics**. Each row has its own short name, such as *State of charge*, so Home
Assistant doesn't put the device name in front of every row; the card's title names the
device once (#851).

1. **Build**, then **Copy**.
2. In Home Assistant, open a dashboard → **⋮** (top right) → **Edit dashboard**.
3. **+ Add card** → **Manual**.
4. Replace the example with the copied card → **Save**, then **Done**.

Entities this gateway publishes that Home Assistant doesn't have are listed by name under
the card and left out of it. If none are found, the card says so: check that publishing is
on (**MQTT** tab) and that the Home Assistant under **Home Assistant → Instances** is the
one that uses this bridge's MQTT broker.
