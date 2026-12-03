"""What the solar sent to the grid is worth, per hour (#967).

The solar share of the export is :mod:`energy_flow`'s ``solar_to_grid`` arc (the battery's
export is not solar's), held per sample as Energy Flow integrates it, and priced at the
export (feed-in) price in force at that sample. The price comes from the caller, from the
same sources in the same order as the Prices tab (#916).

Pure — no I/O, no clock. The caller supplies the samples, the zone and the price.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable

from . import energy_flow


def _bounds(tz, day_start: int, days: int) -> list[int]:
    """The site's hour boundaries from ``day_start`` (a local midnight), DST-safe."""
    d0 = dt.datetime.fromtimestamp(day_start, tz).date()
    out = []
    for i in range(days):
        d = d0 + dt.timedelta(days=i)
        out += [int(dt.datetime.combine(d, dt.time(h), tz).timestamp()) for h in range(24)]
    out.append(int(dt.datetime.combine(d0 + dt.timedelta(days=days), dt.time(), tz).timestamp()))
    return out


def hours(rows: list[dict], tz, day_start: int, sell_at: Callable[[float], float | None],
          now: float, days: int = 2) -> dict:
    """Today's and tomorrow's hours: each with its export price (``sell_c_kwh``, c/kWh) and,
    for the hours so far, the solar exported (``export_kwh``) and its value (``value_c``,
    cents). ``today`` sums them; ``priced`` says whether any price is known."""
    b = _bounds(tz, day_start, days)
    n = len(b) - 1
    kwh = [0.0] * n
    val = [0.0] * n
    unpriced = [False] * n
    rows = sorted((r for r in rows if r.get("ts") is not None), key=lambda r: r["ts"])
    steps = [rows[i + 1]["ts"] - rows[i]["ts"] for i in range(len(rows) - 1)]
    cap = energy_flow._gap_cap([d for d in steps if d > 0])
    i = 0
    for k, r in enumerate(rows[:-1]):
        dt_s = min(rows[k + 1]["ts"] - r["ts"], cap)
        ts = r["ts"]
        if dt_s <= 0 or ts < b[0] or ts >= b[-1]:
            continue
        while b[i + 1] <= ts:
            i += 1
        e = energy_flow.split_sample(r)["solar_to_grid"] * dt_s / 3_600_000.0
        if not e:
            continue
        kwh[i] += e
        price = sell_at(ts)
        if price is None:
            unpriced[i] = True
        else:
            val[i] += e * price
    out = []
    for i in range(n):
        start = b[i]
        local = dt.datetime.fromtimestamp(start, tz)
        sell = sell_at(start)
        past = start < now
        out.append({"start": start, "end": b[i + 1], "date": local.date().isoformat(),
                    "hm": local.strftime("%H:00"),
                    "sell_c_kwh": None if sell is None else round(sell, 2),
                    "export_kwh": round(kwh[i], 3) if past else None,
                    "value_c": round(val[i], 2) if past and not unpriced[i] else None})
    priced = any(h["sell_c_kwh"] is not None for h in out)
    today = [h for h in out[:24] if h["export_kwh"] is not None]
    return {"hours": out, "priced": priced, "today": {
        "export_kwh": round(sum(h["export_kwh"] for h in today), 3),
        "value_c": round(sum(h["value_c"] or 0 for h in today), 2) if priced else None}}


def sell_lookup(segments: list[dict]) -> Callable[[float], float | None]:
    """``ts -> sell c/kWh`` from priced segments (``start``, ``end``, ``sell``)."""
    segs = sorted((s for s in segments if s.get("sell") is not None), key=lambda s: s["start"])

    def at(ts: float) -> float | None:
        for s in segs:
            if s["start"] <= ts < s["end"]:
                return s["sell"]
        return None
    return at
