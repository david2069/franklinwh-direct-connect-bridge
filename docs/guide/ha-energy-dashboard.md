# Energy dashboard

[Back to the guide index](index.md) · [Home Assistant and MQTT](home-assistant.md) ·
[Home Assistant entities](ha-entities.md) · [Dashboard card](ha-dashboard-card.md)

How to put the bridge's energy counters into Home Assistant's **Energy dashboard**, which
entity goes in which slot, and what to watch out for.

The screenshots on this page were taken on 2026-12-05 on a test Home Assistant OS
(2026.10.1) with the bridge's add-on reading an emulated aGate (the FranklinWH Gateway
Emulator), so no real serial number shows. In the entity ids below, `<id>` is the last 8
characters of your gateway's serial number, in lower case.

---

## Before you start

- The bridge publishes to Home Assistant over MQTT: see
  [Home Assistant and MQTT](home-assistant.md). Your gateway's device,
  **FranklinWH Direct &lt;last 8 of the serial&gt;**, is in Home Assistant.
- The **Energy (today, kWh)** group is on, on the bridge's **MQTT** tab
  ([Entity groups](home-assistant.md#entity-groups)). It is on by default.
- A new entity needs a few minutes before Home Assistant has statistics for it. Until then
  the Energy settings may say *statistics not defined*, and the dashboard fills in from the
  next full hour.

---

## Which entity goes where

In Home Assistant open **Settings → Dashboards → Energy** and fill the slots. The names
below are Home Assistant 2026.10's; older versions call the grid fields **Grid
consumption** and **Return to grid**.

| Energy dashboard slot | Bridge entity | Entity id |
|---|---|---|
| **Electricity grid → Add grid connection → Energy imported from grid** (Grid consumption) | Grid Import Today | `sensor.franklinwh_direct_<id>_grid_import_today` |
| **Electricity grid → Add grid connection → Energy exported to grid** (Return to grid) | Grid Export Today | `sensor.franklinwh_direct_<id>_grid_export_today` |
| **Solar Panels → Add solar production** | Solar Today | `sensor.franklinwh_direct_<id>_solar_today` |
| **Home Battery Storage → Add battery system → Energy charged into the battery** (energy going in) | Battery Charged Today | `sensor.franklinwh_direct_<id>_battery_charged_today` |
| **Home Battery Storage → Add battery system → Energy discharged from the battery** (energy going out) | Battery Discharged Today | `sensor.franklinwh_direct_<id>_battery_discharged_today` |
| **Home Battery Storage → Battery state of charge sensor** (optional) | State of Charge | `sensor.franklinwh_direct_<id>_state_of_charge` |
| **Individual electrical devices → Add device** | Smart Circuit 1 Energy Today, Smart Circuit 2 Energy Today, Smart Circuit 3 Energy Today | `sensor.franklinwh_direct_<id>_smart_circuit_1_energy_today` (and `_2_`, `_3_`) |
| **Individual electrical devices → Add device** | Generator Today | `sensor.franklinwh_direct_<id>_generator_today` |
| **Individual electrical devices → Add device** | V2L Import Energy, V2L Export Energy | `sensor.franklinwh_direct_<id>_v2l_import_energy`, `sensor.franklinwh_direct_<id>_v2l_export_energy` |

Every entity in the table except State of Charge is published with the unit `kWh`,
`device_class: energy` and `state_class: total_increasing` (`ENTITIES` in
`publish/entities.py`), which is what these slots take, so every one of them fits its slot.
State of Charge is a `%` sensor with `device_class: battery`, which is what the battery's
state-of-charge field takes. Home Assistant's own check of the settings found no problem
with any of them on the test system (a circuit the emulator doesn't read was *unknown*;
see the notes below).

The battery's **Battery capacity** field is optional: Home Assistant uses it only to
weigh several batteries' state of charge. The **Type of power measurement** fields are
optional too; this page doesn't cover them.

![Settings → Dashboards → Energy with the bridge's entities in each slot (mock gateway: FranklinWH Gateway Emulator)](../images/home-assistant/23-energy-config.png)

![The same Energy settings on a phone (mock gateway: FranklinWH Gateway Emulator)](../images/home-assistant/23-energy-config-390.png){ width="320" }

![Configure grid connection: Grid Import Today and Grid Export Today, with a static price and rate (mock gateway: FranklinWH Gateway Emulator)](../images/home-assistant/23-energy-grid-dialog.png){ width="480" }

![Configure battery system: Battery Discharged Today, Battery Charged Today and State of Charge (mock gateway: FranklinWH Gateway Emulator)](../images/home-assistant/23-energy-battery-dialog.png){ width="480" }

**Home Load Today** is not needed: the Energy dashboard works out the home's use from the
grid, solar and battery counters.

**Notes on the Individual electrical devices:**

- Home Assistant's **Individual electrical devices** are for energy used. They are shown on their
  own and are not added to the grid, solar and battery totals. **Generator Today** is
  energy the generator *made*, and the dashboard has no generator slot, so it can only go
  in Individual electrical devices, where it reads as a device of its own. Leave it out if that is
  confusing.
- **V2L Import Energy** and **V2L Export Energy** are *lifetime* counters, not daily ones.
  The Energy dashboard uses the change in a counter, so that works the same way.
- Smart Circuit and V2L energy come from the smart-circuit meter, read every 60 seconds.
  A circuit or V2L port that is not read stays *unknown*, and its device shows no energy.

---

## Costs

In the grid connection, **Cost tracking** prices the imported energy and **Export
compensation** the exported energy. For each, choose:

- **Use a static price** (for export, **Use a static rate**): a fixed price per kWh. Use
  this unless you have a price entity.
- **Use an entity with current price** (for export, **Use an entity with current rate**):
  a sensor whose *state* is the current price per kWh.

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.74</span>

The bridge publishes the price now: **Import Price Now**
(`sensor.franklinwh_direct_<id>_import_price_now`) for **Cost tracking** and **Export Price
Now** (`sensor.franklinwh_direct_<id>_export_price_now`) for **Export compensation**, both
with **Use an entity with current price**. They come from the bridge's Prices tab (your
billing plan, the FranklinWH TOU rates or the Dynamic tariff source) in your currency per
kWh. Home Assistant accepts them when their unit is its own currency per kWh, so the
currency of your billing plan has to be Home Assistant's. Import is what you pay per kWh
and export what you are paid per kWh; either can be negative. With AEMO NEM there is no
export price: use a static rate for export.
[Prices now](ha-entities.md#prices-now).

**TOU Tariff Now** (`sensor.franklinwh_direct_<id>_tou_tariff_now`) still has the price
band as its state and the buy and sell rates as attributes.
[TOU entities](ha-entities.md#tou-entities).

---

## The daily counters reset at midnight

**Grid Import Today**, **Grid Export Today**, **Solar Today**, **Battery Charged Today**,
**Battery Discharged Today**, **Generator Today** and the **Smart Circuit Energy Today**
counters count from the start of the day and go back to 0 at midnight, on the aGate's
clock.

That is what `state_class: total_increasing` is for. Home Assistant treats a counter that
falls as a *meter reset*: it starts a new cycle from the new value and keeps adding up, so
the long-term total never goes down and the reset adds nothing to the day's figure. You
don't need a utility meter or a template.

Don't join one of these daily counters to a lifetime counter from another integration:
matching units do not make them the same series
([Reinstalling, and keeping your history](home-assistant.md#reinstalling-and-keeping-your-history)).

---

## Don't double count

Use **one** integration's counters for each aGate. If the same aGate is also in Home
Assistant through a cloud integration (such as richo's FranklinWH integration,
`franklin_wh`), the FranklinWH Modbus Bridge or FWHAI, don't add their grid, solar or
battery counters to the Energy dashboard as well. Each counts the same energy again, and
the dashboard shows twice the real figure.

- **Pick one source per slot.** For an aGate this bridge reads, use this bridge's
  counters and remove the others from **Settings → Dashboards → Energy**.
- **Several aGates?** Add each aGate's counters once: one **Solar production** and one
  battery per aGate. Home Assistant adds them up.
- To find other FranklinWH software on your broker, use **MQTT actions → Scan conflicts**:
  [Sharing a broker with other FranklinWH software](home-assistant.md#sharing-a-broker-with-other-franklinwh-software).

---

## Related

- [Home Assistant entities](ha-entities.md): every entity, with its id, unit, and how
  often it is read.
- [Dashboard card](ha-dashboard-card.md): a ready-made card for this gateway's entities.
- [Energy and costs](energy-and-costs.md): the bridge's own energy charts and tariffs.
