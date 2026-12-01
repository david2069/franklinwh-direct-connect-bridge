# Battery dispatch: best practices

[Back to the guide index](index.md) · [Control and write safety](control.md) · [Scheduler](scheduler/index.md)

A **force** command (Force Charge, Force Discharge or Force Standby) tells the battery
exactly what to do, overriding the aGate's own operating mode until it is released. This
page is about using it well: which mode to leave the aGate in, how to time a force, how
to tell one is running, and how to end it.

The behaviour described here was read from the bridge's code on `main` (release 0.5.2)
on 2026-10-17, unless it says otherwise. It was not exercised on a gateway for this
page.

!!! danger "A force moves real power"
    A force charges from the grid or discharges into it at up to the battery's rated
    rate. Keep your system within the settings your installer configured and within
    your grid and VPP obligations.

---

## The two rules

### 1. Leave the aGate in Self-Consumption or Emergency Backup

Leave the aGate in its default operating mode, **Self-Consumption** or **Emergency
Backup**. Do not use the aGate's **Time-of-Use** (TOU) mode to time charging and
discharging. Use the bridge's [Scheduler](scheduler/index.md) instead: a **force** action in a
window, with conditions that decide whether it starts and exit conditions and a target
SoC that end it.

This is the owner's recommendation for this bridge. **To discharge, use Self-Consumption.**
From 0.5.66 a Force Discharge is refused while the aGate is in Emergency Backup, whose
reserve is 100 % (see [Discharge and the reserve](#discharge-and-the-reserve)). Force
Charge and Force Standby work in either mode.

The reasons, from the code:

- The Scheduler can gate a force on live data, such as SoC, a price or a Home Assistant
  entity, and can end it early. See [Scheduler](scheduler/index.md).
- The aGate's TOU schedule cannot be written locally. `GET /api/capabilities` lists it
  as cloud-only ("1407 accepts the write and discards it"; see the
  [guide index](index.md#the-one-thing-to-understand-first)).
- When a force ends, the battery goes back to whatever the aGate's mode does. In
  Self-Consumption that is predictable. Releasing a force does not change or restore the
  operating mode: `battery_control` writes only the SunSpec power setpoint, and nothing
  in it writes the mode.

### 2. "VPP Mode" in the FranklinWH app is expected

!!! note "Observed by the owner, not documented by FranklinWH"
    On the owner's aGate in Australia (firmware V12R02B30D06), while a force from this
    bridge is active, the **FranklinWH app shows "VPP Mode"**, and the app cannot
    override it. To end it, release it from the bridge (below).

    This is one observation on one site and one firmware. It is not documented
    FranklinWH behaviour. The bridge's own code records a related measurement: during a
    force, the aGate's local run status (1707 `ibgRunStatus`) read 9 (comment in
    `vpp_monitor.py`, measured 2026-10-12).

So if you open the FranklinWH app during a scheduled charge and see VPP Mode, nothing is
wrong. Do not try to fix it from the app. Release it from the bridge if you want it to
end.

---

## What a force needs

**The Modbus client (this bridge) must be on.** Force commands go from the Modbus client
(this bridge) to the Modbus TCP Server (aGate :502). The client is **off on a new
install** (from 0.5.9); turn it on under **Control → Modbus client (this bridge)**. While it is off, the Battery Control card is
disabled and shows why: "This bridge's Modbus client is off (Control → Modbus client);
the aGate's Modbus TCP Server is not affected" (`battery_control.available()`).

Before each force the bridge checks that it can actually read the aGate over SunSpec
(`battery_control.capability()`). It reports one of **not configured**, **unreachable**,
**no SunSpec** or **ready**, and sends nothing unless the answer is ready.

The Modbus TCP Server (aGate :502) itself is an aGate setting. This bridge does not
change it, and you should not need to.

### Discharge and the reserve

From 0.5.66, before every **Force Discharge** the bridge runs the reserve and mode check
from the `franklinwh-modbus` library (its safety fix #90; [#895](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/895)).
It reads the aGate's mode and that mode's reserve over Modbus on the same connection:

| Situation | Result |
|---|---|
| Emergency Backup (reserve 100 %) | Refused, nothing sent: `E002 … conflicts with reserve (100% …)` |
| The mode can't be read or isn't recognised | Refused, nothing sent: `E007: Reserve level unknown …` |
| A target SoC below the reserve plus 5 % | Refused, nothing sent: `E002 …`, with the minimum allowed |
| No target SoC | Sent, and it stops at the reserve plus 5 %; the result says where, e.g. "stops at 25% (the reserve floor)" |
| The battery's SoC can't be read | Refused: "the battery's state of charge can't be read" |

The refusal is the command's result, in Battery Control, the schedule's history and Home
Assistant. Force Charge, Force Standby and Release are never checked, so stopping a force
always works.

The bridge also opens a fresh Modbus session for each command and closes it afterwards
(`persistent=False`), so the Modbus TCP Server (aGate :502) stays free for the Modbus
Bridge and other clients.

---

## Starting a force

| From | How |
|---|---|
| **Control → Battery Control** | Pick **Force Charge**, **Force Discharge** or **Force Standby** from **Command**, with power (watts or percent of the rated rate), a duration and an optional target SoC. It asks for confirmation. |
| **A schedule** | A `force` action. It starts when the window opens and the conditions hold. See [Scheduler → The force action in detail](scheduler/actions.md#battery-actions-force-charge-and-force-discharge). |
| **The API** | `POST /api/battery/command`. Not confirm-gated; see [Control](control.md#which-gate-applies-to-what). |

### Any trigger works

A scheduled force runs until its window closes, in every trigger type (#160), unless its
target SoC or an exit condition ends it first.

---

## How to tell a force is running

| Where | What you see | Source |
|---|---|---|
| Top bar | A **FORCE** chip, while this bridge holds the force (#333). | `topbar.html`; `isOwnForce` in `app.js` |
| Top bar | A red, pulsing **Release** button, while this bridge holds a force. Hover it to see the command and the seconds left. | `topbar.html`; polled from `GET /api/battery/command` every 15 s |
| Dashboard | The **Run status** row reads **Force**, coloured, with a source chip. Hover it to see the source. | `dashboard.html`; `runStatusLabel` in `app.js` |
| Control → Battery Control | The **Active** row shows the command. | `control.html` |
| FranklinWH app | "VPP Mode" (the owner's observation above). | — |

FORCE and VPP are different states (#333):

- **FORCE** shows only while **this bridge** holds a force in its own memory
  (`battery_control.current()`), the same source as the Release button.
- **VPP** shows when the aGate's programme id (1707) is 9 and this bridge holds no
  force: some other remote controller has the battery, such as a Modbus Bridge or a
  utility VPP programme. With the Cloud API the tooltip also names the programme. The
  bridge does not read SunSpec Model 704, so it cannot tell another client's force from
  a VPP; both show VPP, with no Release button.

The Control tab's **Active** row is read when the tab loads and after each command. It
may not change by itself when the watchdog ends a force; reload to be sure. This is read
from the code and was not tested.

---

## Releasing a force

There are four ways, and they are not quite the same.

| Where | Label | What it does |
|---|---|---|
| **Top bar** | **Release** (red, pulsing) | Asks "Release force dispatch", then sends `Release` (`releaseBattery()` in `app.js` → `POST /api/battery/command`). Shown only while this bridge holds a force, and only if the **Release** item is switched on in the top-bar preferences. |
| **Control → Battery Control** | **Command → Release** (or **Not Active**) | Sends `Release` at once, without asking, because releasing is the safe direction (`battery_control.js`). |
| **Scheduler → a schedule card** | **Stop** | Shown while the schedule is active. Asks "Stop this schedule?", then `POST /api/schedules/{id}/stop`. Acts only if this schedule started a dispatch that is still running; then it releases, and marks the run stopped. The schedule stays enabled and does not fire again in the same window. |
| **API only** | — | `POST /api/schedules/{id}/pause` releases and keeps the run, so `POST /api/schedules/{id}/resume` can re-enter it while the window is open. There is no Pause button in the UI. |

There is no release item in any menu. The "use the Release button" wording in the
bridge's own messages (`vpp_monitor.py`) means the top-bar button.

What a release does: `battery_control.execute("Release")` tells the Modbus TCP Server
(aGate :502) to stop following the setpoint (`reset_control_state()` in the
`franklinwh-modbus` library), clears the bridge's record of the force, and closes the
saved dispatch record.

Things to know:

- **A release is global.** It clears whatever force the aGate is following, including
  one a schedule card's **Stop** did not start. Stop checks that its own schedule
  started a dispatch, but the release it sends is the same one.
- **A release needs the Modbus client (this bridge) on.** If you switch the client off
  while a force is running, the release is refused: the message says the force is still
  active and to switch the Modbus client on in **Control → Modbus client**, then Release.
- **A release is checked.** The bridge reads the setpoint back: *released*, *release
  sent; not confirmed* when the read fails, or an error when the aGate still reports the
  force on (#174).

!!! note "Planned: an always-visible Release"
    A Release button that is always visible, as in the Modbus Bridge, is planned in
    #165. It is not available yet.

---

## How a force ends on its own

| Event | What happens | Source |
|---|---|---|
| Its duration runs out | The bridge's watchdog releases it. It checks every 5 seconds. A duration of 0 means no time limit. | `_watch()` in `battery_control.py` |
| It reaches the target SoC | Charging stops at SoC ≥ target, discharging at SoC ≤ target, from the gateway's last poll. A discharge without a target stops at the reserve floor (above). | `_watch()` |
| A schedule's window closes, or its exit conditions become true | On the first tick after, the schedule releases the force if it still holds it. It sends nothing if it never fired, or if another schedule or Battery Control replaced its force. | `tick()` and `holds_dispatch()` in `scheduler.py` |
| A newer force | The new command replaces the old one. | `battery_control` |
| Its schedule is deleted | The schedule's force is released, then the schedule is removed. | `api_schedule_delete()` in `app.py` |
| The bridge shuts down cleanly | It stops the scheduler, waits up to 5 s for its last tick, then releases every force it holds, including one that tick started (#367). | `stop_then_release` in `scheduler_worker.py` |
| The bridge restarts mid-force | `dispatch_interrupt_policy` decides. The default, `release`, releases the force if its window has ended and re-arms the auto-release if not. `notify` only sends you a notification. | `reconcile_interrupted()` in `battery_control.py`; see [Control](control.md#after-a-bridge-restart-mid-dispatch) |

The aGate's own revert timer is not relied on. The code calls it "cosmetic" on this
firmware, so the bridge's watchdog is what ends a force. **If the bridge stops
unexpectedly, a force can keep running** until something releases it.

A schedule's **Restore on exit** option does nothing for a force. It applies only to
mode changes (`RESTORABLE` in `scheduler.py`); a force auto-releases.

---

## Known issues

Checked with `gh issue view` on 2026-11-23. All are open.

- **#162:** the Scheduler has no **Release** action, no release policies, and no "hold
  instead of release". A force ends by its window, exit conditions, target SoC or
  duration.
- **#124:** detecting VPP through the cloud and through the Modbus client (this bridge)
  is to be retired in favour of the aGate's local run status. Until then, the VPP chip's
  wording may change.
