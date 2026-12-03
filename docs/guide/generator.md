# Generator

The **Generator** tab shows and edits the aGate's generator settings over Direct Connect
(cmdType 1901). Like the FranklinWH app, the tab is **always there**, whether or not a
generator is connected. Your installer turns the generator feature on in the FranklinWH
app; the bridge can't (see [Installing a generator](#installing-a-generator)).

![The Generator tab on a mock gateway: not installed, so the settings are read-only (mock bridge)](../images/generator/01-generator-tab-1280.png)
![The Generator tab on a phone (mock bridge)](../images/generator/01-generator-tab-390.png){ width="260" }

!!! warning "No generator hardware has been tested"
    Every write on this tab has been checked against a reference aGate **without a
    generator**: the aGate stores the value and reads it back. What a connected generator
    then *does* with those settings has not been observed by this project.

## What the bridge can and cannot know

The aGate returns the full generator block whether or not a generator is wired up, so the
bridge **cannot tell** whether a generator is installed. It shows what the aGate reports:

| Shown as | From | Meaning |
|---|---|---|
| Installed / not installed / not reported | `genEn` | Set by your installer in the FranklinWH app. *Not reported* when the firmware does not send it. |
| V2L installed | `v2LModeEnable` | In the same block on newer firmware. With V2L installed, the generator is unavailable, and the tab says so. |
| Mode | `mode` | Named as the FranklinWH app shows it: 1 = **Auto Schedule**, 2 = **Manual** (one site, three observations), with the raw value beside it. Read-only. |
| Model, rated power | `genModel`, `genRatedPower` | Reported by the aGate. Empty or 0 when it reports nothing. |
| Run state (raw) | `genStat` | Standby / OFF, Running / ON, Cooldown, Fault. With no generator model or rated power, a 1 shows as **genStat 1 (unconfirmed)**, not *Running*: on the reference aGate it reads 1 as soon as the feature is enabled, with nothing wired (#245). |
| Generator power | `genpowerGen` | Generator output. The block's other `power` / `curr` / `volt` / `freq` fields are gateway-level values shared with the smart-circuit meter, so they are not shown as generator output. |

FranklinWH's field names don't reliably describe what a field does. Where a field's meaning
is not confirmed, the tab shows it under its raw key rather than guessing a label.

**Which module gives V2L (Australia).** On the AU reference site the generator module is,
by the owner's account, the **V2** (V2L-capable) version, and the rule that V2L makes the
generator unavailable belongs to that version (#849). That is one site and no SKU is known,
so the bridge's device list marks it *owner-stated*. FranklinWH's own table says the AU
Smart Circuits module has no V2L; the app offered V2L on that site, so the device list
records the two as a conflict rather than picking one.

## Installing a generator

The bridge never installs or removes an accessory: it has no Enable or Disable generator
button and no endpoint for it (#848). Your installer sets this up in the FranklinWH app, and
what these modules can do varies between versions. To configure a generator, contact
**FranklinWH Support or your authorised installer**.

While the generator is not installed, the settings are shown read-only, and the
dashboard's Power Flow leaves out the Generator row (it would only ever read 0 W). State,
Output and Rated are labelled **raw**: what those fields mean is not established (#245).

Through the REST API, saving a window, the exercise run or the SoC thresholds while the
generator is not installed answers **409** with the reason, and nothing is sent to the aGate
(#875). The refusal comes from `franklinwh-direct-connect-api` itself, from 0.7.0 (#970).

The generator only supplies power **off-grid**: its settings apply on grid, but it will not
run until the aGate islands.

## Settings

| Setting | Fields | Endpoint |
|---|---|---|
| Auto start / stop SoC | `genStartElec` (start below), `genCloseElec` (stop at or above) | `PUT /api/generator/soc` |
| Operating windows (3) | `charge1..3En`, `StartTime`, `EndTime` | `PUT /api/generator/window/{1-3}` |
| Exercise (**Maintenance run**) | `oilmanoEn`, `manoFre` (every N days), `manoStartTime`, `manoTime` (minutes) | `PUT /api/generator/exercise` |

Saving a window, the maintenance run or the start / stop SoC opens the command dialog
(#847): it waits up to 60 s for the aGate to read the new value back and shows the result,
*Done: the aGate reads back the new value*, *Sent, but the aGate still reads back the old
value*, or the refusal, with **Try again**. From 0.5.70 a write that gets no reply is sent
once and reported as *sent, no reply; not resent*. See
[Control → The Control tab](control.md#the-control-tab).

FranklinWH's Generator support page describes *"up to 3 non-overlapping operating periods
(00:00-23:59) with minimum 1-minute intervals"*, which matches the three windows. On a
gateway with no generator, window 1 may still show as enabled (11:00–23:59): a stored value
does not mean an active schedule.

`allow_writes` no longer blocks these writes (since 0.5.2; see
[Control](control.md#1-allow_writes-no-longer-blocks-writes)).

## Mode: not available yet

The tab shows the generator's **mode** fields raw (`mode` and `manuSw`) and does not let you
change them (#237):

- Until 0.5.11 the Auto / Manual buttons wrote `manuSw`. Captures of the FranklinWH cloud app
  (franklinwh-cloud, DEF-GEN-MODE-WRITES-MANUSW) show `manuSw` acts as a **manual start/stop**
  command; one write stopped a running generator.
- The same captures show `mode` is the field the app uses to set the mode, but what its
  values mean is not confirmed.

Change the mode in the FranklinWH app. `POST /api/generator/mode` answers 409 and writes
nothing.

## Raw data

**Raw JSON** shows the complete 1901 block (`GET /api/generator/raw`), including fields the
tab leaves out.
