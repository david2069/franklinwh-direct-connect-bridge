# Smart Dispatch

[Back to Home Energy Management System (HEMS)](index.md) · [Next 48 hours](forecast-model.md)

The **Smart Dispatch** tab plans the next 24 hours of your battery, half hour by half hour,
from your utility plan's prices, the solar forecast, your home's load forecast and the
battery's charge. It shows what it would do now and why.

The tab has two sub-tabs: **Plan** (this page) and **Next 48 h**, the next 48 hours modelled
from now under your mode or this plan, read-only (see [Next 48 hours](forecast-model.md)).

**It controls the battery through the Scheduler.** The tab writes nothing to the aGate or
the FranklinWH cloud itself. With **Create schedules** it adds the plan to the **Scheduler**
as one-off force tasks, and the Scheduler runs them (see [Draft schedules](#draft-schedules)).

!!! warning "With Auto On, the battery is forced without a click"
    With [Auto](#auto) **On**, Smart Dispatch creates and replaces those tasks every hour on
    its own, and the Scheduler runs them: the battery is charged, discharged or held with no
    review of each task. **Off** (the default) and **Shadow** create nothing.

## What it needs

| Needed | Where to set it |
|---|---|
| Your utility plan (tariff) | **Billing & Utilities → Plans & meters** |
| A price source (a **Dynamic (live)** plan only) | **Billing & Utilities → Dynamic tariff** |
| Battery capacity | **Settings → Gateways → System setup** (aPower model), or your constants |
| A first reading from the gateway | Automatic |
| Solar forecast (optional) | **Settings → Location & Prices → Location & Solar** (location and solar size) |
| Load forecast (automatic) | Learnt from the bridge's history (see [Home load](#home-load)) |

While something is missing, the tab lists it under **Needed for a plan**, with **Open** to go
there.

### Prices

The **Your plan** card (#912) shows the plan in force for this gateway's meter: its name,
retailer and rate type. **More** opens that type's details: today's Time-of-Use bands with the
current one marked, the flat rate, or, for a **Dynamic (live)** plan, the **Prices** (#870), the
live price source's buy and sell price now and the forecast's low and high. It's the same card
as on [Billing & Utilities → Summary](../energy-and-costs.md#billing-utilities). With no plan
for the meter, it says so and links to Billing & Utilities.

The plan is priced from your utility plan's rates. A **Dynamic (live)** plan is priced from
the price source on **Billing & Utilities → Dynamic tariff** (#870):

- the buy and sell price now, for the current half hour;
- then the forecast's intervals (Amber's **General** and **Feed-in** forecast sensors);
- past the end of the forecast, the last price carried forward (an estimate).

AusNEM gives the price now only, so it is carried forward for the whole plan. A source with
no sell price uses the buy price for export, as billing does. The steps table's **Tariff**
column says where each step's price came from: **Now**, **Forecast** or **Estimate**, and
the assumptions say how many of the 48 steps the forecast covers. With no price source chosen,
**Needed for a plan** asks for one.

#### Prices used

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.76</span>

The **Prices used** strip at the top of **Plan** names the prices the 24-hour plan uses: the
source, the meter, the retailer and plan, the tariff type, the last update and how many of the
24 hours the source prices, as on [Next 48 hours](forecast-model.md#prices-used).
**Change** opens Billing & Utilities at that meter's plan, or at **Dynamic tariff**.

### Plan inputs

The **Plan inputs** card at the top says what the plan is using, each with a dot (green:
complete, amber: partial, red: missing) and a button to where it is set:

- **Home load:** the days of local history, the always-on load from HEMS setup, and that the
  FranklinWH cloud's history isn't used yet. **Re-run HEMS setup** opens the setup wizard at
  its Usage step, which shows how many days of history there are.
- **Solar:** the solar size, or that the plan has no solar.
- **Battery:** the capacity and the SoC now.
- **Tariff:** the utility plan.

### Home load

Each hour of the plan takes the home load from the first of these that has a value, and the
plan's notes say how many steps came from each:

1. the load model (with 28 days of history or more);
2. the weekday-hour average (the same weekday and hour in the last 11 weeks);
3. the hour-of-day average (that hour on any day: one day of history is enough);
4. your always-on load from **HEMS setup**, a guide for hours with no history at all.

Without any of these, the hour is planned at 0 kW and the notes say so.

The heavy loads in **HEMS setup** (with run times and a power) are added on their own days
and hours; the **Plan inputs** card counts them.

## Your target and your utility's limits

Once a utility plan is entered, the tab asks what you want the battery to do and what your
utility allows. Pre-filled answers are marked **Please confirm**. Only the questions that fit
your plan and site are asked.

| Question | Choices |
|---|---|
| What should the battery optimise for? | **Emergency Backup only** (keep it charged; never discharge for savings) · **Follow my time-of-use rates** · **Lowest bill, including demand charges** · **Self-consumption** (use your own solar and battery first; ignores prices) · **Most export earnings, with low grid charges** |
| Lowest charge to keep (reserve) | % (never planned below) |
| Highest charge to plan to | % |
| Solar size | Shown from Settings; change it there |
| Charging the battery from the grid | Allowed · Limited to a size (kW) · Prohibited |
| Exporting to the grid | Allowed · Limited to a size (kW) · Prohibited (asked when you have solar or an export tariff) |
| Export from the battery | Yes / no (only *Most export earnings* starts at yes) |
| Shave peaks in demand-charge windows | Yes / no (asked when your plan has a demand charge) |
| Export penalties | A note when your plan charges for some export or its export price can go negative |

**Check** works the plan out with your answers without saving them; **Save** keeps them.

## The plan

- **Now:** the action, why, until when, and the charge it aims for.
- **Planned cost** against **self-consumption alone** (what the aGate does without a plan),
  the **saving** (counting the value of the energy left in the battery at the end), and the
  **value of 10 % charge**.
- **The plan's next 24 hours, in kWh** (owner 2026-11-25): the sources (solar, grid import,
  battery discharge), the loads (home, battery charge) and the exports (to the grid, how much
  of it from the battery, and solar curtailed), from the forecasts and the plan.
- **Next 24 hours:** planned SoC, battery kW, and import and export prices.
  - **Tariff shading** (owner 2026-11-25): the chart shades your tariff's windows, each with
    its own filter, shown only when your plan has it: **TOU bands** (off-peak green, shoulder
    amber, peak red), **Demand charge** (when a demand charge applies), **Export bonus** (when
    export pays more than its lowest rate in these 24 hours) and **Export penalty** (when
    exporting costs money). Where two overlap, the penalty, then demand, then bonus, then the
    band is shown.
  - **Tariff** (beside **Chart**) shows the same as bands, like the FranklinWH emulator's TOU
    schedule: the plan's action, the tariff band, and demand and export windows when there are
    any. Hover a band for its name and times.
  - **Actuals** adds what the battery did from the site's midnight to now, from the bridge's
    own history: actual SoC and battery kW (+ charging) on the chart, and earlier half hours
    above the plan in the table, with **Actual kW** and **Actual SoC** columns. The half hour
    under way shows both.
- **Each half hour** (folded; open it with the arrow): the action, the tariff band (and *demand* inside a demand-charge
  window), the prices and why. The actions are relative to self-consumption:

| Action | Means |
|---|---|
| Self-consumption | Nothing to do: the battery follows the home and solar |
| Charge from grid | Charge from the grid now (only when you allow grid charging) |
| Export from battery | Sell from the battery now (only when you allow battery export) |
| Hold | Keep the battery's energy for later, or let solar export now and store later |

Below the table are the assumptions behind the plan: battery size, power, round trip, wear
cost, and which forecasts were used. The plan is worked out again every 15 minutes when the
tab is open, or straight away with **Re-evaluate**.

## Draft schedules

Below the plan, **Draft schedules** shows the plan as one-off **Scheduler** tasks: each run
of the same action is one task, split at midnight.

| Plan action | Task |
|---|---|
| Charge from grid | Force charge at the run's highest kW, to the SoC the plan reaches at its end |
| Export from battery | Force discharge at the run's highest kW, to the SoC the plan reaches at its end |
| Hold, battery idle | Force standby |
| Hold, battery discharging less | Force discharge at the run's highest kW (for example to keep a demand peak down) |
| Hold, battery still charging from solar | No task: self-consumption stores the solar as it comes, earlier than planned (forcing a charge could take it from the grid) |
| Self-consumption | No task |

A forced task ends at its window's end, as any force schedule does. A Hold that lets solar
export now is its own task, apart from a Hold that keeps the battery for later.

#### Each task checks its basis

Each task keeps the plan's reason (in **Explain** as *Why* and in the Scheduler's log), and
ends early, releasing the force, when what the plan relied on no longer holds. Any one of
its checks ends it:

| Task | Ends early when |
|---|---|
| Hold (keep the battery for later) | Solar is more than the home uses, so the battery can store it; or the import price rises above the plan's |
| Hold (let solar export now) | The feed-in price falls below the plan's |
| Charge from grid | The import price rises above the plan's |
| Export from battery | The feed-in price falls below the plan's |

A price check allows 0.005/kWh either way, and is left out when the plan had no price. A
notification goes when a task starts, with the plan's reason, and when it ends early, with
which check no longer held: **Smart Dispatch task started /
ended early** (on by default), under **Settings → Integrations → Notifications → Auto-notify
triggers** (Scheduler group).

- **Clashes with:** names your enabled schedules on this gateway that drive the battery
  (force, mode or reserve) in the same window.
- **The gateway is in Time-of-Use:** outside the tasks' windows, its schedule in the
  FranklinWH app still charges and discharges.
- **Force charge and discharge need the Modbus client:** shown when this bridge's Modbus
  client is off (**Settings → Integrations → Modbus client**).

### Create schedules

**Create schedules** adds the drafts to the Scheduler as one-off tasks named
*Smart Dispatch: …*, enabled, on this gateway. It needs an admin or user account (custom
roles: the **Schedules** action).

- **Creating again** keeps the Smart Dispatch tasks that haven't started and are still in the
  plan, and replaces the rest. A task already running is left to finish, and a draft over it
  is not created.
- **Your own schedules are never changed.** A draft that clashes with one is not created; the
  card says which and why.
- **Edit a task in the Scheduler and it is yours:** Smart Dispatch no longer replaces it.
- **Force unavailable:** with the Modbus client off, nothing is created.

The card shows how many Smart Dispatch tasks are in the Scheduler, with **Open** to go there.
In the Scheduler they carry a **Smart Dispatch** badge, and the list and History can be
filtered by source (**Yours** / **Smart Dispatch**).
The Scheduler's log records each task created or replaced.

### Auto

**Auto** works the plan out again about every hour, while the gateway's readings are fresh:

| Auto | Every hour |
|---|---|
| Off | Nothing (the default) |
| Shadow | Logs what **Create schedules** would do: create, replace, keep, skip. Nothing is created |
| On | Does it: the same rules as **Create schedules** |

- **On needs a week of Shadow first.** The card shows when Shadow started and from when On is
  allowed. Turning Auto off keeps the week already done.
- **An unchanged plan changes nothing:** tasks still in the plan are kept, so the Scheduler isn't
  rewritten every hour.
- **The log** under the selector shows the last 24 runs, and any reason a run did nothing (no
  plan yet, Modbus client off). A week and a day of runs are kept.
- **Turning Auto off** leaves the tasks already created; delete them in the Scheduler if you
  don't want them.

## How it plans

The plan comes from hems (`hems.dispatch`): dynamic programming over the battery's charge in
1 % steps, each half hour costed for your target (import less export at that half hour's
prices, battery wear per kWh, the demand charge on the window's peak), keeping inside your
SoC range and your utility's limits. If the plan would cost more than self-consumption,
self-consumption is the plan. Off grid, there are no grid actions.

Limits of this phase:

- A **Dynamic (live)** plan uses the source's price now and its forecast; past the end of
  the forecast the last price is carried forward (see [Prices](#prices)).
- Battery power is the **Max continuous power (kW) — fallback** constant in Settings.
- An export charge's free allowance is ignored, so its penalty is counted on all export in
  its window.
