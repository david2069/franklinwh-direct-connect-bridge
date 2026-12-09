# HEMS troubleshooting

[Home Energy Management System (HEMS) overview](index.md)

**The solar forecast is empty.** The site has no location or array size: set them in
Settings → Location & Prices → Location & Solar (**Sync from gateway** reads the location).

**The solar forecast says stale.** Open-Meteo couldn't be reached; the last forecast is kept
until the next fetch works. The log shows `Solar forecast unavailable since HH:MM (…)` once, then `Solar forecast recovered after …` when it's back (from 0.5.86). **DNS lookup failed** means the bridge's host couldn't resolve Open-Meteo's name: its network or internet was down, not the aGate.

**The solar forecast is too high or too low.** It calibrates itself after 5 days with real
sun. Check the array size, tilt and direction first: changing any of them starts the
calibration afresh.

**The Load Forecast `method` says `cold_start`.** There are fewer than 4 weeks of history;
it moves to the model by itself.

**Health says the load forecast "needs 4 weeks of history".** The backtest predicts each day
from the days before it, so it needs four weeks first.

**Load Forecast is missing in Home Assistant.** It is published once there is something to
predict, every 30 minutes; check that Home Assistant publishing is on for the gateway (mock
gateways are never published).

**The wear figures are blank.** Wear cost needs the replacement value and the warranted
throughput; throughput used needs the install date and the first daily snapshot (taken after
midnight); pace needs the warranty end.

**The warranty end and throughput weren't filled in.** The cloud pre-fill needs the
FranklinWH cloud signed in; it is read at most once a day. Type them from your warranty.

**Round-trip efficiency says "no full cycle yet".** It needs a full cycle: at least 3 kWh
each way, back to the same SoC within 1 point.

**A load shows a problem.** Its control needs something this bridge can't do here, such as a
smart-circuit switch on a gateway with no smart circuits, or battery power without the Modbus
client (this bridge) on. See [Loads and controllability](loads.md#what-this-bridge-can-control).

**Smart Dispatch shows "Needed for a plan".** Each line says what is missing (a utility
plan, a price source for a Dynamic (live) plan, the aPower model in System setup, or the
gateway's first reading), with **Open** to go there.

**Smart Dispatch creates no tasks.** Force charge and discharge need the Modbus client
(this bridge): turn it on under **Settings → Integrations → Modbus client**. A draft that
clashes with one of your schedules is not created; the **Draft schedules** card says which.

**Auto did nothing.** The log under the **Auto** selector gives the reason for each run, such
as no plan yet or the Modbus client off. **Shadow** only logs; **On** needs a week of Shadow
first.

**The always-on load or usage periods are empty.** They come from the last 28 days of home
load; a new install fills them in as history builds up.
