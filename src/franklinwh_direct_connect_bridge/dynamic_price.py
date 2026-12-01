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
    scaled as its price is ($/kWh -> c/kWh). [] when it has none."""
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
        if c is not None:
            out.append({"start": start, "end": end, "c_kwh": round(c, 2)})
    return sorted(out, key=lambda i: i["start"])


def forecast_stats(intervals: list[dict]) -> dict | None:
    """The forecast's low and high, each with its interval's start; None without one."""
    if not intervals:
        return None
    lo = min(intervals, key=lambda i: (i["c_kwh"], i["start"]))
    hi = max(intervals, key=lambda i: (i["c_kwh"], -i["start"]))
    return {"low": {"c_kwh": lo["c_kwh"], "start": lo["start"]},
            "high": {"c_kwh": hi["c_kwh"], "start": hi["start"]}}


def summary(settings, store, now: float) -> dict[str, Any]:
    """The Dynamic tariff source's prices now and its forecast (#870), under the retailer's
    names. AusNEM has the spot price only; a source without a value leaves it None."""
    from .scheduler import _ha_price_to_c_kwh, shared_dynamic_provider, site_nem_region
    src = shared_dynamic_provider(settings)
    names = {"buy": (getattr(settings, "price_buy_name", "") or "").strip() or "Buy",
             "sell": (getattr(settings, "price_sell_name", "") or "").strip() or "Sell"}
    cur = dict.fromkeys(("buy_c_kwh", "sell_c_kwh", "buy_descriptor", "sell_descriptor",
                         "renewables_pct"))
    fc: dict[str, list] = {"buy": [], "sell": []}
    if src and src["source"] == "nem":
        from . import aemo_nem
        try:
            region = (site_nem_region(store, None) if store is not None else None) or src["region"]
            sp = aemo_nem.spot_price(region)
        except Exception:                                       # noqa: BLE001
            sp = None
        cur["buy_c_kwh"] = (sp or {}).get("price_c_kwh")
    elif src and src["source"] == "ha":
        ids = {k: (getattr(settings, k, "") or "").strip() for k in (
            "tariff_price_entity", "tariff_feedin_entity", "tariff_price_forecast_entity",
            "tariff_feedin_forecast_entity", "tariff_price_descriptor_entity",
            "tariff_feedin_descriptor_entity", "tariff_renewables_entity")}
        got = _states(store, [i for i in ids.values() if i])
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
        fc["buy"] = forecast_intervals(g("tariff_price_forecast_entity"), now)
        fc["sell"] = forecast_intervals(g("tariff_feedin_forecast_entity"), now)
    return {"source": src["source"] if src else None, "names": names, "now": cur,
            "forecast": fc, "has_forecast": bool(fc["buy"] or fc["sell"]),
            "stats": {"buy": forecast_stats(fc["buy"]), "sell": forecast_stats(fc["sell"])}}


def price_book(settings, store, now: float):
    """The Dynamic tariff source's prices as a hems ``PriceBook`` for Smart Dispatch (#870
    part 2), in $/kWh: the price now (``actual``) from the start of this half hour (Smart
    Dispatch's step) until the next forecast interval, then the
    forecast's intervals (``forecast``); past them hems carries the last price forward as
    ``estimate``. A sell price the source lacks is the buy price, as billing does. None
    without a source or a price now."""
    from hems.prices import PriceBook
    s = summary(settings, store, now)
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
