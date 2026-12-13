# Scheduler

[Back to the guide index](../index.md)

The Scheduler is the bridge's automation engine. Each **schedule** says *when* its window
opens, *whether* conditions allow it to act, *what* to send, *which gateway* to send it to
and *when to stop*. The bridge checks every schedule every 15 seconds (by default), per
gateway, against the values the poller last read.

You find it on the **Scheduler** tab. It has four views: **Schedules** (the cards),
**Timeline**, **History** and **FranklinWH TOU**. On a wide screen each is also one click
away under **Scheduler** in the sidebar.

!!! warning "A force command takes the battery out of its own mode"
    **Force charge / discharge / standby** writes a SunSpec power setpoint through the Modbus
    client (this bridge) to the Modbus TCP Server (aGate :502). That overrides the aGate's
    own mode until the bridge releases it. The aGate does not end a force by itself: the
    bridge's timer and the window's end do (see [Exit and release](exit-and-conflicts.md)).

## Pages in this section

| Page | What it covers |
|---|---|
| [Concepts](concepts.md) | The model (trigger → conditions → action → gateway → exit → outcome), the tick, by time / by event / by sensor. **Start here.** |
| [Triggers](triggers.md) | Every trigger type, calendar restrictions, Next, what happens to a window that is missed. |
| [Conditions](conditions.md) | Operators, Value vs Lookup, groups (ALL/ANY), scope, hold, Test, every sensor. |
| [Actions](actions.md) | Battery actions, mode, reserve, off-grid and circuits, HA-only schedules, Home Assistant actions and notifications. |
| [Targets](targets.md) | The gateway a schedule runs on, and **All gateways** (`gateway_scope` `all`). |
| [Exit and release](exit-and-conflicts.md) | How a window ends, End early when…, release, restore on exit. |
| [Priorities and conflicts](priorities.md) | Which schedule gets a resource, If busy, manual control. |
| [Outcomes and audit](outcomes.md) | History, runs, retries, the dispatch record, Run now, Stop, Pause and Resume. |
| [Restarts and the clock](restarts-and-clock.md) | What a restart does, the site clock, daylight saving. |
| [Dependencies and troubleshooting](dependencies.md) | What each condition and action needs; fixes for "never fires", "always false", "does nothing". |
| [Examples](examples.md) | Worked recipes. |

!!! note "What these pages are based on"
    The scheduler pages describe the code of this release. Many behaviours have no automated
    test yet; the [Scheduler test plan](../../dev/scheduler-test-plan.md) lists each one with
    its test status, and the pages flag the known problems in warning boxes.

## Your first schedule

This walkthrough discharges the battery on weekday evenings, but only if it has charge to
spare, and stops at your minimum discharge SoC.

!!! note "Force commands need the Modbus client (this bridge)"
    **Force charge / discharge / standby** goes through the Modbus client (this bridge) to
    the Modbus TCP Server (aGate :502). If the Modbus client (this bridge) is off, the action
    is listed as *unavailable*, with the reason. To try the Scheduler without it, use the
    **Set operating mode** action instead.

![Edit schedule: the gateway action with priority, If busy and gateway, then the entry conditions (mock bridge)](../../images/scheduler/12-hold-and-conflicts-1280.png)

!!! tip "Make the form bigger"
    **Default**, **Medium** and **Full** at the top right of the form size it, and its
    bottom-right corner drags to any size in between. The browser remembers the size you
    pick. A notification's message box can be dragged taller and grows as you type.

1. On the **Scheduler** tab, press **Add schedule**.
2. **Name:** `Evening discharge`.
3. **Trigger type:** **Weekly at time**. Under **Days**, tick **Mon** to **Fri** (none
   ticked means every day). Set **Fire at** to `17:00` and **Duration (min)** to `180`.
4. **Gateway action:** **Force charge / discharge / standby**. Set **Direction** to
   **Force discharge**, **Power unit** to **% of inverter power**, and **Power** to `50`.
   Leave **Target SoC** empty.
5. Leave **Priority** at `0`, **If busy** at `override` and the gateway on the one the
   form starts on, the active gateway.
6. **Entry conditions (must hold to fire):** press **+ row**. Pick **Battery SoC (%)**,
   operator `>`, value `40`.
7. **End early when…:** press **+ row**. Pick **Battery SoC (%)**, operator `<=`, press
   **Lookup**, and pick **Const: min discharge SoC (%)**. Set that constant first under
   **Settings → Automation → Automation Constants**.
8. Press **Test** under each block. Each row is marked *pass*, *fail* or *no value* against
   the live data.
9. Untick **Enabled** while you try it, and press **Create Entry**. Tick it and **Save
   Changes** when you are happy.

What happens once it is enabled:

- At 17:00 on a weekday the bridge checks the SoC. Above 40 %, it starts the force
  discharge, with the window's 180 minutes as its time limit. Otherwise it logs *gated*
  (once a day) and checks again every tick until 20:00, so it can still start later.
- When the SoC falls to your minimum discharge SoC, the exit condition closes the window
  and the force is released. The schedule does not fire again until tomorrow's window.
- At 20:00 the window closes and the bridge sends a release.

!!! note "A force runs until its window closes"
    In every trigger type, a force runs until the window closes (#160), unless its target
    SoC or an exit condition ends it first. **Run now** uses the schedule's **Duration
    (min)** as the time limit.

To check it before the window opens, open the card's **⋮** menu and choose **Test against
live**. It says *Would fire* or *Would not fire*, with the reason and each row's live value.

## The entry list

Pick how the list looks with **Cards / Compact / Table**; the browser remembers it.

![The Schedules view as Cards (mock bridge)](../../images/scheduler/20-schedules-list-1280.png)

![The same list on a phone (mock bridge)](../../images/scheduler/20-schedules-list-390.png){ width="260" }

![The Schedules view as a Table (mock bridge)](../../images/scheduler/21-schedules-table-1280.png)

| View | Shows |
|---|---|
| **Cards** | One card per schedule: the name; the Fire at time and duration, the recurrence in words and the action (battery action or *No gateway action*, the gateway, HA actions, who is asked); **Next:** (see [Triggers → Next fire](triggers.md#next-fire)) and the last result. |
| **Compact** | One line per schedule: name, time, action and **Next:**. On a phone the buttons go on a second line. |
| **Table** | Columns Name, When, Action, Next and Status. On a phone only Name, Status and the buttons; Action and Next from tablet width. |

Each schedule shows **On** or **Off**. A one-off whose date has passed shows **Done**, with "Next: done": it has nothing left to run. It stays switched on, so editing its date makes it run again.

Schedule times are on each schedule's gateway clock: hover a Fire at time for its zone, and
the form says it under **Fire at** and the windows ("On the gateway's clock: AEDT"). When your
gateways are in different time zones, a note above the list names each gateway's zone.

Every view shows **● active** while a schedule's window is open and it has fired,
**Smart Dispatch** on a task that [Smart Dispatch](../hems/smart-dispatch.md#create-schedules)
created, and **On** or **Off**. A schedule that is off is dimmed. Each has only **Explain**,
**Edit** and **⋮** as buttons; everything else is in **⋮**.

| Control | What it does |
|---|---|
| **N active now** | Counts the cards showing **● active**. |
| **All / Enabled / Disabled** | Filters the list. A note says how many are hidden. |
| **All sources / Yours / Smart Dispatch** | Shown once Smart Dispatch has created a task. Filters the list by where they came from. A Smart Dispatch task you edit becomes yours. |
| **Explain** | A plain-language summary of the schedule, at three levels: **min**, **medium** and **full**. A Home Assistant action that runs on exit reads "… when it ends". The browser remembers the level you last chose. |
| **Edit** | Opens the form. If the schedule is **● active**, saving asks first. |
| **⋮ → Stop** | First in the menu while **● active**. Releases the force this schedule started; the schedule stays enabled. See [Run now and Stop](outcomes.md#run-now-and-stop). |
| **⋮ → Turn on** / **Turn off** | Enables or disables the schedule. |
| **⋮ → Test against live** | Evaluates the schedule against live values, without acting. |
| **⋮ → Run now** | Runs the actions now, ignoring the window and the entry conditions. Asks first. |
| **⋮ → Duplicate** | Opens a copy in the form, named "Copy of …", with **Enabled** unticked. It is saved as a new schedule. |
| **⋮ → Delete** | Removes the schedule, after asking. A force it is running is released first. |

The list shows **all** schedules by default.
<!-- @b IDX-01 ;; src: static/js/scheduler_tab.js:20, static/js/scheduler_tab.js:500-507 ;; untested ;; write: no ;; b: The list shows all schedules by default; All/Enabled/Disabled filter it and a note counts the hidden ones ;; test: browser: load the tab with one disabled schedule; assert it is shown -->

**Duplicate** opens an unsaved copy named "Copy of <name>" with **Enabled** unticked; nothing
is written until you press **Create Entry**.
<!-- @b IDX-02 ;; src: static/js/scheduler_tab.js:309-315 ;; untested ;; write: no ;; b: Duplicate opens an unsaved form copy named 'Copy of …' with enabled false and no id ;; test: browser: duplicate, cancel; assert no new schedule -->

Saving a schedule that is **● active** asks "This schedule is running now — saving will apply
the changes to the window in progress." The change is read by the next tick. A force that is
already running is not re-sent: the schedule has fired this occurrence, so a changed power,
direction or target SoC takes effect at the next window.
<!-- @b IDX-03 ;; src: static/js/scheduler_tab.js:545-553, scheduler.py:538-541 ;; untested ;; write: yes ;; b: Saving an active schedule asks to confirm; the running force is not re-sent because the occurrence is already fired ;; test: unit: change power on a fired, open-window entry; assert no second Force this occurrence -->

**Turn on / Turn off** sends only part of the schedule; since 0.5.2 the bridge merges it into
the stored schedule, so nothing else changes (#157).
<!-- @b IDX-08 ;; src: static/js/scheduler_tab.js:578-592, app.py:3105-3134 ;; tested: tests/test_schedule_update_merge.py::test_the_toggle_body_changes_only_enabled ;; write: yes ;; b: The toggle's partial PUT changes only enabled; every other stored field is kept ;; test: -->

A `PUT` without `enabled` leaves it as it was (#168).
<!-- @b IDX-09 ;; src: app.py (update_schedule, model_fields_set) ;; unclear ;; write: yes ;; b: PUT without enabled keeps the stored enabled state (#168) ;; test: unit (API): PUT {name} on a disabled schedule; assert still disabled -->

### Templates, export and import

![The built-in Templates (mock bridge)](../../images/scheduler/17-working-with-schedules-1280.png)

- **Templates** opens a list of presets. **Use** loads one into the form **unticked**, for
  review; nothing is saved until you press **Create Entry**. There is no prompt to enable it
  afterwards. Presets marked **Modbus** use a force action and need the Modbus client (this
  bridge).
  <!-- @b IDX-04 ;; src: static/js/scheduler_tab.js:157-179, templates/tabs/scheduler.html:312-342 ;; untested ;; write: yes ;; b: A template loads into the form with enabled false and is not saved until Create Entry ;; test: browser: Use a template, cancel; assert nothing created -->
- The presets: Self-Consumption all day, Time-of-Use in the evening, Emergency Backup
  (storm), Turn a circuit off overnight, Low battery alert (notify only), Peak window —
  notify start & end, Storm Hedge: notify, Time-of-Use at peak (only if charged), and four force presets: Peak
  shaving, Battery Bonus export (evening), Solar sponge (charge midday) and Off-peak charge
  (overnight), each with an SoC condition and a target SoC.
- **Actionable notification**: **Wait for a reply** is 5 minutes in a new schedule. The
  wait must fit the schedule's window: a reply after the window closes cannot run the
  action, so a longer wait is refused on save. The window is the duration (a duration of 0
  runs only in its start minute, so 1 minute), or the shortest window of a **Recurring
  windows** schedule; **Always** has no window and takes any wait. Schedules saved before
  this rule keep running, and can still be switched on and off. The question sent to the
  phone ends with the deadline, for example "Charge now? (reply within 5 min)".
- Eight **Ask** presets watch their conditions all the time (trigger **Always**), ask once
  each time the conditions become true, wait 5 minutes for a reply, and skip if nobody
  answers. Each threshold is a condition value; edit it like any other.
    - **Off-grid (user requested) for 30 min**: asks whether to go back on-grid
      (**Go back on-grid** reconnects / **Stay off-grid**).
    - **Off-grid (grid outage) for 30 min**: **Acknowledge** / **Dismiss**; no battery
      action.
    - **Cheap wholesale price** (`tariff.spot_price` ≤ 5 c/kWh) and **Cheap tariff import
      rate** (`tariff.buy_rate` ≤ $0.05/kWh): **Charge** / **Not now**; force charge to 90%.
    - **Price spike** (`tariff.price_spike == 1`, set under **Billing & Utilities → Dynamic tariff → Price events**) and **High tariff feed-in
      rate** (`tariff.sell_rate` ≥ $0.50/kWh): only while `battery.soc_pct` is at or above
      the **min discharge SoC** Automation Constant (`const.min_discharge_soc`, default 20%).
      **Export** / **Hold**; force discharge to a 20% floor.
    - **Demand charge window** (`tariff.demand_window_active == 1`): only while SoC is at or
      above the **demand-charge min SoC** Automation Constant (`const.demand_charge_min_soc`,
      default 30%). **Self-consume** / **Leave it**; switches to Self-Consumption, and puts
      back the mode that was active before it when the window ends or SoC falls below the
      minimum (the schedule's `restore_on_exit`, logged as "restored mode.name -> …").
    - **Battery export bonus** (`tariff.bonus_window_active == 1`): **Export** / **Hold**;
      force discharge to a 30% floor.

  The five force presets are marked **Modbus**; the force is released when the conditions
  stop holding.
  <!-- @b IDX-10 ;; src: scheduler.py:554-623 ;; tested: tests/test_scheduler.py::test_dispatch_presets_present_and_valid ;; write: yes ;; b: Eleven presets; the four force presets need Modbus, carry an SoC gate and a target SoC, and validate as imports ;; test: -->
- **Export ▾** downloads every schedule, as **This bridge** (`franklinwh-local-schedules`)
  or **Modbus bridge** (`franklinwh-automations`). Through the API,
  `GET /api/schedules/export?ids=<id>,<id>` exports some. The Modbus bridge format has no
  months, day of month, start and end dates, **All gateways**, mode restore or actionable
  notification; an export that drops any of them says so (`warnings`), and **If busy**
  defaults to `override`, as here (#580).
- **Import** opens a small window: **Choose file…**, or paste the JSON and **Import pasted
  JSON**, or **Cancel** (on a phone the file picker is the system's own screen, so the
  window is the way back). The bridge first validates it (a dry run) and shows, per entry,
  errors (a missing name, a Fire at that is not `HH:MM`, an unknown action) and warnings (a
  gateway or notify device that does not exist here). **Import valid** creates the valid
  entries **disabled**. An entry whose gateway does not exist here goes on the gateway you
  import into. Both bundle types are read; a Modbus bridge bundle is mapped field by field:
  an entry with time windows and no trigger becomes **Recurring windows** with the same windows,
  one with a date becomes a **One-off** on that date at its window, `every_seconds` becomes
  **Every N minutes**, a service on an HA entity becomes a **Service call** (domain from the
  entity), and a notify service becomes a **Notify** row on the notify device with that
  service (a warning names it when this bridge has none). An HA instance id this bridge doesn't
  have (the Modbus Bridge's `local`) becomes your HA instance when you have exactly one, in HA
  actions and `ha:` conditions alike; with several, a warning says to choose it after import.
  <!-- @b IDX-05 ;; src: app.py:3251-3310, scheduler.py:631-861 ;; tested: tests/test_scheduler.py::test_import_maps_modbus_automations_bundle ;; write: no ;; b: Import is a dry run unless dry_run=false, creates valid entries disabled and maps a franklinwh-automations bundle field by field ;; test: -->

The card menu has no **Export** for a single schedule; to export only some, use the API
call above.

## Visual timeline

![Timeline: the operating-mode band, the SoC line and the now line; no schedules enabled today](../../images/scheduler/23-timeline-1280.png)

![The Timeline on a phone](../../images/scheduler/23-timeline-390.png){ width="260" }

The **Timeline** view shows today, 00:00 to 24:00, on each gateway's site clock, with a
**lane per gateway** (#579). The list next to "now" picks a gateway or **All gateways**
(shown with more than one gateway); it starts on the active gateway. Each lane has:

- a band along the top coloured by the operating mode the gateway actually ran;
- the battery SoC as a line;
- dashed markers where one of that gateway's runs *fired*, *exit*ed, was *gated* or had
  an *error*;
- a line at the current time.

Below it, **Planned windows** lists that gateway's enabled schedules for today as bars
(*(+1d)* when a window wraps past midnight). <span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">From 0.5.89</span>
A short upright mark on a bar shows where that window was **stopped** or **paused** by a
person (violet) or **failed** (red); hover or long-press it for what happened, when and who
(#1181). A Stop with nothing running leaves no mark. An Every N minutes or Custom cron schedule
shows each of today's slots ("12× from 00:00"); an Always schedule is a faint bar across
the day, "while its conditions hold". Schedules the calendar excludes today are not drawn.
Rules set to **All gateways** are drawn once, on the **Site · All gateways** row at the
end.
<!-- @b IDX-06 ;; src: scheduler.py timeline_segments, app.py api_schedule_timeline ;; tested: tests/test_timeline_lanes_579.py ;; write: no ;; b: Planned windows: enabled entries only, today's calendar only; per gateway lane; scope-all on the Site row; interval/cron slots and always drawn ;; test: -->

A One-off schedule appears only on its date.
<!-- @b IDX-07 ;; src: scheduler.py:874-875 ;; untested ;; write: no ;; b: A one-off is drawn only when today is its date (calendar check) ;; test: unit: timeline_segments for a once entry on another date is empty -->

<!-- @b IDX-11 ;; src: app.py:3328-3358 ;; untested ;; write: no ;; b: The timeline ignores the gateway for segments and markers and uses the container clock ;; test: unit (API): two gateways' schedules; ?gateway=gw2 still returns both -->

## FranklinWH TOU schedule

The **FranklinWH TOU** view on the Scheduler shows the time-of-use schedule set in the
FranklinWH app. The aGate runs it while the operating mode is **Time-of-Use**. The local
API can't read it, so the bridge reads it from the FranklinWH cloud (read-only). This needs
the cloud sign-in in **Settings → Integrations → FranklinWH Cloud API**, for this aGate.

**This bridge's schedules are recommended instead of FranklinWH TOU.** TOU's one advantage
is that the aGate runs it without the bridge. That is also its drawback: the bridge can't
see it, add conditions to it or notify on it, and a bridge schedule can work against it.

- **The copy.** The bridge keeps a dated copy of the schedule. It reads it at start-up (the
  first cloud status pass), whenever the operating mode becomes Time-of-Use and once a day
  (*daily re-read*); **Sync now** reads it at once. A new copy is kept only when the schedule changed; otherwise the latest
  copy's *last checked* time moves on. **Copies** lists them, each with why it was taken.
  *Last changed in the FranklinWH app* is the cloud's own date.
- **Today.** The day's blocks as a bar and a table with the columns **Time**, **Dispatch** (what
  the aGate does, in the app's names, such as *aPower charges from solar/grid*), **Band**
  (the tariff period), **Buy** and **Sell**. **All seasons** shows every season with a
  table like it for each day type: a band can cost one thing on weekdays and another at
  weekends. A band with a rate but no block that day has its own row. On a phone a table
  scrolls sideways inside its box. The cloud gives
  the rates without a unit; the bridge takes them as your currency per kWh, so please
  check them against the FranklinWH app. A copy taken before rates were kept shows none
  until the next read.
- **Home Assistant.** TOU Schedule, TOU Dispatch Now / Next and TOU Tariff Now / Next are
  worked out from the copy, with no cloud read
  ([Home Assistant](../home-assistant.md#sensors)).
- **Clashes.** Battery dispatch only: an enabled **Force** schedule on this gateway (or All
  gateways) that runs today in a TOU block wanting the battery to do something else.
  A schedule that sets the mode, the reserve, off-grid or a smart circuit never clashes.

  | TOU block | Force charge | Force discharge | Force standby |
  |---|---|---|---|
  | aPower charges from solar/grid, aPower charges from solar | — | clash | clash |
  | aPower to home/grid, aPower to home, Self-consumption | clash | — | clash |
  | aPower on standby | clash | clash | — |

  Under today's TOU bar, **This bridge's schedules** draws today's mode and Force
  schedules on the same 24 h scale (hours 0, 6, 12, 18, 24 below both bars). A Force is
  drawn in the TOU colour of the same battery direction (charge blue, discharge amber,
  standby grey); a mode schedule is grey. The clashing minutes are hatched on that bar and
  outlined on the TOU bar, red while TOU mode is on and amber while it is off. Hover a
  span, or tap it on a phone, for its name, action and times. With no such schedules
  today the second bar is left out.

  Below the bars, **Clashes today** lists them, or one line says *No clashes today.*
  The table has one row per schedule and TOU block: **Schedule**, **Time** (its first to
  last minute in the block), **Repeats** (for an interval or cron schedule, with how many
  runs), **TOU block** and **Bridge** (its Force). **Edit** opens the schedule. While TOU
  mode is on, each row works against the aGate; with it off, the table says they would if
  it were set.
- **Today** shows two rows, **Dispatch** and **Tariff**, in the same colours as Smart Dispatch: off-peak green, mid-peak amber, on-peak red; standby purple, charging blue, export amber, self-consumption grey.
- **Sidebar.** On a wide screen, **FranklinWH TOU** under Scheduler opens this view in one click. On a phone, use Scheduler → FranklinWH TOU.
- **Editing** (#421, admins, with writes on). The section's ☁ icon means its data comes
  from the FranklinWH cloud. The bridge saves through franklinwh-cloud.
    - **Edit…** opens today's season and day type. Each table in **All seasons** has its
      own **Edit** link.
    - In the editor, blocks run end to end from 00:00 to 24:00. Each has a **Dispatch**
      ([the six dispatch codes](tou-dispatch-reference.md)) and a **Tariff period**.
      **Split** divides a block in two, and **✕** removes one, giving its time to the block
      before. Block settings such as grid limits are kept as they are.
    - Editing a season's weekdays leaves its weekends unchanged, and the other way round.
      Other seasons are not changed.
    - **With no TOU schedule** (a site can have none), the section says so and offers
      **Create one…**: it starts as Self-consumption all day, every day, all year.
    - **Save** asks once more, because the FranklinWH cloud replaces the **whole** schedule
      on every save. Before saving, the bridge keeps the schedule as it was as a
      **backup**. After saving, it reads the schedule back and compares it. The dialog says
      *Saved, and read back the same*, or what differs.
    - Saving doesn't change the operating mode: the aGate runs the schedule only in
      Time-of-Use.
    - **Backups** lists the schedule as it was before each save or restore. **Restore**
      (asked twice) puts one back, after backing up the schedule as it is.
    - Every save and restore is in **Logs → Audit trail** and the application log, with the
      blocks, the backup number and whether the read-back matched. Each also adds a copy
      under **Copies** (*saved here*, *restored here*).
    - REST: `POST /api/cloud/tou/schedule/day` (`month`, `day_type`, `blocks`,
      `confirm`) and `POST /api/cloud/tou/backups/{id}/restore` (`confirm`), both admin
      only. `GET /api/cloud/tou/schedule` lists the `backups`.
- **Import as schedules…** asks first, with the trade-off above, then makes bridge
  schedules for Self-Consumption as the base mode:
    - *aPower charges from solar/grid* → **Force charge**; *aPower to home/grid* →
      **Force discharge**; *aPower on standby* → **Force standby**. Set the **Force power**
      (pre-filled 100 %; please confirm).
    - *Self-consumption* and *aPower to home* need no schedule: Self-Consumption does them.
    - *aPower charges from solar* has no bridge action; the dialog lists those blocks.
    - The same block in several seasons or day types is one schedule when its days (or
      months) are the same, so it never runs on a day TOU doesn't.

  The schedules are created **disabled**. Enable them and set Self-Consumption when you are
  ready, so they and TOU don't both run. The result stays in the dialog. Nothing is changed
  in the FranklinWH app or on the aGate.

## Activity Log

Every decision the scheduler makes is written to **History**, newest first (in the bridge
host's zone, named above the list): created,
*fired*, *gated*, *waiting*, *deferred*, *exit*, *error*, *missed* and more. The status list
and filter chips are on [Outcomes and audit](outcomes.md#activity-log-results). Times are in
the bridge host's zone.

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">From 0.5.89</span>
**One colour code** (#1181), the same in History, **Logs → Audit trail** and **Logs → Bridge
log**:

| Row | Means |
|---|---|
| Red bar and tint | A failure: an error, a release that failed, a refused command. |
| Violet bar, bold | A person stepped in: Stop, Pause, a Release from the Battery tab or the top bar, Delete while a force runs, a command from Home Assistant or a notification. |
| Green bar | A resume. |
| No bar | A routine event. |

The **Monitor** card above it shows, tick by tick, why each schedule is or is not
running ([Monitor](outcomes.md#monitor)).

<span id="using-schedules-from-home-assistant-direct-connect-only"></span>

## Using schedules from Home Assistant

Everything the Scheduler tab does is also a REST call. Home Assistant can make those calls
with `rest_command`, so automations and scripts can read, create, update, delete and run
schedules. Home Assistant entities for run, pause and state over MQTT are planned (#128).

**The address.** From Home Assistant, the add-on is reachable on its internal hostname. The
add-on's **Info** page shows it (for example `4a12892f-franklinwh-local-bridge`). Use
`http://<that hostname>:8101`. A Docker install uses its own host and port.

> With Security off, the HTTP API has no login: anything that can reach it can do all of
> the below. Keep it on a trusted network. With Security on, call `https://<hostname>:8102`
> with an API token for an account whose role can edit schedules
> ([Security](../security/api-access.md)).

```yaml
# configuration.yaml
rest_command:
  fwh_schedule_create:          # body: a full schedule (see "The fields" below)
    url: "http://<hostname>:8101/api/schedules"
    method: POST
    content_type: "application/json"
    payload: "{{ schedule | tojson }}"
  fwh_schedule_update:          # merges what you send (#157); always send name
    url: "http://<hostname>:8101/api/schedules/{{ id }}"
    method: PUT
    content_type: "application/json"
    payload: "{{ schedule | tojson }}"
  fwh_schedule_delete:
    url: "http://<hostname>:8101/api/schedules/{{ id }}"
    method: DELETE
  fwh_schedule_run:             # runs its actions NOW, ignoring the window and conditions
    url: "http://<hostname>:8101/api/schedules/{{ id }}/run"
    method: POST
  fwh_schedule_stop:            # releases this schedule's battery dispatch; stays enabled
    url: "http://<hostname>:8101/api/schedules/{{ id }}/stop"
    method: POST
```

**Update merges.** `PUT` changes only the fields you send (since 0.5.2, #157), but always
send `name` (required). Left out, `enabled` keeps its value (#168).

**Reading.** A `rest` sensor on `GET /api/schedules` lists every schedule with `enabled`,
`next_fire` and `active_now` (container clock, #161). `GET /api/schedules/runs` and
`GET /api/schedules/log` give what ran and why.

**Pause vs disable: they are different.**

| You want | Call |
|---|---|
| Release a **battery dispatch** this schedule started, and leave the rule enabled | `stop` |
| Stop the rule from **firing at all** until further notice | `PUT` with `"name"` and `"enabled": false` |
| Hold the current run and resume it later | `pause`, then `resume` while its window is open |

`pause` releases the run's force and holds the run; the scheduler leaves it alone until
`resume`, which runs it again while its window is open (#200). See
[Outcomes and audit](outcomes.md#run-now-and-stop).
<!-- @b IDX-12 ;; src: app.py (pause, resume), scheduler.py (tick: paused) ;; tested: tests/test_pause_holds_200.py ;; write: yes ;; b: Pause holds a run and Resume re-enters it ;; test: — -->

**Run means real actions.** `run` does what the schedule does: a mode change, a smart
circuit, off-grid, or a battery force. Test a new rule with `POST /api/schedules/{id}/test`
first: it evaluates the conditions and says what *would* happen, without acting.

**The fields** are those of the Scheduler tab's form. A minimal rule that switches to
Self-Consumption at midnight:

```json
{"name": "Self-Consumption all day", "enabled": true,
 "fire_at": "00:00", "duration_min": 0,
 "action": {"kind": "set_mode", "mode": "self"}}
```

For anything more involved, build it in the Scheduler tab and **export** it
(`GET /api/schedules/export`): each entry is the exact JSON the API accepts.

## Where the old sections went

The Scheduler used to be two pages. Their sections now live here:

| Old section | New place |
|---|---|
| <span id="concepts"></span>Concepts | [Concepts](concepts.md) |
| <span id="how-a-schedule-is-evaluated"></span>How a schedule is evaluated | [Concepts → The tick](concepts.md#the-tick) |
| Your first schedule | [above](#your-first-schedule) |
| <span id="the-schedule-list"></span>The schedule list | [The entry list](#the-entry-list) |
| <span id="timeline"></span>Timeline | [Visual timeline](#visual-timeline) |
| <span id="history"></span>History | [Outcomes → Activity Log results](outcomes.md#activity-log-results) |
| <span id="1-trigger-when-the-window-opens"></span>1. Trigger | [Triggers](triggers.md) |
| <span id="calendar-restrictions"></span>Calendar restrictions | [Triggers → Summary](triggers.md#summary) |
| <span id="how-fast-can-a-schedule-react"></span>How fast can a schedule react | [Concepts → The tick](concepts.md#the-tick) |
| <span id="which-clock"></span>Which clock | [Restarts and the clock → The clock](restarts-and-clock.md#the-clock) |
| <span id="2-conditions-the-gate"></span>2. Conditions | [Conditions](conditions.md) |
| <span id="operators"></span>Operators | [Conditions → Operators](conditions.md#operators) |
| <span id="value-or-lookup"></span>Value or Lookup | [Conditions → Value and Lookup](conditions.md#value-and-lookup) |
| <span id="all-any-and-nesting"></span>ALL / ANY, and nesting | [Conditions → Groups and items](conditions.md#groups-and-items-all-any) |
| <span id="the-rule-that-matters-most"></span>The rule that matters most | [Conditions → Rules for every condition](conditions.md#rules-for-every-condition) |
| <span id="what-you-can-gate-on"></span>What you can gate on | [Conditions → Every sensor in the picker](conditions.md#every-sensor-in-the-picker) |
| <span id="gating-on-home-assistant"></span>Gating on Home Assistant | [Conditions → Home Assistant entities](conditions.md#home-assistant-entities) |
| <span id="3-hold-and-conflict-resolution"></span>3. Hold, and conflict resolution | [Conditions → Hold for](conditions.md#hold-for-dwell), [Priorities and conflicts](priorities.md) |
| <span id="4-actions-what-the-rule-does"></span>4. Actions | [Actions](actions.md) |
| <span id="the-force-action-in-detail"></span>The force action in detail | [Actions → Force Charge and Force Discharge](actions.md#battery-actions-force-charge-and-force-discharge) |
| <span id="home-assistant-actions"></span>Home Assistant actions | [Actions → Home Assistant actions](actions.md#home-assistant-actions) |
| <span id="5-exit-ending-the-window"></span>5. Exit | [Exit and release](exit-and-conflicts.md) |
| <span id="6-working-with-schedules"></span>6. Working with schedules | [Templates, export and import](#templates-export-and-import), [Conditions → Test Verification](conditions.md#test-verification) |
| <span id="run-now-stop-pause-and-resume"></span>Run now, Stop, Pause and Resume | [Outcomes → Run now and Stop](outcomes.md#run-now-and-stop) |
| <span id="when-a-run-fails-is-missed-or-the-bridge-restarts"></span>When a run fails, is missed, or the bridge restarts | [Outcomes → Retries](outcomes.md#retries), [Restarts and the clock](restarts-and-clock.md) |
| <span id="not-available-in-this-bridge"></span>What the Scheduler doesn't do | each page says so where it applies; several are tracked in [#162](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/162) |
| <span id="7-using-schedules-from-home-assistant"></span>7. Using schedules from Home Assistant | [above](#using-schedules-from-home-assistant) |
| <span id="multi-gateway-behaviour"></span>Multi-gateway behaviour | [Targets](targets.md) |
