# Next 48 hours (forecast model)

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.73</span>

[Home Energy Management System (HEMS) overview](index.md) · [Smart Dispatch](smart-dispatch.md)

**Smart Dispatch → Next 48 h** shows the next 48 hours from now, hour by hour: what the solar,
your home, the battery and the grid are expected to do, and what that costs. It starts from
the gateway's reading now and follows the gateway's operating mode, or the Smart Dispatch
plan when [Auto](smart-dispatch.md#auto) is On.

**It is read-only.** It changes nothing on the aGate or in the FranklinWH cloud, and
schedules nothing. To act on a plan, use the **Plan** sub-tab.

Open it from the sidebar (**Smart Dispatch → Next 48 h**), or with **Model the next 48 h** on
the [Prices tab](../energy-and-costs.md#prices-tab) and on **Solar**.

## What it shows

- **The chart**, laid out as the Prices tab's, with each hour as one step:
    - **Solar** as bars;
    - **Home load**;
    - **Battery**, + while charging and − while discharging;
    - **Grid**, + while importing and − while exporting;
    - **SoC**, dashed, on the right axis (0–100 %), with the reserve dotted.

    Hover or tap an hour to read its values, cost, credit and weather.
- **Over the 48 hours:**
    - **Import cost**: import × the buy price;
    - **Export credit**: export × the sell price;
    - **Net**;
    - the SoC at the end and the lowest;
    - the kWh of solar, home load, grid import and export, and battery charge and discharge.

    An hour with no buy price is left out of the cost, and the card says how many there were.
- **Assumptions:** everything the model used and everything it was missing, one line each.
  The **pvlib active** / **pvlib not active** chip says whether the weather adjustment ran
  (see [pvlib](#pvlib-the-weather-adjustment)).

### Prices used

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.76</span>

A strip at the top says which prices the 48 hours use, for example
*Prices used: Dynamic tariff · NEM NSW1 spot · Meter Home · Example Energy Flex · Dynamic ·
updated 14:40 (3 min ago) · priced 25 of 48 h*: the source (the Dynamic tariff from AEMO NEM
or a Home Assistant entity, the FranklinWH TOU rates with the date of the bridge's copy, or
your billing plan), the gateway's meter, the retailer and plan, the tariff type, when the
price was last updated (site time) and how many of the hours have a buy price. A meter or plan
not set says **not set**. A source with no sell price adds *export uses the buy price*.
**Change** opens Billing & Utilities at that meter's plan, or at **Dynamic tariff** for the
Dynamic source. The Assumptions line *Prices from …* stays.

## Where each input comes from

| Input | Source |
|---|---|
| This hour | The gateway's last reading: SoC, home load and solar |
| Solar | The [solar forecast](solar-forecast.md) (Open-Meteo, three days so the 48 hours are covered), with its temperature and cloud cover |
| Home load | The [load forecast](load-forecast.md), as Smart Dispatch uses it |
| Prices | The Prices tab's source: your billing plan, else the FranklinWH TOU rates, else the Dynamic tariff source's forecast. A source with no sell price uses the buy price, as billing does |
| Battery | Capacity and power as Smart Dispatch has them (System Setup or your constants); round trip measured by [Battery warranty and wear](battery-wear.md), else 90 % |
| Reserve | The active mode's Reserve SoC, from the gateway |
| Mode | The gateway's operating mode, or the Smart Dispatch plan when Auto is On |

Whatever is missing is modelled as 0 (solar, load) or left out of the cost (prices), and the
Assumptions list says so.

## How each mode is modelled

| Mode | The battery |
|---|---|
| **Self-Consumption** | Stores surplus solar and covers the home, down to the reserve |
| **Time-of-Use** | Follows the blocks of your FranklinWH TOU schedule (the copy under Scheduler → FranklinWH TOU), self-consumption outside them. Each block's dispatch as the FranklinWH app names it: *aPower to home* covers the home and lets surplus solar export; *aPower on standby* rests; *aPower charges from solar* stores surplus solar only; *Self-consumption*; *aPower to home/grid* discharges at full power, the rest exported; *aPower charges from solar/grid* charges at full power from solar and the grid |
| **Emergency Backup** | Charges back up to the reserve from solar and the grid, stores surplus solar, never discharges |
| **Smart Dispatch plan** (Auto On) | The plan's battery power for each half hour, within the limits; self-consumption after the plan's 24 hours |

In every mode, the SoC stays between the reserve and 100 %, the battery stays within its
charge and discharge power, and the round trip is lost half on the way in and half on the way
out. The model works in 15-minute steps, so a block that starts on the half hour counts from
there.

The model is `hems.model` in hems, the shared engine: the same battery step Smart Dispatch's
self-consumption uses.

## pvlib: the weather adjustment

With **pvlib** installed, `hems.solar_pv` adjusts the solar forecast for the weather:

- **Hot or cool panels.** For an hour with a forecast and a temperature, the cell temperature
  comes from pvlib's Faiman model in place of the simple one the forecast uses. On a hot,
  still day that takes a little more off; on a cool, windy day, a little less.
- **Cloud, past the forecast.** For an hour with no solar forecast but a cloud cover, the
  solar is modelled from the clear-sky sunlight for your location, reduced for the cloud.

The forecast's own sunlight already includes the cloud, so it isn't reduced again.

### Installing pvlib: pros and cons {#installing-pvlib}

pvlib is optional. Nothing is lost without it: the model runs in full on the bridge's own
calibrated solar forecast, the page shows **pvlib not active**, and the Assumptions list
says *pvlib not installed*.

| | With pvlib | Without pvlib (default) |
|---|---|---|
| Solar in the model | Adjusted for panel temperature and cloud | The calibrated forecast as it is |
| Size | About **360 MB** more (numpy, pandas, scipy, h5py come with it) | Nothing extra |
| Install and updates | Slower first install; larger downloads | As today |
| Small machines (Raspberry Pi, small SD cards) | Uses noticeably more disk and memory | Fine |
| Later (#1039 phase 2) | Also array orientation, tilt and age | The calibrated forecast still learns your array |

**Who can install it, and how:**

- **Standalone (pip): yes, at any time.** In the bridge's virtual environment, run:

  ```
  pip install "franklinwh-direct-connect-bridge[pv]"
  ```

  For a clone: `pip install ".[cloud,pv]"`. Then restart the bridge. To remove it again,
  `pip uninstall pvlib` and restart; the model goes back to *pvlib not active*.
- **Home Assistant add-on and Docker: not for now.** Their image is built without it and
  there is no option to add it, to keep the image small. Adding it later is feasible and
  planned with #1039 phase 2: either an add-on option that installs it into the add-on's
  data folder on the next start (needs internet once; that start is slower), or a
  larger image to choose at install. Until then these installs always show
  **pvlib not active**.
