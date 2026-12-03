# FranklinWH TOU: dispatch codes and block settings

A FranklinWH Time-of-Use schedule is made of **seasons** (by month). Each season holds one
or two **day types**, and each day type holds the **blocks** that cover its 24 hours. Each
block has a start and end time, a **tariff period** (`waveType`) and a **dispatch**
(`dispatchId`). It can also carry the **block settings** listed below.

This page lists what the bridge knows about each code, and where that knowledge comes from:

- **Cloud**: the FranklinWH Cloud API's own description, as returned by
  `getTouDispatchDetail` (`detailDefaultVo.touDispatchList`) and kept in franklinwh-cloud's
  test fixture `tou_dispatch_detail_multi_season.json`.
- **Library**: franklinwh-cloud's constants and documentation (`const/tou.py`,
  `docs/TOU_SCHEDULE_GUIDE.md`, `docs/CLI_TOU_COMMAND.md`, `defect_list.md`).
- **Not documented**: nobody has published what the field does. The bridge doesn't guess,
  and won't offer it for editing until it is confirmed.

## Dispatch codes

| `dispatchId` | App code | Name in the app | What it does (Cloud) | Recommended for (Cloud) | Library names |
|---|---|---|---|---|---|
| 1 | F | aPower to home | The aPower(s) supply home loads, and solar is exported to the grid for maximum energy revenue. | On-peak; high grid export tariff | `HOME`, `HOME_LOADS` |
| 2 | B | aPower on standby | The aPower(s) stay on standby. Solar first supplies home loads; any excess solar is exported. | Mid-peak; low grid export tariff | `STANDBY` |
| 3 | E | aPower charges from solar | Solar charges the aPower(s). The grid supplies home loads. | Off-peak; low grid import tariff | `SOLAR`, `SOLAR_CHARGING` |
| 6 | D | Self-consumption | Home load supply priority: solar, aPower(s), then grid. | Low grid export tariff; export not allowed; reduce grid dependency | `SELF`, `SELF_CONSUMPTION` |
| 7 | H | aPower to home/grid | The aPower(s) keep supporting home loads, with excess energy available for grid export. Solar keeps exporting. | On-peak; high grid export tariff; batteries allowed to export | `GRID_EXPORT`, `GRID_DISCHARGE`, `FORCE_DISCHARGE` |
| 8 | G | aPower charges from solar/grid | Solar and the grid charge the aPower(s). The grid supplies home loads. | Off-peak; low grid import tariff; grid charging allowed | `GRID_CHARGE`, `GRID_IMPORT`, `FORCE_CHARGE` |

The cloud accepts only these six (`dispatchId` 1, 2, 3, 6, 7, 8). Ids 4 and 5 are not used.

**This bridge's Force schedules and TOU.** The bridge compares each Force schedule with the
TOU block running at the time, and marks a clash when their directions disagree (see
[Clashes with the bridge's schedules](index.md#franklinwh-tou-schedule)):

- 8 (solar/grid charge) is the bridge's **Force charge** direction.
- 7 (to home/grid) is **Force discharge**.
- 2 (standby) is **standby**.
- 1, 3 and 6 also count as charging (3) or discharging (1, 6) when the bridge compares
  directions.

### Solar and load priority

Each dispatch carries two priority strings: `solarPriority` and `loadPriority`. The library
copies them onto each new block from the dispatch list above (`DEF-TOU-BLOCK-ENRICHMENT`):

| `dispatchId` | `solarPriority` | `loadPriority` |
|---|---|---|
| 1 | `1,2,0` | `1,2,3` |
| 2 | `1,2,0` | `1,2,0` |
| 3 | `1,2,3` | `1,2,0` |
| 6 | `1,3,2` | `1,3,2` |
| 7 | `1,2,0` | `1,2,3` |
| 8 | `1,2,3` | `1,2,0` |

**Not documented:** what each digit stands for. The bridge never edits these strings. They
always follow the block's dispatch.

## Tariff periods (`waveType`)

| `waveType` | Period | Rate fields (`eleticRate…` buy, `eleticSell…` sell) |
|---|---|---|
| 0 | Off-peak | `…Valley` |
| 1 | Mid-peak | `…Shoulder` |
| 2 | On-peak | `…Peak` |
| 4 | Super off-peak | `…SuperOffPeak` |

The rates also have a **Sharp** field, but no `waveType` for it is known. The bridge keeps
its rate and shows it on its own.

## Day types

| `dayType` | Days |
|---|---|
| 1 | Weekdays (Monday to Friday) |
| 2 | Weekends |
| 3 | Every day |

A season has either one `dayType` 3 entry, or both 1 and 2. When the bridge saves one day
type of a season that is split into weekdays and weekends, it sends the other day type
unchanged with it, so that day type isn't lost.

## Block settings

These are the optional fields of a block (`detailVoList` entry). The library fills every
one of them, `null` when not set, and keeps any value already on an overlapping block
unless you change it. The **Firmware** column gives what the library reports.

| Field | What is known | Values | Firmware |
|---|---|---|---|
| `gridChargeMax` | Library: a grid charge limit for the block. | Captured values are only −1, 0, 2.5, 5 and 10, so **kW** (inferred, `DEF-COOKBOOK-BLOCK-UNITS`). The library's cookbook example says watts; the captures say otherwise. | Library: may be ignored |
| `gridDischargeMax` | Library: a grid discharge limit for the block. | kW, as above (inferred) | Library: may be ignored |
| `gridFeedMax` | Library: the global setting with this name is the feed-in (export) limit. Its meaning on a block isn't confirmed. | −1 = unlimited, 0 = no export, more than 0 = a kW cap (the global setting) | Library: may be ignored |
| `gridMax` | Not documented | kW, as above (inferred) | — |
| `chargePower` | Library: listed as an advanced field | kW, as above (inferred) | Library: may be ignored |
| `dischargePower` | Library: listed as an advanced field | kW, as above (inferred) | Library: may be ignored |
| `chargeMax`, `dischargeMax` | Not documented | — | — |
| `maxChargeSoc` | Library: highest SoC to charge to in the block | % | Library: "accepted by the API but not enforced by all firmware versions" |
| `minDischargeSoc` | Library: lowest SoC to discharge to in the block | % | Library: "ignored by aGate firmware in all tested configurations" |
| `solarCutoff` | Not documented. The library sets 0. | integer | — |
| `rampTime` | Library: listed as an advanced field | integer | Library: may be ignored |
| `gcaoMax`, `heatEnable`, `powerOffApower`, `offGrid` | Not documented | integer or null | — |
| `useModeFlag` | Not documented. The library sets 0. | integer | — |
| `briefDescribe` | A text description; the library sets "". | text | — |
| `buyRate`, `sellRate`, `dispatch` | Not documented on a block. The rates are held per day type instead (above). | — | — |
| `id`, `strategyId` | The cloud's own keys. The library keeps them when it saves. | — | — |

**Power is in kW, not watts.** The FranklinWH Cloud API's block values are kW, judging by
every captured value. A screen that asks for watts has to divide by 1000 before saving.
Sending 5000 would mean 5000 kW, which is effectively no limit.

**Editing in the bridge.**

- Phase 1 edits only the start, end, tariff period and dispatch. The other settings on a
  block are kept as they are.
- Phase 2 adds editing, on each block, of only the settings that apply to its dispatch:
  the grid charge and export limits (kW), and the max-charge SoC. Before it does, the bridge
  will check each one by saving and reading back on a test system, and will note any setting
  the firmware ignores.

**Other limits (library):**

- Times off the half hour (e.g. 11:49) are accepted, but the FranklinWH app may show them
  wrongly, or overwrite them when the schedule is edited in the app.
- A save replaces the **whole** schedule; there is no partial update. This is why the
  bridge takes a backup before every save.
