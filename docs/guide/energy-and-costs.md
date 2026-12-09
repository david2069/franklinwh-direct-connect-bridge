# History, costs and tariffs

[Back to the guide index](index.md)

The bridge keeps its own history in a local SQLite database, and prices it against a
tariff you describe. This page covers what is stored, what the numbers mean, and how much
to trust them.

---

## What is stored, and for how long

![Settings → Admin → Database storage](../images/energy-and-costs/01-what-is-stored-1280.png)

| Store | Retention |
|---|---|
| Power / metrics samples | **1 year** by default; Settings → Admin → Local history → **Keep for** (90 days, 1 year, 2 years or Forever) |
| Battery tab recordings | **90 days** and **200 MB** by default; Settings → Admin → Local history → **Battery recordings: keep … days, up to … MB**. Past either, the oldest finished recordings are deleted first; one still recording is kept |
| Application log | the newest **50,000** rows |
| Hourly link-health buckets | 90 days |

**Full resolution for the last 10 days, then 5-minute rows.** Every poll is kept as it was
read for 10 days (Home Assistant's recorder keeps 10 by default too). After that, each
gateway's samples become one row per 5 minutes: each value's average, with its min and max
and the sample count, the last mode and the last tariff-tier counters. Energy over those 5
minutes is unchanged, so the charts and Billing & Utilities read the same totals. Once an hour the
bridge deletes what is past **Keep for**, then makes the 5-minute rows, and logs both, for
example: `Local history: 2880 samples older than 10 days kept as 288 five-minute rows (full
resolution for the last 10 days)`.

**How much disk it takes is measured, not assumed.** The Local history card shows, per
gateway, what the last 10 days take a day and what older days take a day, from this
database. On a test install polling every 30 seconds that was about 8 MB a day for the
last 10 days (each poll keeps every number it read) and about 0.4 MB a day older, so two
years come to roughly 350 MB per gateway. Keeping a year or more locally is deliberate: it
removes the only reason the gateway's own history (about 105 days) looked like the longer
record.

Settings → Admin → **Database storage** shows the space on disk with the WAL and SHM files
counted, and each table's rows, size and time span.

### Choosing how long it is kept, or turning it off

![Settings → Admin → Local history](../images/energy-and-costs/02-history-auto-off-1280.png)

Settings → Admin → **Local history** has the switch and **Keep for**: 90 days, 1 year
(the default), 2 years or **Forever**. The card shows the database size now and how fast
it grows (about 0.35–0.7 MB a day per gateway); with Forever it keeps growing. A change
applies at once and is kept across restarts.

Local history is **on by default everywhere**, the Home Assistant add-on included: the
Dashboard's power history, Analytics and Billing & Utilities read only this store. On the add-on
with MQTT on, Home Assistant's recorder also keeps the values the bridge publishes, so this
is a second copy of them; the card says so. Turning it off asks first, because those
charts stop getting new data; what is already stored is kept.

`METRICS_ENABLED` and `METRICS_RETENTION_DAYS` (environment variables, or the add-on's
options) still decide when they are set: the card then shows them as set for this install,
and they are changed there.

If the store is disabled, the features built on it degrade honestly rather than
pretending: the Logs tab falls back to an in-memory ring, and the endpoints that need the
store answer **503 "metrics store is disabled"**.

---

## Analytics

![Analytics, Local, Day (5-min), yesterday](../images/energy-and-costs/03-analytics-1280.png)

![Analytics on a phone](../images/energy-and-costs/03-analytics-390.png){ width="260" }

Longer-horizon charts over the stored samples — power, battery, energy — with a
selectable range. This is the bridge's own record, so it survives a gateway reboot and
goes back further than the aGate's.

Local and Cloud share one layout. The top row has the time span (Day (5-min), Day (hourly),
Week, Month, Year or Lifetime; one choice for both sources, remembered in this browser) and
**Chart ▾**, one choice for both: Line, Area, Bars, **Bars stacked** (each slot's sources
piled above zero and its uses below) or Flow; Analytics opens on the last one picked, then **Local | Cloud**, **Export ▾** and
**Refresh**. **Chart ▾ → Colours…** (or **Colours** at the end of the legend) sets a colour for each series: tap one for a palette (or type a hex colour), then **Done** (Local's Battery and Grid
take Battery discharged's and Grid exported's), for Local and Cloud alike and remembered in
this browser; **Dark background** and **Light background** are ready-made sets, and
**Reset to defaults** brings back the original colours (SoC in magenta, apart from the
battery's greens). **Detailed metrics** in the same dialog lists Cloud's Details ▾
fields (solar to home, grid to battery, …): each takes its source's colour (Solar's, Grid
imported's, …) until you pick one, and **Use its source's** goes back. Under it, one date picker serves Local, Cloud and Flow: **‹ ›** move by the
period (a day, a Monday-to-Sunday week, a month or a year on the site's calendar), the
period button (9 Nov 2026, Week of 2 Nov 2026, October 2026, 2026) opens a calendar of days,
months or years to pick from, and **Today** comes back to the current one. On Day (5-min) and Day (hourly),
**From** and **To** beside the date set the stretch shown, each from a time grid (an hour,
and on Day (5-min) a minute in 5-minute steps), then **Apply**: Local, Cloud and Flow show
just that stretch, in the view's own slots. A To at or before From is the next day's (22:00
to 02:00 runs past midnight, marked "+1 day"); **Whole day** goes back to the full day, and
**‹ ›** keep the times as they move the day. **‹** stops at the oldest stored sample;
the caption under the chart says where the history starts ("history from …").

**Custom** (last in the time span list) shows any range: **From** and **To** each open the
calendar with the time grid (5-minute steps); pick a day and a time, then **Apply**. To is
where the range stops and isn't included, so 00:00 the next day takes in the whole of a day;
To must be after From. The range is remembered in this browser, and Local, Cloud and Flow
all show it. The longer the range, the coarser the slots, the same on both sources: 5-minute
power up to 2 days, kWh per hour up to 31 days, per day up to a year, per month beyond. On
Cloud a long hourly range reads the cloud once per day the first time, then from the cache.

Local shows the same quantity as Cloud: Day (5-min) is power in **kW** (5-minute averages), and Day (hourly), Week, Month, Year and Lifetime are **kWh** per hour, day,
month or year with Cloud's series (home, solar, battery discharged and charged, grid
imported and exported; charge and export below zero) plus the average SoC. Local's kWh are
summed from the bridge's power samples, as Energy Flow does, so they are an estimate, not a
meter; the caption says what share of the period has samples, and a slot with none is
left empty. The cards under the chart, on Local and Cloud alike, show the period:

- **Solar, Home load, Grid imported, Grid exported, Battery discharged, Battery charged**: the
  kWh totals.
- **Self-sufficiency**: the share of the home load that didn't come from the grid
  (1 − grid imported ÷ home load).
- **Solar used on site**: the share of solar that wasn't exported (1 − grid exported ÷ solar).
- **Battery cycles**: kWh discharged ÷ the battery capacity in Settings → Automation
  constants; not shown while the capacity is unset.
- **Avg SoC**, where the source has SoC.
- **History**: the period in the chart, such as "9–15 Nov 2026" for a week (with the From
  and To times on a Day view or Custom range, and the first day to today for Lifetime), and
  under it how long the shown source has data for, such as "1 year 23 days, cloud, since
  22 Jul 2024". Local counts from the bridge's oldest sample; Cloud from the day the aGate
  was activated on the FranklinWH cloud.

**Show range**, above the cards, adds a line under each one with the range of that measure
for the period shown (#853), from the readings already on the chart, on Local and Cloud:

- **Day (5-min)**: the peak with its time, the median and the low, e.g. *"peak 4.2 kW at
  18:40 · median 0.6 kW · low 0.2 kW"*.
- **Week, Month, Year, Lifetime** (and Day hourly): the highest and lowest slot with its
  date, the median and the average a slot, e.g. *"highest day 14.1 kWh (12 Nov) · median
  6.8 · lowest 2.3 (3 Nov) · average 7.0 a day"*. The median is shown because one heavy day
  (an EV charge) doesn't move it.
- **Avg SoC**: the highest and lowest with their times. Self-sufficiency, Solar used on
  site, Battery cycles and History have no range. With fewer than two readings the card
  says there aren't enough.

The switch is one for all the cards and is remembered in this browser.

A day of power (Day, 5-min) shows the peak solar, home load and grid import instead of
the kWh totals. A period older than the
stored history is shown empty. The chips
under the chart (SoC, Grid, Solar, Battery, Home load, Generator for a day; Cloud's series for
the kWh periods) show or hide each series;
**Chart ▾** at the top picks the style (SoC, on its own % axis, stays a line, and a
value with nothing either side of it is drawn as a dot);
until one is picked, a day draws lines and the kWh periods bars, as Cloud does. The SoC %
axis shows only when a SoC line is drawn: Cloud has no SoC for Week, Month, Year and
Lifetime, so those have no SoC axis. **Lifetime** is one total a year, so Line and Area are
greyed in the Chart menu with the reason and Lifetime shows bars; the style you picked
comes back on the other periods. Dates are in
your browser's own format. Local and Cloud charts are the same height, and Local's kW or kWh axis
is scaled as Cloud's (zero always shown, four even steps), so the same data looks the same in
both.

### Explain: trends and what to change

**Explain**, next to Refresh, opens a dialog about the period shown, on Local or Cloud:

- **Range** (collapsible, closed until you open it; remembered in this browser): the same
  highest, median and lowest of each measure as **Show range** puts under the cards (#853).

- **Your objectives**: pick one or two of **Lowest bill**, **Most self-sufficiency**,
  **Backup ready**, **Most export earnings** and **Battery care**. They are remembered for the
  gateway.
- **Trends**: each total per day against the previous period and the same period last
  year, such as "Grid imported up 25% on the previous period", and a run of rises or falls
  ("falling 3 periods running"). Local compares only with a window it recorded at least
  half of; Cloud reads the two earlier periods from the cloud (two more reads, cached).
  A period still under way (today, this week, month or year) is compared with **the same
  span** of the previous period and of last year, never with their whole: Local with the
  same hours and minutes so far, Cloud with the same whole hours, days or months. The
  dialog says so, e.g. *"Today so far (to 11:00), against the same hours of the previous
  day and of last year."* Before the first whole hour, day or month it says it is too early
  to compare (#852).
- **What it shows**: self-sufficiency, how much solar went to the grid, how hard the
  battery works, and the mode the gateway runs in now.
- **For your objectives**: what to change, why, with the numbers, and an estimated effect a
  month in kWh ("less from the grid" or "more from the grid") and, with a tariff set, $
  ("saved" or "more on the bill"). For example, Emergency Backup with an idle battery
  → Self-Consumption with a 20% reserve; a time-of-use tariff run in Self-Consumption →
  Time-of-Use for the peak; a reserve under 30% for **Backup ready** → 30%. Each opens the
  Control tab or the Scheduler; nothing is changed from the dialog.
- **For a fuller answer**: what's missing, such as the battery capacity or a tariff
  (Billing & Utilities → Plans & meters → your meter → **+ Add tariff**). A missing tariff
  has an **Open Billing & Utilities (Plans & meters)** button that closes the dialog and
  opens that page.

Each part has its own heading, with a divider between parts and each suggestion in its own
box, so the dialog reads the same on a phone and on the desktop.

The answers come from fixed rules over the period's totals (franklinwh-ha-cloud-analytics
`insights`), the same each time, and the effects are estimates. The mode and reserve are
read from the aGate when the dialog opens. `GET /api/analytics/insights` returns the same
answer as data.

### Local or Cloud

The **Local | Cloud** switch in the top row picks the source, and the page says which one
it is showing. **Export ▾** (CSV or JSON) and **Refresh** beside it work on whichever source
is shown. For Cloud, the export is the shown period (`fwh-cloud-<period>-<date>.csv`) with
every series the cloud returned, including any hidden with its chip.

Cloud needs the FranklinWH cloud account: while it is missing or
refused, a **Cloud account** link at the top of the Cloud view opens Settings → Integrations →
**FranklinWH Cloud API**. **Local** is the bridge's own record, above. **Cloud** shows the
FranklinWH cloud's energy history for the gateway picked in the top bar:

| Period | Chart |
|---|---|
| Day (5-min) | home, solar, battery and grid power in kW, as lines, and SoC on a % axis |
| Day (hourly) | each hour's kWh, as bars, and the hour's average SoC |
| Week, Month | each day's kWh, as bars |
| Year | each month's kWh |
| Lifetime | each year's kWh |

The cloud keeps SoC only for the day views. Week to Lifetime have no SoC from the cloud, so
their SoC % axis stays empty (it is kept so the plot lines up with Local's); Local has the
average SoC for every period.

The cloud's other fields with data for the period are listed under **Details ▾**, after the
chips; tick one to give it a chip (remembered):
home from solar, grid and battery; battery charged from solar and grid; export from solar and
battery; and on a day, each 5-minute flow (solar → home, grid → battery, …). They take their
source's colour, dashed or lighter. Fields with no data (V2L, solar sub-meters) get no chip,
but **Export ▾ → JSON** includes every array the cloud returned.

Pick the period from the time span in the top row, then step with **‹ ›**, choose a date, or press
**Today** to come back to the current period; Week starts on
its Monday, and Month and Year on the 1st. Battery discharge and grid import are drawn
above zero, battery charge and grid export below. A period with no data is left empty,
never drawn as 0. Values marked **≈** are added up from the cloud's 5-minute flows rather
than read as a total. **(inferred)** marks a value the cloud's field is only named for,
never checked. A generator that never ran is left out.

Under the chart, a chip per series shows or hides it, and the chart rescales to what is
shown. **Chart ▾** at the top picks the style for any period but Lifetime, which is bars
(a day starts as lines, the longer periods as bars). Hover, or tap on a phone, anywhere on the chart for every shown
value at that time. Dates are shown in your browser's own format (5 Nov in
Australia, Nov 5 in the US); times are 24-hour, on the site's clock. **Chart ▾ → Bars
stacked** draws one column per bar instead of one per value: where the energy came from (solar, battery, grid import) above zero, and where it
went (home, battery charge, grid export) below. Refresh **↻** is at
the end of the line that says what is shown.

Cloud needs your FranklinWH cloud account in **Settings → Integrations → FranklinWH Cloud API**; without one, or for a mock
gateway, the panel says why it's empty. The bridge asks the cloud as little as it can: the
current period is kept for 5 minutes and a finished one for 6 hours (**↻** asks again).
The choice of Local or Cloud and the period are remembered in this browser.

## The energy-flow Sankey

![The Energy Flow card on the Dashboard](../images/energy-and-costs/04-energy-flow-sankey.png)

On the Dashboard. It shows directional flows for a local day: solar to home, solar to
battery, solar to grid, battery to home, battery to grid, grid to home, grid to battery.

The card says where its numbers come from, and **Local | Cloud** switches between them:
**Cloud** is the FranklinWH cloud's own metered breakdown, with a cloud icon (it needs the
sign-in in Settings → Integrations → **FranklinWH Cloud API**, and is greyed out until
then); **Local** is this bridge's estimate (below), with a slashed cloud and how many days of
samples the bridge holds ("Local · 12 days of data"). The choice is the same one as
Analytics' Local | Cloud, so changing either changes both; until one is picked it's Cloud
when signed in. If the cloud can't answer, the card says why and shows Local. **‹ ›** move
by the period, the date button opens the same calendar as Analytics (days, or months for
Month, or years for Year) and shows the period ("Week of 2 Nov 2026", "November 2026"), and
**Today** comes back. **In Analytics** opens the same period in Analytics → Flow. The line under the heading says which one is shown ("Cloud · metered by the FranklinWH
cloud" or "Local · 402 days of data").

Hover over a flow, or tap it on a touch screen, to see what it carried, e.g.
"Solar → Battery 321.7 kWh"; the other flows dim while it shows. Tapping outside the flows
puts the label away.

**Be clear about what this is.** The gateway reports *node* totals — how much solar, how
much import — and never the arcs between them. The bridge reconstructs the arcs from its
own power samples by a merit-order split. It is a well-founded estimate, not a meter
reading. The response carries a `quality.coverage` figure saying how much of the span
actually had samples, and the UI surfaces it; a low coverage means a gap in polling, and
the numbers should be read accordingly.

### In Analytics: Flow

**Flow** in Analytics' **Chart ▾** menu draws the same diagram
for the time span and day picked there (a day, a week, a month, a year or lifetime), from
either source:

- **Local**: the estimate above, from this bridge's samples, with its coverage.
- **Cloud**: the FranklinWH cloud's own breakdown of where the energy went (home from solar,
  battery charged from solar, export from the battery, …), metered rather than estimated;
  for a day, its 5-minute flows added up.

The totals under the diagram are the period's, and **Export ▾** downloads them (each arc
and node in kWh) as CSV or JSON.

---

## Billing & Utilities

![Billing & Utilities: the Summary with the setup steps](../images/energy-and-costs/05-energy-costs-1280.png)

![The Summary on a phone](../images/energy-and-costs/05-energy-costs-390.png){ width="260" }

The **Billing & Utilities** page (**Billing** in the menu; it was Energy Costs) is laid out as
[OUTUS](https://github.com/david2069/outus) presents a bill: summary, then detail, then
history, then the plans behind them. With more than one meter, **Meter** at the top picks
which one.

- **Summary.** While something is missing, the setup steps come first, in order: **Site →
  Meter → Plan → Tariffs**. Each is ticked when done and has **Set up**, which opens the
  editor that does it. Then this period: net cost so far, the projection to the period's
  end, day *n* of *N*, the source (**Calculated**: worked out by the bridge), last period's
  total for comparison, and a tile per part of the bill.

  **Your plan** (#912): the plan in force for the meter shown, its retailer and its rate
  type (**Dynamic (live)** with its source, **Time-of-Use** with the band and rate now,
  **Tiered**, or **Flat rate** with its rate). **More** opens that type's details only, and
  the card remembers on this device whether it was open:
  - **Time-of-Use:** today's bands with their $/kWh, the current one marked *now*.
  - **Flat rate:** the rate. **Tiered:** the rate depends on the period's use; see Bill detail.
  - **Dynamic (live):** the **Prices** below.

  Dynamic prices show only when the meter's plan is Dynamic (live); with any other plan the
  source chosen on **Dynamic tariff** is still the scheduler's price signal.

  **Prices** (#870), inside **Your plan** for a Dynamic (live) plan once a source is chosen
  on **Dynamic tariff**: the buy and sell price now under your retailer's names (e.g.
  *General* and *Feed-in*; *Buy* and *Sell* when none is set), each with its
  descriptor when the source has one, renewables on the grid, and the forecast's **Low** and
  **High** with their times (next 24 hours, as far as the forecast goes). AusNEM has the spot
  price only, and the card says **No forecast from this source**; with Home Assistant, the
  forecast comes from the forecast entities under **More from the price source**. The same
  **Your plan** card is on [Smart Dispatch](hems/smart-dispatch.md), for its gateway's meter. It refreshes every 5 minutes while
  the tab is open; `GET /api/prices/summary` gives the same.
- **Bill detail.** The open period's bill, worked out by hems from the meter's 5-minute
  ledger (its gateways' grid readings, added together): lines grouped by tariff (General,
  Export) and then the plan's own charges, each with its formula, for example
  `0.987 kWh × $0.25` or `14.21 days × $1.10`, then the net so far and the tax it includes.
  **Close period now** snapshots the period. **Now** shows each tariff's rate and band now,
  the demand peak so far and this demand interval, the free export left, and any energy
  with no rate. A **Dynamic (live)** plan is priced from the live prices the bridge recorded
  for the meter (see below); a time with no recorded price (before 0.5.67, or while the
  bridge was stopped or the price source unreachable) is left unpriced, and the **Energy**
  and **Feed-in credit** lines say how many kWh that was (for example
  `6.000 kWh with no price`). The fixed charges are always priced. The Summary's figures
  come from the same bill. With no site timezone set
  (Settings → Setup → **Where is this site?**), the page says that time-of-use windows and the period's days are in UTC.
  The period's days, **Close period now** and the plan in force are worked out on the
  gateway's own clock (site time), the one schedules run on, not the bridge's.
- **History.** **Bills**: each closed period's bill, worked out by hems when the period
  ends and kept, newest first. Each opens to its lines and formulas, with **Export bill**
  (an OUTUS `outus/bill` file) and **Export usage** (the period's 5-minute intervals as
  `outus/usage`). **Recalculate** works a bill out again with today's plan, for example after
  you correct a tariff: the new bill supersedes the old one, which is kept (tick **Show
  superseded** to see it). Below, **Recorded periods** are the running tracker's periods and
  any imported from a Modbus Bridge, with **Export history CSV** (its last column,
  `gateway_id`, says which gateway each period was recorded for) and **Import from Modbus**.
- **Plans & meters.** Sites, meters, retailers and tariffs (below). The same editors are
  also in **Settings → Billing & Utilities**. A tariff's **Export** also gives it as an OUTUS plan
  (`/api/tariffs/<id>/export?format=outus`).

The setup steps come from [hems](https://github.com/david2069/hems), the OUTUS engine, so
the page, Explain and the scheduler's messages say the same thing.

The cost is computed by integrating your grid import and export against the rate in force
at the time, plus demand charges, export charges, battery-export bonuses and standing
charges where your tariff defines them. It is an estimate for your own use — not a
revenue-grade meter, and not a substitute for your bill.

---

## Tariffs

![Billing & Utilities → Plans & meters: a meter with its tariff and an earlier plan](../images/energy-and-costs/06-tariffs.png)

Set up on each meter's card under **Billing & Utilities → Plans & meters**: the
tariff in force today (retailer, name, dates) with **New plan**, **Import**, **Edit** and
**Export**, and the meter's other plans under **Show other plans**. The retailer is chosen
(or added with **+ New retailer**) in the tariff editor; a retailer added there is saved
with the tariff, so **Cancel** leaves nothing behind. With one meter, a tariff on no meter
goes onto it by itself when its dates don't clash with the meter's plans. Otherwise tariffs
on no meter, and retailers with no tariff, are listed under **Not on a meter**, where
**Use on meter** moves a tariff
to the default meter. **Export** (the tariff-profile JSON) is on every saved tariff: the
one in force, each of **Show other plans**, each under **Not on a meter**, and at the
foot of the tariff editor (**Edit** or **View**). The meter is what a gateway connects to. (See
[Multi-gateway and sites](multi-gateway.md) for why the tariff hangs off the meter rather
than the gateway.)

**Import tariff** takes a tariff as JSON (`franklinwh-bridge/tariff-profile`, the same
format a tariff's Export writes and the Modbus Bridge uses): paste it into the box or
choose a file, or **Cancel**. **Check** shows what it contains (retailer, network, plan, seasons, fixed
charges); **Import** adds it as a plan of the default meter (rules below). In the
preview (`POST /api/tariffs/import?dry_run=true`), `has_demand` is true only when the peak
demand charge is on: `has_peak_demand` is not 0 and `demand_rate` is not 0. Every Modbus
Bridge profile carries a demand window, on or off, so the window alone doesn't count.
Why a tariff was not accepted is shown in the dialog. After **Import** the dialog says what
was added and to which meter (and which plan it ended, if any); **Done** closes it. To import
another, open Import again.

### Import from FranklinWH

**Import from FranklinWH** on a meter turns the TOU schedule set in the FranklinWH app into
that meter's plan (#656). It shows while the FranklinWH cloud is signed in for a gateway on
the meter, and uses the latest copy of the schedule (the one on **Scheduler → FranklinWH
TOU**; it reads one first if there is none). Nothing is written to the cloud or the aGate,
and the rates are copied, not linked.

1. **Pre-fill.** The retailer, tariff name and country come from the cloud; the seasons,
   bands, blocks and buy and sell rates come from the copy, shown per day type as the app
   has them. The currency, whether the app's rates are per kWh or in cents, the network
   (found in the tariff's name when it names one) and the start date (today at the site)
   are guesses: each is marked *please confirm*. A band priced differently on weekdays and
   at weekends keeps both rates: its weekday rate, and its weekend rate for Saturday and
   Sunday. A band with no matching time period (Sharp) and the app's grid fee are shown
   but not imported.
2. **Ask.** The app doesn't hold the billing day, the daily supply charge, another fixed
   charge, tax on fixed charges, a demand charge, an export bonus or an export charge, or
   the plan's end date. Each starts as *doesn't apply*; untick it to enter it. A band with
   no sell rate in the app sells at 0.
3. **Check.** The tariff check (months covered once, every hour priced, a rate for each
   band), what importing does (the plan it ends), and today's price by hour. **Import** is
   enabled when there are no problems.

**Import** adds the plan through the tariff import, so the rules below apply. The result
stays in the dialog until **Done**. When the app's schedule changes later (a newer copy),
the plan in force shows **Schedule changed — re-import?**, which opens the import again.

**One tariff in force per meter.** A tariff has **Effective from** and **Effective to**
(blank = current). A retailer has **Provider from** and **Provider until** the same way;
both are optional and save blank. An empty date box stays blank (Safari otherwise greys
in today's date, which nobody set). On a phone the two date boxes sit side by side at the
same size. "Today" here is the site's date (the aGate's time zone), so a plan starting
today is in force from the site's midnight. A meter has one tariff in force on any day, and each day is priced
with the tariff in force that day (energy, fixed charges, the `tariff.*` sensors). A
tariff dated to start tomorrow takes over at midnight by itself. The billing period it
interrupts is closed at the switch and shows in history under the tariff that priced it,
with that tariff's fixed charges for its own days.

- Adding or importing a tariff for a meter ends its current tariff the day before the new
  one starts. With no start date, the new one starts today.
- A tariff whose dates would overlap another on the same meter is refused, with the
  reason shown in the editor.
- **New plan** (↻ on a tariff) starts a copy from today; Save ends the old one the day
  before.
- Importing a tariff from the same retailer and network adds a plan to that utility
  instead of a second utility. The import preview says which tariff it replaces.
- Deleting a utility lists its tariffs and deletes them with it.

**Audit trail.** Adding, editing and deleting a site, meter, retailer or tariff, importing a
tariff, and a bill's **Recalculate** are recorded in **Logs → Audit trail** and the bridge
log: the name, the meter, and for an edit the fields it changed (see
[Control and write safety](control.md)).

**Retired plans are locked.** Once a plan's end date has passed, it opens as **View**:
its rates and charges stay visible, unchanged, so bills from that time can be reconciled
against what applied. To change one, **Unlock to edit**; to remove one, delete it:

- Ended under 13 months ago: two warnings that past bills can no longer be checked, then
  type the plan's name.
- Ended 13 or more months ago: one confirm.

Saving an unlocked plan locks it again. Moving a retired plan onto a meter (**Use on
meter**) changes none of its rates or dates, so it needs no unlock.

### Static or dynamic

![The tariff editor's Rate type set to Dynamic (live)](../images/energy-and-costs/07b-dynamic.png)

The editor's **Rate type** toggle offers two, and only two, options:

- **Static** — your plan as written. A default buy and sell rate, which may itself be a
  **tier ladder** rather than a single number, plus optional **seasons** and **time
  periods**. Time periods are defined as periods rather than as prices, so import and
  export boundaries can differ, and a tiered price *inside* a time-of-use band needs no
  extra concept — a time period with a tiered price *is* the hybrid plan. A plain flat or
  tiered tariff is complete with no seasons and no periods at all.

  A time period can also have a **weekend rate** (#656): Saturday and Sunday use it, and
  every other day uses the period's own rate, as the FranklinWH app prices a band per day
  type. In the tariff profile it is an optional `weekend` beside the period's `buy` and
  `sell`, for example
  `"off_peak": {"buy": 0.20, "sell": 0, "weekend": {"buy": 0.18, "sell": 0.04}}`; a side
  left out of `weekend` is the period's own. A tariff without one prices every day the
  same, as before, and **Export** and **Import** carry it unchanged. The editor shows a
  period's weekend rate under it when it has one. There is no holiday list: a public
  holiday on a weekday uses the weekday rate.
- **Dynamic (live)** — priced at the live rate while this tariff is active, from the one
  source chosen on **Billing & Utilities → Dynamic tariff** (#870; see [Prices](#prices)).
  The editor shows that source and **Change in Dynamic tariff** opens it; there is no
  second picker in the plan. A plan set up before 0.5.63 with its own provider keeps it
  until a source is chosen there.

  The source is saved with the tariff (`pricing.kind: "dynamic"` and `pricing.dynamic` in
  the tariff profile, as the Modbus Bridge's), so **Export** and **Import** carry it
  unchanged.

  **Recorded prices (#910).** While a Dynamic (live) plan is in force, the bridge records
  the buy and sell price it reads each minute, per meter, with a new row only when the
  price changes. Any interval works (5, 15, 30 or 60 minutes, daily, or irregular): a change
  is placed on its five minutes, the bill's interval. Bill detail, closed bills and
  **Recalculate** price each five minutes from this record. A price not seen for more than
  15 minutes is not carried across the gap: that time stays unpriced. The record is small
  (at most 288 rows a day) and is kept with the bills.

A dynamic tariff drives two things at once: the billing figures on Billing & Utilities,
and the `tariff.spot_price` / `tariff.feed_in_price` sensors available to the
[Scheduler](scheduler/conditions.md) — so a rule can charge when the price is negative without you
wiring the price in twice. `GET /api/tariff/spot` shows both providers side by side.

Tariffs can be **exported, imported and validated** one at a time, so a plan can be moved
between installs or shared.

### Prices

**Billing & Utilities → Dynamic tariff** holds the rest of what prices the scheduler sees
(#582), on its own sub-tab (#850). **Settings → Location & Prices** has a link to it. Before
0.5.42 these were under Integrations (Dynamic price, and the Wholesale region under Location
& Solar).

Each Home Assistant entity picker shows the entity's **friendly name**, whether or not it is
exposed to the bridge, with its entity id in small grey text under it. **Fill from the same
integration** lists what it found by name too.

- **Dynamic price source** — the one place to choose the live price (#870). **Source**:
  Off, **AusNEM (AEMO spot) — demo** or **Home Assistant price entities**.
  - **AusNEM** is the wholesale spot price for your site's region (**Sites & Meters →
    Region**: AU-NSW and AU-ACT → NSW1, AU-QLD → QLD1, AU-SA → SA1, AU-TAS → TAS1,
    AU-VIC → VIC1), not a retailer's price: use it to try things out.
  - **Home Assistant price entities**: a buy entity, and optionally a sell (feed-in) one.
    Values in dollars are auto-detected and scaled to c/kWh.

  It feeds `tariff.spot_price` (buy) and `tariff.feed_in_price` (sell) to the scheduler,
  and a plan with the **Dynamic (live)** rate type is billed from it. With a fixed or TOU
  plan it is a price signal only.

  **Your retailer's names** for the buy (import) and sell (export) price, e.g. Amber's
  **General** and **Feed-in**, label the prices wherever they show; empty shows Buy and
  Sell. **Fill from the same integration** proposes them for Amber Electric and **Use
  these** saves them, unless you have set your own.

  The labels say **retailer** when the site is in Australia or New Zealand (the gateway's
  model country, or the site's time zone) and **utility** elsewhere; Plans & meters does the
  same. If Home Assistant can't be reached, the entity pickers say so and show entity ids
  only, because the friendly names come from Home Assistant.
- **More from the price source** — the other dynamic-pricing attributes, each a scheduler
  sensor, from a Home Assistant entity:

    | Sensor | What |
    |---|---|
    | `tariff.price_forecast` | the buy price forecast, c/kWh |
    | `tariff.feed_in_forecast` | the feed-in price forecast, c/kWh |
    | `tariff.price_descriptor` | the buy price descriptor, as the source says it (Amber: `very_low` … `spike`) |
    | `tariff.feed_in_descriptor` | the feed-in price descriptor |
    | `tariff.renewables_pct` | renewables on the grid, % |

  Not every source has them: AEMO NEM gives the price only, and a US utility price may
  give the price only too. Whatever a source doesn't give has **no value** (empty, Home
  Assistant's "unknown"), never 0 or NaN, so a rule using it simply doesn't match.
  **Fill from the same integration** reads the buy (or feed-in) entity's integration and
  lists its other sensors for you to confirm, then **Use these** saves them. Today it knows
  the Amber Electric integration (`sensor.<site>_general_price` and its siblings, including
  the price spike and demand window sensors), whether or not they are exposed.
- **Price events**:
    - **Price spike** — at or above a number of c/kWh (0 = off), or from a Home Assistant
      spike sensor (a binary sensor, which wins when set). Gives `tariff.price_spike` (1
      during a spike, 0 otherwise, no value with neither set) and `tariff.spike_threshold`.
      The **Price spike — ask to export** template uses it.
    - **Demand / peak window** — from the tariff's demand window, or from a Home Assistant
      binary sensor, calendar or switch, which wins when set. Feeds
      `tariff.demand_window_active`.

The buy and feed-in pickers list the entities exposed to the bridge; typing in **Filter**
also searches all of Home Assistant's sensors, so "Amber" finds an Amber price sensor that
isn't exposed. The spike and demand-window pickers list exposed entities, and show one
filled from the integration even when it isn't exposed; the bridge reads it either way.
On the first start of 0.5.42 a saved
wholesale region is given to any site with no region (NSW1 → AU-NSW); a site whose region
disagrees keeps its own, and the bridge log says so.

### Prices tab

The **Prices** tab (#893) shows whenever the bridge knows your prices, just as **Solar**
shows only with solar. You can still hide it in **Customise → Navbar**. The prices come from
the first of these that has them, and the line under the title names it (#916):

1. **Your billing plan (Billing & Utilities)**: the plan in force on the gateway's meter. A
   TOU or flat plan gives each time of day its rate, today and tomorrow.
2. **FranklinWH TOU schedule**: with no billing plan, the rates in the bridge's copy of your
   FranklinWH TOU schedule (no extra cloud read). The cloud gives these rates without a unit;
   the bridge assumes your currency per kWh.
3. **Dynamic tariff source**: a Dynamic (live) plan, or nothing above, uses the source set
   on Billing & Utilities → Dynamic tariff, as described below.

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.76</span>

**Prices used:** the strip at the top of the tab says which prices it shows: the source, the
meter, the retailer and plan, the tariff type, the last update and how many of the next 48
hours have a buy price (see [Next 48 hours](hems/forecast-model.md#prices-used)). A meter or
plan not set says **not set**. **Change** opens Billing & Utilities at that meter's plan, or at
**Dynamic tariff** for the Dynamic source.

**Change source** opens Billing & Utilities: **Dynamic tariff** for the Dynamic source, else
**Plans & meters**. **Model the next 48 h** opens Smart Dispatch → **Next 48 h**: these prices
with the solar, home load and battery, hour by hour (see
[Next 48 hours](hems/forecast-model.md)). With a billing plan or the FranklinWH rates, the chart shows the plan's
rate for every time of day; the rest of this section describes the Dynamic source.

- **Now**: the buy and feed-in price under your retailer's names, with their descriptors.
  Renewables %, **Price spike** and **Demand window** also show when the source has them.
- **Price forecast** is laid out like the [Solar forecast](#solar-forecast) card:
    - **Today** and **Tomorrow** cards. Each shows the average buy price, the cheapest and
      dearest times, how long the price is below zero, and the average feed-in price.
      Today's card also shows **Recorded so far**: the average of the prices the bridge
      recorded today.
    - When a day's forecast stops before midnight, the card says **Forecast to** with the
      time. Before the forecast reaches a day at all, the card says **Not published yet**.
      With a source that has no forecast (AusNEM), it says **No forecast from this source**.
      The bridge never guesses prices.
    - A 48-hour chart of the buy and feed-in prices, drawn as steps, with a **Now** line:
        - Before now, the lines show the prices the bridge recorded for a Dynamic (live) plan
          (see Bill detail).
        - After now, they show the source's forecast.
        - The buy price's **Predicted range** is shaded when the source gives one (Amber's
          `range_min` / `range_max`).
        - **Renewables** is on the right-hand % axis, and the **Solar** forecast's hourly
          bars sit underneath. Cheap or negative prices often line up with the midday solar
          peak. Both have toggles, which this browser remembers.
- **Home Assistant entities**: each entity the prices come from, with its friendly name,
  value and when it last changed.

Times are in the site's zone. The tab refreshes every 5 minutes while it is open.

---

## HEMS setup

**Settings → Gateways → HEMS setup** (#713) describes your home for energy planning: the
always-on load, your usage periods and your heavy loads, checked against what this bridge can
control. It is optional and off until you switch it on. The full description is in
[HEMS → Loads and controllability](hems/loads.md); the whole feature is in the
[HEMS section](hems/index.md).

## Solar tab

The **Solar** tab has three sub-tabs, also listed under Solar in the sidebar (#967):

- **Overview**: generating now, energy today and the installed size; the **Solar export
  value** card; and the Solar Forecast card.
- **Inputs**: the built-in AC PV inputs and remote solar (aPbox).
- **Relays & limits**: the system relays, and the export limit and protection.

**Solar export value** is what the solar sent to the grid today is worth: the kWh exported,
its value and the feed-in price now. Hover the forecast chart for each hour's feed-in price
and, for the hours so far, its export and value. The solar's share of the export is worked
out from the bridge's power samples, as Energy Flow does (the battery's exports are not
counted), so it is an estimate, not a meter. The feed-in price comes from the same place as
the [Prices tab](#prices-tab): your billing plan, else the FranklinWH TOU rates, else the
Dynamic tariff source. The card, and the hover lines, show only when exporting is allowed
(the export limit isn't 0) and a feed-in price is known.

## Solar forecast

![Settings → Location & Prices → Location & Solar](../images/energy-and-costs/08-solar-forecast.png)

Optional, and off until the bridge has a location. The forecast comes from Open-Meteo. It is fetched at most every 15 minutes. If Open-Meteo can't be reached, the last forecast is shown marked stale, and the bridge waits before trying again: 1 minute, doubling up to 30 <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.86</span>. The log records one line when the outage starts, with when and why (*Solar forecast unavailable since 12:04 (DNS lookup failed); retrying with back-off*), and one when it ends (*Solar forecast recovered after 3m 37s (4 failed fetches)*), however many sites and forecasts are waiting.

**How it is worked out.** From Open-Meteo's sunlight on your panels and the air temperature,
scaled to your array and then calibrated against the solar your gateways measured. The
details are in [HEMS → Solar forecast](hems/solar-forecast.md).

**Location & Solar** is under **Settings → Location & Prices**. The default site on
Billing & Utilities → Plans & meters shows its location and solar size and links to it, the card
links to the **Solar** tab, and the Solar tab's **Location & array settings** link comes back
here. (Before 0.5.42 it was under Integrations.)

Under **Settings → Location & Prices → Location & Solar**, press **Sync from gateway**. The
bridge reads the location your installer configured on the aGate, over the local API
(`cmdType 1201`), and saves it as the latitude and longitude. No cloud account is needed,
and nothing needs typing. If the aGate has no location configured, the sync says so and
leaves the fields as they were. Only then type the coordinates in yourself.

### One location per site

Each site has its own location and solar array (#675). The **Site** picker at the top of
the card chooses which site's you are looking at. The default site's are the ones this card
always had, so a one-site install sees no change. A gateway uses its site's: gateway →
meter → site, and a gateway with no meter is on the default site. Its Solar Forecast card,
its weather and solar-forecast sensors in the Scheduler, and Analytics all use its site's
location and size. Each site on Billing & Utilities → Plans & meters shows its own
**Location & Solar** line, which opens this card on that site.

**Gateways on this site** lists each of the site's gateways with the location the gateway
itself reports (1201). The bridge no longer assumes they are all at the same place. A
gateway within 1 km of the site's location shows **✓ same place**. One further away shows
how far, and asks whether it belongs on another site: give it a meter on that site
(gateway Edit), then pick that site here and press **Sync from gateway**.

**Sync from gateway** reads a gateway on the picked site (the active one when it is on the
site, else the site's first) and saves its location into that site. The button names that
gateway (*Sync from gateway: House*) (#362).

Then set the array: tilt and azimuth, and check the size.

**Size (kWp)** comes from your gateways by default (#583): their rated PV inputs (1903),
added up over the site's gateways (each site's own), shown as "Gateway 6.6 kWp". Leave the field blank to
use it. Enter a number of your own when the gateway's is not the whole story: DC panels
larger than the inverter's AC rating (common in Australia, such as 8 kWp on a 6.6 kW
inverter), or remote or third-party solar the aGate doesn't rate. The field then shows both
("Gateway 6.6 kWp · You 8 kWp") with **Use gateway** to go back. A number below the
gateway's is allowed, for shading or clipping, with a one-line note. The forecast and
Analytics → Explain use your number when set, else the gateway's; the Solar tab shows
"Forecast uses … kWp (yours)" under **Installed** when they differ.

With neither (the gateway hasn't reported its size yet, and you entered none) the field
says **Please confirm** and there is no forecast: before 0.5.42 the bridge assumed 5 kWp.

**Azimuth uses Open-Meteo's convention**, which is not the one most people assume:
`0` is south, `-90` is east, `90` is west.

With a location set you get the **Solar Forecast card**, on the Dashboard and on the
Solar tab under the live figures (the same card): hourly forecast bars for today and tomorrow, the current weather, actual PV
generated today against the forecast, and an ahead/behind figure versus the forecast to
now. Hours are shown in the PV location's local time, aligned to now by the forecast's own
offset, so it reads correctly from any timezone. The server caches the forecast for about
15 minutes.

The card is laid out as the Energipays Bridge's (#676): today's and tomorrow's totals side
by side, then one chart over both days with kW on the left and a red **NOW** line. Two
toggles in the header draw lines over the bars, and the browser remembers them:

- **Actual**: the solar actually generated today, hour by hour (orange), from the bridge's
  own history.
- **Temp**: the temperature for today and tomorrow (dashed blue), from the same Open-Meteo
  forecast, with °C on the right.

Hover over a bar for the hour's forecast kW, the actual kW and the temperature. The battery
strip under the chart and the legend stay as before.

**Won't fill the battery.** While solar is still forecast today, the Today box says when the
solar left today won't take the battery to 100 %: about how many kWh are left, and how many
the battery needs (Battery capacity × (100 − SoC), with the capacity from Settings →
Automation). Home use is not taken off, so if it says the battery won't fill, it won't. The
same goes out as a notification once a day per gateway: the trigger **Today's solar won't
fill the battery** in [notifications](ha-setup-and-notifications.md), on by default.

The same data becomes scheduler sensors: today's forecast kWh, today's peak kW, remaining
kWh today, tomorrow's kWh, and two solar-*tracker* sensors comparing actual generation
against the forecast (percentage of today's forecast reached, and percentage versus
forecast-to-now, where above 100 means ahead of schedule).

---

## Storage and backups

![Settings → Admin: Database storage, Export power history and Backups](../images/energy-and-costs/09-storage-and-backups-1280.png)

**Settings → Admin → Storage & Admin.**

- **Database storage** — how much the database is using, per table.
- **Vacuum** — reclaim space after a retention prune.
- **Backups** — **Create backup** writes one (the newest 10 are kept); each is listed with
  **Download**, **Restore** and a delete button.
- **Restore** — replace the live database from a backup. It needs an explicit
  confirmation, because it is destructive. (`allow_writes` no longer blocks it; see
  [Control](control.md#1-allow_writes-no-longer-blocks-writes).)
- **Export power history** — download the recent samples (24 h, 3 d, 7 d or 30 d) as
  **CSV** or **JSON**.

One caution from this project's own history: in a container deployment the data directory
is a mount, and the database in it is the real one. Treat a restore as the destructive
operation it is.
