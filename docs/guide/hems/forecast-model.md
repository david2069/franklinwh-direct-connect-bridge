# Next 48 hours (forecast model)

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

**Who has it:**

- The Home Assistant add-on and the Docker image don't include it for now: it would add about
  360 MB to the image. It's planned for them with the next phase (array orientation, tilt
  and age).
- A pip install can add it with:

```
pip install "franklinwh-direct-connect-bridge[pv]"
```

Without pvlib, the solar forecast is used as it is, and the Assumptions list says
*pvlib not installed*.
