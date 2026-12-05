"""Generic dynamic-pricing attributes (owner 2026-11-16).

One list of what a dynamic price source can tell the scheduler, whatever the source: the
buy and feed-in price, their forecasts and descriptors, the grid's renewables share, a
price spike and a demand window. Each comes from a Home Assistant entity when one is set;
AEMO NEM gives the buy price only. A source that has no such value leaves it **None**
(Home Assistant's "unknown", the scheduler's "no value"), never NaN: NaN can't go into
JSON or MQTT and reads as a number.

``related`` finds the rest of a retailer integration's sensors from one of them, so
picking Amber Electric's price fills the others (please confirm).
"""
from __future__ import annotations

from typing import Any

#: Every attribute: its scheduler sensor, the setting naming its HA entity, and its kind
#: (``price`` c/kWh, ``pct``, ``text``, ``on`` for a binary sensor).
ATTRIBUTES: list[dict[str, str]] = [
    {"sensor": "tariff.spot_price", "setting": "tariff_price_entity", "kind": "price",
     "label": "Buy price"},
    {"sensor": "tariff.feed_in_price", "setting": "tariff_feedin_entity", "kind": "price",
     "label": "Feed-in price"},
    {"sensor": "tariff.price_forecast", "setting": "tariff_price_forecast_entity",
     "kind": "price", "label": "Buy price forecast"},
    {"sensor": "tariff.feed_in_forecast", "setting": "tariff_feedin_forecast_entity",
     "kind": "price", "label": "Feed-in price forecast"},
    {"sensor": "tariff.price_descriptor", "setting": "tariff_price_descriptor_entity",
     "kind": "text", "label": "Buy price descriptor"},
    {"sensor": "tariff.feed_in_descriptor", "setting": "tariff_feedin_descriptor_entity",
     "kind": "text", "label": "Feed-in price descriptor"},
    {"sensor": "tariff.renewables_pct", "setting": "tariff_renewables_entity", "kind": "pct",
     "label": "Renewables on the grid"},
    {"sensor": "tariff.price_spike", "setting": "price_spike_entity", "kind": "on",
     "label": "Price spike"},
    {"sensor": "tariff.demand_window_active", "setting": "demand_window_entity", "kind": "on",
     "label": "Demand window"},
]

#: Retailer integrations whose sensors share a site prefix: {setting: (domain, suffix)}.
#: Amber Electric (the HA core integration): sensor.<site>_general_price and so on.
FAMILIES: dict[str, dict[str, tuple[str, str]]] = {
    "Amber Electric": {
        "tariff_price_entity": ("sensor", "_general_price"),
        "tariff_feedin_entity": ("sensor", "_feed_in_price"),
        "tariff_price_forecast_entity": ("sensor", "_general_forecast"),
        "tariff_feedin_forecast_entity": ("sensor", "_feed_in_forecast"),
        "tariff_price_descriptor_entity": ("sensor", "_general_price_descriptor"),
        "tariff_feedin_descriptor_entity": ("sensor", "_feed_in_price_descriptor"),
        "tariff_renewables_entity": ("sensor", "_renewables"),
        "price_spike_entity": ("binary_sensor", "_price_spike"),
        "demand_window_entity": ("binary_sensor", "_demand_window"),
    },
}


#: The names each retailer integration gives its buy and sell price (#870), proposed for
#: the user to confirm: {family: (buy, sell)}.
FAMILY_NAMES: dict[str, tuple[str, str]] = {"Amber Electric": ("General", "Feed-in")}


def family_names(sid: str) -> dict[str, str]:
    """``{price_buy_name, price_sell_name}`` for the integration ``sid`` belongs to, or {}."""
    parts = _split(sid)
    if not parts:
        return {}
    eid = parts[1]
    for fam, settings in FAMILIES.items():
        if fam in FAMILY_NAMES and any(eid.startswith(d + ".") and eid.endswith(s)
                                       for d, s in settings.values()):
            buy, sell = FAMILY_NAMES[fam]
            return {"price_buy_name": buy, "price_sell_name": sell}
    return {}


def _split(sid: str) -> tuple[str, str] | None:
    sid = (sid or "").strip()
    if sid.startswith("ha:") and sid.count(":") >= 2:
        _, inst, eid = sid.split(":", 2)
        return inst, eid
    return None


def friendly_names(states: list[dict], instance: str) -> dict[str, str]:
    """``ha:<instance>:<entity_id>`` -> Home Assistant's friendly name, for every entity that
    has one, exposed or not (#850: pickers show names, not ids)."""
    out = {}
    for st in states or []:
        name = ((st.get("attributes") or {}).get("friendly_name") or "").strip()
        if name and st.get("entity_id"):
            out[f"ha:{instance}:{st['entity_id']}"] = name
    return out


def related(sid: str, states: list[dict]) -> dict[str, str]:
    """The settings a retailer integration can fill, from one of its sensors (``sid``,
    ``ha:<inst>:<entity>``) and that HA's states: only sensors that exist. ``{}`` when
    ``sid`` is not one a known integration names."""
    parts = _split(sid)
    if not parts:
        return {}
    inst, eid = parts
    have = {s.get("entity_id") for s in states}
    for fam in FAMILIES.values():
        site = None
        for dom, suffix in fam.values():
            if eid.startswith(dom + ".") and eid.endswith(suffix):
                cand = eid[len(dom) + 1:-len(suffix)]
                # the longest suffix that fits wins (_feed_in_price vs _price)
                if site is None or len(cand) < len(site):
                    site = cand
        if not site:
            continue
        out = {setting: f"ha:{inst}:{dom}.{site}{suffix}" for setting, (dom, suffix) in fam.items()
               if f"{dom}.{site}{suffix}" in have}
        if out:
            return out
    return {}


def _states(store, ids) -> dict[str, dict]:
    """The given ``ha:<inst>:<entity>`` entities' state objects, read from their instances
    (bounded to those). Never raises; an unreadable one is absent."""
    from . import ha_instances
    want: dict[str, dict[str, str]] = {}
    for sid in ids:
        parts = _split(sid)
        if parts:
            want.setdefault(parts[0], {})[parts[1]] = sid
    if not want or store is None:
        return {}
    try:
        insts = {i["id"]: i for i in store.ha_instances()}
    except Exception:                                           # noqa: BLE001
        return {}
    out: dict[str, dict] = {}
    for inst_id, eids in want.items():
        inst = insts.get(inst_id)
        if not inst or not inst.get("enabled"):
            continue
        try:
            for st in ha_instances.states(inst["base_url"], inst.get("token")):
                if st.get("entity_id") in eids:
                    out[eids[st["entity_id"]]] = st
        except Exception:                                       # noqa: BLE001
            continue
    return out


def _value(kind: str, st: dict) -> Any:
    from .scheduler import _ha_price_to_c_kwh
    state = st.get("state")
    if state in (None, "", "unknown", "unavailable"):
        return None
    if kind == "price":
        return _ha_price_to_c_kwh(st)
    if kind == "pct":
        try:
            return round(float(state), 2)
        except (TypeError, ValueError):
            return None
    return str(state)


def read(settings, store) -> dict[str, Any]:
    """The attributes whose HA entity is set and readable. The spike and demand-window
    sensors are read too, under their own ``ha:`` ids, so ``price_events`` finds them
    even when they aren't exposed (it used to see exposed entities only)."""
    from .scheduler import _coerce
    ids = {a["sensor"]: (getattr(settings, a["setting"], "") or "").strip() for a in ATTRIBUTES}
    got = _states(store, [i for i in ids.values() if i])
    out: dict[str, Any] = {}
    for a in ATTRIBUTES:
        st = got.get(ids[a["sensor"]])
        if st is None:
            continue
        if a["kind"] == "on":
            out[ids[a["sensor"]]] = _coerce(st.get("state"))
            continue
        v = _value(a["kind"], st)
        if v is not None:
            out[a["sensor"]] = v
    return out


def fill_missing(snapshot: dict) -> None:
    """Every attribute in the snapshot: a source without one leaves it None."""
    for a in ATTRIBUTES:
        snapshot.setdefault(a["sensor"], None)


# ── The Prices card (#870): now, and the forecast's low and high ─────────────────────────

def _epoch(v) -> int | None:
    import datetime as dt
    try:
        return int(dt.datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp())
    except (TypeError, ValueError):
        return None


def forecast_intervals(st: dict | None, now: float, hours: int = 24) -> list[dict]:
    """A forecast sensor's ``forecasts`` attribute (Amber: ``start_time``, ``end_time``,
    ``per_kwh``) as ``[{start, end, c_kwh}]`` from now for ``hours``, in the sensor's unit
    scaled as its price is ($/kWh -> c/kWh). An interval the source gives them for also has
    ``renewables`` (%) and ``lo`` / ``hi``, the predicted range (Amber's ``range_min`` /
    ``range_max``, #893). [] when it has none."""
    from .scheduler import _ha_price_to_c_kwh
    attrs = (st or {}).get("attributes") or {}
    out = []
    for f in attrs.get("forecasts") or []:
        if not isinstance(f, dict):
            continue
        start, end = _epoch(f.get("start_time")), _epoch(f.get("end_time"))
        if start is None or end is None or end <= now or start >= now + hours * 3600:
            continue
        c = _ha_price_to_c_kwh({"state": f.get("per_kwh"), "attributes": attrs})
        if c is None:
            continue
        iv = {"start": start, "end": end, "c_kwh": round(c, 2)}
        if isinstance(f.get("renewables"), (int, float)):
            iv["renewables"] = f["renewables"]
        for k, key in (("lo", "range_min"), ("hi", "range_max")):
            v = _ha_price_to_c_kwh({"state": f.get(key), "attributes": attrs}) \
                if f.get(key) is not None else None
            if v is not None:
                iv[k] = round(v, 2)
        out.append(iv)
    return sorted(out, key=lambda i: i["start"])


def forecast_stats(intervals: list[dict]) -> dict | None:
    """The forecast's low and high, each with its interval's start; None without one."""
    if not intervals:
        return None
    lo = min(intervals, key=lambda i: (i["c_kwh"], i["start"]))
    hi = max(intervals, key=lambda i: (i["c_kwh"], -i["start"]))
    return {"low": {"c_kwh": lo["c_kwh"], "start": lo["start"]},
            "high": {"c_kwh": hi["c_kwh"], "start": hi["start"]}}


def summary(settings, store, now: float, hours: int = 24,
            states: dict | None = None) -> dict[str, Any]:
    """The Dynamic tariff source's prices now and its forecast for ``hours`` (#870), under
    the retailer's names. AusNEM has the spot price only; a source without a value leaves it
    None. ``states`` are the entities already read, when the caller has them."""
    from .scheduler import _ha_price_to_c_kwh, shared_dynamic_provider, site_nem_region
    src = shared_dynamic_provider(settings)
    names = {"buy": (getattr(settings, "price_buy_name", "") or "").strip() or "Buy",
             "sell": (getattr(settings, "price_sell_name", "") or "").strip() or "Sell"}
    cur = dict.fromkeys(("buy_c_kwh", "sell_c_kwh", "buy_descriptor", "sell_descriptor",
                         "renewables_pct"))
    fc: dict[str, list] = {"buy": [], "sell": []}
    meta: dict[str, Any] = {}           # where the prices came from, for Prices used
    if src and src["source"] == "nem":
        from . import aemo_nem
        region = None
        try:
            region = (site_nem_region(store, None) if store is not None else None) or src["region"]
            sp = aemo_nem.spot_price(region)
        except Exception:                                       # noqa: BLE001
            sp = None
        cur["buy_c_kwh"] = (sp or {}).get("price_c_kwh")
        meta = {"region": region, "settlement": (sp or {}).get("settlement")}
    elif src and src["source"] == "ha":
        ids = {k: (getattr(settings, k, "") or "").strip() for k in (
            "tariff_price_entity", "tariff_feedin_entity", "tariff_price_forecast_entity",
            "tariff_feedin_forecast_entity", "tariff_price_descriptor_entity",
            "tariff_feedin_descriptor_entity", "tariff_renewables_entity")}
        got = states if states is not None else _states(store, [i for i in ids.values() if i])
        g = lambda k: got.get(ids[k]) if ids[k] else None       # noqa: E731
        for side, ent in (("buy", "tariff_price_entity"), ("sell", "tariff_feedin_entity")):
            if g(ent) is not None:
                c = _ha_price_to_c_kwh(g(ent))
                cur[f"{side}_c_kwh"] = round(c, 2) if c is not None else None
        for side, ent in (("buy", "tariff_price_descriptor_entity"),
                          ("sell", "tariff_feedin_descriptor_entity")):
            if g(ent) is not None:
                cur[f"{side}_descriptor"] = _value("text", g(ent))
        if g("tariff_renewables_entity") is not None:
            cur["renewables_pct"] = _value("pct", g("tariff_renewables_entity"))
        fc["buy"] = forecast_intervals(g("tariff_price_forecast_entity"), now, hours)
        fc["sell"] = forecast_intervals(g("tariff_feedin_forecast_entity"), now, hours)
        buy = g("tariff_price_entity") or {}
        meta = {"entity": ids["tariff_price_entity"].split(":", 2)[-1],
                "name": ((buy.get("attributes") or {}).get("friendly_name") or "").strip() or None,
                "last_changed": buy.get("last_changed")}
    return {"source": src["source"] if src else None, "names": names, "now": cur, "meta": meta,
            "forecast": fc, "has_forecast": bool(fc["buy"] or fc["sell"]),
            "stats": {"buy": forecast_stats(fc["buy"]), "sell": forecast_stats(fc["sell"])}}


# ── The Prices tab (#893): today and tomorrow, as the Solar Forecast card ──────────────────

def _recorded(store, meter_id: str | None, start: int, now: float) -> list[dict]:
    """The meter's recorded prices (#910) from ``start`` to now as ``[{start, end, buy,
    sell}]`` in c/kWh; a time no price was seen is left out."""
    from .price_series import GAP_S
    if store is None or not meter_id:
        return []
    try:
        rows = store.price_rows(meter_id, start, int(now))
    except Exception:                                           # noqa: BLE001
        return []
    out = []
    for r, nxt in zip(rows, rows[1:] + [None]):
        end = min(nxt["start"] if nxt else int(now), r["until"] + GAP_S, int(now))
        a = max(r["start"], start)
        if end > a:
            c = lambda v: None if v is None else round(v * 100, 2)   # noqa: E731
            out.append({"start": a, "end": end, "buy": c(r["import"]), "sell": c(r["export"])})
    return out


def _side_stats(segs: list[dict], side: str) -> dict | None:
    """Time-weighted average, the low and high (each with when) and how long the price is
    below zero, over the segments that have a ``side`` price; None when none has."""
    have = [s for s in segs if s.get(side) is not None and s["end"] > s["start"]]
    if not have:
        return None
    dur = sum(s["end"] - s["start"] for s in have)
    lo = min(have, key=lambda s: (s[side], s["start"]))
    hi = max(have, key=lambda s: (s[side], -s["start"]))
    return {"avg": round(sum(s[side] * (s["end"] - s["start"]) for s in have) / dur, 2),
            "low": {"c_kwh": lo[side], "start": lo["start"]},
            "high": {"c_kwh": hi[side], "start": hi["start"]},
            "negative_s": sum(s["end"] - s["start"] for s in have if s[side] < 0)}


def _clip(segs: list[dict], start: int, end: int) -> list[dict]:
    return [{**s, "start": max(s["start"], start), "end": min(s["end"], end)}
            for s in segs if s["end"] > start and s["start"] < end]


# ── Where the Prices tab's prices come from (owner 2026-12-03, #916) ─────────────────────
#: The first that has prices: the bridge's own billing plan, else the FranklinWH TOU
#: schedule's rates (the cloud copy, no cloud read), else the Dynamic tariff source.
SLOT_S = 1800


def _c_kwh(v) -> float | None:
    return None if v is None else round(float(v) * 100, 2)


def _plan_rate(tariff: dict, tz):
    """``ts -> (buy, sell)`` in c/kWh from a static billing plan's rate model."""
    import datetime as dt
    from . import rate_model
    pr = tariff.get("pricing") or {}

    def at(ts):
        r = rate_model.resolve(pr.get("seasons"), dt.datetime.fromtimestamp(ts, tz),
                               default_rate=pr.get("default_rate"))
        return _c_kwh(r.get("buy")), _c_kwh(r.get("sell"))
    return at


def _tou_rate(copy: dict, now: float, tz, days: int = 2):
    """``ts -> (buy, sell)`` in c/kWh from the FranklinWH TOU copy's blocks today and
    tomorrow (``days``; the cloud gives no unit; the copy assumes local currency per kWh)."""
    import datetime as dt
    from . import cloud_tou
    runs = cloud_tou._runs(copy["schedule"], dt.datetime.fromtimestamp(now, tz), days=days)

    def at(ts):
        t = dt.datetime.fromtimestamp(ts, tz)
        b = next((r for r in runs if r["_s"] <= t < r["_e"]), None)
        return (_c_kwh(b.get("buy")), _c_kwh(b.get("sell"))) if b else (None, None)
    return at


def basis(settings, store, meter: dict | None, gateway_id: str | None, now: float, tz):
    """``(kind, rate_at)``: ``billing`` with a static plan in force, ``dynamic`` with a
    Dynamic plan (or no plan and no TOU rates) and a Dynamic tariff source, ``fwh_tou``
    with no plan and a FranklinWH TOU copy that has rates; ``(None, None)`` when none."""
    import datetime as dt
    from . import tariff_plans
    from .scheduler import shared_dynamic_provider
    src = shared_dynamic_provider(settings)
    try:
        tar = tariff_plans.tariff_for(store, meter, dt.datetime.fromtimestamp(now, tz).date())
    except Exception:                                           # noqa: BLE001
        tar = None
    pr = (tar or {}).get("pricing")
    if isinstance(pr, dict) and pr.get("kind") == "dynamic":
        return ("dynamic", None)
    if isinstance(pr, dict) and any(_plan_rate(tar, tz)(now)):
        return ("billing", _plan_rate(tar, tz))
    try:
        from . import cloud_tou
        copy = cloud_tou.latest(store, gateway_id) if store is not None and gateway_id else None
    except Exception:                                           # noqa: BLE001
        copy = None
    if copy:
        at = _tou_rate(copy, now, tz)
        if any(v is not None for t in range(int(now), int(now) + 86400, SLOT_S) for v in at(t)):
            return ("fwh_tou", at)
    return ("dynamic", None) if src else (None, None)


def _static_intervals(rate_at, start: int, end: int) -> list[dict]:
    """[start, end) priced every ``SLOT_S`` by ``rate_at``, equal neighbours merged."""
    out: list[dict] = []
    for t in range(start, end, SLOT_S):
        buy, sell = rate_at(t)
        if buy is None and sell is None:
            continue
        e = min(t + SLOT_S, end)
        if out and out[-1]["end"] == t and (out[-1]["buy"], out[-1]["sell"]) == (buy, sell):
            out[-1]["end"] = e
        else:
            out.append({"start": t, "end": e, "buy": buy, "sell": sell})
    return out


def days(settings, store, now: float, tz, meter_id: str | None = None,
         basis: tuple | None = None) -> dict[str, Any]:
    """Today and tomorrow in ``tz`` (#893): the prices now, the forecast from now for 48 h
    as ``intervals`` (buy, sell, the buy price's predicted range, renewables), today's
    ``actual`` prices recorded for ``meter_id``, and per day the buy and sell stats over
    what is known (recorded, then forecast) with ``forecast_to``. A day without a forecast
    has no stats: nothing is guessed.

    ``basis`` (from ``basis()``, #916) is where the prices come from: a billing plan or the
    FranklinWH TOU rates price both whole days from their rate model, with nothing
    recorded or forecast; without it, the Dynamic tariff source as above."""
    import datetime as dt
    from .scheduler import shared_dynamic_provider
    src = shared_dynamic_provider(settings)
    ids = {a["setting"]: (getattr(settings, a["setting"], "") or "").strip() for a in ATTRIBUTES}
    got = _states(store, [i for i in ids.values() if i]) if src and src["source"] == "ha" else {}
    s = summary(settings, store, now, hours=48, states=got if src else None)
    for key, setting in (("price_spike", "price_spike_entity"),
                         ("demand_window", "demand_window_entity")):
        st = got.get(ids[setting]) if ids[setting] else None
        s["now"][key] = None if st is None or st.get("state") in (None, "", "unknown", "unavailable") \
            else st.get("state") == "on"
    d0 = dt.datetime.fromtimestamp(now, tz).date()
    bounds = [int(dt.datetime.combine(d0 + dt.timedelta(days=i), dt.time(), tz).timestamp())
              for i in range(3)]
    fb = {i["start"]: i for i in s["forecast"]["buy"]}
    fs = {i["start"]: i for i in s["forecast"]["sell"]}
    intervals = []
    for t in sorted(set(fb) | set(fs)):
        b, se = fb.get(t), fs.get(t)
        iv = {"start": max(t, int(now)), "end": (b or se)["end"], "buy": (b or {}).get("c_kwh"),
              "sell": (se or {}).get("c_kwh")}
        for k in ("lo", "hi"):
            if b and k in b:
                iv[k] = b[k]
        ren = (b or {}).get("renewables", (se or {}).get("renewables"))
        if ren is not None:
            iv["renewables"] = ren
        if iv["start"] < min(iv["end"], bounds[2]):
            intervals.append(iv)
    actual = _recorded(store, meter_id, bounds[0], now)
    kind, rate_at = basis if basis else (("dynamic" if src else None), None)
    if rate_at is not None:              # a billing plan or the FranklinWH TOU rates (#916)
        intervals, actual = _static_intervals(rate_at, bounds[0], bounds[2]), []
        b, se = rate_at(now)
        s["now"] = {**dict.fromkeys(s["now"]), "buy_c_kwh": b, "sell_c_kwh": se}
    out_days = []
    for i in range(2):
        a, e = bounds[i], bounds[i + 1]
        fc = _clip(intervals, a, e)
        segs = _clip(actual, a, e) + fc
        so_far = _clip(actual, a, e)
        fto = max((x["end"] for x in fc), default=None)
        out_days.append({
            "date": d0.isoformat() if i == 0 else (d0 + dt.timedelta(days=1)).isoformat(),
            "start": a, "end": e, "buy": _side_stats(segs, "buy"), "sell": _side_stats(segs, "sell"),
            "forecast_to": fto, "complete": fto is not None and fto >= e,
            "actual": ({"from": so_far[0]["start"], "to": so_far[-1]["end"],
                        "buy_avg": (_side_stats(so_far, "buy") or {}).get("avg"),
                        "sell_avg": (_side_stats(so_far, "sell") or {}).get("avg")}
                       if so_far else None)})
    entities = []
    labels = {a["setting"]: a["label"] for a in ATTRIBUTES}
    for setting, sid in ids.items():
        st = got.get(sid) if sid and rate_at is None else None
        if st is not None:
            entities.append({"label": labels[setting], "entity": sid.split(":", 2)[-1],
                             "name": (st.get("attributes") or {}).get("friendly_name"),
                             "state": st.get("state"),
                             "unit": (st.get("attributes") or {}).get("unit_of_measurement"),
                             "last_changed": st.get("last_changed")})
    has_fc = bool(src and src["source"] == "ha" and (ids["tariff_price_forecast_entity"]
                                                     or ids["tariff_feedin_forecast_entity"]))
    has_fc = has_fc or rate_at is not None
    return {"source": s["source"], "basis": kind, "names": s["names"], "now": s["now"],
            "timezone": getattr(tz, "key", str(tz)), "days": out_days, "intervals": intervals,
            "actual": actual, "has_forecast_source": has_fc, "entities": entities,
            "meta": s.get("meta") or {}}


def price_book(settings, store, now: float, seen: dict | None = None):
    """The Dynamic tariff source's prices as a hems ``PriceBook`` for Smart Dispatch (#870
    part 2), in $/kWh: the price now (``actual``) from the start of this half hour (Smart
    Dispatch's step) until the next forecast interval, then the
    forecast's intervals (``forecast``); past them hems carries the last price forward as
    ``estimate``. A sell price the source lacks is the buy price, as billing does. None
    without a source or a price now. ``seen`` gets the summary read (``summary``), so Prices
    used needn't read it again."""
    from hems.prices import PriceBook
    s = summary(settings, store, now)
    if seen is not None:
        seen["summary"] = s
    buy = s["now"]["buy_c_kwh"]
    if s["source"] is None or buy is None:
        return None
    sell = s["now"]["sell_c_kwh"]
    sell = buy if sell is None else sell
    start = int(now) // 1800 * 1800
    fb = {i["start"]: i for i in s["forecast"]["buy"] if i["start"] > start}
    fs = {i["start"]: i for i in s["forecast"]["sell"] if i["start"] > start}
    starts = sorted(set(fb) | set(fs))
    ivs = [{"start": start, "duration_s": (starts[0] if starts else start + 1800) - start,
            "import": round(buy / 100, 6), "export": round(sell / 100, 6), "kind": "actual"}]
    for t in starts:
        b, se = fb.get(t), fs.get(t)
        buy = b["c_kwh"] if b else buy
        sell = se["c_kwh"] if se else sell
        ivs.append({"start": t, "duration_s": (b or se)["end"] - t, "import": round(buy / 100, 6),
                    "export": round(sell / 100, 6), "kind": "forecast"})
    book = PriceBook(s["source"])
    book.add(ivs)
    return book


# ── Home Assistant: the price now (owner 2026-12-05) ────────────────────────────────────
#: Where the price now comes from, as the Import/Export Price Now ``source`` attribute: the
#: FranklinWH TOU schedule's rates, AEMO NEM, a Home Assistant entity, or the bridge's
#: billing plan.
HA_SOURCE = {"fwh_tou": "TOU", "nem": "NEM", "ha": "HA", "billing": "Plan"}
#: billing_page.plan_summary's rate type -> Tariff Type.
HA_TARIFF_TYPE = {"tou": "TOU", "dynamic": "Dynamic", "flat": "Flat", "tiered": "Tiered"}

_CURRENCY: dict[str, tuple[float, str | None]] = {}     # gateway -> (when, currency)
CURRENCY_TTL_S = 300


def currency(store, gateway_id: str | None, now: float | None = None) -> str | None:
    """The configured currency for a gateway's prices: its meter's site's (when set), else
    its billing plan's in force, else any site's; None when none is set. Kept 5 min."""
    import time as _time
    now = _time.time() if now is None else now
    hit = _CURRENCY.get(gateway_id or "")
    if hit and now - hit[0] < CURRENCY_TTL_S:
        return hit[1]
    cur = None
    try:
        import datetime as dt
        from hems import billing as hbilling
        from . import billing_page
        from .scheduler import _meter_for_gateway
        meter = _meter_for_gateway(store, gateway_id) if store is not None else None
        if meter and meter.get("site_id"):
            cur = ((store.site(meter["site_id"]) or {}).get("currency") or "").strip() or None
        if cur is None and meter:
            plan = hbilling.plan_in_force(billing_page._plans(store, meter["id"]),
                                          dt.datetime.fromtimestamp(now).date())
            cur = ((plan or {}).get("currency") or "").strip() or None
        if cur is None and store is not None:
            cur = next(((s.get("currency") or "").strip() for s in store.sites()
                        if (s.get("currency") or "").strip()), None)
    except Exception:                                           # noqa: BLE001
        cur = None
    _CURRENCY[gateway_id or ""] = (now, cur)
    return cur


def _money(c_kwh) -> float | None:
    """c/kWh -> currency per kWh. The sign is kept: a negative price stays negative."""
    return None if c_kwh is None else round(float(c_kwh) / 100.0, 5)


def ha_payload(settings, store, gateway_id: str | None, now: float) -> dict[str, Any]:
    """Import Price Now, Export Price Now and Tariff Type for Home Assistant: the price now
    from the Prices tab's source (``basis``: the billing plan, the FranklinWH TOU rates or the
    Dynamic tariff source), in the configured currency per kWh.

    Import is what you pay per kWh imported and export what you are paid per kWh exported,
    as billing uses them (an export credit is the export price × kWh); a negative price is
    the reverse, and is passed on as it is. A price not known is None (HA: unavailable),
    never 0. AEMO NEM gives the spot price only, so its export price is None, as on the
    Prices tab."""
    import datetime as dt
    from zoneinfo import ZoneInfo

    from . import billing_page
    from .scheduler import _meter_for_gateway
    out: dict[str, Any] = {"import_price": None, "export_price": None, "source": None,
                           "tariff_type": None, "currency": currency(store, gateway_id, now)}
    meter = _meter_for_gateway(store, gateway_id) if store is not None else None
    tz = (billing_page._zone(store, {}, meter) if meter else None) or ZoneInfo("UTC")
    kind, rate_at = basis(settings, store, meter, gateway_id, now, tz)
    if kind is None:
        return out
    if kind == "dynamic":
        s = summary(settings, store, now, hours=1)
        out.update(import_price=_money(s["now"]["buy_c_kwh"]),
                   export_price=_money(s["now"]["sell_c_kwh"]),
                   source=HA_SOURCE.get(s["source"]), tariff_type="Dynamic")
        return out
    buy, sell = rate_at(now)
    out.update(import_price=_money(buy), export_price=_money(sell), source=HA_SOURCE[kind])
    ps = None
    if kind == "billing" and meter:
        try:
            ps = billing_page.plan_summary(store, meter["id"],
                                           dt.datetime.fromtimestamp(now, dt.timezone.utc))
        except Exception:                                       # noqa: BLE001
            ps = None
    out["tariff_type"] = tariff_type(kind, ps)
    return out


def tariff_type(kind: str | None, plan: dict | None) -> str | None:
    """The Tariff Type (#1051) for a price basis: Dynamic for the Dynamic tariff source, TOU
    for the FranklinWH TOU rates, else the billing plan's rate type (``plan`` from
    ``billing_page.plan_summary``): TOU, Dynamic, Flat or Tiered; None when not known."""
    if kind == "dynamic":
        return "Dynamic"
    if kind == "fwh_tou":
        return "TOU"
    if kind == "billing":
        return HA_TARIFF_TYPE.get((plan or {}).get("kind"))
    return None


# ── Prices used (owner approved 2026-12-05): which prices a view uses ────────────────────
#: The price basis -> the strip's first words.
USED_LABELS = {"dynamic": "Dynamic tariff", "fwh_tou": "FranklinWH TOU rates",
               "billing": "Billing plan"}
#: AEMO's settlement times are market time (AEST, no daylight saving).
NEM_TZ = 10 * 3600


def _when(ts: float, tz, now: float) -> str:
    """HH:MM in ``tz`` today, else "3 Dec HH:MM"."""
    import datetime as dt
    t = dt.datetime.fromtimestamp(ts, tz)
    if t.date() == dt.datetime.fromtimestamp(now, tz).date():
        return f"{t:%H:%M}"
    return f"{t.day} {t:%b %H:%M}"


def _summary_from_days(d: dict) -> dict:
    """A ``days()`` result as a ``summary()`` for its coverage (its intervals as forecast)."""
    ivs = d.get("intervals") or []
    return {"source": d.get("source"), "now": d.get("now") or {}, "meta": d.get("meta") or {},
            "forecast": {side: [{"start": i["start"], "end": i["end"], "c_kwh": i[side]}
                                for i in ivs if i.get(side) is not None]
                         for side in ("buy", "sell")}}


def _dynamic_updated(store, meter: dict | None, meta: dict) -> int | None:
    """When the Dynamic tariff price was last updated: the bridge last saw it (#910's record),
    else the HA entity's last change or AEMO's settlement time."""
    import datetime as dt
    if store is not None and meter:
        try:
            row = store.last_price_row(meter["id"])
        except Exception:                                       # noqa: BLE001
            row = None
        if row and row.get("until"):
            return int(row["until"])
    if meta.get("last_changed"):
        return _epoch(meta["last_changed"])
    st = meta.get("settlement")
    if st:
        try:
            t = dt.datetime.fromisoformat(str(st))
            if t.tzinfo is None:
                t = t.replace(tzinfo=dt.timezone(dt.timedelta(seconds=NEM_TZ)))
            return int(t.timestamp())
        except (TypeError, ValueError):
            return None
    return None


def prices_used(settings, store, gateway_id: str | None, now: float, hours: int = 48, *,
                dyn: dict | None = None, days: dict | None = None,
                fetch: bool = True) -> dict[str, Any]:
    """Which prices a view uses (owner approved 2026-12-05), for the Prices used strip on
    Smart Dispatch → Next 48 h and Plan and on the Prices tab: the Prices tab's source
    (``basis``) with its label and detail (AEMO NEM region, the HA entity's name, the
    FranklinWH TOU copy's date), the gateway's meter, the retailer and plan in force, the
    Tariff Type (#1051), when the price was last updated, ``coverage`` (hours from the
    start of this hour with a buy and a sell price, of ``hours``) and notes. ``parts`` are
    the strip's words, a meter or plan not set saying so; ``text`` joins them.

    Reads nothing new: ``dyn`` is the Dynamic tariff summary the view already read (or
    ``days``, the Prices tab's ``days()``); without either it is read here only when
    ``fetch``, else the coverage is not known. Never raises."""
    import datetime as dt
    from zoneinfo import ZoneInfo
    hours = int(hours)
    meter = None
    try:
        from .scheduler import _meter_for_gateway
        meter = _meter_for_gateway(store, gateway_id) if store is not None else None
    except Exception:                                           # noqa: BLE001
        meter = None
    tz = None
    try:
        from . import billing_page, load_forecast
        tz = (billing_page._zone(store, {}, meter) if meter else None) or (
            load_forecast._zone(store) if store is not None else None)
    except Exception:                                           # noqa: BLE001
        tz = None
    tz = tz or ZoneInfo("UTC")
    try:
        kind, rate_at = basis(settings, store, meter, gateway_id, now, tz)
    except Exception:                                           # noqa: BLE001
        kind, rate_at = None, None
    ps = None
    if meter:
        try:
            ps = billing_page.plan_summary(store, meter["id"],
                                           dt.datetime.fromtimestamp(now, dt.timezone.utc))
        except Exception:                                       # noqa: BLE001
            ps = None
    out: dict[str, Any] = {
        "kind": kind, "label": USED_LABELS.get(kind, "No prices set up"), "detail": None,
        "source": None, "region": None, "entity": None, "entity_name": None,
        "meter": (meter.get("name") or "Meter") if meter else None,
        "meter_id": meter.get("id") if meter else None,
        "retailer": (ps or {}).get("retailer"), "plan": (ps or {}).get("name"),
        "tariff_type": tariff_type(kind, ps), "updated_at": None,
        "coverage": {"hours": hours, "buy": 0, "sell": 0}, "notes": [],
        "timezone": getattr(tz, "key", str(tz)),
        "link": {"tab": "energy_costs", "sub": "dynamic" if kind == "dynamic" else "plans",
                 "meter": meter.get("id") if meter else None}}
    first = int(now) // 3600 * 3600
    starts = [first + i * 3600 for i in range(hours)]
    try:
        if kind == "dynamic":
            from . import forecast_model
            from .scheduler import shared_dynamic_provider
            src = shared_dynamic_provider(settings) or {}
            s = dyn if dyn is not None else _summary_from_days(days) if days is not None else \
                summary(settings, store, now, hours=hours + 1) if fetch else None
            meta = (s or {}).get("meta") or {}
            out["source"] = (s or {}).get("source") or src.get("source")
            if out["source"] == "nem":
                out["region"] = meta.get("region") or src.get("region")
                out["detail"] = f"NEM {out['region']} spot"
            elif out["source"] == "ha":
                out["entity"] = meta.get("entity") or (src.get("buy_entity") or "").split(":", 2)[-1]
                out["entity_name"] = meta.get("name")
                out["detail"] = f"HA entity {out['entity_name'] or out['entity']}"
            if s is None:
                out["coverage"] = None
            else:
                sides = forecast_model._dynamic_hours(s, starts, now)
                out["coverage"].update(buy=len(sides["buy"]), sell=len(sides["sell"]))
                if sides["buy"] and not sides["sell"]:
                    out["notes"].append("export uses the buy price")
            out["updated_at"] = _dynamic_updated(store, meter, meta)
        elif rate_at is not None:
            if kind == "fwh_tou":
                from . import cloud_tou
                copy = cloud_tou.latest(store, gateway_id)
                rate_at = _tou_rate(copy, now, tz, days=hours // 24 + 2)
                d = dt.datetime.fromtimestamp(copy["first_ts"], tz)
                out["detail"] = f"copy dated {d.day} {d:%b %Y}"
                out["updated_at"] = int(copy.get("checked_ts") or copy["first_ts"])
            else:
                from . import tariff_plans
                tar = tariff_plans.tariff_for(store, meter,
                                              dt.datetime.fromtimestamp(now, tz).date()) or {}
                out["updated_at"] = int(tar["updated_at"]) if tar.get("updated_at") else None
            for side in (0, 1):
                out["coverage"]["buy" if side == 0 else "sell"] = sum(
                    1 for t in starts
                    if any(rate_at(x)[side] is not None for x in (t, t + 1800)))
    except Exception:                                           # noqa: BLE001
        pass
    parts = [{"key": "source", "text": out["label"]}]
    if out["detail"]:
        parts.append({"key": "detail", "text": out["detail"]})
    parts.append({"key": "meter", "text": f"Meter {out['meter']}" if meter else "Meter not set",
                  "missing": not meter})
    plan = " ".join(x for x in (out["retailer"], out["plan"]) if x)
    parts.append({"key": "plan", "text": plan if out["plan"] else "Plan not set",
                  "missing": not out["plan"]})
    parts.append({"key": "tariff_type", "text": out["tariff_type"] or "Tariff type not set",
                  "missing": not out["tariff_type"]})
    if out["updated_at"]:
        parts.append({"key": "updated", "ts": out["updated_at"],
                      "text": f"updated {_when(out['updated_at'], tz, now)}"})
    cov = out["coverage"]
    if cov is None:
        parts.append({"key": "coverage", "text": "coverage not known", "missing": True})
    else:
        parts.append({"key": "coverage", "text": f"priced {cov['buy']} of {hours} h"})
        if cov["sell"] and cov["sell"] != cov["buy"]:
            parts.append({"key": "coverage_sell", "text": f"sell {cov['sell']} of {hours} h"})
    parts += [{"key": "note", "text": n} for n in out["notes"]]
    out["parts"] = parts
    out["text"] = " · ".join(p["text"] for p in parts)
    return out
