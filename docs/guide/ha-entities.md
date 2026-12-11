# Home Assistant entities

[Back to the guide index](index.md) · [Home Assistant and MQTT](home-assistant.md) ·
[Energy dashboard](ha-energy-dashboard.md) · [Dashboard card](ha-dashboard-card.md)

Every entity the bridge can publish to Home Assistant, grouped as Home Assistant's device
page groups them: **Controls**, **Sensors** and **Diagnostic** on the gateway's device
(**FranklinWH Direct &lt;last 8 of the serial&gt;**), then the bridge's own device. The
tables are generated from `publish/entities.py`, so they match what the bridge publishes.

The devices nest as the system does: **Bridge → aGate → aPower**. Each gateway's device
is connected via the bridge's own device, and each aPower has a device of its own,
**aPower &lt;last 4 of its serial&gt;**, connected via its gateway's device
([Each aPower's device](#each-apowers-device)). Home Assistant shows the link on the device
page.

Which ones appear depends on the [entity groups](home-assistant.md#entity-groups) that are
on, and on each entity's [Source](#source).

<span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.76</span>

Every entity has its own icon, the FranklinWH HA Integrator's where the entity is the same.
The Smart Circuit switches show an AU socket on an AU aGate and a US socket otherwise. The
battery SoCs and **Bridge problem** keep Home Assistant's own icon, which follows the level
or the problem state. You can change any icon in the entity's settings in Home Assistant.

![The MQTT tab: the Home Assistant ids, the filters, the published groups and the entity list](../images/home-assistant/04-entities.png)

**How to read the tables**

- **Key** is the field in the state JSON and the last part of the entity's unique id.
- **Entity id** is the id Home Assistant gives the entity when it is first discovered:
  the domain, then the device name and the entity name in lower case. `<id>` is the last
  8 characters of the gateway's serial number, in lower case. Home Assistant adds `_2` when
  the id is taken, and you can change an id yourself, so check the entity's settings in
  Home Assistant when an id doesn't match.
- **Read every** is how often the value is read. *Each poll* is the gateway's poll
  interval, 30 seconds unless you changed it.
- **Source** is where the value comes from: [Source](#source).

---

## Controls

![The MQTT tab filtered to writable entities](../images/home-assistant/06-controls.png)

The writable entities (the **Controls (writable)** group). Each control's state is read
back every poll.

| Key | Name | Entity id | HA type | Options | State read every | Source |
|---|---|---|---|---|---|---|
| `operating_mode` | Operating Mode | `select.franklinwh_direct_<id>_operating_mode` | `select` | The modes the aGate lists: Time-of-Use · Self-Consumption · Emergency Backup · Smart Energy Dispatch (with the Cloud API, see below) | Each poll | local |
| `smart_circuit_1` | Smart Circuit 1 | `switch.franklinwh_direct_<id>_smart_circuit_1` | `switch` | ON / OFF | Each poll | local |
| `smart_circuit_2` | Smart Circuit 2 | `switch.franklinwh_direct_<id>_smart_circuit_2` | `switch` | ON / OFF | Each poll | local |
| `smart_circuit_3` | Smart Circuit 3 | `switch.franklinwh_direct_<id>_smart_circuit_3` | `switch` | ON / OFF | Each poll | local |
| `reserve_soc_tou` | TOU Reserve SoC | `number.franklinwh_direct_<id>_tou_reserve_soc` | `number` | 0–100 % | Each poll | cloud |
| `reserve_soc_self` | Self-Consumption Reserve SoC | `number.franklinwh_direct_<id>_self_consumption_reserve_soc` | `number` | 0–100 % | Each poll | cloud |
| `off_grid` | Go Off-Grid | `switch.franklinwh_direct_<id>_go_off_grid` | `switch` | ON / OFF | Each poll | local |
| `battery_command` | Battery Command | `select.franklinwh_direct_<id>_battery_command` | `select` | Not Active · Force Charge · Force Discharge · Force Standby · Release | Each poll | modbus |
| `battery_command_power` | Command Power | `number.franklinwh_direct_<id>_command_power` | `number` | 0–5000 W in steps of 100 | Each poll | modbus |
| `battery_command_power_pct` | Command Power % | `number.franklinwh_direct_<id>_command_power_2` (see below) | `number` | 0–100 % in steps of 5 | Each poll | modbus |
| `battery_command_duration` | Command Duration | `number.franklinwh_direct_<id>_command_duration` | `number` | 0–7200 s in steps of 60 | Each poll | modbus |
| `battery_command_target_soc` | Target SoC | `number.franklinwh_direct_<id>_target_soc` | `number` | 0–100 % in steps of 5 | Each poll | modbus |
| `control_lock` | Control Lock | `switch.franklinwh_direct_<id>_control_lock` | `switch` (config) | ON / OFF; off for 5 minutes, then on again | On change | bridge |
| `lock_grid` | Lock Grid Disconnect | `switch.franklinwh_direct_<id>_lock_grid_disconnect` | `switch` (config) | ON / OFF | On change | bridge |
| `lock_operating_mode` | Lock Operating Mode | `switch.franklinwh_direct_<id>_lock_operating_mode` | `switch` (config) | ON / OFF | On change | bridge |
| `lock_battery_dispatch` | Lock Battery Dispatch | `switch.franklinwh_direct_<id>_lock_battery_dispatch` | `switch` (config) | ON / OFF | On change | bridge |

The publisher subscribes to `…/control/+/set` and routes by the key in the topic.

**Command Power** and **Command Power %** have names that make the same entity id, so Home
Assistant gives the one discovered second `_2`; which one that is depends on the order
they arrived in. The [Dashboard card](ha-dashboard-card.md) finds each by its unique id.

**Reserve SoC goes through the FranklinWH cloud.** The aGate discards a reserve written
over the local API, so the two reserve numbers write through the cloud, as the bridge's
own Control page does. Emergency Backup has no number: its reserve is fixed at 100 %. They
appear only when your FranklinWH cloud credentials are set in Settings and they are for
this gateway's aGate, and leave Home Assistant when they no longer are (see
[Source](#source)). Mock gateways never have them. Each number shows the reserve the aGate
reports locally every poll, so a change made in the app shows up too. The result of each
change is in the bridge's log.

**Battery Command** is **Control → Battery Control**, with the Modbus Bridge's entity
names and ranges. Set **Command Power** (watts) or **Command Power %** (of the aGate's
rating; the last one set wins), and optionally **Command Duration** and **Target SoC**,
then choose *Force Charge*, *Force Discharge* or *Force Standby* in **Battery Command**;
*Release* (or *Not Active*) ends the force. The numbers are the same staged values
Battery Control shows, and the force runs the same way: over the Modbus TCP Server (aGate
:502), with the bridge's watchdog ending it at the duration or target, recorded like a
force from Battery Control. The controls are published only while the Modbus client (this
bridge) is switched on in Settings → Integrations → Modbus client (see
[Source](#source)); a refusal is in the bridge's log. **Battery Command** shows the force
this bridge holds on the gateway. Mock gateways don't have these controls: they have no
Modbus TCP Server.

### Answers, once per tap

<span class="fwh-pill fwh-pill--fixed">Fixed</span> <span class="fwh-pill fwh-pill--version">0.5.76</span>

A control no longer goes back to its old value until the next poll. After an operating
mode, smart circuit or Go Off-Grid write, the bridge republishes the control's state at once
and polls the aGate again a couple of seconds later. The state it republishes is the value
the write's read-back proved (a changed mode, a smart circuit read back as switched), or
else the value the aGate last reported, never an assumed one. Going off-grid takes the aGate
a moment, so that switch follows on the early poll.

Commands run one at a time per gateway, in the order they came, and no longer on the MQTT
connection's own thread. A second identical command (the same control and value) that
arrives while the first is still waiting or running is ignored: **Last Command Result**
says *Already running: second tap ignored*. A different command still runs, after the
one before it.

**Last Command** and **Last Command Result** ([Sensors](#sensors)) say what was last sent
to the aGate and what came of it, from Home Assistant, the web UI or the scheduler.

<span class="fwh-pill fwh-pill--fixed">Fixed</span> <span class="fwh-pill fwh-pill--version">From 0.5.86</span>

A refused operating mode says why in **Last Command Result** itself, in a few words: for
example *Refused: needs the FranklinWH Cloud API* for Smart Energy Dispatch without the Cloud
API (#1154). The full reason is the entity's `detail` attribute.

### Unavailable entities

<span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">From 0.5.86</span>

The gateway's entities go **unavailable** after 3 failed polls in a row (about a minute
at the default interval), not after one. A short aGate drop-out keeps the last good values
(#1163). A bridge started while the aGate is unreachable shows them unavailable at once,
since there is nothing to keep.

The bridge's own entities, Last Command, Last Command Result, the prices, Smart Dispatch and
the Control Locks, don't follow the aGate at all. They stay available through a drop-out and
go unavailable when the bridge stops. Before, each drop-out made them unavailable, and the
value coming back was logged as a new entry, so one command read as several.

### Control Locks

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.76</span>

Four switches on the aGate device, under its **Configuration** card, keep an accidental
tap from going off-grid, switching the operating mode or dispatching the battery. They
work as the FranklinWH HA Integrator's Control Lock:

| Switch | Guards | Default |
|---|---|---|
| **Control Lock** | Turns the locks below on or off together. Turned off, it turns itself back on after 5 minutes. | On |
| **Lock Grid Disconnect** | **Go Off-Grid** turned on. Reconnecting to the grid is never locked. | On |
| **Lock Operating Mode** | The **Operating Mode** select. | Off |
| **Lock Battery Dispatch** | Running a **Battery Command**. Setting **Command Power**, **Command Duration** or **Target SoC** is not locked. | Off |

A locked command writes nothing. The control goes back to the value the aGate reports,
**Last Command Result** says which switch to turn off (for example *Operating mode locked:
turn off Lock Operating Mode to switch*), and the Audit trail has the refusal.

**To unlock:** turn off the category's switch (**Lock Grid Disconnect**, **Lock Operating
Mode** or **Lock Battery Dispatch**), or turn off **Control Lock** to allow every locked
command for 5 minutes. **Control Lock** turns itself back on after that, also when the
bridge restarts in between (at once, if the 5 minutes ended while it was stopped).

Each gateway has its own locks, kept in the bridge's database across restarts. Each switch
always shows its real state and has a `last_updated` attribute: when it last changed. The
locks apply to Home Assistant only; the web UI asks for confirmation instead. They are
published with the rest of the **Controls (writable)** group.

**Smart-circuit schedules are not published**: the gateway discards that write, and an
HA control that silently does nothing is worse than no control.

### Operating Mode options

<span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.74</span>

The **Operating Mode** select offers the modes the aGate's mode list (1726) names, in the
app's order, as Control → Operating mode shows them: an aGate that lists only Emergency
Backup offers only that, and **Smart Energy Dispatch** appears when the aGate lists it.
Until the gateway's first poll the select offers Time-of-Use, Self-Consumption and
Emergency Backup, as before. The entity and its id are unchanged.

<span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.86</span> Choosing **Smart Energy Dispatch** switches it through the FranklinWH Cloud API
when that is signed in for the gateway (#1145), and the Audit trail records the outcome.
Direct Connect has no way to switch to it (#1015), so without the Cloud API the select
**doesn't offer it**, as cloud entities aren't published without the Cloud API. While it is
the active mode (switched in the FranklinWH app) it stays in the list, so the select shows
it. A choice the bridge can't make anyway, such as a mode the aGate doesn't list, is
**refused**: nothing is written to the aGate, the select goes back to the mode the aGate
reports, and the refusal is in the bridge's log (a warning), the Audit trail and **Last
Command Result**.

There is an **Operating Mode** sensor as well as the select:
[Why Operating Mode appears twice](home-assistant.md#why-operating-mode-appears-twice).

---

## Sensors

![The MQTT tab filtered to sensors](../images/home-assistant/05-sensors.png)

The read-only entities Home Assistant files under **Sensors**: the **Core**, **Power
flows** and **Energy** groups.

| Key | Name | Entity id | Unit | Group | Read every | Source |
|---|---|---|---|---|---|---|
| `soc` | State of Charge | `sensor.franklinwh_direct_<id>_state_of_charge` | % | core | Each poll | local |
| `grid_w` | Grid Power | `sensor.franklinwh_direct_<id>_grid_power` | W | power | Each poll | local |
| `solar_w` | Solar Power | `sensor.franklinwh_direct_<id>_solar_power` | W | power | Each poll | local |
| `battery_w` | Battery Power | `sensor.franklinwh_direct_<id>_battery_power` | W | power | Each poll | local |
| `load_w` | Load Power | `sensor.franklinwh_direct_<id>_load_power` | W | power | Each poll | local |
| `load_forecast` | Load Forecast | `sensor.franklinwh_direct_<id>_load_forecast` | kW | power | 30 min | local |
| `tou_schedule` | TOU Schedule | `sensor.franklinwh_direct_<id>_tou_schedule` | — | core | 1 min, from the bridge's copy | cloud |
| `tou_dispatch_now` | TOU Dispatch Now | `sensor.franklinwh_direct_<id>_tou_dispatch_now` | — | core | 1 min, from the bridge's copy | cloud |
| `tou_dispatch_next` | TOU Dispatch Next | `sensor.franklinwh_direct_<id>_tou_dispatch_next` | — | core | 1 min, from the bridge's copy | cloud |
| `tou_dispatch_remaining` | TOU Dispatch Remaining | `sensor.franklinwh_direct_<id>_tou_dispatch_remaining` | min | core | 1 min, from the bridge's copy | cloud |
| `tou_dispatch_next_start` | TOU Dispatch Next Start | `sensor.franklinwh_direct_<id>_tou_dispatch_next_start` | timestamp | core | 1 min, from the bridge's copy | cloud |
| `tou_dispatch_next_end` | TOU Dispatch Next End | `sensor.franklinwh_direct_<id>_tou_dispatch_next_end` | timestamp | core | 1 min, from the bridge's copy | cloud |
| `tou_tariff_now` | TOU Tariff Now | `sensor.franklinwh_direct_<id>_tou_tariff_now` | — | core | 1 min, from the bridge's copy | cloud |
| `tou_tariff_next` | TOU Tariff Next | `sensor.franklinwh_direct_<id>_tou_tariff_next` | — | core | 1 min, from the bridge's copy | cloud |
| `import_price_now` | Import Price Now | `sensor.franklinwh_direct_<id>_import_price_now` | your currency/kWh | core | 1 min | bridge |
| `export_price_now` | Export Price Now | `sensor.franklinwh_direct_<id>_export_price_now` | your currency/kWh | core | 1 min | bridge |
| `tariff_type` | Tariff Type | `sensor.franklinwh_direct_<id>_tariff_type` | — | core | 1 min | bridge |
| `smart_dispatch_auto` | Smart Dispatch Auto (binary sensor) | `binary_sensor.franklinwh_direct_<id>_smart_dispatch_auto` | — | core | 5 min | bridge |
| `next_dispatch_action` | Next Dispatch Action | `sensor.franklinwh_direct_<id>_next_dispatch_action` | — | core | 5 min | bridge |
| `next_dispatch_time` | Next Dispatch Time | `sensor.franklinwh_direct_<id>_next_dispatch_time` | timestamp | core | 5 min | bridge |
| `cost_today` | Cost Today | `sensor.franklinwh_direct_<id>_cost_today` | your currency | core | 5 min | bridge |
| `credit_today` | Credit Today | `sensor.franklinwh_direct_<id>_credit_today` | your currency | core | 5 min | bridge |
| `storm_hedge_active` | Storm Hedge Active (binary sensor) | `binary_sensor.franklinwh_direct_<id>_storm_hedge_active` | — | core | 1 min, from the cloud watcher's last read | cloud |
| `last_franklinwh_message` | Last FranklinWH Message | `sensor.franklinwh_direct_<id>_last_franklinwh_message` | — | core | 1 min, from the cloud watcher's last read | cloud |
| `franklinwh_app_messages` | FranklinWH App Messages | `sensor.franklinwh_direct_<id>_franklinwh_app_messages` | — | core | 1 min, from the cloud watcher's last read | cloud |
| `last_command` | Last Command | `sensor.franklinwh_direct_<id>_last_command` | — | core | On each command | bridge |
| `last_command_result` | Last Command Result | `sensor.franklinwh_direct_<id>_last_command_result` | — | core | On each command | bridge |
| `generator_w` | Generator Power | `sensor.franklinwh_direct_<id>_generator_power` | W | power | Each poll | local |
| `mode` | Operating Mode | `sensor.franklinwh_direct_<id>_operating_mode` | — | core | Each poll | local |
| `solar_today_kwh` | Solar Today | `sensor.franklinwh_direct_<id>_solar_today` | kWh | energy | Each poll | local |
| `grid_import_today_kwh` | Grid Import Today | `sensor.franklinwh_direct_<id>_grid_import_today` | kWh | energy | Each poll | local |
| `grid_export_today_kwh` | Grid Export Today | `sensor.franklinwh_direct_<id>_grid_export_today` | kWh | energy | Each poll | local |
| `battery_charge_today_kwh` | Battery Charged Today | `sensor.franklinwh_direct_<id>_battery_charged_today` | kWh | energy | Each poll | local |
| `battery_discharge_today_kwh` | Battery Discharged Today | `sensor.franklinwh_direct_<id>_battery_discharged_today` | kWh | energy | Each poll | local |
| `load_today_kwh` | Home Load Today | `sensor.franklinwh_direct_<id>_home_load_today` | kWh | energy | Each poll | local |
| `battery_status` | Battery State | `sensor.franklinwh_direct_<id>_battery_state` | — | power | Each poll | local |
| `status_grid_status` | Grid Status | `sensor.franklinwh_direct_<id>_grid_status` | — | core | Each poll | local |
| `active_reserve_pct` | Active Reserve SoC | `sensor.franklinwh_direct_<id>_active_reserve_soc` | % | core | Each poll | local |
| `grid_voltage_v` | Grid Voltage | `sensor.franklinwh_direct_<id>_grid_voltage` | V | power | Each poll | local |
| `grid_frequency_hz` | Grid Frequency | `sensor.franklinwh_direct_<id>_grid_frequency` | Hz | power | Each poll | local |
| `status_vpp` | VPP Active (binary sensor) | `binary_sensor.franklinwh_direct_<id>_vpp_active` | — | core | Each poll | local |
| `offgrid_reason` | Off-Grid Reason | `sensor.franklinwh_direct_<id>_off_grid_reason` | — | core | Each poll | local |
| `offgrid_min` | Off-Grid Duration | `sensor.franklinwh_direct_<id>_off_grid_duration` | min | core | Each poll | local |
| `generator_today_kwh` | Generator Today | `sensor.franklinwh_direct_<id>_generator_today` | kWh | energy | Each poll | local |
| `circuit_1_power_w` … `circuit_3_power_w` | Smart Circuit 1–3 Power | `sensor.franklinwh_direct_<id>_smart_circuit_<n>_power` | W | power | 60 s | local |
| `circuit_1_today_kwh` … `circuit_3_today_kwh` | Smart Circuit 1–3 Energy Today | `sensor.franklinwh_direct_<id>_smart_circuit_<n>_energy_today` | kWh | energy | 60 s | local |
| `v2l_power_w` | V2L Power | `sensor.franklinwh_direct_<id>_v2l_power` | W | power | 60 s | local |
| `v2l_export_kwh` | V2L Export Energy | `sensor.franklinwh_direct_<id>_v2l_export_energy` | kWh | energy | 60 s | local |
| `v2l_import_kwh` | V2L Import Energy | `sensor.franklinwh_direct_<id>_v2l_import_energy` | kWh | energy | 60 s | local |
| `generator_state` | Generator State | `sensor.franklinwh_direct_<id>_generator_state` | — | power | 60 s | local |
| `reserve_backup_pct` | Emergency Backup Reserve SoC | `sensor.franklinwh_direct_<id>_emergency_backup_reserve_soc` | % | core | Each poll | local |
| `offgrid_reconnect_soc` | Off-grid Reconnect SoC | `sensor.franklinwh_direct_<id>_off_grid_reconnect_soc` | % | core | Each poll | local |
| `force_result` | Battery Command Result | `sensor.franklinwh_direct_<id>_battery_command_result` | — | core | Each poll | modbus |
| `force_elapsed_s` | Battery Command Elapsed | `sensor.franklinwh_direct_<id>_battery_command_elapsed` | s | core | Each poll | modbus |
| `force_setpoint_w` | Battery Command Setpoint | `sensor.franklinwh_direct_<id>_battery_command_setpoint` | W | core | Each poll | modbus |
| `apower_1_soc_pct` … `apower_15_soc_pct` | SoC, on aPower N's device | `sensor.apower_<sn4>_soc` | % | core | 60 s | local |
| `grid_to_battery_w` | Grid Charging Battery | `sensor.franklinwh_direct_<id>_grid_charging_battery` | W | power | Each poll | local |
| `solar_to_battery_w` | Solar Charging Battery | `sensor.franklinwh_direct_<id>_solar_charging_battery` | W | power | Each poll | local |
| `solar_to_grid_w` | Solar Export to Grid | `sensor.franklinwh_direct_<id>_solar_export_to_grid` | W | power | Each poll | local |
| `battery_to_grid_w` | Battery Export to Grid | `sensor.franklinwh_direct_<id>_battery_export_to_grid` | W | power | Each poll | local |
| `available_capacity_kwh` | Available Capacity | `sensor.franklinwh_direct_<id>_available_capacity` | kWh | core | Each poll | local |
| `mppt_active_power_w` | MPPT Active Power | `sensor.franklinwh_direct_<id>_mppt_active_power` | W | power | 1 min, from the cloud status check's last read | cloud |
| `mppt_total_power_w` | MPPT Total Power | `sensor.franklinwh_direct_<id>_mppt_total_power` | W | power | 1 min, from the cloud status check's last read | cloud |
| `remote_solar_pv1_w` | Remote Solar PV1 | `sensor.franklinwh_direct_<id>_remote_solar_pv1` | W | power | 1 min, from the cloud status check's last read | cloud |
| `remote_solar_pv2_w` | Remote Solar PV2 | `sensor.franklinwh_direct_<id>_remote_solar_pv2` | W | power | 1 min, from the cloud status check's last read | cloud |

**Load Forecast** (#713) is the home load the bridge expects this hour, in kW, with the next
48 hours in its `forecast` attribute for HAEO and similar optimisers. How it is learnt, its
attributes and how to keep it out of the recorder are in
[HEMS → Load forecast](hems/load-forecast.md).

The daily `kWh` counters (the **Energy** group) are published as `total_increasing` with
the `energy` device class, which is what the **Home Assistant Energy dashboard** needs. They
come out of the same payload the bridge already polls, so they cost nothing extra. Which
one goes in which slot: [Energy dashboard](ha-energy-dashboard.md).

**Battery State** is derived from the sign of battery power: negative is charging,
positive is discharging, zero is standby (*Charging*, *Discharging*, *Standby*; lower case
before #770).

**Grid Status** is *SimulatedOffGrid* when the aGate is off grid because someone asked it
to be, and *Outage* when it is off grid with no request the bridge knows about. A real
outage has not been measured yet, so *Outage* means "not requested", not a confirmed
outage. *OffGrid* means off grid with the cause unknown. **Active Reserve SoC** is the
reserve of the operating mode in use. **Grid Voltage** is the aGate's service voltage
(1707 `gridLineVol`), and **Grid Frequency** the grid frequency (1707 `gridFreq`).

**VPP Active** is on while a VPP programme (1707 programme 9) controls the aGate.
**Off-Grid Reason** (*user requested*, *grid outage* or *unknown*) and **Off-Grid
Duration** have a value only while the aGate is off grid, and are unknown on the grid; the
duration counts from the first poll that saw it off grid, so after a bridge restart it
starts again.

**Smart Circuit 1–3 Power and Energy Today**, **V2L Power and Energy**, and **Generator
State** come from the smart-circuit meter and generator read every 60 seconds (the same
read as the scheduler's sensors); a circuit or V2L port that isn't read stays unknown, and
mock gateways don't publish the meter ones, because the emulator reports no meter. A
circuit's energy today counts from its first reading of the day. **V2L Export Energy** and
**V2L Import Energy** are lifetime counters. **Generator State** is *Standby / OFF*,
*Running / ON*, *Cooldown* or *Fault*, or *genStat 1 (unconfirmed)* with no generator
model or rating (#245).

### TOU entities

**TOU Schedule** is the FranklinWH TOU schedule's name. Its attributes: the utility, when it
was last changed in the app, when it was last checked, the rate unit, and today's blocks
with their buy and sell rates. **TOU Dispatch Now** and **Next** are what the TOU block has
the battery do, and the next change (attributes: start, end). **TOU Tariff Now** and
**Next** are the price band (*Off-peak*, *Mid-peak*, *On-peak*, *Super off-peak*) and the
next change (attributes: buy, sell, start, and end for now, and the rate unit).

<span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">From 0.5.87</span>

**TOU Schedule** and the five **TOU Dispatch** entities are **unavailable while the aGate
isn't in Time-of-Use** (the active mode in the aGate's mode list), and come back as soon as
it is (#1165). They aren't removed, so dashboard cards and automations that use them keep
working. **TOU Tariff Now**, **TOU Tariff Next** and **Tariff Type** stay available in
every mode: the utility's rates apply whatever the mode. During an aGate drop-out, when
the mode isn't known, they keep their last state.

The TOU entities are worked out once a minute from the bridge's latest copy of the
TOU schedule (Scheduler → FranklinWH TOU), so they cost no cloud read. The copy is read
at start-up, when TOU mode is set, once a day and on **Sync now**. The cloud gives the
rates without a unit; they're taken as your currency per kWh, so please check them
against the FranklinWH app.

### Prices now

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.74</span>

**Import Price Now** and **Export Price Now** are the prices now from the
[Prices tab](energy-and-costs.md#prices-tab)'s source: your billing plan, else the
FranklinWH TOU schedule's rates, else the Dynamic tariff source (AEMO NEM or a Home
Assistant entity). They are in your currency per kWh, not cents: the unit is your billing
plan's currency (from its country), or the site's when one is set; with neither (the
FranklinWH TOU rates and no plan) they have no unit. They are worked out once a minute with
no device or cloud read. Their attributes:
`source` (*TOU* the FranklinWH TOU rates, *NEM*, *HA* a Home Assistant entity, *Plan* your
billing plan), `tariff_type` and `currency`. **Tariff Type** is *TOU*, *Dynamic*, *Flat* or
*Tiered*: your plan's rate type, *TOU* for the FranklinWH TOU rates.

The sign follows billing:

- **Import price** is what you pay per kWh you import.
- **Export price** is what you are paid per kWh you export.
- A **negative** price is the reverse: a negative import price means you are paid to
  import, a negative export price means you pay to export. The bridge passes either sign
  on as the source gives it, and never flips it or drops the sign.

AEMO NEM gives the spot price only, so with NEM the export price is unavailable, as on the
Prices tab. A Home Assistant price entity is taken as it is, as billing takes it: check
that its feed-in price is positive when you are paid. A price the bridge doesn't know is
**unavailable**, never 0.

### Smart Dispatch entities

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.74</span>

Published once Smart Dispatch is set up for the gateway (its answers saved), and removed
when it no longer is. Worked out every 5 minutes from the plan Smart Dispatch shows:

- **Smart Dispatch Auto** is on while Auto is **On**; Shadow and Off are off. Attribute
  `mode`: *off*, *shadow* or *on*.
- **Next Dispatch Action** is the plan's next change of action (*Charge from grid*,
  *Export from battery*, *Hold* or *Self-consumption*), and **Next Dispatch Time** when it
  starts. Attributes: `now` (the action now), `until`, `target_soc_pct` and `reason`.
  Unavailable while there is no plan or no change ahead in it.
- **Cost Today** and **Credit Today** are estimates from billing for the site day so far,
  with your plan in force: the energy charges for what was imported, and what you were paid
  for what was exported (negative with negative prices). Daily and other fixed charges are
  not in them. Unavailable without a plan in force.

### Storm Hedge and FranklinWH app messages

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.74</span>

**Last Command** <span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.76</span>
is the last command sent to this aGate, for example *Operating mode → Self-Consumption*,
with the attributes `time` and `source` (`ha`, `ui` or `scheduler`). **Last Command Result**
is what came of it, as a short sentence: *Sent: Self-Consumption…* the moment a Home
Assistant command arrives, then *Confirmed: Self-Consumption* (read back), *Accepted: …*
(the aGate took it; not read back as changed), *Refused: …* or *Failed: aGate not
reachable*. Its `result` attribute is `sent`, `accepted`, `confirmed`, `refused` or
`failed`, for automations; `detail` is the full reason and `time` when it came. Both come
from the Audit trail, so after a restart they show the last command it holds.

**Storm Hedge Active** is on while the FranklinWH cloud lists a storm in progress for the
aGate (franklinwh-cloud `get_progressing_storm_list`), off when it lists none, and unknown
when the cloud has not answered for 15 minutes. **Last FranklinWH Message** is the title of
the newest message in the FranklinWH app (`get_notifications`), with its time, type, category
and text as attributes. `category` <span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.76</span> is the app's category for the message, such as
*Grid outage* or *Storm* (see [categories](ha-setup-and-notifications.md#message-categories)). The `time` attribute is on the aGate's clock with its offset
(`2026-12-05T15:57:12+11:00`); the cloud gives it in UTC. <span class="fwh-pill fwh-pill--fixed">Fixed</span> <span class="fwh-pill fwh-pill--version">0.5.76</span> **FranklinWH App Messages** is how many app messages the bridge holds for
the aGate (a plain count: the oldest are dropped past 500, so it can go down), with
`new_since_start`, the new ones announced since the bridge started, as an attribute. All
three come from the bridge's cloud watcher, which reads the cloud with each
cloud status check (every 5 minutes by default), and are published once a minute from what
it last read. They need the FranklinWH cloud signed in for this aGate (#1047). See
[FranklinWH app messages and Storm Hedge](ha-setup-and-notifications.md#franklinwh-app-messages-and-storm-hedge).

### Power flows, capacity and TOU times

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.76</span>

- **Grid Charging Battery**, **Solar Charging Battery**, **Solar Export to Grid** and
  **Battery Export to Grid** are where each poll's power goes, in W, split from Solar,
  Grid, Battery and Load Power as the Energy Flow view splits them: solar serves the house
  first, then charges the battery, and only the rest is exported; the house draws on the
  battery before the grid. They are worked out, not measured, so a split inside one poll
  is not seen. Unavailable while one of the four readings is unknown.
- **Available Capacity** is the usable capacity **System Setup** has (the aPowers the
  gateway lists × the model's usable kWh) times the SoC; **Total Capacity** (Diagnostic)
  is that usable capacity. Both are unavailable while System Setup doesn't know the aPower
  model; set it there.
- **TOU Dispatch Remaining** is the minutes until the TOU dispatch changes, and **TOU
  Dispatch Next Start** and **Next End** are when the next one starts and ends, from the
  same copy of the TOU schedule as **TOU Dispatch Now** and **Next** (see
  [TOU entities](#tou-entities)). Unavailable while there is no block now or no change
  ahead in the copy.

### Reserve, reconnect and Battery Command sensors

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.73</span>

These read-only sensors (#1030) come from the aGate's Direct Connect API unless
the Source says `modbus`; none of them is a control:

- **Emergency Backup Reserve SoC** is that mode's reserve from the mode list (1726) every
  poll reads. **Off-grid Reconnect SoC** is the 1723 `offgridSoc` every poll reads: the
  **Reconnect SoC** of Control → Off-grid. The **Go Off-Grid** switch shows only whether
  off-grid was requested.
- **Battery Command Result**, **Elapsed** and **Setpoint** are the force this bridge
  holds: the last Battery Command's result, and while a force runs, the seconds since it
  started and its power in W (positive charges, negative discharges). Published only while
  the Modbus client (this bridge) is on.

The other sensors added with them are under [Grid limits, aPowers and ratings](#grid-limits-apowers-and-ratings).

---

## Diagnostic

The entities Home Assistant files under **Diagnostic** (the **Diagnostic** group), and the
gateway's **Bridge problem**, which is published whatever the groups.

| Key | Name | Entity id | Unit | Group | Read every | Source |
|---|---|---|---|---|---|---|
| `latency_ms` | Round-trip Latency | `sensor.franklinwh_direct_<id>_round_trip_latency` | ms | diagnostic | Each poll | local |
| `ambient_temp_c` | Ambient Temperature | `sensor.franklinwh_direct_<id>_ambient_temperature` | °C | diagnostic | Each poll | local |
| `run_status` | Run Status | `sensor.franklinwh_direct_<id>_run_status` | — | diagnostic | Each poll | local |
| `run_status_desc` | Run Status Description | `sensor.franklinwh_direct_<id>_run_status_description` | — | diagnostic | Each poll | local |
| `net_in_use` | Network In Use | `sensor.franklinwh_direct_<id>_network_in_use` | — | diagnostic | 10 min | local |
| `net_available` | Networks Available | `sensor.franklinwh_direct_<id>_networks_available` | — | diagnostic | 10 min | local |
| `net_write_safety` | Network Write Safety | `sensor.franklinwh_direct_<id>_network_write_safety` | — | diagnostic | 10 min | local |
| `net_fallback` | Network Fallback | `sensor.franklinwh_direct_<id>_network_fallback` | — | diagnostic | 10 min | local |
| `net_wifi_signal` | WiFi Signal | `sensor.franklinwh_direct_<id>_wifi_signal` | % | diagnostic | 10 min | local |
| `net_4g_signal` | 4G Signal | `sensor.franklinwh_direct_<id>_4g_signal` | — | diagnostic | 10 min | local |
| `net_if_eth0` | Ethernet 0 | `sensor.franklinwh_direct_<id>_ethernet_0` | — | diagnostic | 10 min | local |
| `net_if_eth1` | Ethernet 1 | `sensor.franklinwh_direct_<id>_ethernet_1` | — | diagnostic | 10 min | local |
| `net_if_wifi` | WiFi Link | `sensor.franklinwh_direct_<id>_wifi_link` | — | diagnostic | 10 min | local |
| `net_if_4g` | 4G Link | `sensor.franklinwh_direct_<id>_4g_link` | — | diagnostic | 10 min | local |
| `net_cloud` | Cloud Connection | `sensor.franklinwh_direct_<id>_cloud_connection` | — | diagnostic | 10 min | local |
| `net_cloud_endpoint` | Cloud Endpoint | `sensor.franklinwh_direct_<id>_cloud_endpoint` | — | diagnostic | 10 min | local |
| `net_cloud_via` | Cloud Connection Via | `sensor.franklinwh_direct_<id>_cloud_connection_via` | — | diagnostic | 10 min | local |
| `device_firmware` | Firmware Version | `sensor.franklinwh_direct_<id>_firmware_version` | — | diagnostic | Each poll | local |
| `relay_main1` | Main Relay 1 (binary sensor) | `binary_sensor.franklinwh_direct_<id>_main_relay_1` | — | diagnostic | Each poll | local |
| `relay_main2` | Main Relay 2 (binary sensor) | `binary_sensor.franklinwh_direct_<id>_main_relay_2` | — | diagnostic | Each poll | local |
| `relay_grid2` | Grid Relay 2 (binary sensor) | `binary_sensor.franklinwh_direct_<id>_grid_relay_2` | — | diagnostic | Each poll | local |
| `relay_black_start` | Black Start Relay (binary sensor) | `binary_sensor.franklinwh_direct_<id>_black_start_relay` | — | diagnostic | Each poll | local |
| `generator_enabled` | Generator Enabled (binary sensor) | `binary_sensor.franklinwh_direct_<id>_generator_enabled` | — | diagnostic | 60 s | local |
| `active_alarms` | Active Alarms | `sensor.franklinwh_direct_<id>_active_alarms` | — | diagnostic | Each poll | local |
| `grid_soft_limit` | Grid Soft Limit | `sensor.franklinwh_direct_<id>_grid_soft_limit` | — | diagnostic | 10 min | local |
| `grid_hard_limit` | Grid Hard Limit | `sensor.franklinwh_direct_<id>_grid_hard_limit` | — | diagnostic | 10 min | local |
| `grid_import_limit` | Grid Import Limit | `sensor.franklinwh_direct_<id>_grid_import_limit` | — | diagnostic | 10 min | local |
| `grid_export_enabled` | Grid Export Enabled (binary sensor) | `binary_sensor.franklinwh_direct_<id>_grid_export_enabled` | — | diagnostic | 10 min | local |
| `pcs_discharge_enabled` | PCS Discharge Enabled (binary sensor) | `binary_sensor.franklinwh_direct_<id>_pcs_discharge_enabled` | — | diagnostic | 10 min | local |
| `relay_generator` | Generator Relay (binary sensor) | `binary_sensor.franklinwh_direct_<id>_generator_relay` | — | diagnostic | 10 min | local |
| `serial_number` | Serial Number | `sensor.franklinwh_direct_<id>_serial_number` | — | diagnostic | Each poll | local |
| `apower_count` | aPower Count | `sensor.franklinwh_direct_<id>_apower_count` | — | diagnostic | Each poll | local |
| `apower_1_soh_pct` … `apower_15_soh_pct` | SoH, on aPower N's device | `sensor.apower_<sn4>_soh` | % | diagnostic | 60 s | local |
| `apower_1_temp_max_c` … `apower_15_temp_max_c` | Max Cell Temperature, on aPower N's device | `sensor.apower_<sn4>_max_cell_temperature` | °C | diagnostic | 60 s | local |
| `apower_1_temp_min_c` … `apower_15_temp_min_c` | Min Cell Temperature, on aPower N's device | `sensor.apower_<sn4>_min_cell_temperature` | °C | diagnostic | 60 s | local |
| `apower_1_voltage_v` … `apower_15_voltage_v` | Voltage, on aPower N's device | `sensor.apower_<sn4>_voltage` | V | diagnostic | 60 s | local |
| `apower_1_current_a` … `apower_15_current_a` | Current, on aPower N's device | `sensor.apower_<sn4>_current` | A | diagnostic | 60 s | local |
| `max_charge_w` | Max Charge Power | `sensor.franklinwh_direct_<id>_max_charge_power` | W | diagnostic | Each poll (the rating is kept 1 h) | modbus |
| `max_discharge_w` | Max Discharge Power | `sensor.franklinwh_direct_<id>_max_discharge_power` | W | diagnostic | Each poll (the rating is kept 1 h) | modbus |
| `site_timezone` | Site Timezone | `sensor.franklinwh_direct_<id>_site_timezone` | — | diagnostic | Each poll, from the site clock the scheduler last read | local |
| `total_capacity_kwh` | Total Capacity | `sensor.franklinwh_direct_<id>_total_capacity` | kWh | diagnostic | Each poll | local |
| `relay_solar_pv1` | Solar PV Relay 1 (binary sensor) | `binary_sensor.franklinwh_direct_<id>_solar_pv_relay_1` | — | diagnostic | Each poll | local |
| `relay_solar_pv2` | Solar PV Relay 2 (binary sensor) | `binary_sensor.franklinwh_direct_<id>_solar_pv_relay_2` | — | diagnostic | Each poll | local |
| `mppt_status` | MPPT Status | `sensor.franklinwh_direct_<id>_mppt_status` | — | diagnostic | 1 min, from the cloud status check's last read | cloud |
| `bridge_problem` | Bridge problem (binary sensor) | `binary_sensor.franklinwh_direct_<id>_bridge_problem` | — | any | When an alert opens or closes, and every minute | bridge |

**Network In Use**, **Networks Available**, **Network Write Safety** (*Redundant* or
*Single path*) and **Network Fallback** are the aGate's network, read every few minutes;
they show *None* when empty. **Ethernet 0**, **Ethernet 1**, **WiFi Link** and **4G Link**
are *Active*, *Available*, *Off* or *Down*. **Cloud Connection** (*Connected* or *Not
connected*), **Cloud Endpoint** and **Cloud Connection Via** are the aGate's own link to
the FranklinWH cloud. Mock gateways don't publish the network entities: the emulator
models no network.

A relay is on when it conducts. Mock gateways don't publish the relays, because the
emulator doesn't model them. **Active Alarms** counts the alarms System view lists for
the gateway: the devices' own and the bridge's open alerts for it. **Bridge problem** on
the gateway's device is on while an alert for this gateway, or for the whole bridge, is
open; its attributes list them.

### Grid limits, aPowers and ratings

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.73</span>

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
- **SoH, Max Cell Temperature, Min Cell Temperature, Voltage and Current** are each
  aPower's 1705 battery read (`batSoh`, the hottest and coolest of `batTemp`,
  `batTotalVolt`, `currGrp`) in the 60-second device read, by its id in the aGate's device
  list (1105) (`apower_<n>_…`, *n* as the Battery tab numbers them). They are on the
  aPower's own device ([Each aPower's device](#each-apowers-device)), published only for
  the aPowers the gateway lists, and appear after its first device read. **Current** is the
  current's size, as System view shows it: which way it flows is not established from its
  sign.
  **SoH** shows one decimal (a real aGate reports values such as 94.699997).
- **Max Charge Power** and **Max Discharge Power** are the ratings the Modbus client
  (this bridge) reads (SunSpec 702, kept for an hour), the same as the Grid tab's
  inverter maximums. They are published only while the Modbus client is on, and are
  unknown when it can't reach the Modbus TCP Server (aGate :502).

### Site Timezone, solar relays, MPPT and remote solar

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.76</span>

- **Site Timezone** is the aGate's timezone: the site's zone from the setup wizard (for
  example *Australia/Sydney*) while it agrees with the aGate's clock, else the aGate's
  offset (*UTC+11:00*). Attribute `utc_offset` (*+11:00*). Unavailable until the bridge has
  read the aGate's clock.
- **Solar PV Relay 1** and **Solar PV Relay 2** are the relays of the aGate's two AC solar
  inputs (1707 `solarRelayStatus` and `pvRelay2`, the Solar tab's), from the read every
  poll makes; on when they conduct, as the other relays. Mock gateways don't publish them.
  There is no **aPowerBox Relay**: the aGate's local replies don't carry it (the cloud's
  `BFPVApboxRelay` only).
- **MPPT Active Power**, **MPPT Total Power** (W) and **MPPT Status** (the cloud's
  `mpptSta` number) are the aPower S's DC solar input. No local reply carries them, so they come from the FranklinWH cloud: the
  `get_stats` the cloud status check already makes (every 5 minutes by default), published
  once a minute from its last read. Published only when **System Setup**'s aPower model is
  **aPower S** and the FranklinWH cloud is set up for this aGate (see [Source](#source)); an
  unknown model publishes none of them until you set it in System Setup. Unavailable when
  the cloud has not answered for 15 minutes.
- **Remote Solar PV1** and **PV2** (W) are the remote solar inputs' power, from the same
  cloud read. Published only when System Setup's solar type is *Remote* and the cloud is
  set up for this aGate.

### Each aPower's device

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.73</span>

Each aPower the gateway lists (1105) has its own device, connected via the gateway's
device, with its SoH, Max Cell Temperature, Min Cell Temperature, Voltage and Current:

| Field | Value |
|---|---|
| Name | **aPower &lt;last 4 of its serial&gt;** (1105 `devSN`), or **aPower &lt;n&gt;** while the serial is unknown |
| Model | The aPower model from **System Setup**: yours, else named by the FranklinWH cloud's aPower table, else read from the gateway (to confirm); left out while unknown |
| Manufacturer | FranklinWH Technologies Co., Ltd, as the gateway's device |
| Serial number | Its 1105 `devSN` |
| Firmware | The aPower's own firmware (1833 `bms_ver`, as the Battery tab shows it, e.g. V11R50B03D00), read at start and then hourly; left out while unknown, never the bridge's version |
| Connected via | The gateway's device |

<span class="fwh-pill fwh-pill--fixed">Fixed</span> <span class="fwh-pill fwh-pill--version">0.5.74</span>

In 0.5.73 the aPower's device showed the bridge's version as its firmware. It no longer
has a firmware field. Home Assistant keeps a value it was given until the device is
removed, so a device created by 0.5.73 may still show it.

<span class="fwh-pill fwh-pill--fixed">Fixed</span> <span class="fwh-pill fwh-pill--version">0.5.76</span>

Each aPower's device shows the aPower's own firmware again, read from 1833 at start and
then hourly, never on each poll. A mock gateway shows its emulator's firmware. An existing
aPower device updates to it, including one that still showed the bridge's version.

Each aPower's **SoC** is its 1705 `batSoc`, from the same 60-second device read as its
other entities (<span class="fwh-pill fwh-pill--added">Added</span>
<span class="fwh-pill fwh-pill--version">0.5.74</span>).

The device is identified by the aPower's serial, so it stays the same device when the
gateway lists its aPowers in another order. The entity ids above use `<sn4>`, the last 4
characters of that serial in lower case. Each entity's unique id is unchanged
(`<gateway>_apower_<n>_…`), so the [dashboard card](ha-dashboard-card.md) still finds it.
When an aPower leaves the gateway's list, its entities are removed from Home Assistant,
and its device with them. Mock gateways get the same devices for their mock aPowers.

---

## Source

The **Source** column says where each entity's value comes from, or where a control
writes (#711):

| Source | What it is | Published |
|---|---|---|
| `local` | The aGate's Direct Connect API, which the bridge polls | Always |
| `cloud` | The FranklinWH cloud | Only while your FranklinWH cloud credentials are set and are for this gateway's aGate |
| `modbus` | The Modbus client (this bridge), to the Modbus TCP Server (aGate :502) | Only while the Modbus client is on (Settings → Integrations → Modbus client) |
| `bridge` | The bridge itself: its alerts, the prices now, Smart Dispatch | Always; the Smart Dispatch entities only once Smart Dispatch is set up for the gateway |

The bridge checks every poll. When a source turns on, its entities appear in Home
Assistant; when it turns off, they are removed (not left *unavailable*). Mock gateways are
never published to Home Assistant; the setup wizard's **Yes** to publishing turns it on for
real gateways only.

---

## The bridge's own device

A separate device, **FranklinWH Direct Connect Bridge**, holds what belongs to the bridge
rather than to a gateway. Each gateway's device is connected via it, and each aPower's
device via its gateway's (Bridge → aGate → aPower). Its entities are diagnostic and don't
depend on the groups:

| Key | Name | Entity id | HA type | State |
|---|---|---|---|---|
| `heartbeat` | Bridge heartbeat | `sensor.franklinwh_direct_connect_bridge_bridge_heartbeat` | `sensor` (timestamp) | Sent every minute while MQTT is connected |
| `bridge_problem` | Bridge problem | `binary_sensor.franklinwh_direct_connect_bridge_bridge_problem` | `binary_sensor` (problem) | On while any alert is open, every gateway's included |
| `bridge_version` | Bridge Version | `sensor.franklinwh_direct_connect_bridge_bridge_version` | `sensor` | This bridge's version, e.g. `0.5.50` (#706) |
| `cloud_api` | Cloud API | `sensor.franklinwh_direct_connect_bridge_cloud_api` | `sensor` (enum) | *Connected*, *Not connected* or *Not set up* |
| `cloud_api_last_update` | Cloud API Last Update | `sensor.franklinwh_direct_connect_bridge_cloud_api_last_update` | `sensor` (timestamp) | When the bridge last read the FranklinWH cloud |
| `modbus_client` | Modbus Client | `sensor.franklinwh_direct_connect_bridge_modbus_client` | `sensor` (enum) | *Connected*, *Paused*, *Off* or *Error* |
| `modbus_client_last_update` | Modbus Client Last Update | `sensor.franklinwh_direct_connect_bridge_modbus_client_last_update` | `sensor` (timestamp) | When the Modbus client last read the Modbus TCP Server (aGate :502) |
| `bridge_warnings_24h` | Bridge Warnings (24h) | `sensor.franklinwh_direct_connect_bridge_bridge_warnings_24h` | `sensor` | Warnings in the bridge's log over the last 24 hours |
| `bridge_errors_24h` | Bridge Errors (24h) | `sensor.franklinwh_direct_connect_bridge_bridge_errors_24h` | `sensor` | Errors in the bridge's log over the last 24 hours |
| `most_frequent_problem` | Most Frequent Problem | `sensor.franklinwh_direct_connect_bridge_most_frequent_problem` | `sensor` | The warning or error repeated most in 24 hours, attribute `count` |
| `last_restart` | Last Restart | `sensor.franklinwh_direct_connect_bridge_last_restart` | `sensor` (timestamp) | When the bridge process started |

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

### Cloud API and Modbus Client

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.74</span>

These are always published, so a link that is off shows as off:

- **Cloud API** is the bridge's own sign-in to the FranklinWH cloud (your FranklinWH
  cloud credentials in Settings), as its status check reads it every 5 minutes:
  *Connected* while the last check read the cloud, *Not connected* when it failed or is
  older than 15 minutes, *Not set up* without credentials. It is not the aGate's own cloud
  link, which is the gateway's **Cloud Connection**.
- **Modbus Client** is the Modbus client (this bridge) for all gateways: *Off* when it is
  switched off, *Paused* during a pause for all gateways
  ([Pause the Modbus client](control.md#pause-the-modbus-client-this-bridge)),
  *Connected* when every gateway's last connection to the Modbus TCP Server (aGate :502)
  answered, *Error* when one didn't, and unknown before the first connection. It opens no
  connection of its own.
- **Cloud API Last Update** and **Modbus Client Last Update** are when each last read
  successfully; unknown before the first.

They are sent when the bridge connects to MQTT, when one changes, and with every heartbeat.

### Log counts and Last Restart

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.76</span>

- **Bridge Warnings (24h)** and **Bridge Errors (24h)** count the warnings and errors (errors
  include critical) in the bridge's log, as the Logs tab shows it, over the last 24 hours.
- **Most Frequent Problem** is the warning or error repeated most in those 24 hours, with
  its `count` as an attribute, or *None*. Numbers, addresses, serials, ids and e-mail
  addresses are replaced (`<n>`, `<ip>`, `<id>`, `<email>`) and a gateway's `[…]` prefix is
  dropped, so repeats count as one problem and nothing identifying is published.
- **Last Restart** is when the bridge process started.

They are sent with every heartbeat (every minute) while MQTT is connected.
