# Outcomes and audit

Direct Connect Bridge. Mirrors the Modbus Bridge page
[Outcomes and audit](https://david2069.github.io/franklinwh-modbus-bridge/user/scheduler/outcomes/)
section for section.

How you find out what a schedule did: the History view, the run queue, the dispatch
record and notifications. Also the controls that act outside the schedule: **Run now**,
**Stop**, and the API-only **Pause** and **Resume**.

## Where to look

| Where | What |
|---|---|
| **Scheduler → History** | every decision the scheduler made and every change to a schedule, newest first (`GET /api/schedules/log`) |
| **Run queue** (`GET /api/schedules/runs`, `GET /api/schedules/stats`) | one row per run the scheduler expected: pending, running, ok, failed, missed, skipped, unknown, paused, stopped. No view in the UI. |
| **Card** on the Schedules view | the last result with its date, **Next:**, **● active** |
| **Logs** tab | the application log: each fired schedule (info) and each missed run (warning) |
| **Logs → Audit trail** (`GET /api/control-log`) | each consequential control, its source and result; for the scheduler, Pause and Resume |

**Not in this bridge:** hardware state before and after each command, and a
dispatch-outcomes record (see [below](#the-dispatch-record)).

## Monitor

![History with the Monitor card and the filter chips, including Yours and Smart Dispatch](../../images/scheduler/22-history-monitor-1280.png)

![History on a phone](../../images/scheduler/22-history-monitor-390.png){ width="260" }

The **Monitor** card at the top of **History** shows why each schedule is, or is not,
running. Open it and it adds one line per enabled schedule per gateway after every
scheduler tick (every 15 s by default). Tap or hover a line to see each condition with its live
value and result. The bridge keeps the last 500 lines in memory only: they are not saved,
and a restart empties them. The card asks for new lines every 5 s, only while it is open.

| State | Meaning |
|---|---|
| idle | outside its window, or the calendar excludes today |
| blocked | the entry conditions fail (up to two failing rows with live values), or an exit condition already holds |
| holding | conditions met; the hold is counting down |
| ready | conditions met this tick |
| running | fired this occurrence and the window is still open |
| skipped | another rule held the target this occurrence; names the winner on the tick it lost |
| deferred | another dispatch holds the battery (*If busy = defer* or *wait*) |
| retrying | the action failed; attempts, the last reason and the next try |
| done | finished this occurrence |

**Pause** stops new lines arriving; **Resume** catches up. **Clear** empties the card
only, not the bridge. **Copy** copies the lines and their conditions.

## Activity Log results

The **History** view is this bridge's activity log. It loads the latest 200 rows. Times
are in bridge-host time, shown short on the left ("18 Nov 18:01"); hover or tap a time
for the full date and seconds. The chips at the top filter by status (one chip per status
present); **battery** shows the rows written by the force path and the VPP monitor.
Once Smart Dispatch has created a task, **Yours** and **Smart Dispatch** chips filter by
where the schedule came from. Each row records its source when it is written, so a Smart
Dispatch task's runs stay marked after the task is gone; rows from before this was added are
marked from the tasks still there. `GET /api/schedules/log?source=user|smart_dispatch` filters
the same way.
<!-- @b OUT-03 ;; src: static/js/scheduler_tab.js:71-100 ;; untested ;; write: no ;; b: The History view fetches 200 rows, offers one chip per status present plus a battery chip for _batt and _vpp rows ;; test: browser: load History with mixed rows, assert the chips and the battery filter -->

| Status | Meaning |
|---|---|
| created, updated, enabled, disabled, deleted | a change to the schedule ("created enabled", "settings changed", "toggled", "removed") |
| fired | the action and the on-entry HA actions ran and were judged a success; the detail is what each returned, or "nothing to do" |
| gated | the window was open but the entry conditions failed; up to two failing rows with live values; once a day per schedule and gateway |
| waiting | conditions met and the hold is counting, or *If busy = wait* |
| deferred | lost a same-tick contest, or *If busy = defer* |
| exit | the window closed: "exit condition met" or "window closed" |
| error | the action failed; with the attempt number and the next retry |
| unknown | the outcome could not be told; not retried (see [Retries](#retries)) |
| retried | the retry helper needed more than one try inside one attempt; how many |
| missed | the window closed with no successful run, or a force came due while the Modbus client (this bridge) was paused (#1024) |
| coalesced | an open run left by downtime was folded into the current one |
| manual | **Run now** |
| stopped, paused, resumed | **Stop**, or the Pause and Resume API calls |
| dispatch-start, dispatch-end | a force started or ended (also the watchdog's duration and target-SoC releases); under **battery** |
| vpp-start, vpp-stop, orphan | the VPP monitor; under **battery** |
| exception | the scheduler tick itself raised an error (a bug, not a rule) |

Changes to a schedule are logged with a short word only; the detail does not list which
fields changed. Import creates schedules without a *created* row.
<!-- @b OUT-01 ;; src: app.py:3095-3103, app.py:3124-3132, app.py:3140-3144, app.py:3295-3309 ;; untested ;; write: no ;; b: Create logs created, update logs enabled/disabled ('toggled') or updated ('settings changed'), delete logs deleted; import logs nothing; no field list ;; test: unit (API): create, toggle, edit, delete, import; assert the rows and that import writes none -->

Through the API, `GET /api/schedules/log` filters by `schedule_id`, `status` and
`severity`, newest first, `limit` 1–500.
<!-- @b OUT-02 ;; src: app.py:3311-3325, db.py:1025-1043 ;; tested: tests/test_scheduler.py::test_fire_history_is_logged_and_filterable ;; write: no ;; b: The schedule log is newest first and filters by schedule_id and status (store level) -->

Each row has a severity class: **error** for *error*, *failed*, *missed* and *unknown*;
**exception** for *exception*; **event** for everything else. Each class has its own cap
(2000, 1000 and 500 rows), so routine *gated* rows cannot push a failure out.
<!-- @b OUT-40 ;; src: db.py:991-1022 ;; tested: tests/test_occurrences.py::test_routine_chatter_can_no_longer_evict_a_failure ;; write: no ;; b: Log rows are classed event/error/exception from the status and capped per class, so the event cap cannot evict an error -->

A run that did nothing still leaves a row: an HA-only schedule with no HA actions logs
*fired* — "nothing to do".
<!-- @b OUT-41 ;; src: scheduler.py:2417, scheduler.py:2453-2458 ;; tested: tests/test_scheduler.py::test_a_fire_that_did_nothing_still_logs_why ;; write: no ;; b: An entry with no action and no HA actions logs fired 'nothing to do' -->

### The run queue (Direct Connect only)

**Direct Connect only.** Before it acts, the scheduler writes the run it expects into the
`occurrences` table: one row per schedule, gateway and occurrence. The row records attempts,
the outcome and the reason. `GET /api/schedules/runs` lists the rows, newest first;
`GET /api/schedules/stats` counts runs, ok, missed, failed, skipped, stopped and paused per
schedule, with the first, last and last failure. Finished rows are kept 90 days.
<!-- @b OUT-39 ;; src: scheduler.py:2142-2156, scheduler.py:2317-2350, db.py:2162-2211, app.py:3231-3242 ;; tested: tests/test_occurrences.py::test_stats_answer_runs_first_last_and_last_failure ;; write: no ;; b: Each run is claimed in occurrences before it is attempted; stats count runs, ok, missed and failed with first, last and last failure (store level) ;; test: unit (API): GET /api/schedules/runs and /stats return the rows, incl. skipped/stopped/paused counts -->

If several runs of one schedule on one gateway are still open, for example after downtime,
the older ones are closed as *skipped* — "coalesced into the run for …" and logged
*coalesced*. Only the newest proceeds; a backlog is never replayed.
<!-- @b OUT-30 ;; src: scheduler.py:2330-2346, db.py:1964-2000 ;; tested: tests/test_occurrences.py::test_an_older_open_run_is_collapsed_into_the_newer_one ;; write: no ;; b: Older open runs of the same schedule and gateway are closed skipped as coalesced into the newer one -->

## Retries

A failed action does not use up the occurrence. The run is left open and tried again
while the window is open:

- **Between ticks.** After *N* failed attempts the next try waits 30 s × 2^(N−1), capped at
  10 minutes: 30 s, 60 s, 2 min, 4 min, 8 min, then every 10 min. Each failure logs
  *error* — "… — attempt N; retrying in 60s while the window is open".
  <!-- @b OUT-04 ;; src: scheduler.py:2353-2372, scheduler.py:2151-2153 ;; tested: tests/test_occurrences.py::test_backoff_grows_and_is_capped ;; write: yes ;; b: A failed run is retried after 30 s doubling to a 600 s cap while its window is open -->
  <!-- @b OUT-42 ;; src: scheduler.py:2459-2466 ;; tested: tests/test_fire_entry_outcomes.py::test_a_failure_is_logged_with_the_retry_interval ;; write: yes ;; b: A failed attempt is not marked fired, the run is finished failed, and an error row names the attempt and the retry delay (see also test_a_failed_action_does_NOT_mark_fired) -->
- **Within one tick.** A device write (force, mode, smart circuit, off-grid) is tried
  **once** per tick. There is no retry or wait inside the tick, so one failing gateway
  never holds up the others; the between-ticks backoff above does the retrying (#197).
  <!-- @b OUT-33 ;; src: scheduler.py:1879-1884, resilience.py:107-110 ;; tested: tests/test_force_ownership.py::test_a_failing_scheduled_write_never_sleeps_inside_the_tick ;; write: yes ;; b: A scheduled device write is one attempt per tick (resilience.SCHEDULED, attempts=1); no sleep runs inside the tick -->
- A success after failures logs *fired* and closes the run as ok. There is no
  "recovered after N attempts" wording.
  <!-- @b OUT-05 ;; src: scheduler.py:2453-2458 ;; tested: tests/test_fire_entry_outcomes.py::test_success_marks_fired_and_closes_the_run ;; write: yes ;; b: A successful attempt marks the occurrence fired, closes the run ok and logs fired -->
- A run that is retrying and then loses a same-tick priority contest is closed as
  *skipped*. <!-- @b OUT-06 ;; src: scheduler.py:2296-2314 ;; untested ;; write: yes ;; b: A loser's open run (pending or failed) is finished skipped with the winner named ;; test: unit: a failed run, next tick a higher-priority entry ready together; assert the run becomes skipped -->

**A refused or rejected write is a failure**, not *fired* (#191). These are logged
*error* and retried while the window is open:

- a **force** refused because the Modbus client (this bridge) is off, the
  Modbus TCP Server (aGate :502) does not answer, or SunSpec does not respond
  ("force charge failed: This bridge's Modbus client is off …");
- a **Set operating mode** or **Go off-grid** that the aGate rejects
  ("mode -> tou: failed: {'ok': False, 'result': 3}").

<!-- @b OUT-34 ;; src: scheduler.py:1826-1830, scheduler.py:2020-2034 ;; tested: tests/test_force_ownership.py::test_a_refused_force_is_a_failed_run_not_fired ;; write: yes ;; b: A force refused for capability and a mode/offgrid write with ok False return text containing 'failed', so the run is failed and retried, not fired (see also test_a_rejected_mode_write_is_a_failed_run) -->

**An unknown outcome is not retried**: if the scheduler is told the outcome is *unknown*
(the write may have landed), it logs *unknown*, closes the run and does not send again.
<!-- @b OUT-31 ;; src: scheduler.py:2437-2452 ;; tested: tests/test_fire_entry_outcomes.py::test_an_unknown_write_is_never_retried_and_settles_the_run ;; write: yes ;; b: An UNKNOWN outcome settles the run as unknown, marks it fired, logs unknown and is not retried -->

A device write that timed out after the request left is *unknown* (#201), as is one the
library reports as "sent, no reply; not resent", whatever lost the reply. A refused
connection or a connect timeout is *error* and retried.
<!-- @b OUT-32 ;; src: scheduler.py (run_action_outcome, _NO_REPLY) ;; tested: tests/test_unknown_outcome_201.py ;; write: yes ;; b: A timed-out device write raises TimeoutError inside resilience, so the verdict is UNKNOWN and it is not retried -->

Each attempt has its own row (*fired*, *error* or *unknown*). If the retry helper itself
had to try more than once inside one attempt, a *retried* row says how many tries it took
(#201). <!-- @b OUT-35 ;; src: resilience.py (_report), scheduler.py (_audit_action) ;; tested: tests/test_unknown_outcome_201.py::test_the_audit_hook_takes_resilience_s_call ;; write: no ;; b: The audit hook takes resilience's call; it logs retried only when the call made more than one attempt -->

**A window that closes without success is recorded as missed.** On every tick the
scheduler closes runs still pending, running or failed whose window ended more than
2 minutes ago, and logs *missed* — "window closed with N attempt(s) and no success". There
is no catch-up: a missed run is never fired late.
<!-- @b OUT-29 ;; src: scheduler_worker.py:39, scheduler_worker.py:119-145, db.py:2102-2131 ;; tested: tests/test_occurrences.py::test_grace_lets_a_late_run_still_catch_up ;; write: no ;; b: Runs whose window ended more than 120 s ago while pending/running/failed are swept to missed and logged missed (store level; the worker's log row is untested) -->

Each failed attempt updates one `SCHEDULE_FAILED` alert for the window (see
[Notifications](#notifications)).

## Supervision of a running command

**Not in this bridge.** After a force is accepted, the bridge does not check that the
setpoint stays enabled, does not check that the battery moves, and never re-sends. The only
watch on a running force is the watchdog's duration and target SoC (see
[Exit and release](exit-and-conflicts.md#how-a-run-ends)). Tracked in
[#162](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/162).

## The dispatch record

**Not in this bridge** as a per-command outcome record. The closest thing is the
`dispatches` table: one row per force the bridge sends successfully, from a schedule, from
**Run now** or from the Battery Control widget. It records the direction, power, target SoC
and window, and a status:

| Status | Meaning |
|---|---|
| `active` | running, as far as the bridge knows |
| `ended` | released by the watchdog, by a window-end or exit Release, or by the widget's Release |
| `superseded` | a newer force was recorded for the same gateway and host |
| `stopped`, `paused` | **Stop** or **Pause** |
| `interrupted`, `released`, `resumed` | handled by the boot reconcile after a restart |

<!-- @b OUT-13 ;; src: db.py:2214-2266 ;; tested: tests/test_dispatch_reconcile.py::test_widget_force_is_persisted_and_release_closes_it ;; write: no ;; b: A widget force writes an active dispatches row with direction, signed power, mode, target SoC and window; the widget Release closes it -->
<!-- @b OUT-26 ;; src: scheduler.py:1582-1597 ;; untested ;; write: no ;; b: A scheduled or Run now force that returns ok writes an active dispatches row (signed watts or percent, window end) ;; test: unit: fire a force entry with a real store, assert one active row with schedule_id and window_end_ts -->

A refused or failed force writes no row.
<!-- @b OUT-15 ;; src: scheduler.py:1582-1583 ;; untested ;; write: no ;; b: record_dispatch runs only when execute returned ok, so a refused force leaves no row ;; test: unit: execute returns ok False; assert no row -->

There is no REST endpoint for this table and no dispatch-outcomes endpoint
(`GET /api/gateways/{gw}/dispatch-outcomes` does not exist here). It is used by
**If busy**, **Stop**, **Pause** and the boot reconcile.

## Overshoot guard

**Not in this bridge.** A force is not released because the battery ran faster than
requested. Tracked in
[#162](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/162).

## Notifications

A failed run raises the `SCHEDULE_FAILED` alert and its **Run failed** push; a missed run
sends **Run missed** (#172, #581). The same group has **Run aborted (stopped, deferred or
ended early)** (off by default), **No reply to an actionable notification** and **Smart
Dispatch task started / ended early** (both on by default). Set them under **Settings → Integrations →
Notifications → Auto-notify triggers** (Scheduler group). See
[Notifications](../ha-setup-and-notifications.md#scheduler).
<!-- @b OUT-18 ;; src: scheduler.py (SCHEDULE_FAILED), notify_engine.py (schedule_failed, schedule_missed) ;; unclear ;; write: no ;; b: A failed run raises SCHEDULE_FAILED with the Run failed push; a missed run sends Run missed ;; test: — -->

**Direct Connect only.** After a restart that interrupted a scheduled force, the boot
reconcile notifies your enabled notification devices ("FWH Direct Bridge · Scheduled dispatch
…") when the policy is *notify*. See [Restarts and the clock](restarts-and-clock.md).

## Run now and Stop

![A card's ⋮ menu: Turn on, Test against live, Run now, Duplicate, Delete (mock bridge)](../../images/scheduler/18-using-schedules-from-ha-1280.png)

| Control | Shown | What it does |
|---|---|---|
| **⋮ → Run now** | always (asks first) | Runs the battery action and the on-entry HA actions now. `POST /api/schedules/{id}/run` |
| **⋮ → Stop** | while the schedule shows **● active** (first in the menu) | Releases the force this schedule started. `POST /api/schedules/{id}/stop` |
| **Pause**, **Resume** | API only | See [Pause and Resume](#pause-and-resume-direct-connect-only). |

**● active** (and so **Stop**) shows when the schedule is enabled, its window is open on
the **container's** clock, and it has already fired in this occurrence
([#161](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/161)). An
*Always* schedule never shows it.
<!-- @b OUT-19 ;; src: scheduler.py:509-520, app.py:3033-3038, templates/tabs/scheduler.html:171-173 ;; untested ;; write: no ;; b: Stop is shown when active_now: enabled, inside the window on the container clock and fired this occurrence; never for always ;; test: browser: a fired entry inside its window shows Stop; a gated one does not -->

### Run now

1. Open the schedule's **⋮** menu and choose **Run now**. Confirm.
2. The bridge runs the action now. It ignores the window, the calendar **and the entry
   conditions**; each HA action's own guard still applies, and only **On entry** and
   **Entry & exit** HA actions run. It logs *manual* with what each step returned.
<!-- @b OUT-20 ;; src: app.py:3424-3455 ;; untested ;; write: yes ;; b: Run now sends the battery action and the fire-phase HA actions (guards honoured) without checking the window or entry conditions, and logs manual ;; test: unit (API): an entry whose conditions fail; POST /run; assert the action is sent and a manual row is written -->
<!-- @b OUT-23 ;; src: app.py:3424-3455 ;; untested ;; write: yes ;; b: Run now ignores the trigger window, the calendar and the fired mark, and works on a disabled entry ;; test: unit (API): disabled entry outside its window; POST /run sends -->

A Run now command differs from a scheduled run:

- A force runs for the schedule's **Duration (min)**; with 0 it has no time limit and runs
  until it is released or reaches its target SoC. A **Recurring windows** schedule has the
  hidden value (90 for a new schedule).
  <!-- @b OUT-21 ;; src: app.py:3441-3448 ;; untested ;; write: yes ;; b: Run now passes duration_min as the force's time limit, 0 meaning none ;; test: unit (API): duration_min 0 and 30; assert duration_s 0 and 1800 -->
- It ignores **If busy**: it replaces a running force.
  <!-- @b OUT-22 ;; src: app.py:3424-3455 ;; untested ;; write: yes ;; b: Run now does not check active dispatches; it supersedes another force ;; test: unit (API): an active _widget row; POST /run; assert the force is sent -->
- It is not retried, has no exit conditions and no exit steps, and does not change the
  card's last result.
- A force it sends is recorded under the schedule's id, so **Stop** can release it, and
  other schedules' **If busy** sees it.
  <!-- @b OUT-27 ;; src: app.py:3441-3448, scheduler.py:1582-1597, app.py:3157 ;; untested ;; write: yes ;; b: A Run now force records a dispatches row with the schedule's id, so Stop and If busy see it ;; test: unit (API): POST /run then POST /stop; assert stopped true -->
- Message placeholders read only the gateway's values and Home Assistant entities: tariff,
  weather and other sensors, and `%run.*%`, print `?`.
  <!-- @b OUT-43 ;; src: app.py:3436-3439 ;; untested ;; write: no ;; b: Run now builds its snapshot from the gateway state and HA entities only, so other placeholders render '?' ;; test: unit (API): notify with %tariff.buy_rate%; assert '?' -->

- A schedule bound to a gateway runs on that gateway, whatever the top bar shows. An
  unbound or scope-*all* schedule runs on the gateway selected in the top bar, else the
  default (#193).
  <!-- @b OUT-28 ;; src: static/js/scheduler_tab.js:632-640, app.py:3553-3566 ;; tested: tests/test_multigw_force.py::test_run_now_uses_the_schedules_gateway_not_the_viewed_one ;; write: yes ;; b: The UI appends the top-bar gateway to /run; the endpoint uses the entry's bound gateway first and the query only for an unbound or scope-all entry -->

!!! warning "Run now acts for real"
    Run now does exactly what the schedule does: a mode change, a smart circuit, off-grid,
    or a battery force. Use **⋮ → Test against live** first.

### Stop

1. Press **Stop** on the card. Confirm.
2. If the `dispatches` table has an active force recorded for this schedule, the bridge
   sends a Release to the aGate that force was sent to, marks the rows *stopped* and logs
   *stopped* — "dispatch released by user". The schedule stays enabled.
3. If not, it logs *stopped* — "no active dispatch to stop" and changes nothing.

<!-- @b OUT-24 ;; src: app.py:3261-3290 ;; tested: tests/test_multigw_force.py::test_stop_releases_the_gateway_the_force_was_sent_to ;; write: yes ;; b: Stop releases on each active dispatches row's own host, ends the rows stopped and logs stopped; no exit HA actions, no restore -->
<!-- @b OUT-25 ;; src: app.py:3165-3167 ;; untested ;; write: no ;; b: Stop with no active row logs stopped 'no active dispatch to stop' and does not block the rest of the window ;; test: unit (API): gated entry, POST /stop, then conditions pass, assert it fires -->

Stop does not run the exit HA actions, does not restore the mode, and does not stop the
schedule firing again: it fires at its next occurrence. A schedule that had **not** fired
yet in this window (nothing to stop) can still fire later in the same window. To stop a
schedule from firing at all, disable it: **Turn off** on the card.

### Pause and Resume (Direct Connect only)

**Direct Connect only**, API only (`POST /api/schedules/{id}/pause` and `/resume`).

- **Pause** finds this schedule's open run (pending or failed, window still open), releases
  its recorded force if any, marks the run *paused* and logs *paused*.
- **Resume** returns a paused run to pending, but only while its window is open; after
  that it answers 409 "window has closed — resume is only valid inside it".
- A run still paused when the bridge restarts becomes *stopped*.

<!-- @b OUT-37 ;; src: app.py:3205-3229, db.py:2055-2078 ;; tested: tests/test_occurrences.py::test_resume_refuses_once_the_window_has_closed ;; write: no ;; b: Resume re-opens a paused run only while its window is open, else refuses (store level) -->
<!-- @b OUT-38 ;; src: scheduler_worker.py:190-200, db.py:2080-2100 ;; tested: tests/test_occurrences.py::test_a_restart_while_paused_resolves_to_terminal ;; write: no ;; b: At worker start every paused run is resolved to stopped -->

**Pause holds the run** (#200). It finds the run of the window that is open, whether it
is still to run, being retried, or has already run (a force that is running), releases
its force and marks it *paused*. The scheduler leaves a paused run alone; **Resume** runs
it again, including a run that had already fired.
    <!-- @b OUT-36 ;; src: app.py (_open_run, resume), scheduler.py (tick: paused) ;; tested: tests/test_pause_holds_200.py ;; write: yes ;; b: Pause finds the open window's run (pending, failed or ok); the tick skips paused runs; Resume re-enters a fired run ;; test: — -->
