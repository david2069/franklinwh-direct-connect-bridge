"""Smart Dispatch → Next 48 h (#1039 phase 1, owner approved 2026-12-05).

The next 48 hours from now, hour by hour, modelled by ``hems.model`` (hems 0.4.0, the shared
engine): solar, home load, the battery's power and SoC, grid import and export, and their
cost and credit. Its inputs are the ones the bridge already has:

- **now:** the gateway's last reading (SoC, home load and solar) for the current hour;
- **solar:** the solar forecast (``solar_forecast``, three days so 48 h are covered), with its
  temperature and cloud cover; with the ``pv`` extra (pvlib) ``hems.solar_pv`` adjusts it
  for the weather;
- **home load:** the load forecast, as Smart Dispatch uses it;
- **prices:** the Prices tab's source (#916): the billing plan, the FranklinWH TOU rates or
  the Dynamic tariff source's forecast;
- **the battery:** capacity, power and round trip as Smart Dispatch has them; the reserve of
  the active mode (1726 ``mode_list``);
- **the mode:** Self-Consumption, Time-of-Use (the FranklinWH TOU copy's blocks) or Emergency
  Backup; the Smart Dispatch plan when Auto is On.

Read-only: nothing here writes to a gateway or the cloud, and nothing is scheduled.
"""
from __future__ import annotations

import datetime as dt
import logging
import time

from hems import model as hmodel
from hems import solar_pv

log = logging.getLogger(__name__)

#: Hours modelled.
HOURS = 48
#: FranklinWH TOU dispatchId → hems.model's window action (cloud_tou.DISPATCH's names).
TOU_ACTIONS = {1: "discharge_home", 2: "standby", 3: "charge_solar", 6: "self_consumption",
               7: "discharge_grid", 8: "charge_grid"}
#: The gateway's mode label → hems.model's mode.
MODES = {"Self-Consumption": "self_consumption", "Time-of-Use": "tou",
         "Emergency Backup": "backup"}
#: Where the prices came from (the Prices tab's words).
BASIS = {"billing": "your billing plan", "fwh_tou": "the FranklinWH TOU rates",
         "dynamic": "the Dynamic tariff source"}


def _summary(gateway_id: str) -> dict:
    from . import state
    gw = state.get_gateway(gateway_id)
    return (getattr(gw, "last_summary", None) or {}) if gw is not None else {}


def _reserve(summ: dict) -> float | None:
    """The active mode's reserve SoC (%), from the last poll's mode list."""
    for m in (summ.get("mode") or {}).get("modes") or []:
        if m.get("active") and m.get("reserved_soc") is not None:
            try:
                return float(m["reserved_soc"])
            except (TypeError, ValueError):
                return None
    return None


def _solar(store, settings, gateway_id: str) -> tuple[dict | None, list[dict], dict | None]:
    """(forecast, hourly rows {start, solar_kw, temp_c, cloud_pct}, array); empty without a
    location and a solar size."""
    from . import site_location, solar_forecast
    loc = site_location.for_gateway(settings, store, gateway_id)
    if not (site_location.configured(loc) and loc.get("kwp")):
        return None, [], None
    fc = solar_forecast.forecast(loc["latitude"], loc["longitude"], kwp=loc["kwp"],
                                 tilt=loc["pv_tilt"], azimuth=loc["pv_azimuth"], store=store,
                                 days=3)
    off = dt.timezone(dt.timedelta(seconds=int((fc or {}).get("utc_offset_seconds") or 0)))
    rows = []
    for h in (fc or {}).get("hourly") or []:
        try:
            t = dt.datetime.fromisoformat(h["time"]).replace(tzinfo=off)
        except (KeyError, TypeError, ValueError):
            continue
        rows.append({"start": int(t.timestamp()), "solar_kw": h.get("kw"),
                     "temp_c": h.get("temp_c"), "cloud_pct": h.get("cloud_pct")})
    array = {"latitude": loc["latitude"], "longitude": loc["longitude"],
             "tilt": loc.get("pv_tilt"), "azimuth": loc.get("pv_azimuth"), "kwp": loc["kwp"]}
    return fc, rows, array


def _dynamic_hours(s: dict, starts: list[int], now: float) -> dict[str, dict[int, float]]:
    """``{buy, sell}``: {hour start: currency per kWh} from a Dynamic tariff summary
    (``dynamic_price.summary``), each hour its forecast intervals' time-weighted average, the
    hour now the price now when no interval covers it. An hour without a price is left out."""
    sides = {}
    for side in ("buy", "sell"):
        ivs = s["forecast"][side]
        cur = s["now"][f"{side}_c_kwh"]
        vals = {}
        for t in starts:
            hit = [(min(i["end"], t + 3600) - max(i["start"], t), i["c_kwh"]) for i in ivs
                   if i["end"] > t and i["start"] < t + 3600 and i.get("c_kwh") is not None]
            w = sum(d for d, _ in hit)
            if w > 0:
                vals[t] = round(sum(d * c for d, c in hit) / w / 100, 6)
            elif t <= now < t + 3600 and cur is not None:
                vals[t] = round(cur / 100, 6)
        sides[side] = vals
    return sides


def _prices(settings, store, gateway_id: str, now: float, starts: list[int], seen: dict | None = None
            ) -> tuple[dict[int, tuple[float | None, float | None]], str | None, list[str]]:
    """{hour start: (buy, sell)} in currency per kWh from the Prices tab's source, its kind,
    and notes. An hour the source has no price for is left out. ``seen`` gets the Dynamic
    tariff summary read (``summary``), so Prices used needn't read it again."""
    from zoneinfo import ZoneInfo

    from . import billing_page, cloud_tou, dynamic_price, scheduler
    meter = scheduler._meter_for_gateway(store, gateway_id)
    tz = (billing_page._zone(store, {}, meter) if meter else None) or ZoneInfo("UTC")
    kind, rate_at = dynamic_price.basis(settings, store, meter, gateway_id, now, tz)
    out: dict[int, tuple[float | None, float | None]] = {}
    notes: list[str] = []
    if kind == "fwh_tou":                      # its blocks for three days, not two
        copy = cloud_tou.latest(store, gateway_id)
        rate_at = dynamic_price._tou_rate(copy, now, tz, days=3) if copy else rate_at
    if rate_at is not None:
        for t in starts:
            halves = [rate_at(t), rate_at(t + 1800)]
            vals = []
            for side in (0, 1):
                v = [h[side] for h in halves if h[side] is not None]
                vals.append(round(sum(v) / len(v) / 100, 6) if v else None)
            out[t] = (vals[0], vals[1])
    elif kind == "dynamic":
        s = dynamic_price.summary(settings, store, now, hours=HOURS + 1)
        if seen is not None:
            seen["summary"] = s
        sides = _dynamic_hours(s, starts, now)
        sell_missing = not sides["sell"]
        for t in starts:
            buy = sides["buy"].get(t)
            sell = sides["sell"].get(t, buy if sell_missing else None)
            if buy is not None or sell is not None:
                out[t] = (buy, sell)
        if sell_missing and sides["buy"]:
            notes.append("The price source has no sell price: the buy price is used, as "
                         "billing does")
    if kind:
        notes.insert(0, f"Prices from {BASIS.get(kind, kind)} (the Prices tab's source)")
    return out, kind, notes


def _tou_windows(store, gateway_id: str, now: float, tz) -> tuple[list[dict], str | None]:
    """The FranklinWH TOU copy's blocks from today for three days, as hems.model windows."""
    from . import cloud_tou
    copy = cloud_tou.latest(store, gateway_id) if store is not None else None
    if not copy:
        return [], None
    runs = cloud_tou._runs(copy["schedule"], dt.datetime.fromtimestamp(now, tz), days=3)
    wins = [{"start": r["_s"].timestamp(), "end": r["_e"].timestamp(),
             "action": TOU_ACTIONS[r["dispatch_id"]]}
            for r in runs if r.get("dispatch_id") in TOU_ACTIONS]
    return wins, copy.get("schedule", {}).get("name") or "FranklinWH TOU"


def view(store, settings, gateway_id: str, now: float | None = None) -> dict:
    """The tab's Next 48 h: ``hours`` from hems.model (each with ``action``), ``totals``,
    ``assumptions`` (what was used, what was missing, whether pvlib was active), ``mode``,
    ``reserve_pct``, ``pvlib``, ``currency``; ``missing`` when it can't be modelled."""
    from . import dynamic_price, load_forecast, smart_dispatch, wear
    now = time.time() if now is None else now
    if settings is None:
        from .config import get_settings
        settings = get_settings()
    tz = load_forecast._zone(store)
    first = int(now) // 3600 * 3600
    starts = [first + i * 3600 for i in range(HOURS)]
    summ = _summary(gateway_id)
    power = summ.get("power") or {}
    battery, _sources = smart_dispatch._battery(store, gateway_id, now)
    reserve = _reserve(summ)
    plan_today = smart_dispatch._plan(store, gateway_id, dt.datetime.fromtimestamp(now, tz).date())
    out = {"generated_at": int(now), "timezone": str(tz), "hours": [], "totals": None,
           "assumptions": [], "missing": [], "mode": None, "mode_label": None,
           "reserve_pct": reserve, "pvlib": False, "prices_used": None,
           "currency": (plan_today or {}).get("currency")}
    if not battery.get("capacity_kwh"):
        out["missing"].append({"key": "capacity", "todo": "Set your aPower model in System Setup",
                               "tab": "settings"})
        return out

    notes: list[str] = []
    # Solar, adjusted for the weather by pvlib when it is installed.
    fc, srows, array = _solar(store, settings, gateway_id)
    by_hour = {r["start"]: r for r in srows}
    rows = [{"start": t, **{k: v for k, v in (by_hour.get(t) or {}).items() if k != "start"}}
            for t in starts]
    if array:
        adj = solar_pv.adjust(rows, array)
        rows, out["pvlib"] = adj["hours"], adj["pvlib"]
        notes += adj["assumptions"]
        have = [r["start"] for r in srows if r.get("solar_kw") is not None]
        if have and max(have) < starts[-1]:
            notes.append(f"The solar forecast ends at "
                         f"{dt.datetime.fromtimestamp(max(have) + 3600, tz):%a %H:%M}")
    else:
        notes.append("No solar forecast: set your location and solar size in Settings")
        if not solar_pv.available():
            notes.append("pvlib not installed (hems[pv]): no weather adjustment")

    # Home load, as Smart Dispatch has it.
    load = smart_dispatch._load(store, settings, gateway_id, fc, now)
    methods: dict[str, int] = {}
    for r in rows:
        if r["start"] in load:
            r["load_kw"], m = load[r["start"]]
            methods[m] = methods.get(m, 0) + 1
    if methods:
        notes.append("Home load: " + ", ".join(
            f"{n} of {HOURS} hours from {smart_dispatch.LOAD_METHODS.get(m, m)}"
            for m, n in methods.items()))

    # Start from now: the live reading for this hour.
    live = []
    if power.get("load_w") is not None:
        rows[0]["load_kw"] = float(power["load_w"]) / 1000
        live.append(f"home load {rows[0]['load_kw']:.1f} kW")
    if power.get("solar_w") is not None:
        rows[0]["solar_kw"] = float(power["solar_w"]) / 1000
        live.append(f"solar {rows[0]['solar_kw']:.1f} kW")
    if power.get("soc") is not None:
        live.append(f"SoC {float(power['soc']):g}%")
    if live:
        notes.append("This hour starts from the live reading: " + ", ".join(live))
    else:
        notes.append("No live reading yet: this hour is the forecast")

    # Prices.
    seen: dict = {}
    prices, kind, pnotes = _prices(settings, store, gateway_id, now, starts, seen=seen)
    out["prices_used"] = dynamic_price.prices_used(settings, store, gateway_id, now, HOURS,
                                                   dyn=seen.get("summary"))
    notes += pnotes
    for r in rows:
        r["import_price"], r["export_price"] = prices.get(r["start"], (None, None))

    # The mode: the Smart Dispatch plan when Auto is On, else the gateway's.
    label = power.get("mode")
    mode = MODES.get(label)
    windows, plan = None, None
    if smart_dispatch.auto(store, gateway_id).get("mode") == "on":
        try:
            sd = smart_dispatch.view(store, settings, gateway_id, now)
        except Exception as e:                                   # noqa: BLE001
            log.debug("Next 48 h: no Smart Dispatch plan: %s", e)
            sd = {}
        if (sd or {}).get("result"):
            mode, plan = "plan", sd["result"]
            notes.append("Smart Dispatch Auto is On: the battery follows its plan")
        else:
            notes.append("Smart Dispatch Auto is On but has no plan: the gateway's mode is used")
    if mode is None:
        notes.append(f"Mode {label or 'not known yet'}: modelled as Self-Consumption")
        mode = "self_consumption"
    if mode == "tou":
        windows, name = _tou_windows(store, gateway_id, now, tz)
        notes.append(f"Time-of-Use: the blocks of the FranklinWH TOU schedule ({name})" if name
                     else "Time-of-Use: no copy of the FranklinWH TOU schedule yet "
                          "(Scheduler → FranklinWH TOU → Sync now)")
    if reserve is None:
        notes.append("Reserve SoC not known yet: 0% used")
    if power.get("off_grid"):
        notes.append("The gateway is off-grid now: modelled as on-grid")

    eff = None
    try:
        eff = wear.efficiency(store, gateway_id, now)
    except Exception:                                            # noqa: BLE001
        pass
    bat = {**battery, "reserve_pct": reserve or 0.0}
    res = hmodel.run(rows, bat, mode=mode, windows=windows, plan=plan, efficiency=eff)
    out.update(hours=res["hours"], totals=res["totals"], mode=mode,
               mode_label=hmodel.MODES[mode], assumptions=res["assumptions"] + notes,
               round_trip=res["round_trip"], price_basis=kind)
    return out
