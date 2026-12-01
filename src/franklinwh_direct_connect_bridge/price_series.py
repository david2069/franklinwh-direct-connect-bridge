"""Dynamic prices, recorded (#910, owner 2026-12-02).

A Dynamic (live) plan's price is recorded per meter as the scheduler sees it each tick, a
row only when the buy or sell price changes, so any interval works (5, 15, 30, 60 minutes,
daily or none). A change starts on its five minutes, the ledger's interval. ``until`` is
when the price was last seen, refreshed at most every ``TOUCH_S``; past it plus ``GAP_S``
the price is unknown (the bridge was stopped or the source unreachable) and that time is
left unpriced, never priced at a price nobody saw.

``book`` turns the record into a hems ``PriceBook`` for the bill (Bill detail, closed
bills, Recalculate).
"""
from __future__ import annotations

STEP_S = 300            # the ledger's interval: a change starts on its five minutes
TOUCH_S = 300           # refresh ``until`` at most this often
GAP_S = 900             # not seen for longer: a gap, not the same price


def _meter_id(store, gateway_id) -> str | None:
    from .scheduler import _meter_for_gateway
    return (_meter_for_gateway(store, gateway_id) or {}).get("id")


def record(store, gateway_id, price: dict | None, now: float, source: str | None = None) -> bool:
    """Record this tick's live ``{buy, sell}`` ($/kWh) for the gateway's meter, from
    ``source`` (``ha`` or ``nem``); True when a row was added. Never raises."""
    try:
        if store is None or not price or price.get("buy") is None:
            return False
        mid = _meter_id(store, gateway_id)
        if not mid:
            return False
        ts = int(now)
        imp = round(float(price["buy"]), 6)
        exp = round(float(price["sell"]), 6) if price.get("sell") is not None else None
        last = store.last_price_row(mid)
        if last and ts - last["until"] <= GAP_S and (last["import"], last["export"]) == (imp, exp):
            if ts - last["until"] >= TOUCH_S:
                store.touch_price_row(mid, last["start"], ts)
            return False
        start = ts // STEP_S * STEP_S
        if last and start <= last["start"]:
            start = last["start"] + STEP_S
        if last and ts - last["until"] <= GAP_S:
            store.touch_price_row(mid, last["start"], max(last["until"], start - 1))
        store.add_price_row(mid, start, ts, imp, exp, "actual", source)
        return True
    except Exception:                                           # noqa: BLE001
        return False


def book(store, meter_id: str, start: int, end: int):
    """The meter's recorded prices for [start, end) as a hems ``PriceBook``, with each gap
    as an interval with no price; None when nothing is recorded."""
    from hems.prices import PriceBook
    rows = store.price_rows(meter_id, start, end)
    if not rows:
        return None
    ivs = []
    for r, nxt in zip(rows, rows[1:] + [None]):
        seen_to = r["until"] + GAP_S
        to = min(nxt["start"], seen_to) if nxt else seen_to
        ivs.append({"start": r["start"], "duration_s": max(STEP_S, to - r["start"]),
                    "import": r["import"], "export": r["export"], "kind": r["kind"]})
        if nxt is None or nxt["start"] > to:
            gap_start = (to + STEP_S - 1) // STEP_S * STEP_S
            if nxt is None or gap_start < nxt["start"]:
                ivs.append({"start": gap_start, "duration_s": ((nxt or {}).get("start") or end) - gap_start,
                            "import": None, "export": None, "kind": "missing"})
    b = PriceBook("recorded")
    b.add(ivs)
    return b
