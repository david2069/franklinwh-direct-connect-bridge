"""Schedule engine — time windows that run local actions and HA actions.

Modelled on the Modbus Bridge's Schedule & Automations page, with one honest
difference recorded up front:

  **Force charge / discharge / standby are SunSpec/Modbus controls with no
  Direct-Connect equivalent.** They are offered here only when the bridge's own
  direct-Modbus path (``battery_control``, the proven ``franklinwh-modbus`` library)
  is reachable — the same path the dashboard Battery Control widget uses, independent
  of the modbus-bridge service. When Modbus is unreachable the action is listed with
  the reason rather than firing blind. Everything else — operating mode, smart
  circuits, off-grid — runs over the local channel and is hardware-verified. A
  reserve-SoC action goes through the cloud provider (#129), because the local write
  does not work (see BACKLOG RESEARCH-RESERVE-SOC).

Offering a control that silently does nothing is worse than not offering it, so
unavailable actions are listed with the reason instead of being hidden or faked.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import fnmatch
import re
import time
from typing import Any

from franklinwh_ha_notify import NO, REPLY, YES, Answer, Button, Event, Target

from . import actionable
from . import alerts
from . import site_time
from . import state as _state
from . import ha_instances
from . import resilience


log = logging.getLogger(__name__)
#: Local actions that are hardware-verified. Anything not here is not offered.
ACTIONS: dict[str, dict[str, Any]] = {
    "set_mode": {
        "label": "Set operating mode",
        "params": ["mode"],           # tou | self | backup, or a programme id
        "note": "1727 opt:3 — verified.",
    },
    "smart_circuit": {
        "label": "Smart circuit on/off",
        "params": ["circuit", "on"],
        "note": "1409 full-block RMW with read-back — verified 2026-08-08.",
    },
    "offgrid": {
        "label": "Go off-grid / reconnect",
        "params": ["on", "soc"],
        "note": "1723 — consequential; confirm before enabling a schedule that uses it.",
    },
    "reserve_soc": {
        "label": "Set reserve SoC",
        "params": ["mode", "soc"],
        "requires_provider": "cloud",
        "note": "No local write path exists; set through the FranklinWH cloud credentials.",
    },
    "force": {
        "label": "Force charge / discharge / standby",
        "params": ["direction", "power", "unit", "target_soc"],
        "requires": "modbus",
        "note": "Direct Modbus/SunSpec WSet. Runs for the schedule window and "
                "auto-releases at window end; enforces target SoC if set.",
    },
}

#: Deliberately absent, with the reason — see the module docstring.
UNAVAILABLE: dict[str, str] = {
    # Force charge/discharge/standby moved OUT of here — the direct-Modbus path
    # (battery_control) now provides them, offered when Modbus is reachable.
    "smart_circuit_schedule": "the gateway accepts and discards schedule writes",
}

#: The gate's operators — ported from the Modbus bridge so a condition authored
#: there evaluates identically here. Simple comparisons, plus inclusive ranges,
#: numeric membership, verbatim name lists, and case-insensitive wildcards.
OPERATORS: tuple[str, ...] = (
    "<", "<=", "==", "!=", ">=", ">", "between",
    "in", "not_in", "matchlist", "not_matchlist", "like", "not_like",
)
#: Ops whose RHS is a raw member-list / pattern, so the Value|Lookup toggle is
#: meaningless and hidden for them.
TEXT_RHS_OPERATORS: frozenset[str] = frozenset(
    {"in", "not_in", "matchlist", "not_matchlist", "like", "not_like"})

MATCH_ALL = "all"
MATCH_ANY = "any"


def _coerce_number(v: Any) -> float | None:
    """A number, or None. Bools are NOT numbers — True must not read as 1 in a
    numeric comparison, or ``mode == 1`` style bugs creep in."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


_CLOCK_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*$")


def _clock(v: Any) -> float | None:
    """Minutes since midnight for an ``HH:MM`` time (#958), else None."""
    m = _CLOCK_RE.match(v) if isinstance(v, str) else None
    return float(int(m.group(1)) * 60 + int(m.group(2))) if m else None


def _eq(a: Any, b: Any) -> bool:
    """Equality that compares numerically when both sides are numbers, exactly
    for bools, and case-insensitively for names/enums otherwise."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    na, nb = _coerce_number(a), _coerce_number(b)
    if na is not None and nb is not None:
        return na == nb
    return str(a).casefold() == str(b).casefold()


def _as_ranges(spec: Any) -> list[tuple[float, float]]:
    """Members for ``in``/``not_in``: a scalar becomes a point range; ``a-b`` or
    ``a..b`` (en/em dash accepted) becomes an inclusive range, order-independent.
    Non-numeric members drop out; an empty result matches nothing."""
    toks = list(spec) if isinstance(spec, (list, tuple)) \
        else re.split(r"[,;\n]", str(spec or ""))
    out: list[tuple[float, float]] = []
    for tok in toks:
        s = str(tok).strip()
        if not s:
            continue
        m = re.match(r"^(-?\d+(?:\.\d+)?)\s*(?:\.\.|[-–—])\s*(-?\d+(?:\.\d+)?)$", s)
        if m:
            lo, hi = float(m.group(1)), float(m.group(2))
            out.append((min(lo, hi), max(lo, hi)))
        else:
            n = _coerce_number(s)
            if n is not None:
                out.append((n, n))
    return out


def _text_members(spec: Any) -> list[str]:
    """Members for ``matchlist``: verbatim names, case-folded, no range parsing
    (so ``Self-Consumption`` stays one name)."""
    toks = list(spec) if isinstance(spec, (list, tuple)) \
        else re.split(r"[,;\n]", str(spec or ""))
    return [str(t).strip().casefold() for t in toks if str(t).strip()]


def _like(live: Any, pattern: Any) -> bool:
    """Case-insensitive wildcard: ``*``/``%`` = many, ``?``/``_`` = one. A pattern
    with no wildcard falls back to a substring test."""
    p = str(pattern).replace("%", "*").replace("_", "?").casefold()
    text = str(live).casefold()
    if any(c in p for c in "*?"):
        return fnmatch.fnmatch(text, p)
    return p in text


def _apply_op(op: str, live: Any, value: Any, value2: Any = None) -> bool:
    """One leaf comparison. A missing/None live value is FALSE for EVERY operator
    (including ``!=``): a scheduler must never act on data it does not have."""
    if live is None:
        return False
    if op == "==":
        return _eq(live, value)
    if op == "!=":
        return not _eq(live, value)
    # A time of day (time.hhmm, #958) compares as a time: both sides HH:MM.
    num = _clock if _clock(live) is not None else _coerce_number
    if op in ("<", "<=", ">", ">="):
        lv, rv = num(live), num(value)
        if lv is None or rv is None:
            return False
        return {"<": lv < rv, "<=": lv <= rv, ">": lv > rv, ">=": lv >= rv}[op]
    if op == "between":
        lv, rv, rv2 = num(live), num(value), num(value2)
        if lv is None or rv is None or rv2 is None:
            return False
        if num is _clock and rv > rv2:               # 22:00–06:00 runs past midnight
            return lv >= rv or lv <= rv2
        lo, hi = sorted((rv, rv2))
        return lo <= lv <= hi
    if op in ("in", "not_in"):
        lv = _coerce_number(live)
        if lv is None and isinstance(live, str):     # a name, e.g. date.weekday_name (#958)
            hit = live.strip().casefold() in _text_members(value)
        else:
            hit = lv is not None and any(lo <= lv <= hi for lo, hi in _as_ranges(value))
        return hit if op == "in" else not hit
    if op in ("matchlist", "not_matchlist"):
        hit = str(live).casefold() in _text_members(value)
        return hit if op == "matchlist" else not hit
    if op in ("like", "not_like"):
        hit = _like(live, value)
        return hit if op == "like" else not hit
    return False

#: ``%sensor.id%``, and ``%ha:<instance>:<entity>%`` for an exposed HA entity (#169), each
#: with an optional ``|fmt`` (``%grid.power_w|kw%``).
_VAR = re.compile(r"%([a-zA-Z0-9_.]+(?::[a-zA-Z0-9_.-]+){0,2})(?:\|([a-zA-Z0-9]+))?%")


def _unit_decimals(sid: str) -> int | None:
    """The usual decimals for a value's unit, from its id: % and W 0, kW and kWh 1. None
    when the unit isn't known (a Home Assistant entity, a count, a price)."""
    if sid.startswith("ha:"):
        return None
    if sid.endswith(("_pct", "_w")):
        return 0
    if sid.endswith(("_kw", "_kwh")):
        return 1
    return None


def _fixed(v: float, n: int) -> str:
    out = f"{v:.{n}f}"
    return out[1:] if out.startswith("-") and float(out) == 0 else out   # never "-0"


def format_value(sid: str, val: Any, fmt: str | None = None) -> str:
    """One value as a message prints it. ``fmt``: ``0``/``1``/``2`` decimals, ``kw`` (W →
    kW, 1 decimal), ``kwh`` (1 decimal), ``pct`` (0 decimals) with the unit; an unknown
    format, or a format on text, leaves the value raw. Without one a number gets its
    unit's usual decimals. No value is ``?``. Conditions always use the raw value."""
    if val is None:
        return "?"
    num = float(val) if isinstance(val, (int, float)) and not isinstance(val, bool) else None
    if num is None:
        return str(val)
    f = (fmt or "").lower()
    if fmt:
        if f in ("0", "1", "2"):
            return _fixed(num, int(f))
        if f == "kw":
            return _fixed(num / 1000, 1) + " kW"
        if f == "kwh":
            return _fixed(num, 1) + " kWh"
        if f == "pct":
            return _fixed(num, 0) + "%"
        return str(val)
    n = _unit_decimals(sid)
    return str(val) if n is None else _fixed(num, n)


def substitute(text: str, snapshot: dict) -> str:
    """Replace ``%sensor.id%`` (and ``%ha:<instance>:<entity>%``) with live values,
    formatted by :func:`format_value` (``%id|fmt%``).

    An unreadable value renders as ``?`` rather than blocking the message: a
    notification that arrives with one field missing is far more useful than one
    that never arrives because a sensor was briefly unavailable.
    """
    def repl(m: re.Match) -> str:
        return format_value(m.group(1), snapshot.get(m.group(1)), m.group(2))
    return _VAR.sub(repl, text or "")


def _is_tree(node: dict) -> bool:
    """A node is a GROUP if it carries nested conditions (or a match), else a
    leaf ROW. Matches the Modbus bridge's shape so trees port verbatim."""
    return "conditions" in node or "match" in node


def _eval_node(node: dict, snapshot: dict, trace: list | None) -> bool:
    if _is_tree(node):
        return _eval_tree(node.get("conditions") or [], snapshot,
                          node.get("match", MATCH_ALL), trace)
    op = node.get("op", "==")
    live = snapshot.get(node.get("sensor"))
    if node.get("value_kind") == "sensor":
        # Lookup: compare to another sensor's live value; an absent RHS fails
        # closed exactly like an absent LHS.
        resolved = snapshot.get(node.get("value_sensor"))
        result = False if resolved is None else _apply_op(op, live, resolved)
    else:
        resolved = node.get("value")
        result = _apply_op(op, live, resolved, node.get("value2"))
    if trace is not None:
        row = {"sensor": node.get("sensor"), "op": op, "value": resolved,
               "live_value": live, "result": result}
        if node.get("value_kind") == "sensor":
            row["value_kind"] = "sensor"
            row["value_sensor"] = node.get("value_sensor")
        if op == "between":
            row["value2"] = node.get("value2")
        if "cid" in node:
            row["cid"] = node["cid"]
        trace.append(row)
    return result


def _eval_tree(nodes: list[dict], snapshot: dict, match: str,
               trace: list | None) -> bool:
    # No short-circuit: every leaf is visited so Test Verification gets a full
    # trace. Vacuous truth — empty ALL is True, empty ANY is False.
    results = [_eval_node(n, snapshot, trace) for n in nodes]
    if str(match).lower() == MATCH_ANY:
        return any(results)
    return all(results)


def evaluate(rows: list[dict], snapshot: dict, match: str = "all",
             trace: list | None = None) -> bool:
    """Evaluate a condition tree against the live snapshot.

    Rows may nest into ALL/ANY groups; a flat list behaves exactly as before, so
    existing schedules are unaffected. A missing sensor (LHS or Lookup RHS) is
    FALSE — an absent reading must never fire an action. Pass ``trace`` (a list)
    to collect one entry per leaf for Test Verification.
    """
    if not rows:
        return True
    return _eval_tree(rows, snapshot, match, trace)


def _minutes(hhmm: str) -> int | None:
    try:
        h, m = str(hhmm).split(":")[:2]
        return int(h) * 60 + int(m)
    except (ValueError, AttributeError):
        return None


def _window_end_ts(entry: dict, now: dt.datetime) -> float:
    """Epoch seconds of THIS window's close (fire_at + duration on now's date; a window
    that wraps past midnight ends the next day). Used to persist a dispatch's deadline."""
    start_min = _minutes(entry.get("fire_at", "")) or 0
    dur = int(entry.get("duration_min") or 0)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return (midnight + dt.timedelta(minutes=start_min + dur)).timestamp()


#: The trigger types offered in the editor. Everything except interval/cron/always
#: resolves to one or more daily time windows (gated by the calendar restrictions).
TRIGGER_TYPES: tuple[str, ...] = (
    "window", "once", "daily", "weekly", "interval", "monthly", "cron", "always",
)


def cron_available() -> bool:
    try:
        import croniter  # noqa: F401
        return True
    except Exception:                                          # noqa: BLE001
        return False


def _windows_for(entry: dict) -> list[tuple[int, int]]:
    """Daily time window(s) as (start_min, duration_min). The 'window' trigger uses the
    user's list of start→end pairs (wrap past midnight ok); every other daily-family
    trigger is a single fire_at + duration window."""
    if (entry.get("trigger_type") or "daily") == "window":
        out: list[tuple[int, int]] = []
        empty = False
        for w in entry.get("windows") or []:
            s, e = _minutes(w.get("start", "")), _minutes(w.get("end", ""))
            if s is None or e is None:
                continue
            if s == e:              # start = end is an empty window, not 24 h (#198)
                empty = True
                continue
            out.append((s, (e - s) if e > s else (e + 24 * 60 - s)))   # wrap
        if out or empty:
            return out
    s = _minutes(entry.get("fire_at", "")) or 0
    return [(s, int(entry.get("duration_min") or 0))]


def _cur_inside(cur: int, start: int, dur: int) -> bool:
    """Is minute-of-day ``cur`` inside a window of ``dur`` minutes from ``start``?"""
    if dur <= 0:
        return cur == start
    end = start + dur
    if end <= 24 * 60:
        return start <= cur < end
    return cur >= start or cur < end - 24 * 60                  # wraps past midnight


def _occ_date(now: dt.datetime, start: int, dur: int, cur: int) -> dt.date:
    """The date a currently-open window OPENED on (its post-midnight tail belongs to the
    previous day)."""
    if dur > 0 and (start + dur) > 24 * 60 and cur < start and cur < (start + dur - 24 * 60):
        return now.date() - dt.timedelta(days=1)
    return now.date()


def _interval_window(entry: dict, now: dt.datetime):
    iv = int(entry.get("interval_min") or 0)
    if iv <= 0:
        return ("outside", None, None, now.date())
    dur = int(entry.get("duration_min") or 0)
    win = dur if dur > 0 else 1
    anchor_min = _minutes(entry.get("anchor", "")) or 0
    anchor_dt = now.replace(hour=0, minute=0, second=0, microsecond=0) + dt.timedelta(minutes=anchor_min)
    if now < anchor_dt:
        anchor_dt -= dt.timedelta(days=1)
    k = int((now - anchor_dt).total_seconds() // 60 // iv)
    slot = anchor_dt + dt.timedelta(minutes=k * iv)
    if (now - slot).total_seconds() / 60 < win:
        end = (slot + dt.timedelta(minutes=win)).timestamp()
        return ("inside", f"iv:{int(slot.timestamp())}", end, slot.date())
    return ("outside", None, None, now.date())


def _cron_window(entry: dict, now: dt.datetime):
    expr = (entry.get("cron") or "").strip()
    if not expr:
        return ("outside", None, None, now.date())
    try:
        from croniter import croniter
        if not croniter.is_valid(expr):
            return ("outside", None, None, now.date())
        prev = croniter(expr, now).get_prev(dt.datetime)
    except Exception:                                          # noqa: BLE001
        return ("outside", None, None, now.date())
    dur = int(entry.get("duration_min") or 0)
    win = dur if dur > 0 else 1
    if (now - prev).total_seconds() / 60 < win:
        end = (prev + dt.timedelta(minutes=win)).timestamp()
        return ("inside", f"cr:{int(prev.timestamp())}", end, prev.date())
    return ("outside", None, None, now.date())


def window_now(entry: dict, now: dt.datetime):
    """Is a window open at ``now``? Returns ``(state, key, window_end_ts, occ_date)``
    where ``state`` is 'inside'|'outside', ``key`` uniquely identifies the occurrence
    (for the fire-once guard), ``window_end_ts`` is the window's close epoch (None if
    open-ended), and ``occ_date`` is the date the occurrence belongs to.

    'always' has no time window (it is gated purely by entry conditions, handled in the
    tick); it reports 'inside' here so the tick can drive it from the conditions."""
    tt = entry.get("trigger_type") or "daily"
    if tt == "always":
        return ("inside", "always", None, now.date())
    if tt == "interval":
        return _interval_window(entry, now)
    if tt == "cron":
        return _cron_window(entry, now)
    cur = now.hour * 60 + now.minute
    for idx, (s, dur) in enumerate(_windows_for(entry)):
        if _cur_inside(cur, s, dur):
            d = _occ_date(now, s, dur, cur)
            end = ((dt.datetime.combine(d, dt.time.min, now.tzinfo) + dt.timedelta(minutes=s + dur)).timestamp()
                   if dur else None)
            key = d.isoformat() if idx == 0 else f"{d.isoformat()}#{idx}"   # idx0 = legacy date key
            return ("inside", key, end, d)
    return ("outside", None, None, now.date())


def window_state(entry: dict, now: dt.datetime) -> str:
    """``before`` | ``inside`` | ``after`` for a daily entry.

    Windows that cross midnight are handled: 22:00 for 300 minutes is inside at
    01:00 the next day, which a naive start<=now<end comparison gets wrong.
    """
    start = _minutes(entry.get("fire_at", "")) or 0
    dur = int(entry.get("duration_min") or 0)
    cur = now.hour * 60 + now.minute
    if dur <= 0:
        return "inside" if cur == start else ("before" if cur < start else "after")
    end = start + dur
    if end <= 24 * 60:
        return "inside" if start <= cur < end else ("before" if cur < start else "after")
    # wraps past midnight
    return "inside" if (cur >= start or cur < end - 24 * 60) else "before"


def _window_anchor_date(entry: dict, now: dt.datetime) -> dt.date:
    """The calendar date the CURRENT window occurrence started on. For a window that
    wraps past midnight (e.g. 22:00 for 300 min), the post-midnight tail belongs to the
    previous day — so recurrence is judged against the day the window opened, not the
    day the clock happens to read."""
    start = _minutes(entry.get("fire_at", "")) or 0
    dur = int(entry.get("duration_min") or 0)
    cur = now.hour * 60 + now.minute
    if dur > 0 and (start + dur) > 24 * 60 and cur < start and cur < (start + dur - 24 * 60):
        return now.date() - dt.timedelta(days=1)
    return now.date()


def _calendar_ok(entry: dict, d: dt.date) -> tuple[bool, str]:
    """Does the entry's recurrence permit firing on date ``d``? Every recurrence field is
    a RESTRICTION; absent/empty means 'no restriction' (fires every day, as before).
    Returns ``(ok, reason)``.

    The exception is a trigger whose restriction IS the trigger (#198): Weekly with no days,
    Monthly with no day of month and One-off with no date never fire, rather than every day."""
    tt = entry.get("trigger_type") or "daily"
    if tt == "weekly" and not entry.get("days"):
        return False, "weekly with no days of the week"
    if tt == "monthly" and not entry.get("day_of_month"):
        return False, "monthly with no day of the month"
    if tt == "once" and not entry.get("start_date"):
        return False, "one-off with no date"
    sd, ed = entry.get("start_date"), entry.get("end_date")
    if sd:
        try:
            if d < dt.date.fromisoformat(sd):
                return False, f"before start date {sd}"
        except ValueError:
            pass
    if ed:
        try:
            if d > dt.date.fromisoformat(ed):
                return False, f"after end date {ed}"
        except ValueError:
            pass
    days = entry.get("days") or []
    if days and d.weekday() not in days:
        return False, "not one of its days of the week"
    months = entry.get("months") or []
    if months and d.month not in months:
        return False, "not one of its months"
    dom = entry.get("day_of_month")
    if dom:
        import calendar as _cal
        last = _cal.monthrange(d.year, d.month)[1]
        if d.day != min(int(dom), last):          # clamp: 31 -> 30/28 at month end
            return False, "not its day of the month"
    return True, "recurrence ok"


def next_fire_ts(entry: dict, now: dt.datetime, last_fired_day: str | None = None):
    """Epoch seconds of the next time this entry's WINDOW opens per its recurrence
    (runtime conditions aside). None if disabled, or never within a year (e.g. past
    its end_date). Searches up to 366 days ahead."""
    if not entry.get("enabled"):
        return None
    tt = entry.get("trigger_type") or "daily"
    if tt == "always":
        return None                                        # continuous; no scheduled fire
    if tt == "interval":
        iv = int(entry.get("interval_min") or 0)
        if iv <= 0:
            return None
        anchor_min = _minutes(entry.get("anchor", "")) or 0
        anchor_dt = now.replace(hour=0, minute=0, second=0, microsecond=0) + dt.timedelta(minutes=anchor_min)
        if now < anchor_dt:
            anchor_dt -= dt.timedelta(days=1)
        k = int((now - anchor_dt).total_seconds() // 60 // iv) + 1
        # The series restarts at the anchor every day (_interval_window), so the next slot
        # is never later than tomorrow's anchor. Without this, 24 h or more showed
        # anchor + N while the engine fired at the anchor (#208).
        return min(anchor_dt + dt.timedelta(minutes=k * iv),
                   anchor_dt + dt.timedelta(days=1)).timestamp()
    if tt == "cron":
        try:
            from croniter import croniter
            expr = (entry.get("cron") or "").strip()
            if croniter.is_valid(expr):
                return croniter(expr, now).get_next(dt.datetime).timestamp()
        except Exception:                                  # noqa: BLE001
            pass
        return None
    # daily-family: earliest upcoming window start over the next year.
    wins = _windows_for(entry)
    for i in range(0, 367):
        d = now.date() + dt.timedelta(days=i)
        if not _calendar_ok(entry, d)[0]:
            continue
        best = None
        for idx, (s_min, dur) in enumerate(wins):
            fire_dt = dt.datetime.combine(d, dt.time.min, now.tzinfo) + dt.timedelta(minutes=s_min)
            key = d.isoformat() if idx == 0 else f"{d.isoformat()}#{idx}"
            if i == 0:
                if last_fired_day == key:
                    continue
                end = fire_dt + dt.timedelta(minutes=dur) if dur else fire_dt
                if now >= end:
                    continue
            if best is None or fire_dt < best:
                best = fire_dt
        if best is not None:
            return best.timestamp()
    return None


def active_now(entry: dict, now: dt.datetime, last_fired_day: str | None = None) -> bool:
    """A proxy for 'running now': enabled, inside the current window, and already fired
    this occurrence. 'always' is continuous (determined at tick time) -> reported False
    here. (Runtime conditions/dispatch state aside.)"""
    if not entry.get("enabled"):
        return False
    if (entry.get("trigger_type") or "daily") == "always":
        return False
    state, key, _end, occ_date = window_now(entry, now)
    if state != "inside" or not _calendar_ok(entry, occ_date)[0]:
        return False
    return last_fired_day == key


def due(entry: dict, now: dt.datetime, snapshot: dict,
        last_fired_day: str | None) -> tuple[bool, str]:
    """Should this entry fire now? Returns ``(fire, reason)``.

    The reason is returned whether or not it fires, so the UI can say *why* an
    entry did nothing — the usual complaint about schedulers.
    """
    if not entry.get("enabled"):
        return False, "disabled"
    state, key, _end, occ_date = window_now(entry, now)
    if state != "inside":
        return False, "outside its window"
    cal_ok, cal_reason = _calendar_ok(entry, occ_date)
    if not cal_ok:
        return False, cal_reason
    # Fire once per occurrence (a date for daily-family, a slot/cron ts otherwise). The
    # 'always' trigger has no occurrence — its rising edge is handled in the tick.
    if (entry.get("trigger_type") or "daily") != "always" and last_fired_day == key:
        return False, "already fired this occurrence"
    if not evaluate(entry.get("conditions") or [],
                    snapshot, entry.get("match", "all")):
        return False, "entry conditions not met"
    return True, "conditions met"


EXPORT_TYPE = "franklinwh-local-schedules"
EXPORT_VERSION = 1

#: The two price sources for the cheap-charge / high-export Ask templates (#463):
#: (id prefix, name, question label, sensor, threshold, unit). The user's tariff rates are
#: $/kWh, so their defaults are the wholesale ones (5 and 50 c/kWh) written in $/kWh.
_ASK_CHEAP = (
    ("spot", "wholesale price", "Wholesale price", "tariff.spot_price", 5, "c/kWh"),
    ("tariff", "tariff import rate", "Import rate", "tariff.buy_rate", 0.05, "$/kWh"),
)
#: The high-price ones (#582): the wholesale one fires on the price spike (Location & Prices →
#: Prices), not a fixed 50 c; the tariff one on its feed-in rate. (id prefix, name, question
#: label, sensor shown, unit, condition, when).
_ASK_HIGH = (
    ("spot", "price spike", "Wholesale price", "tariff.spot_price", "c/kWh",
     {"sensor": "tariff.price_spike", "op": "==", "value": 1},
     "the price spikes (Prices → Price spike)"),
    ("tariff", "tariff feed-in rate", "Feed-in rate", "tariff.sell_rate", "$/kWh",
     {"sensor": "tariff.sell_rate", "op": ">=", "value": 0.50},
     "tariff.sell_rate is 0.5 $/kWh or more"),
)

#: Built-in schedule templates. A force one ``requires`` the Modbus client (this bridge);
#: the rest use the local channel. A preset is loaded into the editor, not fired blind.
PRESETS: list[dict[str, Any]] = [
    {"id": "self_consumption", "name": "Self-Consumption all day",
     "description": "Switch to Self-Consumption at midnight.",
     "spec": {"fire_at": "00:00", "duration_min": 0,
              "action": {"kind": "set_mode", "mode": "self"}}},
    {"id": "tou_evening", "name": "Time-of-Use in the evening",
     "description": "Switch to Time-of-Use at 15:00 for the peak window.",
     "spec": {"fire_at": "15:00", "duration_min": 0,
              "action": {"kind": "set_mode", "mode": "tou"}}},
    {"id": "backup_storm", "name": "Emergency Backup (storm)",
     "description": "Switch to Emergency Backup — hold charge for an outage.",
     "spec": {"fire_at": "18:00", "duration_min": 0,
              "action": {"kind": "set_mode", "mode": "backup"}}},
    {"id": "circuit_evening_off", "name": "Turn a circuit off overnight",
     "description": "Smart circuit 1 off at 23:00. Change the circuit to suit.",
     "spec": {"fire_at": "23:00", "duration_min": 0,
              "action": {"kind": "smart_circuit", "circuit": 1, "on": False}}},
    {"id": "low_soc_alert", "name": "Low battery alert (notify only)",
     "description": "Notify when SoC drops below 20% — no battery action.",
     "spec": {"fire_at": "00:00", "duration_min": 1439, "match": "all",
              "conditions": [{"sensor": "battery.soc_pct", "op": "<", "value": 20}],
              "action": {"kind": ""},
              "ha_actions": [{"device_id": "", "title": "FranklinWH",
                              "message": "Battery low: %battery.soc_pct%%"}]}},
    {"id": "peak_window_notify", "name": "Peak window — notify start & end",
     "description": "During the 16:00–21:00 peak, notify when it starts and ends, "
                    "with the live SoC. No battery action — pure awareness.",
     "spec": {"fire_at": "16:00", "duration_min": 300, "action": {"kind": ""},
              "ha_actions": [{"device_id": "", "when": "both", "title": "Peak window",
                              "message": "Peak %mode.name% — SoC %battery.soc_pct%%, "
                                         "grid %grid.power_w%W"}]}},
    {"id": "storm_hedge_notify", "name": "Storm Hedge: notify",
     "description": "Notify when the FranklinWH cloud reports Storm Hedge active, with the "
                    "last FranklinWH app message. No battery action. Needs the FranklinWH "
                    "cloud signed in.",
     "spec": {"fire_at": "00:00", "duration_min": 1439, "match": "all",
              "conditions": [{"sensor": "storm.active", "op": "==", "value": 1}],
              "action": {"kind": ""},
              "ha_actions": [{"device_id": "", "title": "Storm Hedge",
                              "message": "Storm Hedge active: %app_message.last% "
                                         "(%app_message.last_time%), SoC "
                                         "%battery.soc_pct%%"}]}},
    {"id": "tou_if_charged", "name": "Time-of-Use at peak (only if charged)",
     "description": "Switch to Time-of-Use at 16:00 — but only if SoC is above 50%, so "
                    "a near-empty battery is left in Self-Consumption. Shows a condition gate.",
     "spec": {"fire_at": "16:00", "duration_min": 0, "match": "all",
              "conditions": [{"sensor": "battery.soc_pct", "op": ">", "value": 50}],
              "action": {"kind": "set_mode", "mode": "tou"}}},

    # ── Dispatch templates (require Modbus — force charge/discharge via M704 WSet). Ported
    #    from the Modbus bridge's grid-programme presets. Loaded into the editor for review;
    #    the force auto-releases at the window's end and honours the target-SoC guard. ──
    {"id": "peak_shave", "name": "Peak shaving (discharge at peak)", "requires": "modbus",
     "description": "Force-discharge across the 16:00–21:00 peak to cover the home from "
                    "battery — but only while SoC is above 30%, holding a 20% floor.",
     "spec": {"fire_at": "16:00", "duration_min": 300, "match": "all",
              "conditions": [{"sensor": "battery.soc_pct", "op": ">", "value": 30}],
              "action": {"kind": "force", "direction": "discharge", "unit": "pct",
                         "power": 100, "target_soc": 20}}},
    {"id": "export_bonus", "name": "Battery Bonus export (evening)", "requires": "modbus",
     "description": "Force-discharge to the grid during an evening bonus window when the "
                    "battery is well charged (SoC ≥ 50%), holding a 30% floor.",
     "spec": {"fire_at": "18:00", "duration_min": 180, "match": "all",
              "conditions": [{"sensor": "battery.soc_pct", "op": ">=", "value": 50}],
              "action": {"kind": "force", "direction": "discharge", "unit": "pct",
                         "power": 100, "target_soc": 30}}},
    {"id": "solar_sponge", "name": "Solar sponge (charge midday)", "requires": "modbus",
     "description": "Force-charge from midday solar (11:00–15:00) while there's headroom "
                    "(SoC < 80%), soaking up excess PV before the evening.",
     "spec": {"fire_at": "11:00", "duration_min": 240, "match": "all",
              "conditions": [{"sensor": "battery.soc_pct", "op": "<", "value": 80}],
              "action": {"kind": "force", "direction": "charge", "unit": "pct",
                         "power": 100, "target_soc": 100}}},
    {"id": "offpeak_charge", "name": "Off-peak charge (overnight)", "requires": "modbus",
     "description": "Force-charge overnight (01:00–06:00) on cheap tariff, but only if the "
                    "battery is below 50%, topping up to a 90% target.",
     "spec": {"fire_at": "01:00", "duration_min": 300, "match": "all",
              "conditions": [{"sensor": "battery.soc_pct", "op": "<", "value": 50}],
              "action": {"kind": "force", "direction": "charge", "unit": "pct",
                         "power": 100, "target_soc": 90}}},

    # ── Ask templates (#463): watched continuously ('always' fires once as the conditions
    #    become true), and each asks before acting — 5 min to reply, no reply skips. The
    #    threshold is the condition's value, edited like any other. ──
    {"id": "offgrid_user_ask", "name": "Off-grid (user requested) for 30 min — ask",
     "description": "After 30 minutes of a requested (simulated) off-grid, ask whether to go "
                    "back on-grid.",
     "spec": {"trigger_type": "always", "fire_at": "00:00", "duration_min": 0, "match": "all",
              "conditions": [{"sensor": "grid.offgrid_reason", "op": "==",
                              "value": "user requested"},
                             {"sensor": "grid.offgrid_min", "op": ">=", "value": 30}],
              "action": {"kind": "offgrid", "on": False},
              "ask": {"question": "Off-grid (%grid.offgrid_reason%) for %grid.offgrid_min% "
                                  "min, battery %battery.soc_pct%%. Go back on-grid?",
                      "timeout_min": 5, "if_no_reply": "skip",
                      "choices": [{"label": "Go back on-grid", "then": "run"},
                                  {"label": "Stay off-grid", "then": "skip"}]}}},
    {"id": "offgrid_outage_ask", "name": "Off-grid (grid outage) for 30 min — notify",
     "description": "After 30 minutes of a grid outage, send a question to acknowledge. "
                    "No battery action.",
     "spec": {"trigger_type": "always", "fire_at": "00:00", "duration_min": 0, "match": "all",
              "conditions": [{"sensor": "grid.offgrid_reason", "op": "==",
                              "value": "grid outage"},
                             {"sensor": "grid.offgrid_min", "op": ">=", "value": 30}],
              "action": {"kind": ""},
              "ask": {"question": "Grid outage: off-grid for %grid.offgrid_min% min, "
                                  "battery %battery.soc_pct%%.",
                      "timeout_min": 5, "if_no_reply": "skip",
                      "choices": [{"label": "Acknowledge", "then": "run"},
                                  {"label": "Dismiss", "then": "skip"}]}}},
    *[{"id": f"{key}_low_charge_ask", "name": f"Cheap {what} — ask to charge",
       "requires": "modbus",
       "description": f"When {sensor} is {low} {unit} or less, ask whether to force-charge "
                      "from the grid to 90%. Released when the price rises.",
       "spec": {"trigger_type": "always", "fire_at": "00:00", "duration_min": 0,
                "match": "all",
                "conditions": [{"sensor": sensor, "op": "<=", "value": low}],
                "action": {"kind": "force", "direction": "charge", "unit": "pct",
                           "power": 100, "target_soc": 90},
                "ask": {"question": f"{label} is %{sensor}% {unit}, battery "
                                    "%battery.soc_pct%%. Charge from the grid?",
                        "timeout_min": 5, "if_no_reply": "skip",
                        "choices": [{"label": "Charge", "then": "run"},
                                    {"label": "Not now", "then": "skip"}]}}}
      for key, what, label, sensor, low, unit in _ASK_CHEAP],
    # High price exports only while SoC is at or above the Automation Constant
    # const.min_discharge_soc (default 20%), and holds that same 20% as the floor.
    *[{"id": f"{key}_high_export_ask",
       "name": (f"{what.capitalize()} — ask to export" if key == "spot"
                else f"High {what} — ask to export"),
       "requires": "modbus",
       "description": f"When {when} and SoC is at or above the "
                      "minimum discharge SoC (Automation Constants), ask whether to "
                      "force-discharge to the grid, holding a 20% floor. Released when the "
                      "price falls.",
       "spec": {"trigger_type": "always", "fire_at": "00:00", "duration_min": 0,
                "match": "all",
                "conditions": [dict(cond),
                               {"sensor": "battery.soc_pct", "op": ">=",
                                "value_kind": "sensor",
                                "value_sensor": "const.min_discharge_soc"}],
                "action": {"kind": "force", "direction": "discharge", "unit": "pct",
                           "power": 100, "target_soc": 20},
                "ask": {"question": f"{label} is %{sensor}% {unit}, battery "
                                    "%battery.soc_pct%%. Export from the battery?",
                        "timeout_min": 5, "if_no_reply": "skip",
                        "choices": [{"label": "Export", "then": "run"},
                                    {"label": "Hold", "then": "skip"}]}}}
      for key, what, label, sensor, unit, cond, when in _ASK_HIGH],
    # Demand window: Self-Consumption while it lasts, only while SoC is at or above
    # const.demand_charge_min_soc (default 30%), then the mode that was active before it is
    # put back (restore_on_exit, BR-50: captured before the write, kept with the run).
    {"id": "demand_window_ask", "name": "Demand charge window — ask to self-consume",
     "description": "When the tariff's peak-demand window starts and SoC is at or above the "
                    "demand-charge minimum SoC (Automation Constants), ask whether to switch "
                    "to Self-Consumption. The previous mode is put back when the window ends "
                    "or SoC falls below the minimum.",
     "spec": {"trigger_type": "always", "fire_at": "00:00", "duration_min": 0, "match": "all",
              "restore_on_exit": True,
              "conditions": [{"sensor": "tariff.demand_window_active", "op": "==",
                              "value": 1},
                             {"sensor": "battery.soc_pct", "op": ">=",
                              "value_kind": "sensor",
                              "value_sensor": "const.demand_charge_min_soc"}],
              "action": {"kind": "set_mode", "mode": "self"},
              "ask": {"question": "Demand charge window: home %load.power_w% W, battery "
                                  "%battery.soc_pct%%. Switch to Self-Consumption for the "
                                  "window?",
                      "timeout_min": 5, "if_no_reply": "skip",
                      "choices": [{"label": "Self-consume", "then": "run"},
                                  {"label": "Leave it", "then": "skip"}]}}},
    {"id": "bonus_window_ask", "name": "Battery export bonus — ask to export",
     "requires": "modbus",
     "description": "When the tariff's battery-export-bonus window starts, ask whether to "
                    "force-discharge to the grid, holding a 30% floor. Released when the "
                    "window ends.",
     "spec": {"trigger_type": "always", "fire_at": "00:00", "duration_min": 0, "match": "all",
              "conditions": [{"sensor": "tariff.bonus_window_active", "op": "==",
                              "value": 1}],
              "action": {"kind": "force", "direction": "discharge", "unit": "pct",
                         "power": 100, "target_soc": 30},
              "ask": {"question": "Battery export bonus window: battery %battery.soc_pct%%. "
                                  "Export now?",
                      "timeout_min": 5, "if_no_reply": "skip",
                      "choices": [{"label": "Export", "then": "run"},
                                  {"label": "Hold", "then": "skip"}]}}},
]


def preset(preset_id: str) -> dict | None:
    return next((p for p in PRESETS if p["id"] == preset_id), None)


#: Fields carried across an export/import — the whole spec plus name/enabled.
_PORTABLE_KEYS = ("name", "enabled", "fire_at", "duration_min", "match",
                  "entry_hold_s", "gateway_id", "gateway_scope", "restore_on_exit",
                  "conditions", "exit_conditions",
                  "exit_match", "action", "ha_actions",
                  "days", "months", "day_of_month", "start_date", "end_date", "priority", "conflict",
                  "trigger_type", "windows", "interval_min", "anchor", "cron", "ask")


def portable(entry: dict) -> dict[str, Any]:
    """A schedule reduced to what travels — no ids, no last_fired state."""
    return {k: entry.get(k) for k in _PORTABLE_KEYS if k in entry}


# ── cross-bridge import: the Modbus bridge's "franklinwh-automations" bundle ───
#: The Modbus/other bridge's export type we can read + map to our schema.
IMPORT_TYPE_AUTOMATIONS = "franklinwh-automations"

#: Modbus action string → our (kind, direction) for the force family.
_AUTOMATION_FORCE = {
    "force_charge": "charge", "force_discharge": "discharge", "force_standby": "standby",
}


def _map_conditions(nodes) -> list:
    """Map a foreign condition list (leaves + nested ALL/ANY groups) to ours. Match words
    are lower-cased; leaves keep sensor/op/value/value2 verbatim (unknown sensors are
    flagged, not dropped, by validate_import)."""
    out = []
    for n in nodes or []:
        if not isinstance(n, dict):
            continue
        if "conditions" in n or "match" in n:            # nested group
            out.append({
                "match": str(n.get("match", "all")).lower(),
                "conditions": _map_conditions(n.get("conditions")),
            })
        else:                                            # leaf comparison
            leaf = {"sensor": n.get("sensor"), "op": n.get("op"), "value": n.get("value")}
            if "value2" in n:
                leaf["value2"] = n.get("value2")
            out.append(leaf)
    return out


def _map_automation_action(act, params: dict) -> dict:
    """Map a foreign action (string kind + params) to our action object."""
    params = params or {}
    a = (act or "").lower()
    if a in _AUTOMATION_FORCE:
        unit = "pct" if params.get("power_pct") is not None else "w"
        return {"kind": "force", "direction": _AUTOMATION_FORCE[a], "unit": unit,
                "power": params.get("power_pct") if unit == "pct" else params.get("power_w") or 0,
                "target_soc": params.get("target_soc") or 0}
    if a in ("set_mode", "mode"):
        return {"kind": "set_mode", "mode": params.get("mode") or params.get("value") or "self"}
    if a in ("reserve_self", "reserve_tou"):
        return {"kind": "reserve_soc", "mode": "self" if a == "reserve_self" else "tou",
                "soc": params.get("pct") if params.get("pct") is not None else params.get("soc") or 0}
    # release / none / unknown → no direct action (the window/exit handles release)
    return {"kind": ""}


#: Foreign trigger_kind → our trigger_type (unknowns fall through to daily).
_AUTOMATION_TRIGGER = {
    "daily": "daily", "always": "always", "window": "window", "interval": "interval",
    "weekly": "weekly", "monthly": "monthly", "cron": "cron", "once": "once",
}


def _map_automation_ha(h: dict, devices: list) -> dict:
    """A foreign HA action → our row. Theirs: ``kind`` entity (a service on an entity) or
    notify (an HA notify service, e.g. ``mobile_app_phone``). Ours: ``ha_kind`` service with
    a domain, or notify with one of this bridge's notify devices, found by its service."""
    when = h.get("when") or "fire"
    if (h.get("kind") or "").lower() == "notify":
        svc = str(h.get("service") or "").strip()
        dev = next((d["id"] for d in devices or [] if d.get("service") == svc), None)
        return {"ha_kind": "notify", "device_id": dev or svc, "title": h.get("title") or "",
                "message": h.get("message") or "", "when": when}
    ent = str(h.get("entity_id") or "").strip()
    return {"ha_kind": "service", "instance_id": h.get("instance_id") or "",
            "domain": h.get("domain") or ent.split(".")[0], "service": h.get("service") or "",
            "entity_id": ent, "data": h.get("data") or {}, "when": when}


def _map_automation_entry(e: dict, devices: list | None = None) -> dict:
    """One ``franklinwh-automations`` entry → our portable schedule schema."""
    spec = e.get("trigger_spec") or {}
    when = e.get("when_spec") or {}
    wins = [w for w in when.get("windows") or [] if isinstance(w, dict)]
    kind = (e.get("trigger_kind") or "").lower()
    if when.get("date"):            # a one-off on that date, at its (first) window
        kind = "once"
    elif not kind:                  # no trigger: the windows are the schedule
        kind = "window" if wins else "daily"
    tt = _AUTOMATION_TRIGGER.get(kind, "daily")
    every_s = spec.get("every_seconds")
    ec = e.get("entry_conditions") or {}
    xc = e.get("exit_conditions") or None
    dur_s = e.get("duration_s")
    tgt = e.get("target_id")
    out = {
        "name": e.get("name") or "(imported)",
        "enabled": bool(e.get("enabled")),
        "action": _map_automation_action(e.get("action"), e.get("params")),
        "trigger_type": tt,
        "fire_at": spec.get("time_of_day") or (wins[0].get("start") if wins else None) or "18:00",
        "interval_min": (spec.get("minutes") or spec.get("interval_min")
                         or (max(1, round(every_s / 60)) if isinstance(every_s, (int, float)) else 30)),
        "cron": spec.get("cron") or "0 3 * * *",
        "anchor": spec.get("anchor") or "",
        "duration_min": (int(round(dur_s / 60)) if isinstance(dur_s, (int, float))
                         else _window_len(wins[0]) if tt == "once" and wins else 90),
        "match": str(ec.get("match", "all")).lower(),
        "conditions": _map_conditions(ec.get("conditions")),
        "exit_match": str((xc or {}).get("match", "all")).lower(),
        "exit_conditions": _map_conditions((xc or {}).get("conditions")) if xc else [],
        "days": when.get("days") or [],
        "windows": when.get("windows") or [],
        "entry_hold_s": e.get("entry_hold_s") or 0,
        "priority": e.get("priority") or 0,
        "conflict": e.get("conflict") or "override",
        # gateway: a foreign "default"/gateway target → our default gateway ("")
        "gateway_id": "" if (e.get("target_type") != "gateway" or tgt in (None, "default")) else tgt,
        "ha_actions": [_map_automation_ha(h, devices) for h in (e.get("ha_actions") or [])
                       if isinstance(h, dict)],
        "start_date": when.get("date") or e.get("start_date"),
        "end_date": when.get("date") or e.get("end_date"),
    }
    return out


def _window_len(w: dict) -> int:
    """Minutes from a window's start to its end (past midnight wraps)."""
    s, e = _minutes(w.get("start", "")), _minutes(w.get("end", ""))
    if s is None or e is None:
        return 90
    return (e - s) if e > s else (e + 24 * 60 - s)


def _ha_instance_ids_in(entry: dict) -> set:
    """The HA instance ids an entry names: its service calls and ``ha:<id>:…`` sensors."""
    ids = {h.get("instance_id") for h in entry.get("ha_actions") or []
           if isinstance(h, dict) and h.get("ha_kind") == "service" and h.get("instance_id")}
    for sid in _sensor_ids_in(entry.get("conditions")) + _sensor_ids_in(entry.get("exit_conditions")):
        if sid.startswith("ha:") and sid.count(":") >= 2:
            ids.add(sid.split(":")[1])
    return ids


def _rebind_conditions(nodes, old: str, new: str) -> list:
    out = []
    for n in nodes or []:
        if isinstance(n, dict) and "conditions" in n:
            out.append({**n, "conditions": _rebind_conditions(n["conditions"], old, new)})
        elif isinstance(n, dict) and str(n.get("sensor") or "").startswith(f"ha:{old}:"):
            out.append({**n, "sensor": f"ha:{new}:" + n["sensor"][len(f"ha:{old}:"):]})
        else:
            out.append(n)
    return out


def _rebind_ha_instance(entry: dict, instances: list | None) -> dict:
    """Another bridge's HA instance id that this bridge doesn't have (the Modbus Bridge says
    ``local``) → this bridge's HA instance, when it has exactly one. With none or several
    the id is kept and :func:`validate_import` warns."""
    if not instances or len(instances) != 1:
        return entry
    ours = instances[0]
    for old in _ha_instance_ids_in(entry) - {ours}:
        entry = {**entry,
                 "conditions": _rebind_conditions(entry.get("conditions"), old, ours),
                 "exit_conditions": _rebind_conditions(entry.get("exit_conditions"), old, ours),
                 "ha_actions": [{**h, "instance_id": ours}
                                if isinstance(h, dict) and h.get("instance_id") == old else h
                                for h in entry.get("ha_actions") or []]}
    return entry


def import_entries(bundle_type: str | None, entries: list, devices: list | None = None,
                   instances: list | None = None) -> list:
    """Normalise a bundle's entries to OUR schema. Our own type (or none) passes through;
    the Modbus/other ``franklinwh-automations`` type is mapped field-by-field. Returns the
    entries ready for :func:`validate_import` / create."""
    if bundle_type == IMPORT_TYPE_AUTOMATIONS:
        out = [_map_automation_entry(e, devices) for e in (entries or []) if isinstance(e, dict)]
    else:
        out = list(entries or [])
    return [_rebind_ha_instance(e, instances) if isinstance(e, dict) else e for e in out]


# ── reverse: OUR schema → the Modbus bridge's franklinwh-automations bundle ────
_FORCE_ACTION_REV = {"charge": "force_charge", "discharge": "force_discharge",
                     "standby": "force_standby"}


def _to_automation_action(action) -> tuple:
    """Our action object → (action string, params) for franklinwh-automations."""
    a = action or {}
    kind = a.get("kind")
    if kind == "force":
        act = _FORCE_ACTION_REV.get((a.get("direction") or "").lower(), "none")
        params: dict = {}
        if (a.get("unit") or "pct") == "pct":
            params["power_pct"] = a.get("power")
        else:
            params["power_w"] = a.get("power")
        if a.get("target_soc"):
            params["target_soc"] = a.get("target_soc")
        return act, params
    if kind == "set_mode":
        return "set_mode", {"mode": a.get("mode")}
    if kind == "reserve_soc":
        return ("reserve_self" if a.get("mode") == "self" else "reserve_tou"), {"pct": a.get("soc")}
    if not kind:
        return "none", {}
    # local-only actions (smart_circuit / offgrid / notify) have no Modbus equivalent —
    # keep the kind + its params so nothing is silently dropped (the far side flags it).
    return kind, {k: v for k, v in a.items() if k != "kind"}


def _to_automation_conditions(nodes) -> list:
    out = []
    for n in nodes or []:
        if not isinstance(n, dict):
            continue
        if "conditions" in n or "match" in n:
            out.append({"match": str(n.get("match", "all")).upper(),
                        "conditions": _to_automation_conditions(n.get("conditions"))})
        else:
            leaf = {"sensor": n.get("sensor"), "op": n.get("op"), "value": n.get("value")}
            if "value2" in n:
                leaf["value2"] = n.get("value2")
            out.append(leaf)
    return out


def to_automations(entry: dict) -> dict:
    """One of OUR schedules → a ``franklinwh-automations`` entry (inverse of the import)."""
    act, params = _to_automation_action(entry.get("action"))
    tt = entry.get("trigger_type") or "daily"
    spec: dict = {}
    if tt in ("daily", "window", "weekly", "monthly", "once"):
        spec["time_of_day"] = entry.get("fire_at") or "18:00"
    if tt == "interval":
        spec["minutes"] = entry.get("interval_min") or 30
    if tt == "cron":
        spec["cron"] = entry.get("cron") or "0 3 * * *"
    xconds = entry.get("exit_conditions") or []
    dur = entry.get("duration_min")
    gid = entry.get("gateway_id")
    return {
        "name": entry.get("name") or "",
        "action": act, "params": params,
        "target_type": "gateway", "target_id": gid or "default",
        "enabled": bool(entry.get("enabled")),
        "trigger_kind": tt, "trigger_spec": spec,
        "when_spec": {"days": entry.get("days") or [], "windows": entry.get("windows") or []},
        "entry_conditions": {"match": str(entry.get("match", "all")).upper(),
                             "conditions": _to_automation_conditions(entry.get("conditions"))},
        "exit_conditions": ({"match": str(entry.get("exit_match", "all")).upper(),
                             "conditions": _to_automation_conditions(xconds)} if xconds else None),
        "duration_s": int(dur * 60) if isinstance(dur, (int, float)) else None,
        "entry_hold_s": entry.get("entry_hold_s") or 0,
        "priority": entry.get("priority") or 0,
        "conflict": entry.get("conflict") or "override",   # this bridge's default (#580)
        "ha_actions": entry.get("ha_actions") or [],
    }


def automations_export_warnings(entry: dict) -> list[str]:
    """What the ``franklinwh-automations`` export can't carry for one schedule (#580),
    so it is said rather than silently dropped."""
    lost = []
    if entry.get("months"):
        lost.append("months")
    if entry.get("day_of_month"):
        lost.append("day of month")
    if entry.get("start_date") or entry.get("end_date"):
        lost.append("start and end dates")
    if str(entry.get("gateway_scope") or "one").lower() == "all":
        lost.append("All gateways")
    if entry.get("restore_on_exit"):
        lost.append("restore the mode when the window ends")
    if entry_ask(entry):
        lost.append("the actionable notification's wait and buttons")
    return ([f"'{entry.get('name') or entry.get('id')}': the Modbus Bridge format has no "
             f"{', '.join(lost)}; not exported"] if lost else [])


def validate_spec(entry: dict) -> list[str]:
    """What makes a schedule unable to run as written, as readable errors. Empty = valid.

    Used on save and on import, so a schedule that would fire when the user expects nothing
    (or never fire when they expect it to) is refused up front rather than "fixed" (#198)."""
    errors: list[str] = []
    tt = entry.get("trigger_type") or "daily"
    if tt not in TRIGGER_TYPES:
        errors.append(f"unknown trigger_type '{tt}'")
    if tt == "weekly" and not entry.get("days"):
        errors.append("weekly needs at least one day of the week")
    if tt == "monthly" and not entry.get("day_of_month"):
        errors.append("monthly needs a day of the month")
    if tt == "once" and not entry.get("start_date"):
        errors.append("one-off needs a date")
    if tt == "window":
        wins = entry.get("windows") or []
        if not wins:
            errors.append("recurring windows needs at least one window")
        for i, w in enumerate(wins, 1):
            w = w if isinstance(w, dict) else {}
            s, e = _minutes(w.get("start", "")), _minutes(w.get("end", ""))
            if s is None or e is None:
                errors.append(f"window {i}: start and end must be HH:MM")
            elif s == e:
                errors.append(f"window {i}: start and end are the same time")
    # The rest of what the engine would otherwise discover only at run time (#202).
    if tt in ("daily", "weekly", "monthly", "once") and not _HHMM.match(str(entry.get("fire_at", ""))):
        errors.append(f"fire_at '{entry.get('fire_at')}' is not HH:MM")
    for k in ("duration_min", "entry_hold_s"):
        if not _is_int(entry.get(k, 0), lo=0):
            errors.append(f"{k} must be a whole number of 0 or more")
    if any(not _is_int(d, 0, 6) for d in entry.get("days") or []):
        errors.append("days must be 0 (Mon) to 6 (Sun)")
    if any(not _is_int(m, 1, 12) for m in entry.get("months") or []):
        errors.append("months must be 1 to 12")
    if entry.get("day_of_month") is not None and not _is_int(entry["day_of_month"], 1, 31):
        errors.append("day_of_month must be 1 to 31")
    dates = {}
    for dk in ("start_date", "end_date"):
        if entry.get(dk):
            try:
                dates[dk] = dt.date.fromisoformat(str(entry[dk]))
            except ValueError:
                errors.append(f"{dk} '{entry[dk]}' is not YYYY-MM-DD")
    if len(dates) == 2 and dates["end_date"] < dates["start_date"]:
        errors.append("end_date is before start_date")
    if tt == "interval":
        if not _is_int(entry.get("interval_min"), lo=1):
            errors.append("interval_min must be 1 or more")
        if entry.get("anchor") and not _HHMM.match(str(entry["anchor"])):
            errors.append(f"anchor '{entry['anchor']}' is not HH:MM")
    if tt == "cron":
        expr = str(entry.get("cron") or "").strip()
        if not cron_available():
            errors.append("custom cron needs the croniter package, which is not installed")
        else:
            from croniter import croniter
            if not expr or not croniter.is_valid(expr):
                errors.append(f"cron '{expr}' is not a valid cron expression")
    for label, key in (("condition", "conditions"), ("exit condition", "exit_conditions")):
        errors += _condition_errors(entry.get(key) or [], label)
    errors += _action_errors(entry.get("action") or {})
    errors += _ask_errors(entry_ask(entry))
    actionable = [h for h in entry.get("ha_actions") or []
                  if isinstance(h, dict) and h.get("actionable")]
    if len(actionable) > 1:
        errors.append("only one actionable notification per schedule: the run waits for "
                      "one answer")
    if any((h.get("when") or "fire") != "fire" for h in actionable):
        errors.append("an actionable notification goes on entry, before the action")
    errors += _ask_window_errors(entry)
    for i, ha in enumerate(entry.get("ha_actions") or [], 1):
        errors += [f"HA action {i}: {e}" for e in _ha_action_errors(ha)]
    return errors


_HHMM = re.compile(r"^([01]?\d|2[0-3]):[0-5]\d$")


def _is_int(v: Any, lo: int | None = None, hi: int | None = None) -> bool:
    if isinstance(v, bool) or not isinstance(v, int):
        return False
    return (lo is None or v >= lo) and (hi is None or v <= hi)


def _num(v: Any) -> float | None:
    return None if v in (None, "") else _coerce_number(v)


def _condition_errors(nodes: Any, label: str) -> list[str]:
    """A condition tree the evaluator can read: known operators, a sensor on every row,
    a second value for ``between``, a sensor to look up for a Lookup row."""
    if not isinstance(nodes, list):
        return [f"{label}s must be a list"]
    out: list[str] = []
    for n in nodes:
        if not isinstance(n, dict):
            out.append(f"{label} {n!r} is not an object")
        elif _is_tree(n):
            if str(n.get("match", MATCH_ALL)).lower() not in (MATCH_ALL, MATCH_ANY):
                out.append(f"{label} group match '{n.get('match')}' is not all or any")
            out += _condition_errors(n.get("conditions") or [], label)
        else:
            op = n.get("op", "==")
            if not n.get("sensor"):
                out.append(f"{label} has no sensor")
            if op not in OPERATORS:
                out.append(f"{label} operator '{op}' is not one of {', '.join(OPERATORS)}")
            if n.get("value_kind") == "sensor":
                if not n.get("value_sensor"):
                    out.append(f"{label} on {n.get('sensor')} looks up no sensor")
            elif op == "between" and n.get("value2") in (None, ""):
                out.append(f"{label} on {n.get('sensor')}: between needs two values")
    return out


def _action_errors(action: dict) -> list[str]:
    """The parameters each action needs, checked before it is saved rather than when it
    fails at run time (#202)."""
    if not isinstance(action, dict):
        return ["action must be an object"]
    kind = action.get("kind") or ""
    if not kind:
        return []
    if kind not in ACTIONS:
        return [f"unknown action '{kind}'"
                + (f" — {UNAVAILABLE[kind]}" if kind in UNAVAILABLE else "")]
    out: list[str] = []
    if kind == "set_mode" and not str(action.get("mode") or "").strip():
        out.append("set_mode needs a mode")
    if kind in ("smart_circuit", "offgrid"):
        try:
            on_value(action.get("on"))
        except ValueError as e:
            out.append(f"{kind}: {e}")
    if kind == "smart_circuit":
        c = _num(action.get("circuit"))
        if c is None or c < 1 or c != int(c):
            out.append("smart_circuit needs a circuit number")
    if kind == "force":
        direction = (action.get("direction") or "").lower()
        unit = (action.get("unit") or "pct").lower()
        if direction not in _FORCE_SLUG:
            out.append(f"force direction '{direction}' is not charge, discharge or standby")
        if unit not in ("pct", "w", "kw"):
            out.append(f"force unit '{unit}' is not pct, w or kw")
        if direction in ("charge", "discharge"):
            p = _num(action.get("power"))
            if p is None:
                out.append(f"force {direction} needs a power")
            elif p < 0 or (unit == "pct" and p > 100):
                out.append(f"force power {action.get('power')} is out of range")
    for k in ("target_soc", "soc"):
        v = _num(action.get(k))
        if action.get(k) not in (None, "") and (v is None or not 0 <= v <= 100):
            out.append(f"{k} must be 0 to 100")
    return out


def _run_window_min(entry: dict) -> int | None:
    """How long one run of ``entry`` stays open, in minutes; None when it has no time
    window ('always': its conditions are the window). A duration of 0 runs only in its
    start minute, so it counts as 1; a 'window' schedule is bounded by its shortest window."""
    tt = entry.get("trigger_type") or "daily"
    if tt == "always":
        return None
    if tt == "window":
        lens = [dur for _s, dur in _windows_for(entry)]
        return min(lens) if lens else None
    dur = entry.get("duration_min") or 0
    return dur if _is_int(dur, lo=1) else 1


#: An Actionable notification's own fields on its notify row (#576); its question is the
#: row's message, its title the row's title.
ACTIONABLE_KEYS = ("timeout_min", "if_no_reply", "choices", "send_to", "on_tap")


def entry_ask(entry: dict) -> dict:
    """The schedule's ask step, from its Actionable notify row (#576). A schedule saved
    before then may still carry it as ``ask`` until it is moved over. Empty = none."""
    for ha in entry.get("ha_actions") or []:
        if isinstance(ha, dict) and ha.get("actionable"):
            out = {"question": ha.get("message") or "",
                   **{k: ha[k] for k in ACTIONABLE_KEYS if k in ha}}
            if ha.get("title"):
                out["title"] = ha["title"]
            return out
    ask = entry.get("ask")
    return ask if isinstance(ask, dict) else {}


def normalize_spec(spec: dict) -> dict:
    """One notify path (#576): the Notify battery action becomes an On entry notify row,
    and an ``ask`` becomes the Actionable notify row. Already moved: unchanged."""
    spec = dict(spec)
    rows = [dict(h) if isinstance(h, dict) else h for h in spec.get("ha_actions") or []]
    action = spec.get("action")
    if isinstance(action, dict) and action.get("kind") == "notify":
        rows.append({"ha_kind": "notify", "device_id": action.get("device_id") or "",
                     "title": action.get("title") or "", "message": action.get("message") or "",
                     "when": "fire"})
        spec["action"] = {}
    ask = spec.pop("ask", None)
    if isinstance(ask, dict) and ask:          # sent as ``ask``: it is the Actionable row
        row = {"ha_kind": "notify", "when": "fire", "actionable": True,
               "title": ask.get("title") or "", "message": ask.get("question") or "",
               **{k: ask[k] for k in ACTIONABLE_KEYS if k in ask}}
        at = next((i for i, h in enumerate(rows) if isinstance(h, dict) and h.get("actionable")),
                  None)
        if at is None:
            rows.insert(0, row)
        else:
            rows[at] = {**{k: v for k, v in rows[at].items() if k == "guard"}, **row}
    spec["ha_actions"] = rows
    return spec


def migrate_notify_paths(store) -> int:
    """Move saved schedules to the one notify path (#576), once, at start-up. Returns how
    many changed."""
    n = 0
    for sid, spec in store.schedule_specs():
        if spec.get("ask") or (spec.get("action") or {}).get("kind") == "notify":
            store.update_schedule(sid, spec=normalize_spec(spec))
            n += 1
    return n


def _ask_window_errors(entry: dict) -> list[str]:
    """The Ask's wait must fit the schedule's window: a reply after the window closes
    never runs the action. Checked on save only, so saved schedules keep running."""
    ask = entry_ask(entry)
    if not ask or not _is_int(ask.get("timeout_min"), lo=1):
        return []
    win = _run_window_min(entry)
    if win is None or ask["timeout_min"] <= win:
        return []
    return [f"actionable notification: the wait ({ask['timeout_min']} min) is longer than the "
            f"schedule's window ({win} min); a reply after the window closes cannot run it"]


def _ask_errors(ask: Any) -> list[str]:
    """The Actionable notification (#576): empty means the schedule has none."""
    if not isinstance(ask, dict):
        return ["ask must be an object"]
    if not ask:
        return []
    out: list[str] = []
    if not str(ask.get("question") or "").strip():
        out.append("actionable notification needs a message")
    if not _is_int(ask.get("timeout_min"), lo=1):
        out.append("actionable notification: the wait must be 1 minute or more")
    if ask.get("if_no_reply") not in ("continue", "skip"):
        out.append("actionable notification: if no reply must be continue or skip")
    choices = ask.get("choices") or []
    if not isinstance(choices, list):
        return out + ["actionable notification: choices must be a list"]
    if choices and not 2 <= len(choices) <= ASK_MAX_CHOICES:
        out.append(f"actionable notification: give 2 to {ASK_MAX_CHOICES} choices")
    labels = []
    for i, c in enumerate(choices, 1):
        if not isinstance(c, dict):
            out.append(f"actionable notification: choice {i} must be an object")
            continue
        label = str(c.get("label") or "").strip()
        if not label:
            out.append(f"actionable notification: choice {i} needs a label")
        labels.append(label.casefold())
        if c.get("then") not in ("run", "skip"):
            out.append(f"actionable notification: choice {i} must run or skip the action")
    if len(set(labels)) < len(labels):
        out.append("actionable notification: each choice needs its own label")
    if sum(1 for c in choices if isinstance(c, dict) and c.get("reply")) > 1:
        out.append("actionable notification: only one choice can take a text reply")
    if "send_to" in ask:
        from . import notify_engine
        try:
            notify_engine.valid_target(ask["send_to"])
            # A role is a trigger's and an alert's Send to (#763); not a schedule's yet (#470).
            if ask["send_to"].get("type") == "role":
                raise ValueError("a role is not available for a schedule's notification")
        except ValueError as e:
            out.append(f"actionable notification: send to: {e}")
    return out


def _ha_action_errors(ha: Any) -> list[str]:
    if not isinstance(ha, dict):
        return ["is not an object"]
    out: list[str] = []
    if (ha.get("when") or "fire") not in ("fire", "exit", "both"):
        out.append(f"when '{ha.get('when')}' is not fire, exit or both")
    if ha.get("ha_kind") == "service":
        for k in ("instance_id", "domain", "service"):
            if not str(ha.get(k) or "").strip():
                out.append(f"service call needs {k}")
        data = ha.get("data")
        if isinstance(data, str) and data.strip():
            import json as _json
            try:
                _json.loads(data)
            except ValueError:
                out.append("data is not valid JSON")
    else:
        if not ha.get("device_id") and not [d for d in (ha.get("device_ids") or []) if d] \
                and not ha.get("actionable"):   # actionable: its Send to
            out.append("notify needs a device")
        from . import notify_links
        out += notify_links.on_tap_errors(ha.get("on_tap"))
    guard = ha.get("guard")
    if guard:
        nodes = [guard] if not (isinstance(guard, dict) and "conditions" in guard) \
            else guard.get("conditions") or []
        out += _condition_errors(nodes, "guard")
    return out


def known_sensor_ids() -> set[str]:
    """Every built-in sensor id the editor offers (HA entities are ``ha:…`` on top)."""
    return {i for group in (SENSORS, SOLAR_SENSORS, TARIFF_SENSORS, BILLING_WINDOW_SENSORS,
                            DEMAND_SENSORS, ENERGY_SENSORS, BONUS_SENSORS,
                            EXPORT_CHARGE_SENSORS, FIXED_SENSORS, SYSTEM_SENSORS,
                            CONST_SENSORS, DERIVED_SENSORS, ASK_SENSORS,
                            CIRCUIT_SENSORS, GENERATOR_SENSORS, V2L_SENSORS,
                            NET_SENSORS, HEALTH_SENSORS, DATETIME_SENSORS,
                            IDENTITY_SENSORS, SETTINGS_SENSORS, SCHEDULE_SENSORS,
                            CLOUD_SENSORS)
            for i, _ in group}


def _sensor_ids_in(nodes: Any) -> list[str]:
    out: list[str] = []
    for n in nodes if isinstance(nodes, list) else []:
        if isinstance(n, dict):
            if _is_tree(n):
                out += _sensor_ids_in(n.get("conditions") or [])
            else:
                out += [s for s in (n.get("sensor"), n.get("value_sensor")) if s]
    return out


def validate_import(entry: dict, *, gateway_ids: set, device_ids: set,
                    exposed_ha: set | None = None, instance_ids: set | None = None) -> dict:
    """Check one imported entry. Returns ``{name, ok, errors, warnings}`` — never
    raises, so a whole bundle is reported at once rather than failing on the first
    bad row."""
    errors: list[str] = []
    warnings: list[str] = []
    name = entry.get("name") or "(unnamed)"
    if not entry.get("name"):
        errors.append("missing name")

    at = entry.get("fire_at", "")
    if not re.match(r"^([01]?\d|2[0-3]):[0-5]\d$", str(at)):
        errors.append(f"fire_at '{at}' is not HH:MM")

    # validate_spec checks the dates again for every trigger; keep one message each.
    errors += [e for e in validate_spec(entry) if e not in errors and "fire_at" not in e]

    # A sensor this bridge does not know reads as missing, so its condition never passes.
    # Flagged, not refused: an HA entity can be exposed after the import (CND-02, CND-35).
    known = known_sensor_ids()
    for sid in dict.fromkeys(_sensor_ids_in(entry.get("conditions"))
                             + _sensor_ids_in(entry.get("exit_conditions"))):
        if sid.startswith("ha:"):
            if exposed_ha is not None and sid.split(":", 1)[1] not in exposed_ha:
                warnings.append(f"HA entity '{sid}' is not exposed — its conditions read "
                                f"as missing until it is")
        elif sid not in known:
            warnings.append(f"unknown sensor '{sid}' — its conditions will never pass")

    gid = entry.get("gateway_id")
    if gid and gid not in gateway_ids:
        warnings.append(f"gateway '{gid}' not found — will run on the gateway you import into")

    for ha in entry.get("ha_actions") or []:
        for did in dict.fromkeys([ha.get("device_id"), *(ha.get("device_ids") or [])]):   # #1129
            if did and did not in device_ids:
                warnings.append(f"notify device '{did}' not found — set it after import")
    if instance_ids is not None:
        for iid in sorted(_ha_instance_ids_in(entry) - set(instance_ids)):
            warnings.append(f"HA instance '{iid}' not found — its service calls are skipped "
                            f"and its HA conditions read as missing; choose the instance "
                            f"after import")
    send_to = entry_ask(entry).get("send_to") or {}
    for did in (send_to.get("ids") or []) if send_to.get("type") == "device" else []:
        if did not in device_ids:
            warnings.append(f"actionable notification device '{did}' not found — choose "
                            "it again after import")

    return {"name": name, "ok": not errors, "errors": errors, "warnings": warnings}


def _day_blocks(e: dict, now: dt.datetime) -> list[list[int]]:
    """Today's [start_min, end_min] slots of an interval or cron rule, as the engine opens
    them (``_interval_window`` / ``_cron_window``): one per slot, ``duration_min`` long
    (1 minute when 0). Capped at 288 so a 1-minute interval stays drawable."""
    tt = e.get("trigger_type")
    win = int(e.get("duration_min") or 0) or 1
    starts: list[int] = []
    if tt == "interval":
        iv = int(e.get("interval_min") or 0)
        if iv > 0:
            # Before the anchor the slots run on from yesterday's anchor, as the engine.
            anchor = _minutes(e.get("anchor", "")) or 0
            starts = [m for m in range((anchor - 24 * 60) % iv, anchor, iv)]
            starts += list(range(anchor, 24 * 60, iv))
    elif tt == "cron" and cron_available():
        try:
            from croniter import croniter
            expr = (e.get("cron") or "").strip()
            if croniter.is_valid(expr):
                midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
                it = croniter(expr, midnight - dt.timedelta(seconds=1))
                while len(starts) < 288:
                    nxt = it.get_next(dt.datetime)
                    if nxt.date() != midnight.date():
                        break
                    starts.append(nxt.hour * 60 + nxt.minute)
        except Exception:                                      # noqa: BLE001
            starts = []
    return [[s, min(24 * 60, s + win)] for s in starts[:288]]


def timeline_segments(entries: list[dict], now: dt.datetime,
                      gateway_id: str | None = None) -> dict[str, Any]:
    """A day's windows per ENABLED entry, as minutes-from-midnight, for the
    24-hour bar. Handles windows that wrap past midnight (end <= start).

    With ``gateway_id`` (#579), ``segments`` holds that gateway's own rules and ``site``
    the All gateways ones (``gateway_scope`` all), as the Modbus Bridge's Site row;
    without it, every rule is in ``segments``. Each segment has a unique ``key`` (one per
    window) and ``blocks``, its [start, end] slots: interval and cron rules have one per
    slot, and an always rule one for the whole day, ``conditional`` (it runs while its
    conditions hold)."""
    segments, site = [], []
    for e in entries:
        if not e.get("enabled"):
            continue
        scope_all = str(e.get("gateway_scope") or "one").lower() == "all"
        if gateway_id is not None and not scope_all and (e.get("gateway_id") or "") != gateway_id:
            continue
        if not _calendar_ok(e, now.date())[0]:      # not scheduled to run today
            continue
        tt = e.get("trigger_type") or "daily"
        base = {"schedule_id": e["id"], "name": e["name"], "trigger_type": tt,
                "action": (e.get("action") or {}).get("kind") or "notify-only",
                "gateway_id": e.get("gateway_id") or "",
                "scope": "all" if scope_all else "one"}
        out = site if (scope_all and gateway_id is not None) else segments
        if tt in ("interval", "cron"):
            blocks = _day_blocks(e, now)
            if blocks:
                out.append({**base, "key": f"{e['id']}#0", "start_min": blocks[0][0],
                            "end_min": blocks[-1][1], "wraps_midnight": False,
                            "blocks": blocks})
            continue
        if tt == "always":
            out.append({**base, "key": f"{e['id']}#0", "start_min": 0, "end_min": 24 * 60,
                        "wraps_midnight": False, "blocks": [[0, 24 * 60]],
                        "conditional": True})
            continue
        for i, (start, dur) in enumerate(_windows_for(e)):
            end = start + dur if dur > 0 else start
            wraps = dur > 0 and end > 24 * 60
            blocks = ([[start, 24 * 60], [0, end - 24 * 60]] if wraps
                      else [[start, max(end, start + 1)]])
            out.append({**base, "key": f"{e['id']}#{i}", "start_min": start,
                        "end_min": end % (24 * 60) if dur else start,
                        "wraps_midnight": wraps, "blocks": blocks})
    out = {"now_min": now.hour * 60 + now.minute, "segments": segments}
    if gateway_id is not None:
        out["site"] = site
    return out


#: grid.offgrid_reason text per client._off_grid_kind — the same source as the top-bar chip
#: and HA's Grid Status (#463). One copy, shared with the off-grid notification.
from .notify_engine import OFF_GRID_REASON as OFFGRID_REASON  # noqa: E402


#: History statuses the Timeline marks on a window (#1181): a person stepping in, or a
#: failure. "stopped" with nothing running is not an early end, so it is left out.
_MARK_KIND = {"stopped": "user", "paused": "user", "error": "fail"}


def timeline_marks(log_rows: list[dict], midnight: float,
                   gateway_id: str | None) -> dict[str, list[dict]]:
    """Today's stops, pauses and failures per schedule, for the Timeline (#1181):
    ``{schedule_id: [{"min", "kind", "status", "text"}]}``. ``min`` is minutes from the
    site's midnight; ``text`` says what happened and why, for the marker's tooltip.
    ``gateway_id`` None: every gateway's (the Site row)."""
    out: dict[str, list[dict]] = {}
    for ev in log_rows:
        kind = _MARK_KIND.get(ev.get("status") or "")
        if not kind or float(ev.get("ts") or 0) < midnight:
            continue
        res = str(ev.get("result") or "")
        if ev["status"] == "stopped" and res.startswith("no active dispatch"):
            continue
        if gateway_id is not None and ev.get("gateway_id") not in (None, "", gateway_id):
            continue
        m = round(max(0.0, min(1440.0, (float(ev["ts"]) - midnight) / 60.0)), 1)
        hh, mm = divmod(int(m), 60)
        out.setdefault(ev.get("schedule_id") or "", []).append(
            {"min": m, "kind": kind, "status": ev["status"],
             "text": f"{ev['status'].capitalize()} at {hh:02d}:{mm:02d}: {res}"})
    return out


def off_grid_since(prev: float | None, off_grid: Any, now_ts: float) -> float | None:
    """When the current off-grid period began, for ``grid.offgrid_min`` (#463).

    Starts at the first poll that reads off-grid and clears on the first that reads on-grid.
    A poll with no off-grid reading (None) keeps what was there. The bridge cannot see what
    happened before it started: after a restart while already off-grid, the period counts
    from the first poll that saw it, never from a guessed earlier time."""
    if off_grid is None:
        return prev
    if not off_grid:
        return None
    return prev if prev is not None else now_ts


def offgrid_min(state: dict, now_ts: float) -> int | None:
    """Whole minutes of the current off-grid period (see off_grid_since); None on grid or
    with no recorded start."""
    since = (state or {}).get("off_grid_since")
    if not (state or {}).get("off_grid") or since is None:
        return None
    return int(max(0.0, now_ts - float(since)) // 60)


def snapshot_from_state(state: dict, power: dict | None = None,
                        now_ts: float | None = None) -> dict[str, Any]:
    """Flatten the poller's last state into the ``sensor.id`` namespace that
    conditions and message variables both use — one vocabulary, not two."""
    st = dict(state or {})
    snap: dict[str, Any] = {
        "battery.soc_pct": st.get("soc"),
        "battery.power_w": st.get("battery_w"),
        "grid.power_w": st.get("grid_w"),
        "solar.power_w": st.get("solar_w"),
        "load.power_w": st.get("load_w"),
        "generator.power_w": st.get("generator_w"),
        "mode.name": st.get("mode"),
        # Run status BOTH ways, because a rule may reasonably want either: the number
        # for an exact machine test (`status.run_status == 8`), or the label for a
        # readable one (`status.run_status_desc == "Debug Mode"`) and for message
        # substitution. Same value, two spellings — never a third enum of our own.
        "status.run_status": st.get("run_status"),
        "status.run_status_desc": st.get("run_status_desc"),
        # Programme id. 9 means VPP; normal programmes use large arbitrary ids, so a
        # rule must test `== 9` and never `!= 9` to mean "no programme".
        "status.programme_id": st.get("programme_id"),
        "bridge.latency_ms": st.get("latency_ms"),
    }
    # The aGate's network (#944): the same read as the HA diagnostic entities, every
    # NET_EVERY_S; None until it has been read (never for a mock).
    for sid, key in NET_KEYS:
        snap[sid] = st.get(key)
    # grid.connected is derived from the off-grid state, not from grid power: 0 W is a
    # normal reading on grid, and `grid_w != 0` read it as disconnected (#206). No
    # off-grid reading is no reading (None), never a guess.
    og = st.get("off_grid")
    snap["grid.connected"] = None if og is None else int(not og)
    # Booleans as 1/0 so they compare with `== 1` like every other boolean sensor
    # here, rather than needing a separate true/false vocabulary in the editor.
    for key, src in (("status.vpp", "vpp"), ("status.off_grid", "off_grid"),
                     ("status.debug", "debug")):
        v = st.get(src)
        snap[key] = None if v is None else int(bool(v))
    # Why it is off-grid (#463): "user requested" (the aGate's simulated off-grid) or
    # "grid outage"; "unknown" while off-grid with no reason read; None on grid.
    snap["grid.offgrid_reason"] = (OFFGRID_REASON.get(st.get("off_grid_kind"), "unknown")
                                   if og else None)
    snap["grid.offgrid_min"] = offgrid_min(st, time.time() if now_ts is None else now_ts)
    # state IS the summary power block (poller sets last_state = summary['power']), so the daily
    # solar counter is here — available in the scheduler ENGINE tick too (where power is None).
    snap["solar.today_kwh"] = st.get("kwh_sun")   # actual PV generated today
    snap["generator.today_kwh"] = st.get("kwh_gen")   # generator energy today (#698)
    if power:
        snap["run_status"] = power.get("run_status")
    return snap


def _by_circuit(d: dict | None, n: int) -> Any:
    """``d[n]``; keys are ints from the poll and strings once they went through JSON."""
    d = d or {}
    return d.get(n, d.get(str(n)))


def device_snapshot(summary: dict | None, extras: dict | None = None) -> dict[str, Any]:
    """Smart circuits, V2L and the generator (#698): on/off and names from the poll's
    own 1409 read; watts, energy and the generator from the 60 s read (``extras``). Not
    read is no reading (None), never 0 or off."""
    s, ex = summary or {}, extras or {}
    meter, car, gen = ex.get("meter") or {}, ex.get("carsw") or {}, ex.get("generator") or {}
    snap: dict[str, Any] = {}
    for n in CIRCUIT_IDS:
        on = _by_circuit(s.get("circuits_on"), n)
        snap[f"circuit.{n}.on"] = None if on is None else int(bool(on))
        snap[f"circuit.{n}.name"] = str(_by_circuit(s.get("circuit_names"), n) or "").strip() or None
        snap[f"circuit.{n}.power_w"] = (_by_circuit(meter, n) or {}).get("watts")
        snap[f"circuit.{n}.today_kwh"] = _by_circuit(ex.get("today_kwh"), n)
    snap["circuit.count"] = ex.get("circuit_count")
    en = s.get("carsw_enabled")
    snap["v2l.enabled"] = None if en is None else int(bool(en))
    snap["v2l.power_w"] = car.get("watts")
    snap["v2l.export_kwh"] = car.get("export_lifetime_kwh")
    snap["v2l.import_kwh"] = car.get("import_lifetime_kwh")
    snap["generator.enabled"] = None if not gen else int(bool(gen.get("enabled")))
    snap["generator.state"] = gen.get("state") if gen else None
    snap["generator.state_desc"] = gen.get("state_name") if gen else None
    rated = gen.get("rated_power_w")
    snap["generator.rated_kw"] = round(rated / 1000, 2) if isinstance(rated, (int, float)) else None
    return snap


def _calibrate(store, loc: dict, fc: dict, gateway_id: str, now_ts: float) -> None:
    """Today's uncalibrated forecast and this gateway's measured solar so far, for the
    site's calibration (#713). The site's day comes from the forecast's UTC offset."""
    from . import solar_forecast
    off = int((fc or {}).get("utc_offset_seconds") or 0)
    day = dt.datetime.fromtimestamp(now_ts, dt.timezone(dt.timedelta(seconds=off))).date().isoformat()
    pred = next((d.get("raw_total_kwh", d.get("total_kwh")) for d in (fc or {}).get("days") or []
                 if d.get("date") == day), None)
    gw = _state.get_gateway(gateway_id)
    meas = ((getattr(gw, "last_summary", None) or {}).get("power") or {}).get("kwh_sun")
    solar_forecast.observe(store, solar_forecast.site_key(
        loc["latitude"], loc["longitude"], loc["pv_tilt"], loc["pv_azimuth"], loc["kwp"]),
        day=day, gateway_id=gateway_id, predicted_kwh=pred,
        measured_kwh=meas if isinstance(meas, (int, float)) else None)


def ha_sensor_id(instance_id: str, entity_id: str) -> str:
    """The scheduler id for an exposed HA entity: ``ha:<instance>:<entity>``.

    Same namespace the Modbus Bridge uses, so a condition can gate on a Home
    Assistant value exactly as it does on a local one.
    """
    return f"ha:{instance_id}:{entity_id}"


def _coerce(state: Any) -> Any:
    """HA states are strings. Compare numerically when they look numeric, and map
    on/off to 1/0 so a binary_sensor works in a `== 1` condition. ``unavailable``,
    ``unknown`` and an empty state are NO reading (None), never 0: a 0 made
    ``price < 10`` true while the sensor was down and fired a force (#167)."""
    if state is None:
        return None
    if isinstance(state, str):
        low = state.strip().lower()
        if low in ("", "unavailable", "unknown", "none"):
            return None
        if low in ("on", "true", "open", "home"):
            return 1
        if low in ("off", "false", "closed", "away"):
            return 0
        try:
            return float(state)
        except ValueError:
            return state
    return state


def ha_snapshot(store) -> dict[str, Any]:
    """Live values for the EXPOSED HA entities, keyed ha:<instance>:<entity>.

    Only exposed entities are read — a scheduler that pulled all 3,949 every tick
    would hammer Home Assistant. Missing/unreachable ones, and ones whose state is
    unavailable or unknown, are simply absent; an absent sensor counts as False in evaluate().
    """
    exposed = store.ha_exposed_ids()
    if not exposed:
        return {}
    want = {e.split(":", 1)[0]: set() for e in exposed}
    for e in exposed:
        inst, eid = e.split(":", 1)
        want.setdefault(inst, set()).add(eid)
    out: dict[str, Any] = {}
    for inst in store.ha_instances():
        if not inst.get("enabled") or inst["id"] not in want:
            continue
        try:
            for st in ha_instances.states(inst["base_url"], inst.get("token")):
                eid = st.get("entity_id", "")
                if eid in want[inst["id"]]:
                    v = _coerce(st.get("state"))
                    if v is not None:          # no reading → absent → its conditions are False
                        out[ha_sensor_id(inst["id"], eid)] = v
        except Exception:                                       # noqa: BLE001
            continue
    return out


def ha_sensor_options(store) -> list[dict[str, Any]]:
    """Exposed HA entities as scheduler sensor options, grouped by instance —
    the picker the Modbus Bridge shows under 'HA Live: …'. Each row names its instance
    and the entity's domain, for the picker's Source and Kind chips."""
    exposed = store.ha_exposed_ids()
    if not exposed:
        return []
    names = {i["id"]: i["name"] for i in store.ha_instances()}
    out = []
    for e in sorted(exposed):
        inst, eid = e.split(":", 1)
        out.append({"id": ha_sensor_id(inst, eid),
                    "label": f"{names.get(inst, inst)}: {eid}",
                    "group": names.get(inst, inst),
                    "instance_id": inst, "domain": eid.split(".", 1)[0]})
    return out


SENSORS = [
    ("battery.soc_pct", "Battery SoC (%)"),
    ("battery.power_w", "Battery power (W)"),
    ("grid.power_w", "Grid power (W)"),
    ("grid.connected", "Grid connected"),
    ("grid.offgrid_reason", "Off-grid reason (text: \"user requested\", \"grid outage\", "
                            "\"unknown\")"),
    ("grid.offgrid_min", "Off-grid for (minutes; counted from the first poll that saw it "
                         "after a bridge restart)"),
    ("solar.power_w", "Solar power (W)"),
    ("load.power_w", "Home load (W)"),
    ("generator.power_w", "Generator power (W)"),
    ("mode.name", "Operating mode"),
    ("status.run_status", "Run status (number: 0 Standby, 1 Charging, 2 Discharging, "
                          "5-7 off-grid, 8 Debug, 9 VPP)"),
    ("status.run_status_desc", "Run status (text: \"Discharging\", \"Debug Mode\", …)"),
    ("status.vpp", "Under external control / VPP mode"),
    ("status.off_grid", "Off-grid (islanded)"),
    ("status.debug", "Debug Mode — FranklinWH remote support session"),
    ("status.programme_id", "Programme id (9 = VPP; others are arbitrary ids)"),
    ("bridge.latency_ms", "Round-trip latency (ms)"),
]

#: Weather + solar-forecast sensors (Open-Meteo), a separate group in the picker.
SOLAR_SENSORS = [
    ("weather.temp_c", "Weather: temperature (°C)"),
    ("weather.condition", "Weather: condition"),
    ("solar_forecast.today_kwh", "Solar forecast: today (kWh)"),
    ("solar_forecast.today_peak_kw", "Solar forecast: today peak (kW)"),
    ("solar_forecast.remaining_kwh", "Solar forecast: remaining today (kWh)"),
    ("solar_forecast.tomorrow_kwh", "Solar forecast: tomorrow (kWh)"),
    ("solar.today_kwh", "Solar generated today, actual (kWh)"),
]

#: The aGate's network (#944), from the poller's network read (every 10 min): the same
#: values as the Home Assistant diagnostic entities. A separate "Network" group.
NET_KEYS = [
    ("net.in_use", "net_in_use"), ("net.cloud_via", "net_cloud_via"),
    ("net.wifi", "net_if_wifi"), ("net.4g", "net_if_4g"),
    ("net.eth0", "net_if_eth0"), ("net.eth1", "net_if_eth1"),
    ("net.wifi_signal", "net_wifi_signal"), ("net.4g_signal", "net_4g_signal"),
    ("net.cloud", "net_cloud"),
]
NET_SENSORS = [
    ("net.in_use", "Network: link in use (Wi-Fi, Ethernet, 4G; read every 10 min)"),
    ("net.cloud_via", "Network: link to the FranklinWH cloud (read every 10 min)"),
    ("net.wifi", "Network: Wi-Fi (Active, Available, Off, Down; read every 10 min)"),
    ("net.4g", "Network: 4G (Active, Available, Off, Down; read every 10 min)"),
    ("net.eth0", "Network: Ethernet 0 (Active, Available, Off, Down; read every 10 min)"),
    ("net.eth1", "Network: Ethernet 1 (Active, Available, Off, Down; read every 10 min)"),
    ("net.wifi_signal", "Network: Wi-Fi signal (%; read every 10 min)"),
    ("net.4g_signal", "Network: 4G signal (read every 10 min)"),
    ("net.cloud", "Network: FranklinWH cloud (Connected, Not connected; read every 10 min)"),
    ("net.on_4g_min", "Network: minutes on 4G so far (0 when not on 4G)"),
]

#: The bridge, the gateway link and alerts (#944). A separate "Bridge & health" group.
HEALTH_SENSORS = [
    ("bridge.uptime_min", "Bridge: minutes since it started (every poll)"),
    ("gateway.online", "Gateway: answers polls (1/0; every poll)"),
    ("gateway.last_poll_age_s", "Gateway: seconds since the last good poll (every poll)"),
    ("alerts.open", "Alerts: open for this gateway (every poll)"),
    ("alerts.critical", "Alerts: open critical alerts for this gateway (every poll)"),
    ("health.status", "Health: the latest daily health report (ok, warning, critical)"),
    ("cloud.connected", "Cloud: signed in to the FranklinWH cloud (1/0)"),
    ("cloud.last_update", "Cloud: last good read of the FranklinWH cloud (HH:MM today, "
                          "Yesterday HH:MM, else D Mon HH:MM; the gateway's clock)"),
    ("cloud.age_min", "Cloud: minutes since the last good read of the FranklinWH cloud"),
    ("modbus.status", "Modbus client (this bridge): Connected, Paused, Off, Error (text)"),
    ("modbus.last_update", "Modbus client (this bridge): last good read (HH:MM today, "
                           "Yesterday HH:MM, else D Mon HH:MM; the gateway's clock)"),
    ("modbus.age_min", "Modbus client (this bridge): minutes since the last good read"),
    ("alert.grid_charge_self", "Alerts: battery charging from the grid in Self-Consumption "
                               "is open (1/0)"),
]

#: Storm Hedge and the FranklinWH app's messages (#1047), per gateway, read with each cloud
#: status check. A separate "FranklinWH cloud" group.
CLOUD_SENSORS = [
    ("storm.active", "Storm Hedge: active (1/0; from the FranklinWH cloud)"),
    ("app_message.last", "App message: title of the last FranklinWH app message (text; "
                         "from the FranklinWH cloud)"),
    ("app_message.last_time", "App message: time of the last FranklinWH app message (HH:MM "
                              "today, Yesterday HH:MM, else D Mon HH:MM; from the "
                              "FranklinWH cloud)"),
    ("app_message.age_min", "App message: minutes since the last FranklinWH app message "
                            "(from the FranklinWH cloud)"),
    ("app_messages.new", "App messages: new since the bridge started (from the FranklinWH "
                         "cloud)"),
]

#: Who and what this is: the gateway, its site, the bridge, the aGate's firmware and its
#: aPowers. A separate "Identity" group. Every value is one the bridge already holds.
IDENTITY_SENSORS = [
    ("gateway.label", "Gateway: name, as in the gateway picker (text)"),
    ("gateway.serial", "Gateway: aGate serial (text)"),
    ("gateway.serial_short", "Gateway: last 4 characters of the aGate serial (text)"),
    ("site.name", "Site: name (text)"),
    ("bridge.name", "Bridge: name (text)"),
    ("bridge.version", "Bridge: version (text)"),
    ("agate.firmware", "aGate: firmware (text)"),
    ("apower.count", "aPower: units the aGate reports"),
]
#: What the gateway is set to now, in the "Gateway" group.
SETTINGS_SENSORS = [
    ("reserve.soc_pct", "Reserve SoC for the current mode (%)"),
    ("vpp.programme", "VPP programme name (text; from the FranklinWH cloud)"),
]
#: The schedule that sends the message: from its entry, for messages only (conditions
#: are evaluated before a run exists). A "This schedule" group. ``ask.answer`` already
#: is the reply to an Ask, so there is no schedule.answer.
SCHEDULE_SENSORS = [
    ("schedule.name", "Schedule: name (text)"),
    ("schedule.started_at", "Schedule: started at (HH:MM, the gateway's clock)"),
    ("schedule.ends_at", "Schedule: ends at (HH:MM; none for Always)"),
    ("schedule.reason", "Schedule: why it started (the entry conditions that held)"),
]
#: Text values: the condition picker offers them no numeric operator.
TEXT_VALUES: frozenset[str] = frozenset(
    {i for i, _ in IDENTITY_SENSORS if i != "apower.count"}
    | {"vpp.programme"} | {i for i, _ in SCHEDULE_SENSORS}
    | {"app_message.last", "app_message.last_time", "modbus.status", "modbus.last_update",
       "cloud.last_update"})
#: The operators that compare numbers (or times), not offered for a text value.
NUMERIC_OPERATORS: tuple[str, ...] = ("<", "<=", ">", ">=", "between")


def identity_snapshot(store, gateway_id: str | None) -> dict[str, Any]:
    """The Identity values, the reserve, the VPP programme and the cloud sign-in. Never
    raises; a value the bridge doesn't hold is None (no value)."""
    from . import __version__, notify, system_view
    out: dict[str, Any] = {k: None for k, _ in IDENTITY_SENSORS + SETTINGS_SENSORS}
    out["bridge.name"] = notify.BRAND
    out["bridge.version"] = __version__
    gw = _state.get_gateway(gateway_id) if gateway_id else None
    if gw is not None:
        # The gateway picker's own fallback (the roster's label).
        try:
            out["gateway.label"] = (getattr(gw, "label", "") or getattr(gw, "configured_host", "")
                                    or getattr(gw, "id", None) or None)
            serial = str(getattr(gw, "serial", None) or "").strip()
            out["gateway.serial"] = serial or None
            out["gateway.serial_short"] = serial[-4:] or None
            summ = getattr(gw, "last_summary", None) or {}
            out["agate.firmware"] = ((summ.get("firmware") or {}).get("IBG_VER")
                                     or getattr(gw, "firmware", None) or None)
            out["apower.count"] = system_view._count(summ)
            out["reserve.soc_pct"] = system_view._reserve(summ)
            out["vpp.programme"] = getattr(gw, "cloud_programme", None) or None
        except Exception:  # noqa: BLE001
            pass
    try:
        from . import site_location
        site = site_location.site_of_gateway(store, gateway_id)
        out["site.name"] = (site or {}).get("name") or None
    except Exception:  # noqa: BLE001
        pass
    return out

#: Health report level → the value ``health.status`` reads.
_HEALTH_LEVEL = {"green": "ok", "amber": "warning", "red": "critical"}


def net_health_snapshot(store, gateway_id: str | None, now_ts: float,
                        net_read: bool) -> dict[str, Any]:
    """``net.on_4g_min`` and the ``bridge.* gateway.* alerts.* health.*`` values (#944).
    Never raises: a value it can't work out is None, which a condition reads as no value."""
    out: dict[str, Any] = {k: None for k, _ in HEALTH_SENSORS}
    out["net.on_4g_min"] = None
    try:
        from . import troubleshoot
        since = troubleshoot.on_4g_since(gateway_id or "")
        if since is not None:
            out["net.on_4g_min"] = max(0, int((now_ts - since) // 60))
        elif net_read:
            out["net.on_4g_min"] = 0
    except Exception:  # noqa: BLE001
        pass
    out["bridge.uptime_min"] = max(0, int((time.time() - _state.STARTED_AT) // 60))
    try:
        from . import providers
        # Signed in, as Settings → Capabilities has it; None until the login is checked.
        out["cloud.connected"] = {"valid": 1, "unconfigured": 0, "invalid": 0,
                                  "locked": 0}.get(providers.cloud_auth_status().get("state"))
    except Exception:  # noqa: BLE001
        pass
    gw = _state.get_gateway(gateway_id) if gateway_id else None
    if gw is not None:
        out["gateway.online"] = {"up": 1, "down": 0}.get(getattr(gw, "link_state", ""))
        ts = getattr(gw, "state_ts", 0.0) or 0.0
        out["gateway.last_poll_age_s"] = max(0, int(now_ts - ts)) if ts else None
    if store is not None:
        try:
            rows = store.alerts(open_only=True, gateway_id=gateway_id or "", limit=500)
            out["alerts.open"] = len(rows)
            out["alerts.critical"] = sum(1 for r in rows if r.get("severity") == "critical")
        except Exception:  # noqa: BLE001
            pass
        try:
            rep = store.latest_health_report("daily")
            out["health.status"] = _HEALTH_LEVEL.get((rep or {}).get("level"))
        except Exception:  # noqa: BLE001
            pass
    return out


def _when_text(when: dt.datetime | None, now: dt.datetime) -> str | None:
    """An event's time for a message: ``HH:MM`` today on ``now``'s clock (the gateway's),
    ``Yesterday HH:MM`` yesterday, else ``D Mon HH:MM`` (``3 Dec 14:05``)."""
    if when is None:
        return None
    local = when.astimezone(now.tzinfo or dt.timezone.utc)
    hhmm = local.strftime("%H:%M")
    days = (now.date() - local.date()).days
    if days == 0:
        return hhmm
    if days == 1:
        return f"Yesterday {hhmm}"
    return f"{local.day} {local.strftime('%b')} {hhmm}"


def _ts_when(ts: float | None, now: dt.datetime) -> dt.datetime | None:
    if ts is None:
        return None
    return dt.datetime.fromtimestamp(float(ts), now.tzinfo or dt.timezone.utc)


def _age_min(when: dt.datetime | None, now: dt.datetime) -> int | None:
    """Whole minutes from ``when`` to ``now`` (real elapsed time, so DST-safe); 0 for a
    time ahead of now; None without one."""
    if when is None:
        return None
    return max(0, int((now.timestamp() - when.timestamp()) // 60))


def cloud_link_snapshot(settings, store, gateway_id: str | None,
                        now: dt.datetime) -> dict[str, Any]:
    """The "FranklinWH cloud" values (Storm Hedge, the app's messages), the
    GRID_CHARGE_SELF_CONSUMPTION alert, and the bridge's links as the Cloud API and Modbus
    Client entities have them (#1051's helpers). Never raises: a value it can't work out
    is None."""
    out: dict[str, Any] = {k: None for k, _ in CLOUD_SENSORS}
    out.update({"cloud.last_update": None, "cloud.age_min": None, "modbus.status": None,
                "modbus.last_update": None, "modbus.age_min": None,
                "alert.grid_charge_self": None})
    try:
        from . import cloud_status
        ok_ts = (cloud_status.api_state(settings, now=now.timestamp())[1] if settings
                 else cloud_status.LAST_OK_TS)
        when = _ts_when(ok_ts, now)
        out["cloud.last_update"], out["cloud.age_min"] = (_when_text(when, now),
                                                          _age_min(when, now))
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import battery_control
        mb, mb_ts = battery_control.ha_client_status()
        when = _ts_when(mb_ts, now)
        out["modbus.status"] = mb
        out["modbus.last_update"], out["modbus.age_min"] = (_when_text(when, now),
                                                            _age_min(when, now))
    except Exception:  # noqa: BLE001
        pass
    gw = _state.get_gateway(gateway_id) if gateway_id else None
    try:
        from . import cloud_messages
        storm = cloud_messages.storm_now(gw, now.timestamp())
        out["storm.active"] = None if storm is None else int(storm)
        out["app_messages.new"] = cloud_messages.new_since_start(gateway_id or "")
    except Exception:  # noqa: BLE001
        pass
    if store is not None and gateway_id:
        try:
            last = (store.cloud_messages(gateway_id, limit=1) or [None])[0] or {}
            out["app_message.last"] = last.get("title") or None
            when = _ts_when(last.get("ts"), now)
            # The text as is when it doesn't parse.
            out["app_message.last_time"] = (_when_text(when, now) if when is not None
                                            else (last.get("time") or None))
            out["app_message.age_min"] = _age_min(when, now)
        except Exception:  # noqa: BLE001
            pass
        try:
            from . import grid_charge_watch
            rows = store.alerts(open_only=True, gateway_id=gateway_id, limit=500)
            out["alert.grid_charge_self"] = int(any(
                r.get("code") == grid_charge_watch.CODE and not r.get("resolved_ts")
                for r in rows))
        except Exception:  # noqa: BLE001
            pass
    return out


#: User-defined automation constants (SoC parameters) — a separate "Automation
#: Constants" group in the picker. Values live in the metrics store (see constants.py).
CONST_SENSORS = [
    ("const.min_discharge_soc", "Const: min discharge SoC (%)"),
    ("const.max_charge_soc", "Const: max charge SoC (%)"),
    ("const.demand_charge_min_soc", "Const: demand-charge min SoC (%)"),
    ("const.default_operating_mode", "Const: default operating mode"),
]


def const_snapshot(store) -> dict[str, Any]:
    """const.* values for the gate snapshot (empty/defaults when unset)."""
    try:
        from . import constants
        return constants.snapshot(store)
    except Exception:                                           # noqa: BLE001
        return {}


#: Date and time on the site's clock (#958) — a "Date & time" group in both pickers. One
#: site time zone per bridge: every gateway is taken to share it.
DATETIME_SENSORS = [
    ("time.hhmm", "Time (HH:MM)"),
    ("time.hour", "Hour (0–23)"),
    ("date.weekday", "Weekday (1 Mon … 7 Sun)"),
    ("date.weekday_name", "Weekday name (Mon … Sun)"),
    ("date.day", "Day of the month"),
    ("date.month", "Month (1–12)"),
    ("date.month_name", "Month name (Jan … Dec)"),
    ("date.month_full", "Month name in full (January … December)"),
    ("date.year", "Year"),
    ("date.iso", "Date (YYYY-MM-DD)"),
    ("date.season", "Season (by hemisphere)"),
    ("site.tz", "Site time zone"),
    ("site.utc_offset", "Site UTC offset (follows DST)"),
]
#: Where a date/time value is offered: only in conditions, or only in messages; the
#: rest in both.
DATETIME_USE = {
    "time.hour": "condition", "date.weekday": "condition", "date.month": "condition",
    "date.month_name": "message", "date.month_full": "message", "date.year": "message", "date.iso": "message",
    "site.utc_offset": "message",
}
_SEASONS = ("winter", "spring", "summer", "autumn")       # meteorological, north


def site_zone(store, gateway_id=None) -> ZoneInfo | None:
    """The site time zone, as Billing resolves it (meter → site → setup); None if unset."""
    try:
        from . import billing_page
        return billing_page._zone(store, {}, _meter_for_gateway(store, gateway_id) or {})
    except Exception:                                           # noqa: BLE001
        return None


def datetime_snapshot(settings, store, gateway_id, now: dt.datetime) -> dict[str, Any]:
    """time.* / date.* / site.* on the site's clock (UTC when no zone is set). The season
    is meteorological, by hemisphere from the site's latitude; None without one."""
    zone = site_zone(store, gateway_id)
    local = now.astimezone(zone or dt.timezone.utc)
    try:
        from . import site_location
        lat = site_location.values(settings, store,
                                   site_location.site_of_gateway(store, gateway_id)).get("latitude")
    except Exception:                                           # noqa: BLE001
        lat = None
    season = None
    if lat is not None:
        season = _SEASONS[(local.month % 12 // 3 + (2 if float(lat) < 0 else 0)) % 4]
    off = int(local.utcoffset().total_seconds() // 60)
    return {
        "time.hhmm": local.strftime("%H:%M"), "time.hour": local.hour,
        "date.weekday": local.isoweekday(), "date.weekday_name": local.strftime("%a"),
        "date.day": local.day, "date.month": local.month, "date.month_name": local.strftime("%b"),
        "date.month_full": local.strftime("%B"),
        "date.year": local.year, "date.iso": local.date().isoformat(), "date.season": season,
        "site.tz": zone.key if zone else "UTC",
        "site.utc_offset": f"{'-' if off < 0 else '+'}{abs(off) // 60:02d}:{abs(off) % 60:02d}",
    }


def ratings_snapshot(host: str | None) -> dict[str, Any]:
    """Battery max charge/discharge (W) from Modbus SunSpec 702, cached ~1 h. Empty
    when Modbus is disabled/unreachable — the at-max-rate ETA then falls back to the
    battery_max_power_kw constant. Only Modbus can read the model-correct rating."""
    if not host:
        return {}
    try:
        from . import battery_control
        chg, dis = battery_control.cached_ratings(host)
        out: dict[str, Any] = {}
        if chg is not None:
            out["ratings.max_charge_w"] = chg
        if dis is not None:
            out["ratings.max_discharge_w"] = dis
        return out
    except Exception:                                           # noqa: BLE001
        return {}


#: Derived battery sensors — computed from live points + user constants (capacity +
#: SoC targets), so a schedule can gate on stored energy / headroom / ETA without the
#: user doing the arithmetic. All fail-closed (None) when an input is missing. Ported
#: from the Modbus bridge. A separate "Derived Battery" group in the picker.
DERIVED_SENSORS = [
    ("battery.status", "Battery state (charging / discharging / standby)"),
    ("battery.capacity_kwh", "Battery capacity (kWh)"),
    ("battery.stored_kwh", "Battery stored energy (kWh)"),
    ("battery.remaining_kwh", "Battery headroom to full (kWh)"),
    ("battery.time_to_charge_now_min", "ETA to max-charge SoC at current rate (min)"),
    ("battery.time_to_discharge_now_min", "ETA to min-discharge SoC at current rate (min)"),
    ("battery.time_to_charge_min", "ETA to max-charge SoC at max rate (min)"),
    ("battery.time_to_discharge_min", "ETA to min-discharge SoC at max rate (min)"),
    ("solar_forecast.day_pct", "Solar tracker: % of today's forecast reached"),
    ("solar_forecast.vs_expected_pct", "Solar tracker: % vs forecast-to-now (>100 ahead, <100 behind)"),
]


def _dnum(snap: dict, k: str) -> float | None:
    v = snap.get(k)
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _eta_now_min(cap, stored, target_soc, signed_w, *, charging: bool) -> float | None:
    """Minutes to reach target_soc at the CURRENT battery power. signed_w < 0 is
    charging, > 0 is discharging (local convention). None when not moving toward the
    target (idle / wrong direction), 0.0 when already at/past it."""
    if cap is None or stored is None or target_soc is None or signed_w is None:
        return None
    target_kwh = cap * target_soc / 100.0
    if charging:
        rate_kw = -signed_w / 1000.0
        delta = target_kwh - stored
    else:
        rate_kw = signed_w / 1000.0
        delta = stored - target_kwh
    if rate_kw <= 0:
        return None
    if delta <= 0:
        return 0.0
    return round(delta / rate_kw * 60.0, 1)


def _eta_min(cap, stored, target_soc, rate_w, *, charging: bool) -> float | None:
    """Best-case minutes to reach target_soc at a constant rate_w (the max rate)."""
    if cap is None or stored is None or target_soc is None or not rate_w:
        return None
    target_kwh = cap * target_soc / 100.0
    delta = (target_kwh - stored) if charging else (stored - target_kwh)
    if delta <= 0:
        return 0.0
    return round(delta / (rate_w / 1000.0) * 60.0, 1)


def derived_snapshot(snap: dict) -> dict[str, Any]:
    """battery.* derived fields from an already-built snapshot (needs battery.soc_pct,
    battery.power_w, and the const.* capacity + SoC targets already merged in)."""
    soc = _dnum(snap, "battery.soc_pct")
    pw = _dnum(snap, "battery.power_w")                 # signed: <0 charging, >0 discharging
    cap = _dnum(snap, "const.battery_capacity_kwh")
    cap = cap if (cap and cap > 0) else None
    stored = round(cap * soc / 100.0, 2) if (cap is not None and soc is not None) else None
    out: dict[str, Any] = {
        "battery.capacity_kwh": cap,
        "battery.stored_kwh": stored,
        "battery.remaining_kwh": (round(cap - stored, 2) if (cap is not None and stored is not None) else None),
        "battery.time_to_charge_now_min": _eta_now_min(
            cap, stored, _dnum(snap, "const.max_charge_soc"), pw, charging=True),
        "battery.time_to_discharge_now_min": _eta_now_min(
            cap, stored, _dnum(snap, "const.min_discharge_soc"), pw, charging=False),
    }
    # "at max rate" ETAs — Modbus 702 rate if available, else the battery_max_power_kw
    # constant (kW → W). Direction-correct (separate charge/discharge when Modbus gives both).
    fb = _dnum(snap, "const.battery_max_power_kw")
    fb_w = fb * 1000.0 if (fb and fb > 0) else None
    max_ch = _dnum(snap, "ratings.max_charge_w") or fb_w
    max_dis = _dnum(snap, "ratings.max_discharge_w") or fb_w
    out["battery.time_to_charge_min"] = _eta_min(
        cap, stored, _dnum(snap, "const.max_charge_soc"), max_ch, charging=True)
    out["battery.time_to_discharge_min"] = _eta_min(
        cap, stored, _dnum(snap, "const.min_discharge_soc"), max_dis, charging=False)
    if pw is not None:
        out["battery.status"] = "charging" if pw < 0 else "discharging" if pw > 0 else "standby"
    # Solar tracker: actual PV today vs the Open-Meteo forecast (both already in the snapshot).
    actual = _dnum(snap, "solar.today_kwh")
    fc_today = _dnum(snap, "solar_forecast.today_kwh")
    fc_remaining = _dnum(snap, "solar_forecast.remaining_kwh")
    if actual is not None and fc_today and fc_today > 0:
        out["solar_forecast.day_pct"] = round(actual / fc_today * 100, 1)
    expected = (fc_today - fc_remaining) if (fc_today is not None and fc_remaining is not None) else None
    if actual is not None and expected and expected > 0:
        out["solar_forecast.vs_expected_pct"] = round(actual / expected * 100, 1)
    return out


def site_nem_region(store, gateway_id) -> str | None:
    """The NEM region of the gateway's site (Sites & Meters → Region, #582), or None."""
    try:
        from . import aemo_nem
        meter = _meter_for_gateway(store, gateway_id) or {}
        site = store.site(meter["site_id"]) if meter.get("site_id") else None
        return aemo_nem.region_for((site or {}).get("region"))
    except Exception:                                          # noqa: BLE001
        return None


def nem_snapshot(settings, store=None, gateway_id=None) -> dict[str, Any]:
    """Wholesale spot sensor from the AEMO NEM built-in — {tariff.spot_price} in c/kWh when
    the price signal is AEMO NEM (``nem_region`` set). The region is the gateway's site's
    (#582), else the saved one. Cached in aemo_nem (~4min); empty otherwise or on fetch
    failure."""
    region = getattr(settings, "nem_region", "") or ""
    if not region:
        return {}
    region = (site_nem_region(store, gateway_id) if store is not None else None) or region
    try:
        from . import aemo_nem
        sp = aemo_nem.spot_price(region)
        return {"tariff.spot_price": sp.get("price_c_kwh")} if sp else {}
    except Exception:                                          # noqa: BLE001
        return {}


def solar_snapshot(settings, store=None, gateway_id: str | None = None, *, tick: bool = False,
                   now_ts: float | None = None) -> dict[str, Any]:
    """Weather/solar-forecast values for the gate snapshot, for the gateway's site (#675).
    Empty when the site's location is not configured or the fetch fails; cached ~15min,
    so cheap to call per tick. ``tick``: the scheduler's own tick, which also feeds the
    forecast's calibration with the gateway's solar today (#713)."""
    try:
        from . import site_location, solar_forecast
        loc = site_location.for_gateway(settings, store, gateway_id)
        if not site_location.configured(loc) or not loc["kwp"]:
            return {}
        fc = solar_forecast.forecast(loc["latitude"], loc["longitude"], kwp=loc["kwp"],
                                     tilt=loc["pv_tilt"], azimuth=loc["pv_azimuth"], store=store)
        if tick and gateway_id:
            _calibrate(store, loc, fc, gateway_id, time.time() if now_ts is None else now_ts)
        return solar_forecast.sensors(fc)
    except Exception:                                           # noqa: BLE001
        return {}


#: Tariff + utility sensors — the meter's rate plan (rate_model) + its utility's
#: export/charge permissions. A separate "Tariff & Utility" group in the picker.
def _ha_price_to_c_kwh(state_obj) -> float | None:
    """Coerce an HA price entity's state to c/kWh. Auto-detects dollars: a
    ``$/kWh`` unit (e.g. 0.28) is scaled x100 to cents; a ``c/kWh`` / ``¢/kWh``
    (or unitless, Amber's native) value is taken as-is. Feed-in may be negative."""
    try:
        v = float(state_obj.get("state"))
    except (TypeError, ValueError):
        return None
    unit = str((state_obj.get("attributes") or {}).get("unit_of_measurement") or "")
    u = unit.lower()
    if "$" in unit or u.startswith("aud") or "dollar" in u:
        return round(v * 100.0, 4)          # $/kWh -> c/kWh
    return round(v, 4)                       # already c/kWh (or Amber-native cents)


def _ha_prices_c(store, ids) -> dict[str, float]:
    """Read the given ``ha:<inst>:<eid>`` price entities -> {id: c/kWh}. Bounded to the
    involved instances; unit-detected; never raises. Shared by the global HA price provider
    and the per-tariff dynamic provider."""
    want: dict[str, dict[str, str]] = {}
    for sid in ids:
        sid = (sid or "").strip()
        if sid.startswith("ha:") and sid.count(":") >= 2:
            _, inst, eid = sid.split(":", 2)
            want.setdefault(inst, {})[eid] = sid
    if not want:
        return {}
    resolved: dict[str, float] = {}
    try:
        insts = {i["id"]: i for i in store.ha_instances()}
    except Exception:                                           # noqa: BLE001
        return {}
    for inst_id, eids in want.items():
        inst = insts.get(inst_id)
        if not inst or not inst.get("enabled"):
            continue
        try:
            for st in ha_instances.states(inst["base_url"], inst.get("token")):
                eid = st.get("entity_id", "")
                if eid in eids:
                    c = _ha_price_to_c_kwh(st)
                    if c is not None:
                        resolved[eids[eid]] = c
        except Exception:                                       # noqa: BLE001
            continue
    return resolved


def tariff_dynamic_provider(store, gateway_id) -> dict | None:
    """The ACTIVE tariff's dynamic-pricing provider config, or None when the tariff is not
    ``kind:dynamic``. Shape: {source:'nem', region:'NSW1'} or {source:'ha', buy_entity, feedin_entity}."""
    try:
        from . import billing
        cfg = billing._billing_cfg(store, gateway_id)
        pr = (cfg or {}).get("pricing") or {}
        if pr.get("kind") == "dynamic":
            return pr.get("dynamic") or {}
    except Exception:                                           # noqa: BLE001
        pass
    return None


def shared_dynamic_provider(settings) -> dict | None:
    """The source chosen on Billing & Utilities → Dynamic tariff (#870), in the same shape as
    a tariff's own provider: HA entities when a buy entity is set, else AusNEM when a region
    is, else None. A Dynamic (live) plan is billed from it."""
    buy = (getattr(settings, "tariff_price_entity", "") or "").strip()
    if buy:
        return {"source": "ha", "buy_entity": buy,
                "feedin_entity": (getattr(settings, "tariff_feedin_entity", "") or "").strip()}
    region = (getattr(settings, "nem_region", "") or "").strip()
    if region:
        return {"source": "nem", "region": region}
    return None


def resolve_dynamic_price(dyn: dict, store) -> tuple:
    """(buy_c_kwh, sell_c_kwh) for a dynamic provider config, or (None, None). NEM uses the
    tariff's own region; HA uses the tariff's own buy/feed-in entities (sell falls back to buy)."""
    src = (dyn or {}).get("source")
    if src == "nem":
        from . import aemo_nem
        sp = aemo_nem.spot_price((dyn.get("region") or "").upper())
        if sp:
            return sp.get("price_c_kwh"), sp.get("price_c_kwh")
    elif src == "ha":
        buy_id = (dyn.get("buy_entity") or "").strip()
        feed_id = (dyn.get("feedin_entity") or "").strip()
        got = _ha_prices_c(store, [buy_id, feed_id])
        buy = got.get(buy_id)
        sell = got.get(feed_id)
        if buy is not None:
            return buy, (sell if sell is not None else buy)
    return None, None


def apply_dynamic_pricing(snapshot: dict, settings, store, gateway_id) -> dict | None:
    """FEAT-BILLING-WHOLESALE: when the ACTIVE tariff is ``kind:dynamic``, resolve the live
    price from the Dynamic tariff source (#870; else the tariff's own provider), OVERRIDE the
    tariff.spot_price/feed_in_price + buy_rate/sell_rate sensors (option B: an active dynamic
    tariff wins over the global sensor source), and return the live ``{buy, sell}`` $/kWh for
    billing. Returns None (static tariff) otherwise — the global nem/ha sensors then stand."""
    dyn = tariff_dynamic_provider(store, gateway_id)
    if dyn is None:
        return None
    # The Dynamic tariff sub-tab's source (#870); a plan set up before it keeps its own.
    dyn = shared_dynamic_provider(settings) or dyn
    if not dyn:
        return None
    if dyn.get("source") == "nem":                 # the site's region (#582)
        dyn = {**dyn, "region": site_nem_region(store, gateway_id) or dyn.get("region")}
    buy_c, sell_c = resolve_dynamic_price(dyn, store)
    if buy_c is None:
        return None
    snapshot["tariff.spot_price"] = round(buy_c, 4)
    if sell_c is not None:
        snapshot["tariff.feed_in_price"] = round(sell_c, 4)
    buy = buy_c / 100.0
    sell = (sell_c / 100.0) if sell_c is not None else buy
    snapshot["tariff.buy_rate"] = round(buy, 5)
    snapshot["tariff.sell_rate"] = round(sell, 5)
    return {"buy": buy, "sell": sell}


def price_events(snapshot: dict, settings) -> None:
    """Price events (#582), after the prices are settled. ``tariff.price_spike``: 1 while
    the HA spike sensor is on, else while the price is at or above the threshold; no
    reading with neither. ``tariff.demand_window_active``: the HA entity wins over the
    tariff's window when one is set."""
    thr = float(getattr(settings, "price_spike_c", 0) or 0)
    ent = (getattr(settings, "price_spike_entity", "") or "").strip()
    spot = _coerce_number(snapshot.get("tariff.spot_price"))
    spike = None
    if ent and snapshot.get(ent) is not None:
        spike = int(bool(_coerce_number(snapshot.get(ent))))
    elif thr > 0 and spot is not None:
        spike = int(spot >= thr)
    snapshot["tariff.price_spike"] = spike
    snapshot["tariff.spike_threshold"] = thr or None
    dw = (getattr(settings, "demand_window_entity", "") or "").strip()
    if dw and snapshot.get(dw) is not None:
        snapshot["tariff.demand_window_active"] = int(bool(_coerce_number(snapshot.get(dw))))


def ha_price_snapshot(settings, store) -> dict[str, Any]:
    """Dynamic-tariff price sensors sourced from a chosen HA entity — the second
    wholesale provider (the first is the AusNEM built-in, see :func:`nem_snapshot`).

    ``tariff_price_entity`` -> ``tariff.spot_price`` (buy, c/kWh);
    ``tariff_feedin_entity`` -> ``tariff.feed_in_price`` (sell, c/kWh). Entities are
    the scheduler ids ``ha:<instance>:<entity_id>``. Reads state+unit directly (so it
    can unit-detect), bounded to the involved instances. Never raises; an absent or
    unreachable entity is simply absent, and applied AFTER nem_snapshot so a
    configured HA entity wins over NEM for the same sensor."""
    # The buy and feed-in price, and the other generic dynamic-pricing attributes whose
    # entity is set: forecasts, descriptors, renewables (dynamic_price, owner 2026-11-16).
    from . import dynamic_price
    return dynamic_price.read(settings, store)


TARIFF_SENSORS = [
    ("tariff.spot_price", "Wholesale spot price (AEMO NEM or HA entity, c/kWh)"),
    ("tariff.feed_in_price", "Dynamic feed-in price (HA entity, c/kWh)"),
    ("tariff.price_forecast", "Buy price forecast (HA entity, c/kWh; none when the source has none)"),
    ("tariff.feed_in_forecast", "Feed-in price forecast (HA entity, c/kWh)"),
    ("tariff.price_descriptor", "Buy price descriptor (HA entity, e.g. very_low … spike)"),
    ("tariff.feed_in_descriptor", "Feed-in price descriptor (HA entity)"),
    ("tariff.renewables_pct", "Renewables on the grid (HA entity, %)"),
    ("tariff.price_spike", "Price spike (1 at or above the spike threshold, or the HA spike sensor on)"),
    ("tariff.spike_threshold", "Price spike threshold (c/kWh)"),
    ("tariff.buy_rate", "Tariff: import rate ($/kWh)"),
    ("tariff.sell_rate", "Tariff: feed-in rate ($/kWh)"),
    ("tariff.season", "Tariff: season"),
    ("tariff.time_period", "Tariff: time period"),
    ("tariff.tier", "Tariff: tier"),
    ("tariff.import_billable", "Tariff: import billable"),
    ("service.export_allowed", "Utility: export allowed"),
    ("service.solar_export_allowed", "Utility: solar export allowed"),
    ("service.battery_export_allowed", "Utility: battery export allowed"),
    ("service.charging_allowed", "Utility: charging allowed"),
    ("service.discharging_allowed", "Utility: discharging allowed"),
    ("service.export_limit_kw", "Utility: export limit (kW)"),
    ("service.plan_type", "Utility: plan type"),
]


#: Billing/tariff WINDOW sensors (Phase 1 of the billing engine) — is `now` inside the
#: meter's tariff demand / bonus / export-charge / grid-import window. Informational
#: (express-don't-enforce): None when a window is not configured. Group with Tariff.
BILLING_WINDOW_SENSORS = [
    ("tariff.demand_window_active", "Tariff: in peak-demand window"),
    ("tariff.bonus_window_active", "Tariff: in battery-export-bonus window"),
    ("tariff.export_charge_window_active", "Tariff: in export-charge window"),
    ("tariff.import_window_active", "Tariff: in a declared grid-import window"),
]


#: Demand-charge sensors (billing Phase 2) — peak/interval grid-import demand + the
#: demand charge to date, from the meter's tariff demand_window + rate. "Demand / Tariff".
DEMAND_SENSORS = [
    ("demand.peak_kw", "Demand: peak this period (kW)"),
    ("demand.interval_kw", "Demand: current interval (kW, running)"),
    ("demand.period_charge", "Demand: charge this period ($)"),
]


#: Energy cost sensors (billing Phase 3) — period import/export + $ integrated against
#: the rate in force. Group "Energy".
ENERGY_SENSORS = [
    ("energy.period_import_kwh", "Energy: grid import this period (kWh)"),
    ("energy.import_cost", "Energy: grid import cost this period ($)"),
    ("energy.export_credit", "Energy: grid export credit this period ($)"),
    ("energy.unpriced_import_kwh", "Energy: import the plan priced no rate for (kWh)"),
    ("energy.unpriced_export_kwh", "Energy: export the plan priced no rate for (kWh)"),
]

#: Battery-export bonus (billing Phase 3). Group "Demand / Tariff".
BONUS_SENSORS = [
    ("bonus.export_kwh", "Bonus: export in the bonus window this period (kWh)"),
    ("bonus.period_credit", "Bonus: battery-export credit this period ($)"),
]

#: Two-way / solar-sponge export CHARGE (billing Phase 3). Group "Tariff & Utility".
EXPORT_CHARGE_SENSORS = [
    ("tariff.export_charge_kwh", "Tariff: export-charge export this period (kWh)"),
    ("tariff.export_charge_free_remaining", "Tariff: free export allowance remaining (kWh)"),
    ("tariff.export_charge_net_kwh", "Tariff: chargeable export above free (kWh)"),
    ("tariff.export_charge_cost", "Tariff: export charge this period ($)"),
]

#: Standing/fixed charges (billing Phase 4) — deterministic time accrual. Group "Fixed Charges".
FIXED_SENSORS = [
    ("fixed.daily_charge", "Fixed: charges per day ($)"),
    ("fixed.accrued_period", "Fixed: accrued this period ($)"),
    ("fixed.period_total", "Fixed: projected this period ($)"),
    ("fixed.remaining", "Fixed: left to cover this period ($)"),
    ("fixed.days_remaining", "Fixed: days left in billing period"),
]

#: System Setup / install profile (FEAT-SYSTEM-SETUP) — derived from the aGate + user
#: override. Group "System Setup".
SYSTEM_SENSORS = [
    ("system.solar_type", "System: solar type (none/ac/dc/remote)"),
    ("system.solar_kwp", "System: solar size (kWp)"),
    ("system.generator_input", "System: generator input"),
    ("system.grid_forming", "System: grid-forming"),
    ("system.whole_home_backup", "System: whole-home backup"),
    ("system.load_shedding", "System: load shedding"),
    ("system.non_backup_loads", "System: non-backup loads panel"),
    ("system.battery_label", "System: battery label"),
    ("system.apower_model", "System: aPower model"),
    ("system.v2l", "System: V2L (car switch) on"),
]

#: Smart Circuits, generator and V2L (#698). Circuit labels name the aGate's own circuit
#: names when the poll has read them (``device_sensor_rows``).
CIRCUIT_IDS = (1, 2, 3)
CIRCUIT_SENSORS = ([(f"circuit.{n}.on", f"Smart circuit {n}: on") for n in CIRCUIT_IDS]
                   + [(f"circuit.{n}.name", f"Smart circuit {n}: name (text)")
                      for n in CIRCUIT_IDS]
                   + [(f"circuit.{n}.power_w", f"Smart circuit {n}: power (W)")
                      for n in CIRCUIT_IDS]
                   + [(f"circuit.{n}.today_kwh", f"Smart circuit {n}: energy today (kWh)")
                      for n in CIRCUIT_IDS]
                   + [("circuit.count", "Smart circuits: installed count")])
GENERATOR_SENSORS = [
    ("generator.today_kwh", "Generator: energy today (kWh)"),
    ("generator.installed", "Generator: installed (System Setup)"),
    ("generator.enabled", "Generator: enabled"),
    ("generator.state", "Generator: state (number: 0 Standby, 1 Running, 2 Cooldown, 3 Fault)"),
    ("generator.state_desc", "Generator: state (text: \"Running / ON\", …)"),
    ("generator.rated_kw", "Generator: rated power (kW)"),
]
V2L_SENSORS = [
    ("v2l.installed", "V2L: installed (System Setup)"),
    ("v2l.enabled", "V2L: car switch enabled"),
    ("v2l.power_w", "V2L: power (W)"),
    ("v2l.export_kwh", "V2L: export energy, lifetime (kWh)"),
    ("v2l.import_kwh", "V2L: import energy, lifetime (kWh)"),
]


def accessories(store, settings, gw) -> dict[str, Any]:
    """Which accessories this gateway has, without reading it (#698): ``circuits`` the
    installed count (the Smart Circuits count setting, else the gateway model's), and
    ``generator`` / ``v2l`` as System Setup has them (your choice, else what was read).
    None when not known, so nothing is greyed on a guess."""
    from . import system_setup
    pinned = str(getattr(settings, "smart_circuit_count", "auto") or "auto")
    circuits = int(pinned) if pinned.isdigit() else \
        (getattr(gw, "last_summary", None) or {}).get("circuits_expected")
    ov = system_setup._overrides(store, gw.id) if store is not None else {}
    hit = system_setup._derive_cache.get(gw.active_host or gw.configured_host or "")
    derived = hit[1] if hit else {}
    out: dict[str, Any] = {"circuits": circuits}
    for key, field in (("generator", "generator_input"), ("v2l", "v2l")):
        v = ov.get(field) if ov.get(field) is not None else derived.get(field)
        out[key] = None if v is None else bool(v)
    return out


def device_inactive(sid: str, acc: dict) -> str | None:
    """"not installed" for a Smart Circuits, Generator or V2L value whose accessory this
    gateway doesn't have (owner 2026-11-17: greyed out in the picker); else None. The
    installed flags themselves stay pickable."""
    parts = sid.split(".")
    if parts[0] == "circuit" and len(parts) == 3 and parts[1].isdigit():
        n = acc.get("circuits")
        return "not installed" if n is not None and int(parts[1]) > int(n) else None
    if sid in ("generator.installed", "v2l.installed"):
        return None
    if sid in {i for i, _ in GENERATOR_SENSORS} and acc.get("generator") is False:
        return "not installed"
    if sid in {i for i, _ in V2L_SENSORS} and acc.get("v2l") is False:
        return "not installed"
    return None


def device_sensor_rows(names: dict[int, list[str]] | None = None) -> list[dict[str, str]]:
    """The Smart Circuits, Generator and V2L picker rows. ``names``: each circuit's names
    as the gateways' aGates call them, so "Smart circuit 1 (Pool pump): on"."""
    names = names or {}
    rows = []
    for sid, label in CIRCUIT_SENSORS:
        part = sid.split(".")[1]
        n = int(part) if part.isdigit() else 0
        known = [x for x in (names.get(n) or []) if x]
        if known:
            label = label.replace(f"Smart circuit {n}:",
                                  f"Smart circuit {n} ({' / '.join(known)}):")
        rows.append({"id": sid, "label": label, "group": "Smart Circuits"})
    rows += [{"id": i, "label": l, "group": "Generator"} for i, l in GENERATOR_SENSORS]
    rows += [{"id": i, "label": l, "group": "V2L"} for i, l in V2L_SENSORS]
    return rows


#: The answer to this run's "Ask before continuing" question (#374 P4): the label of the
#: button tapped, or the text typed into a reply. Absent until someone answers, so a
#: condition on it fails and a message shows ``?``.
ASK_SENSORS = [
    ("ask.answer", "Ask: answer (the button tapped, or the reply typed)"),
]


# ── Feature states (#471) ────────────────────────────────────────────────────
#: The features a value or template can depend on. HA entities depend on their
#: instance, keyed ``ha:<instance>`` on top of these.
FEATURES = ("gateway", "modbus", "solar_forecast", "spot_price", "feed_in_price",
            "price_forecast", "feed_in_forecast", "price_descriptor", "feed_in_descriptor",
            "renewables", "tariff", "utility", "constants", "ask")
#: The generic dynamic-pricing sensors (dynamic_price) -> (their feature, their setting).
_DYN_FEATURE = {"tariff.price_forecast": "price_forecast",
                "tariff.feed_in_forecast": "feed_in_forecast",
                "tariff.price_descriptor": "price_descriptor",
                "tariff.feed_in_descriptor": "feed_in_descriptor",
                "tariff.renewables_pct": "renewables"}
_DYN_SETTING = {"price_forecast": "tariff_price_forecast_entity",
                "feed_in_forecast": "tariff_feedin_forecast_entity",
                "price_descriptor": "tariff_price_descriptor_entity",
                "feed_in_descriptor": "tariff_feedin_descriptor_entity",
                "renewables": "tariff_renewables_entity"}

_SETUP_SOLAR = "set your location in Settings → Location & Prices → Location & Solar"
_SETUP_PRICE = "set it in Billing & Utilities → Dynamic tariff"
_SETUP_TARIFF = "give the meter a tariff in Billing & Utilities → Plans & meters"
_SETUP_UTILITY = "give the meter a retailer in Billing & Utilities → Plans & meters"


def sensor_feature(sid: str) -> str:
    """The feature a value comes from. Values computed from the gateway's own
    readings (derived battery, system setup) are ``gateway``."""
    if sid.startswith("ha:"):
        return "ha:" + sid.split(":")[1]
    if sid in ("tariff.spot_price", "tariff.feed_in_price"):
        return sid.split(".", 1)[1]
    if sid in ("tariff.price_spike", "tariff.spike_threshold"):    # from the price (#582)
        return "spot_price"
    if sid in _DYN_FEATURE:                                       # generic attributes
        return _DYN_FEATURE[sid]
    if sid.startswith(("weather.", "solar_forecast.")):
        return "solar_forecast"
    if sid.startswith("service."):
        return "utility"
    if sid.startswith(("tariff.", "demand.", "energy.", "bonus.", "fixed.")):
        return "tariff"
    if sid.startswith("const."):
        return "constants"
    if sid.startswith("ask."):
        return "ask"
    return "gateway"


def _feature(state: str = "active", reason: str = "") -> dict[str, str]:
    return {"state": state, "reason": reason}


def feature_states(settings, store, gateway_id=None) -> dict[str, dict[str, str]]:
    """Each feature's state — active, off, not_set_up or error — with a short reason.
    Configuration only: it never fetches, so a feature that is set up but has no
    reading right now is still active (its values show "no value")."""
    from . import battery_control
    out = {k: _feature() for k in FEATURES}
    ok, why = battery_control.available()
    if not ok:
        out["modbus"] = (_feature("error", why) if "not installed" in why
                         else _feature("off", "Modbus client off"))
    from . import site_location
    try:                                    # the gateway's site's location (#675)
        _loc = site_location.values(settings, store, site_location.site_of_gateway(store, gateway_id))
    except Exception:                                           # noqa: BLE001
        _loc = {"latitude": getattr(settings, "pv_latitude", None),
                "longitude": getattr(settings, "pv_longitude", None)}
    if not site_location.configured(_loc):
        out["solar_forecast"] = _feature("not_set_up", "solar forecast — " + _SETUP_SOLAR)
    try:
        instances = {i["id"]: i for i in (store.ha_instances() if store is not None else [])}
    except Exception:                                           # noqa: BLE001
        instances = {}
    for iid, inst in instances.items():
        out["ha:" + iid] = (_feature() if inst.get("enabled")
                            else _feature("off", f"Home Assistant '{inst.get('name') or iid}' off"))

    def _entity(eid: str) -> dict[str, str]:
        if not eid.startswith("ha:"):
            return _feature()
        return out.get(sensor_feature(eid)) or _feature("not_set_up", "its Home Assistant instance is gone")

    price = (getattr(settings, "tariff_price_entity", "") or "").strip()
    if price:
        out["spot_price"] = _entity(price)
    elif not (getattr(settings, "nem_region", "") or ""):
        out["spot_price"] = _feature("not_set_up", "wholesale price — " + _SETUP_PRICE)
    feed = (getattr(settings, "tariff_feedin_entity", "") or "").strip()
    out["feed_in_price"] = (_entity(feed) if feed
                            else _feature("not_set_up", "feed-in price — " + _SETUP_PRICE))
    for feat, key in _DYN_SETTING.items():          # the other generic attributes
        eid = (getattr(settings, key, "") or "").strip()
        out[feat] = (_entity(eid) if eid else _feature(
            "not_set_up", feat.replace("_", " ") + " — " + _SETUP_PRICE + " (not every price source has one)"))
    meter = _meter_for_gateway(store, gateway_id) or {}
    from . import tariff_plans
    if not tariff_plans.tariff_for(store, meter or None):
        out["tariff"] = _feature("not_set_up", "tariff — " + _SETUP_TARIFF)
    if not meter.get("utility_id"):
        out["utility"] = _feature("not_set_up", "utility — " + _SETUP_UTILITY)
    return out


def _inactive(feature: str, states: dict) -> str | None:
    f = states.get(feature) or _feature("not_set_up", "its Home Assistant instance is gone")
    if f["state"] == "active":
        return None
    word = {"off": "inactive", "not_set_up": "not set up"}.get(f["state"], f["state"])
    return f"{word}: {f['reason']}"


def sensor_inactive(sid: str, states: dict) -> str | None:
    """Why a value can't be picked, e.g. ``inactive: Modbus client off``; None when its
    feature works (even with no reading right now)."""
    return _inactive(sensor_feature(sid), states)


def template_features(preset: dict) -> list[str]:
    """The features a template needs: Modbus when it says so, plus its conditions'."""
    need = ["modbus"] if preset.get("requires") == "modbus" else []
    for sid in _sensor_ids_in((preset.get("spec") or {}).get("conditions") or []):
        f = sensor_feature(sid)
        if f not in need and f not in ("gateway", "constants", "ask"):
            need.append(f)
    return need


def template_inactive(preset: dict, states: dict) -> str | None:
    """The first reason a template can't run, or None."""
    for f in template_features(preset):
        why = _inactive(f, states)
        if why:
            return why
    return None


def _in_window(win: Any, now: dt.datetime) -> bool:
    """Is `now` inside a tariff window {months, days, start, end}? Empty months/days
    = all. Same-day range or overnight wrap (start > end). Ported from the Modbus
    bridge's billing window matcher; reuses rate_model._hhmm (minutes-since-midnight)."""
    if not isinstance(win, dict):
        return False
    months = {int(m) for m in (win.get("months") or []) if 1 <= int(m) <= 12}
    if months and now.month not in months:
        return False
    days = {int(d) for d in (win.get("days") or []) if 0 <= int(d) <= 6}
    if days and now.weekday() not in days:
        return False
    from . import rate_model
    hs, he = rate_model._hhmm(win.get("start")), rate_model._hhmm(win.get("end"))
    if hs is None or he is None:
        return True                                    # no time bound → whole day
    cur = now.hour * 60 + now.minute
    if hs <= he:
        return hs <= cur < he
    return cur >= hs or cur < he                        # overnight wrap


def billing_snapshot(store, gateway_id=None, now: dt.datetime | None = None) -> dict[str, Any]:
    """tariff.*_window_active for the gateway's meter's tariff. Empty when no tariff;
    a given window is None when that tariff doesn't define it (so a gate on it fails
    closed — the safe default). Windows: demand_window / bonus_window / charge_window
    (JSON columns) + pricing.import_windows[]."""
    now = now or dt.datetime.now().astimezone()
    meter = _meter_for_gateway(store, gateway_id)
    if not meter:
        return {}
    try:
        from . import tariff_plans
        tar = tariff_plans.tariff_for(store, meter, now.date())
    except Exception:                                          # noqa: BLE001
        tar = None
    if not tar:
        return {}
    dw = tar.get("demand_window") if isinstance(tar.get("demand_window"), dict) else None
    bw = tar.get("bonus_window") if isinstance(tar.get("bonus_window"), dict) else None
    cw = tar.get("charge_window") if isinstance(tar.get("charge_window"), dict) else None
    pricing = tar.get("pricing") if isinstance(tar.get("pricing"), dict) else {}
    imports = [w for w in (pricing.get("import_windows") or []) if isinstance(w, dict)]
    return {
        "tariff.demand_window_active": (int(_in_window(dw, now)) if dw else None),
        "tariff.bonus_window_active": (int(_in_window(bw, now)) if bw else None),
        "tariff.export_charge_window_active": (int(_in_window(cw, now)) if cw else None),
        "tariff.import_window_active": (int(any(_in_window(w, now) for w in imports)) if imports else None),
    }


def _meter_for_gateway(store, gateway_id):
    """The meter a gateway connects to, else the (default site's) default meter."""
    try:
        if store is None:
            return None
        gw = store.gateway(gateway_id) if gateway_id else None
        mid = (gw or {}).get("meter_id")
        if mid:
            return store.meter(mid)
        meters = store.meters()
        return next((m for m in meters if m.get("is_default")), (meters or [None])[0])
    except Exception:                                           # noqa: BLE001
        return None


def tariff_snapshot(store, gateway_id=None, now: dt.datetime | None = None) -> dict[str, Any]:
    """tariff.* + service.* for the gateway's meter's tariff + utility. Empty when
    unconfigured — a sensor then reads None and a gate fails closed (never fires),
    which is the safe default. Tiered pricing uses the first tier here (the billing
    engine will later supply period-to-date use for exact tiering)."""
    now = now or dt.datetime.now().astimezone()
    meter = _meter_for_gateway(store, gateway_id)
    if not meter:
        return {}
    out: dict[str, Any] = {}
    try:
        util = store.utility(meter.get("utility_id")) if meter.get("utility_id") else None
        if util:
            out.update({
                "service.export_allowed": int(util.get("export_allowed", 1)),
                "service.solar_export_allowed": int(util.get("solar_export_allowed", 1)),
                "service.battery_export_allowed": int(util.get("battery_export_allowed", 1)),
                "service.charging_allowed": int(util.get("charging_allowed", 1)),
                "service.discharging_allowed": int(util.get("discharging_allowed", 1)),
                "service.export_limit_kw": util.get("export_limit_kw"),
                "service.plan_type": util.get("plan_type"),
            })
        from . import tariff_plans
        tar = tariff_plans.tariff_for(store, meter, now.date())
        if tar and isinstance(tar.get("pricing"), dict):
            from . import rate_model
            pr = tar["pricing"]
            r = rate_model.resolve(pr.get("seasons"), now, default_rate=pr.get("default_rate"))
            out.update({
                "tariff.buy_rate": r.get("buy"),
                "tariff.sell_rate": r.get("sell"),
                "tariff.season": r.get("season"),
                "tariff.time_period": r.get("time_period"),
                "tariff.tier": r.get("tier"),
                "tariff.import_billable": (int(r["billable"]) if r.get("billable") is not None else None),
            })
    except Exception:                                           # noqa: BLE001
        pass
    return out


#: Force-dispatch direction -> Battery Command slug (direct-Modbus WSet).
_FORCE_SLUG: dict[str, str] = {
    "charge": "Force Charge", "discharge": "Force Discharge", "standby": "Force Standby",
}


def _force_dispatch(action: dict, *, host: str | None, window_min: int,
                    gateway_id: str | None, store, dry_run: bool = False,
                    release: bool = False, schedule_id: str | None = None,
                    schedule_name: str | None = None, window_end_ts: float | None = None) -> str:
    """Force charge/discharge/standby over the direct-Modbus path (battery_control) —
    the same engine the dashboard widget uses, independent of the modbus-bridge.

    The dispatch runs until the schedule's window closes (``window_end_ts``; else
    ``window_min``): the bridge's own watchdog auto-releases at window end and also enforces ``target_soc`` (charge
    stops at SoC>=target, discharge at SoC<=target), reading live SoC from this
    gateway's last poll. ``release=True`` ends the dispatch, fired on the window's
    exit edge as a safety net so a force never outlives its window. Never raises.
    """
    from . import battery_control
    from . import state as _state
    if not host:
        return "force skipped: no gateway host to reach over Modbus"
    if release:
        out = battery_control.execute("Release", host=host, dry_run=dry_run,
                                      ended_by="ran to the end of its window")
        if out.get("ok") and not dry_run and schedule_id and hasattr(store, "active_dispatches"):
            for d in store.active_dispatches(host=host):
                if d.get("schedule_id") == schedule_id:
                    store.end_dispatch(d["id"], status="ended")
        return f"force release{'' if out.get('ok') else ' failed'}: {out.get('result', '')}"
    direction = (action.get("direction") or "").lower()
    slug = _FORCE_SLUG.get(direction)
    if not slug:
        return f"force skipped: unknown direction '{direction}'"
    unit = (action.get("unit") or "pct").lower()
    # No power is not 0 W (#209): a charge or discharge with none set is refused, not sent.
    if direction != "standby" and action.get("power") in (None, ""):
        return f"force skipped: no power set for {direction}"
    power = float(action.get("power") or 0)
    if unit == "kw":
        power_w, power_pct, mode = int(power * 1000), 100, "w"
    elif unit == "w":
        power_w, power_pct, mode = int(power), 100, "w"
    else:                          # percent of the rated rate for the direction
        power_w, power_pct, mode = 0, int(power), "pct"

    def _soc():
        try:
            gw = _state.get_gateway(gateway_id) if gateway_id else None
            return (getattr(gw, "last_state", {}) or {}).get("soc")
        except Exception:                                       # noqa: BLE001
            return None

    def _log(status, detail):
        try:
            store.log_schedule_event("_batt", "Battery dispatch (schedule)", status, detail,
                                     gateway_id=gateway_id or "")
            # A clean end (watchdog duration/target, or supersede) closes the persisted
            # row so the boot reconcile does not later see it as interrupted.
            if status == "dispatch-end" and hasattr(store, "end_active_dispatches"):
                store.end_active_dispatches(host=host, status="ended")
        except Exception:                                       # noqa: BLE001
            pass

    tgt = int(action.get("target_soc") or 0)
    # The force runs until its window closes (#160), not for duration_min: a Recurring
    # window doesn't show that field and it defaulted to 90 min. With no close ahead
    # (always, or a zero-length window) the duration is used, as before.
    duration_s = int((window_min or 0) * 60)
    if window_end_ts and float(window_end_ts) > time.time():
        duration_s = max(1, int(float(window_end_ts) - time.time()))
    out = battery_control.execute(
        slug, host=host, power_w=power_w, power_pct=power_pct, power_mode=mode,
        duration_s=duration_s, target_soc=tgt,
        soc_getter=_soc, on_event=_log, dry_run=dry_run)
    # Persist the in-flight dispatch so a bridge restart mid-window can be reconciled.
    if out.get("ok") and not dry_run and hasattr(store, "record_dispatch"):
        try:
            import time as _t
            # Signed magnitude for the reconcile: real watts in 'w' mode, the percent in
            # 'pct' mode (power_mode records which). Sign carries the direction (charge>0,
            # discharge<0) so the watchdog's target-SoC logic works either way.
            mag = int(power_w if mode == "w" else power_pct)
            signed = abs(mag) if direction == "charge" else -abs(mag) if direction == "discharge" else 0
            store.record_dispatch(
                schedule_id=schedule_id, name=schedule_name or "scheduled dispatch",
                gateway_id=gateway_id, host=host, direction=direction, watts=signed,
                power_mode=mode, target_soc=tgt, window_start_ts=_t.time(),
                window_end_ts=window_end_ts)
        except Exception:                                       # noqa: BLE001
            pass
    # A refusal (client off, path not ready) or a write the aGate rejected is a failed
    # run, retried while the window is open, never "fired" (#191).
    return f"force {direction}{'' if out.get('ok') else ' failed'}: {out.get('result', '')}"


#: Which action kinds actually command the device. These go through
#: resilience.call as WRITES, which means: bounded by a deadline, retried only
#: while the fault looks transient, and NEVER retried once the outcome is
#: UNKNOWN — a second force-charge after an ambiguous first one is how you
#: dispatch twice (RUNTIME_DESIGN phase 3).
DEVICE_WRITES = frozenset({"force", "set_mode", "smart_circuit", "offgrid"})

#: A device write's failure text that means the request left but no answer came back
#: (#201), and the connect-stage timeouts that mean it never left. "no reply" is the
#: library's WriteUnconfirmed (franklinwh-direct-connect-api 0.9.0), whatever its cause.
_NO_REPLY = re.compile(r"timed out|timeout|no response|no reply", re.I)
_NOT_SENT = re.compile(r"connect ?timeout|timed out connecting|connection timed out", re.I)


def run_action_outcome(action: dict, *, settings, client, store, snapshot: dict,
                       host: str | None = None, window_min: int = 0,
                       gateway_id: str | None = None, dry_run: bool = False,
                       schedule_id: str | None = None, schedule_name: str | None = None,
                       window_end_ts: float | None = None,
                       notifier=None) -> resilience.Outcome:
    """Execute one action and return a structured :class:`resilience.Outcome`.

    The string-returning :func:`run_action` is kept as a thin wrapper, but the
    scheduler now decides on the VERDICT rather than on the words. It used to
    infer success with ``"failed" not in result`` — so an action whose failure
    text happened not to contain that substring was recorded as a success, and
    an UNKNOWN write was indistinguishable from a clean one.
    """
    kind = (action or {}).get("kind") or ""
    target = f"{gateway_id or host or '?'}"

    def _skip(detail: str) -> resilience.Outcome:
        """Preconditions unmet. Nothing was attempted, so this is not a failure
        and must never be retried or alerted on."""
        return resilience.Outcome(verdict=resilience.Verdict.SKIPPED, action=kind,
                                  target=target, detail=detail)

    def _classify(detail: str) -> resilience.Verdict:
        """Read a verdict out of the body's text.

        `_run_action_body` never raises — it catches and returns a failure STRING.
        That contract is deliberate (one bad step must not kill a schedule), but it
        means resilience.call sees a clean return for a failed write unless the text
        is inspected as well. Missing this is exactly how a failure gets recorded as
        a success, which is the defect phase 3 exists to remove.
        """
        low = str(detail).lower()
        if " skipped" in low or low.startswith("unknown action"):
            return resilience.Verdict.SKIPPED
        if "failed" in low or "not confirmed" in low or "error" in low:
            return resilience.Verdict.FAILED
        return resilience.Verdict.OK

    if kind in DEVICE_WRITES and not dry_run:
        # The window is the deadline: retrying past the end of the window would
        # dispatch into conditions the rule no longer describes.
        policy = resilience.SCHEDULED
        deadline = None
        # Only a window end still ahead bounds the retries. Always and zero-duration
        # schedules pass an end that is already past, which made it 1 second (#209);
        # they keep the policy's own deadline instead.
        if window_end_ts and float(window_end_ts) > time.time():
            deadline = max(1.0, float(window_end_ts) - time.time())
        def _attempt():
            """Raise on a reported failure so resilience can classify and retry it;
            return the text on success so the Outcome carries the same words the UI
            has always shown."""
            text = run_action(action, settings=settings, client=client,
                              store=store, snapshot=snapshot, host=host,
                              window_min=window_min, gateway_id=gateway_id,
                              dry_run=dry_run, schedule_id=schedule_id,
                              schedule_name=schedule_name,
                              window_end_ts=window_end_ts)
            if _classify(text) is resilience.Verdict.FAILED:
                # No reply after the request left: it may have landed, so it is UNKNOWN
                # and never sent again (#201). Anything else never arrived: retried.
                if _NO_REPLY.search(text) and not _NOT_SENT.search(text):
                    raise TimeoutError(text)
                raise ConnectionError(text)      # transient by default, so it retries
            return text

        out = resilience.call(
            _attempt, action=kind, target=target, policy=policy, write=True,
            audit=_audit_action(store, schedule_id, schedule_name, gateway_id),
            notifier=notifier, deadline_s=deadline)
        # Carry the body's own words through, and honour a SKIPPED that came back
        # as a clean return rather than being mistaken for a successful write.
        if out.verdict is resilience.Verdict.OK and isinstance(out.value, str):
            out.detail = out.value
            if _classify(out.value) is resilience.Verdict.SKIPPED:
                out.verdict = resilience.Verdict.SKIPPED
        return out

    # Everything else — notifications, HA service calls, dry runs, and the
    # kinds that are refused outright — keeps the simple path. They command no
    # hardware, so an ambiguous result has no safety consequence.
    try:
        detail = run_action(action, settings=settings, client=client, store=store,
                            snapshot=snapshot, host=host, window_min=window_min,
                            gateway_id=gateway_id, dry_run=dry_run,
                            schedule_id=schedule_id, schedule_name=schedule_name,
                            window_end_ts=window_end_ts)
    except Exception as e:  # noqa: BLE001
        return resilience.Outcome(verdict=resilience.Verdict.FAILED, action=kind,
                                  target=target, error=f"{type(e).__name__}: {e}")
    v = _classify(detail)
    if v is resilience.Verdict.SKIPPED:
        return _skip(str(detail))
    return resilience.Outcome(verdict=v, action=kind, target=target, detail=str(detail))


def _audit_action(store, schedule_id, schedule_name, gateway_id=None):
    """An audit sink for resilience.call that writes to the schedule log. None when
    there is nothing to write to, so a dry run or a unit test stays silent."""
    if store is None or not schedule_id:
        return None

    def _audit(action=None, *, result: str = "", attempts: int = 1, **kw) -> None:
        """Called as resilience calls it (#201). The scheduler logs each attempt itself
        (fired, error or unknown), so only a call that retried inside one attempt gets a
        row of its own, saying how many tries it took."""
        if int(attempts or 1) <= 1:
            return
        try:
            store.log_schedule_event(schedule_id, schedule_name or "", "retried",
                                     result or str(action or ""), gateway_id=gateway_id or "")
        except Exception:  # noqa: BLE001 — auditing must never break the call
            pass
    return _audit


_ON_TRUE = frozenset({"true", "on", "1", "yes"})
_ON_FALSE = frozenset({"false", "off", "0", "no"})


def on_value(v: Any) -> bool:
    """An On/Off action parameter as a real bool, read strictly (#188).

    The editor's On/Off picker stores the TEXT "true"/"false", and ``bool("false")`` is
    True: a schedule set to turn a smart circuit Off turned it On, and "reconnect to the
    grid" went off-grid. Anything that is not clearly on or off raises, so the action is
    refused rather than guessed — a device write must never default to a direction.
    """
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)) and v in (0, 1):
        return bool(v)
    if isinstance(v, str):
        t = v.strip().lower()
        if t in _ON_TRUE:
            return True
        if t in _ON_FALSE:
            return False
    raise ValueError(f"'on' must be true or false, not {v!r}")


def normalize_action(action: Any) -> Any:
    """Store On/Off parameters as real booleans. Raises ValueError on an unreadable one."""
    if isinstance(action, dict) and action.get("kind") in ("smart_circuit", "offgrid") \
            and "on" in action:
        return {**action, "on": on_value(action["on"])}
    return action


def run_action(action: dict, *, settings, client, store, snapshot: dict,
               host: str | None = None, window_min: int = 0,
               gateway_id: str | None = None, dry_run: bool = False,
               schedule_id: str | None = None, schedule_name: str | None = None,
               window_end_ts: float | None = None) -> str:
    """String form, kept for callers and the UI. Prefer `run_action_outcome`.

    Also the single seam the Outcome path goes through, so a caller (or a test) that
    substitutes this function still controls both."""
    res = _run_action_body(action, settings=settings, client=client, store=store,
                           snapshot=snapshot, host=host, window_min=window_min,
                           gateway_id=gateway_id, dry_run=dry_run,
                           schedule_id=schedule_id, schedule_name=schedule_name,
                           window_end_ts=window_end_ts)
    if not dry_run:
        _audit_command(action, res, store=store, gateway_id=gateway_id,
                       schedule_name=schedule_name)
    return res


#: Scheduler action kind -> its Audit trail action, for the commands to the aGate.
_AUDIT_KINDS = {"set_mode": "set_mode", "smart_circuit": "smart_circuit",
                "reserve_soc": "set_reserve", "force": "battery_command"}


def _audit_command(action: dict, res: str, *, store, gateway_id, schedule_name) -> None:
    """A scheduler command to the aGate in the Audit trail (source ``scheduler``), which
    also makes it Home Assistant's Last Command and Last Command Result. Never raises."""
    kind = (action or {}).get("kind")
    try:
        if kind == "offgrid":
            on = on_value(action.get("on"))
            act = "go_off_grid" if on else "reconnect_grid"
            detail = "go off-grid" if on else "reconnect to grid"
        elif kind in _AUDIT_KINDS:
            act = _AUDIT_KINDS[kind]
            if kind == "set_mode":
                detail = f"mode={action.get('mode')}"
            elif kind == "smart_circuit":
                detail = (f"circuit={action.get('circuit')} "
                          f"{'on' if on_value(action.get('on')) else 'off'}")
            elif kind == "reserve_soc":
                detail = f"mode={action.get('mode')} soc={action.get('soc')}%"
            else:
                detail = f"Force {str(action.get('direction') or '').capitalize()}".strip()
        else:
            return
        if schedule_name:
            detail += f" · schedule {schedule_name}"
        text = str(res or "")
        low = text.lower()
        if "skipped" in low:
            return                       # nothing was sent
        ok = not ("failed" in low or "refused" in low or "error" in low)
        if store is not None and hasattr(store, "log_control_event"):
            store.log_control_event(act, gateway_id=gateway_id, source="scheduler",
                                    detail=detail, result=text[:200], ok=ok)
    except Exception as e:  # noqa: BLE001 — auditing never breaks a schedule
        log.debug("Scheduler command not audited: %s", e)


def _run_action_body(action: dict, *, settings, client, store, snapshot: dict,
                     host: str | None = None, window_min: int = 0,
                     gateway_id: str | None = None, dry_run: bool = False,
                     schedule_id: str | None = None, schedule_name: str | None = None,
                     window_end_ts: float | None = None) -> str:
    """Execute one action and return a human-readable outcome.

    Never raises: a failing action must record WHY and let the rest of the
    schedule continue, because a schedule that dies silently on one bad step is
    worse than one that reports a partial run.
    """
    kind = (action or {}).get("kind")
    try:
        if kind == "force":
            return _force_dispatch(action, host=host, window_min=window_min,
                                   gateway_id=gateway_id, store=store, dry_run=dry_run,
                                   schedule_id=schedule_id, schedule_name=schedule_name,
                                   window_end_ts=window_end_ts)

        if kind == "set_mode":
            from . import sed_switch
            if sed_switch.is_sed(action["mode"]):
                # #1145: through the FranklinWH cloud, or skipped with the reason.
                from . import state as _gw_state   # (``_state`` is local further down)
                gw = (_gw_state.get_gateway(gateway_id) if gateway_id
                      else _gw_state.default_gateway())
                if gw is None:
                    return "set_mode skipped: no gateway"
                why = sed_switch.refusal(settings, gw)
                if why:
                    return f"set_mode skipped: {why}"
                if dry_run:
                    return f"mode -> {action['mode']} (dry run): not sent"
                out = sed_switch.switch(settings, gw, host)
                if not out.get("ok"):
                    return f"mode -> {action['mode']}: failed: {out.get('detail')}"
                return (f"mode -> {action['mode']} (cloud): "
                        + ("ok, confirmed" if out.get("confirmed") else f"ok: {out.get('detail')}"))
            out = client.set_mode(settings, action["mode"], host=host)
            return f"mode -> {action['mode']}: {'ok' if out.get('ok', True) else f'failed: {out}'}"

        if kind == "smart_circuit":
            on = on_value(action["on"])          # never bool("false") (#188)
            out = client.set_smart_circuit(settings, int(action["circuit"]), on, host=host)
            # result:0 means the frame parsed; only the read-back proves it applied.
            return (f"circuit {action['circuit']} -> {'on' if on else 'off'}: "
                    f"{'confirmed' if out.get('confirmed') else 'NOT confirmed'}")

        if kind == "offgrid":
            on = on_value(action["on"])          # never bool("false") (#188)
            out = client.set_offgrid(settings, on, int(action.get("soc", 5)), host=host)
            return f"offgrid {on}: {'ok' if out.get('ok') else f'failed: {out}'}"

        if kind == "notify":
            from . import actionable, notify_engine  # noqa: F401 — registers the event
            # #1129: several phones (device_ids), or one saved before (device_id).
            want = [d for d in (action.get("device_ids") or []) if d]
            if not want and action.get("device_id"):
                want = [action["device_id"]]
            sendable, skipped = [], []
            for did in want:
                dev = store.notify_device(did)
                if dev is None:
                    skipped.append("a removed device")
                elif not dev.get("enabled"):
                    skipped.append(f"'{dev['alias']}' (switched off)")
                elif store.ha_instance(dev["instance_id"]) is None:
                    skipped.append(f"'{dev['alias']}' (no HA instance)")
                else:
                    sendable.append(dev)
            if not sendable:
                if len(want) == 1 and skipped:
                    one = skipped[0]
                    return ("notify skipped: device no longer exists" if one == "a removed device"
                            else f"notify skipped: {one.replace(' (switched off)', ' is switched off').replace(' (no HA instance)', ' has no HA instance')}")
                return "notify skipped: " + (", ".join(skipped) if skipped else "no device chosen")
            dev = sendable[0]
            # Through the one Notifier: the Push notifications switch applies (#171), the
            # gateway is named (#361) and the send is recorded.
            res = actionable.send(store, "schedule_notify", gateway=actionable.gateway_name(gateway_id),
                                  device_ids=[d["id"] for d in sendable], on_tap=action.get("on_tap") or {},
                                  title=substitute(action.get("title", ""), snapshot),
                                  message=substitute(action.get("message", ""), snapshot))
            if res is None:
                return f"notify '{dev['alias']}': skipped: notifications have not started"
            if not res.total:
                why = ("notifications are off" if not actionable.notifier().enabled()
                       else "its HA instance is switched off")
                return f"notify '{dev['alias']}': skipped: {why}"
            return (f"notify '{dev['alias']}': "
                    f"{'sent' if res.delivered else res.deliveries[0].error}")

        if kind == "ha_service":
            from . import ha_instances
            import json as _json
            inst = store.ha_instance(action.get("instance_id"))
            if inst is None:
                return "service skipped: no HA instance selected"
            domain = (action.get("domain") or "").strip()
            service = (action.get("service") or "").strip()
            if not domain or not service:
                return "service skipped: domain and service are required"
            data = action.get("data")
            if isinstance(data, str):
                try:
                    data = _json.loads(data) if data.strip() else {}
                except Exception:                               # noqa: BLE001
                    return "service skipped: data is not valid JSON"
            data = dict(data or {})
            # %sensor.id% substitution in the entity id and any string data values.
            ent = substitute(str(action.get("entity_id") or ""), snapshot).strip()
            if ent:
                data.setdefault("entity_id", ent)
            for k, v in list(data.items()):
                if isinstance(v, str):
                    data[k] = substitute(v, snapshot)
            res = ha_instances.call_service(inst["base_url"], inst.get("token"),
                                            domain, service, data)
            return (f"service {domain}.{service}: "
                    f"{'ok' if res.get('ok') else res.get('error')}")

        if kind == "reserve_soc":
            # The aGate discards a local reserve write; the cloud provider sets it, for
            # this schedule's own gateway, as POST /api/cloud/reserve does (#129).
            from . import providers
            from . import state as _state
            mode = action.get("mode")
            try:
                soc = int(round(float(action.get("soc"))))
            except (TypeError, ValueError):
                return f"reserve_soc skipped: not a number: {action.get('soc')!r}"
            gw = _state.get_gateway(gateway_id) if gateway_id else _state.default_gateway()
            if gw is None:
                return "reserve_soc skipped: no gateway"
            if dry_run:
                return f"reserve {mode} -> {soc}% (dry run): not sent"
            has_provider = any(c.get("available") for c in
                               providers.reserve_provider(settings).get("candidates", []))
            refused = providers.cloud_target_refusal(
                settings, serial=gw.serial, serial_locked=bool(getattr(gw, "serial_locked", False)),
                is_mock=bool(getattr(gw, "is_mock", False))) if has_provider else None
            if refused:
                return f"reserve_soc skipped: {refused}"
            try:
                out = providers.set_reserve(settings, mode, soc, serial=(gw.serial or "").upper())
            except providers.ReserveUnavailable as e:
                return f"reserve_soc skipped: {e}"
            except Exception as e:  # noqa: BLE001 — the result IS the answer
                return f"reserve {mode} -> {soc}%: failed: {type(e).__name__}: {e}"
            if not out.get("ok"):                 # #846: the cloud's reply code
                return f"reserve {mode} -> {soc}%: failed: {out.get('detail') or out}"
            return f"reserve {mode} -> {soc}%: accepted by the cloud, not yet confirmed by the aGate"

        if kind in UNAVAILABLE:
            return f"{kind} skipped: {UNAVAILABLE[kind]}"
        return f"unknown action '{kind}'"
    except Exception as e:                                       # noqa: BLE001
        return f"{kind} failed: {type(e).__name__}: {e}"


def _last_fired(entry: dict, store, gateway_id: str | None, wkey: str | None) -> str | None:
    """The occurrence this entry last settled, as ``due()`` reads it. A scope-"all" rule
    is settled per gateway (#270): the schedule-wide ``last_fired_day`` is written by the
    first gateway to fire, and would stop every other gateway's run of that occurrence."""
    if not entry.get("_scope_all"):
        return entry.get("last_fired_day")
    try:
        for o in store.occurrences_for(entry["id"]):
            if (o.get("gateway_id") or "") == (gateway_id or "") \
                    and o.get("occurrence_key") == wkey and o.get("status") in store.OCC_TERMINAL:
                return wkey
    except Exception:                                           # noqa: BLE001
        return entry.get("last_fired_day")
    return None


def holds_dispatch(store, schedule_id: str, host: str | None) -> bool:
    """True when this schedule's force is the active dispatch on ``host`` (#189). A newer
    force on the same aGate supersedes the row, so a rule that was taken over holds
    nothing. Never raises."""
    try:
        return any(d.get("schedule_id") == schedule_id
                   for d in store.active_dispatches(host=host))
    except Exception:                                           # noqa: BLE001
        return False


#: Dwell (entry_hold_s) timers — when conditions first met, keyed by
#: "gateway:entry". In-memory: a restart restarts the hold, which is the safe
#: direction (never fire earlier than the hold demands).
_dwell_since: dict[str, dt.datetime] = {}

#: Whether each entry's window was inside last tick, keyed "gateway:entry". Used
#: to detect the closing edge so exit-tagged HA actions fire once when a window ends.
_window_inside: dict[str, bool] = {}
#: The occurrence key of the window that is currently open. At the exit edge the
#: clock has usually moved past the window, so `window_now` no longer names the
#: run that is ending — the key has to be remembered from when it opened.
_window_key: dict[str, str] = {}
#: The open window's start and end (epoch seconds, None when unknown), kept from when it
#: opened for the same reason, so an On exit message can still say ``schedule.started_at``
#: and ``schedule.ends_at``.
_window_span: dict[str, tuple[float | None, float | None]] = {}

#: Last day a "gated" audit line was logged per entry, so a window that is blocked
#: by its conditions is recorded once (not every tick).
_gated_day: dict[str, str] = {}


def gate_reason(entry: dict, snapshot: dict) -> str:
    """A human reason a gate did not pass — the first failing leaf with its live
    value, e.g. ``battery.soc_pct < 20 (live=27.05)``. This is the audit detail."""
    trace: list[dict] = []
    evaluate(entry.get("conditions") or [], snapshot, entry.get("match", "all"), trace)
    fails = [r for r in trace if not r.get("result")]
    if not fails:
        return "entry conditions not met"
    def fmt(r: dict) -> str:
        rhs = r.get("value")
        if r.get("value_kind") == "sensor":
            rhs = r.get("value_sensor")
        elif r.get("op") == "between":
            rhs = f"{r.get('value')}..{r.get('value2')}"
        return f"{r.get('sensor')} {r.get('op')} {rhs} (live={r.get('live_value')})"
    head = "; ".join(fmt(r) for r in fails[:2])
    return head + ("" if len(fails) <= 2 else f"; +{len(fails) - 2} more")



def _guard_ok(guard: dict | None, snapshot: dict) -> bool:
    """An HA action's optional guard — run the action only if it currently holds.
    ``guard`` is either a single leaf ({sensor,op,value}) or a {match,conditions}
    tree; absent/empty means no guard (always run). Missing data fails closed."""
    if not guard:
        return True
    if isinstance(guard, dict) and "conditions" in guard:
        return evaluate(guard.get("conditions") or [], snapshot, guard.get("match", "all"))
    return evaluate([guard], snapshot)


def _fire_ha_phase(entry: dict, phase: str, *, settings, client, store,
                   snapshot: dict, host: str | None,
                   gateway_id: str | None = None) -> list[str]:
    """Run the entry's HA actions tagged for this edge (``fire`` on entry / ``exit``
    on window close; ``both`` runs on each), each gated by its own guard. Messages name
    ``gateway_id``, the gateway the schedule ran on (#577)."""
    out: list[str] = []
    for ha in entry.get("ha_actions") or []:
        if ha.get("actionable"):        # sent by the ask step, with its buttons (#576)
            continue
        if (ha.get("when") or "fire") not in (phase, "both"):
            continue
        if not _guard_ok(ha.get("guard"), snapshot):
            continue
        akind = "ha_service" if (ha.get("ha_kind") == "service") else "notify"
        out.append(run_action({**ha, "kind": akind}, settings=settings,
                              client=client, store=store, snapshot=snapshot, host=host,
                              gateway_id=gateway_id))
    return out


def build_snapshot(settings, store, state: dict, *, host: str | None, gateway_id: str | None,
                   now: dt.datetime, modbus_host: str | None = None,
                   tick: bool = False) -> dict[str, Any]:
    """Every value a condition or a ``%var%`` can read, for one gateway (#580): the tick,
    the editor's Test / Evaluate and Run now all use this one. ``tick``: this is the
    scheduler's own tick, which feeds the billing accumulators; anything else only reads
    them."""
    from . import billing
    snapshot = snapshot_from_state(state)
    _gw = _state.get_gateway(gateway_id) if gateway_id else None
    snapshot.update(device_snapshot(getattr(_gw, "last_summary", None),
                                    getattr(_gw, "device_extras", None)))   # circuits, V2L, generator (#698)
    snapshot["grid.offgrid_min"] = offgrid_min(state, now.timestamp())   # on the tick's clock
    snapshot.update(net_health_snapshot(store, gateway_id, now.timestamp(),
                                        (state or {}).get("net_in_use") is not None))   # #944
    snapshot.update(identity_snapshot(store, gateway_id))   # gateway, site, bridge, reserve
    snapshot.update(cloud_link_snapshot(settings, store, gateway_id, now))   # Storm Hedge, app messages, links
    snapshot.update(ha_snapshot(store))     # exposed HA entities are conditions too
    snapshot.update(solar_snapshot(settings, store, gateway_id, tick=tick,
                                   now_ts=now.timestamp()))   # weather + solar forecast, the site's
    snapshot.update(nem_snapshot(settings, store, gateway_id))   # tariff.spot_price (AEMO NEM, the site's region)
    snapshot.update(ha_price_snapshot(settings, store))   # HA price entity -> tariff.spot_price/feed_in_price (wins over NEM)
    snapshot.update(tariff_snapshot(store, gateway_id, now))   # tariff.* + service.*
    snapshot.update(billing_snapshot(store, gateway_id, now))   # tariff.*_window_active
    _dyn = apply_dynamic_pricing(snapshot, settings, store, gateway_id)   # per-tariff wholesale override
    price_events(snapshot, settings)            # tariff.price_spike, HA demand window (#582)
    from . import dynamic_price
    dynamic_price.fill_missing(snapshot)        # every dynamic-pricing attribute; None if none
    if tick:
        snapshot.update(billing.billing_tick(store, gateway_id, snapshot.get("grid.power_w"),
                                             now, dynamic_rate=_dyn))   # demand/energy/bonus/charge
        from . import price_series
        price_series.record(store, gateway_id, _dyn, now.timestamp(),   # the bill's prices (#910)
                            source=(shared_dynamic_provider(settings) or {}).get("source"))
    else:
        snapshot.update(billing.billing_read(store, gateway_id, now))   # read only: never accrues
    snapshot.update(billing.fixed_snapshot(store, gateway_id, now))   # fixed.* (pure accrual)
    try:
        from . import system_setup
        snapshot.update(system_setup.snapshot(store, settings, gateway_id, host))   # system.* (derived+override)
    except Exception:  # noqa: BLE001
        pass
    # Installed, as System Setup has it (derived, or the user's choice) (#698)
    for sid, src in (("generator.installed", "system.generator_input"),
                     ("v2l.installed", "system.v2l")):
        v = snapshot.get(src)
        snapshot[sid] = None if v is None else int(bool(v))
    snapshot.update(const_snapshot(store))   # const.* automation constants
    snapshot.update(datetime_snapshot(settings, store, gateway_id, now))   # time.*/date.*, site clock (#958)
    # Modbus (SunSpec 702) target: an explicit modbus_host when the poller resolved one
    # (empty string = skip, e.g. a mock with no Modbus); else fall back to host.
    snapshot.update(ratings_snapshot(modbus_host if modbus_host is not None else host))   # ratings.* from Modbus 702 (cached)
    snapshot.update(derived_snapshot(snapshot))   # battery.* derived (needs const.* + ratings.*)
    return snapshot


def tick(*, settings, client, store, state: dict, host: str | None = None,
         gateway_id: str | None = None, now: dt.datetime | None = None,
         modbus_host: str | None = None) -> list[dict]:
    """Evaluate every schedule once. Returns what happened, for the log and the UI.

    Called from the poller loop, so it inherits the poll interval — a schedule
    cannot react faster than the bridge reads the gateway, which is worth knowing
    before relying on a short window. Every tick is one gateway's (#379): with no
    ``gateway_id`` nothing is evaluated, never every schedule.
    """
    if not gateway_id:
        return []
    # The SITE's clock, not the container's. docs/TIMEZONES.md: a schedule rule is authored
    # in site wall-clock. Aware, so every .timestamp() below converts correctly; falls back
    # to container-local (also aware) when the gateway cannot be read, which is what this
    # did everywhere before.
    if now is None:
        now, _ = site_time.now_site(settings, host)
    snapshot = build_snapshot(settings, store, state, host=host, gateway_id=gateway_id,
                              now=now, modbus_host=modbus_host, tick=True)
    fired: list[dict] = []
    ready: list[dict] = []
    # Debug monitor (#345): each enabled schedule's state as this tick decided it.
    mon: dict[str, tuple[str, str]] = {}
    seen: list[dict] = []
    for entry in store.schedules():
        # A schedule fires only on its own gateway's tick, so a battery action targets
        # the right aGate. Every schedule names its gateway (#379); one that doesn't
        # (saved before #379 and not yet bound at start-up) runs nowhere.
        bound = entry.get("gateway_id") or ""
        # "all" means every gateway evaluates this rule on its own tick, producing one
        # run and one resource claim per gateway (BR-45). Only an exact "all" widens
        # the scope — an unrecognised value falls through to the narrower behaviour.
        scope_all = str(entry.get("gateway_scope") or "one").lower() == "all"
        entry["_scope_all"] = scope_all
        if not scope_all and bound != gateway_id:
            continue
        dkey = f"{gateway_id or ''}:{entry['id']}"
        if entry.get("enabled"):
            seen.append(entry)

        # The window can close two ways: time (fire_at + duration elapses) OR an
        # optional EXIT condition tree becoming true mid-window ("end early when…").
        # The effective window is open only while time-inside AND the exit gate is
        # not (yet) satisfied.
        was_inside = _window_inside.get(dkey)
        tt = entry.get("trigger_type") or "daily"
        state, wkey, wend, occ_date = window_now(entry, now)
        cal_ok = _calendar_ok(entry, occ_date)[0]
        if tt == "always":
            # No time window — the entry conditions ARE the window (continuous).
            time_inside = bool(entry.get("enabled") and cal_ok and evaluate(
                entry.get("conditions") or [], snapshot, entry.get("match", "all")))
            # Each activation is its own occurrence (#190). The fixed key 'always' was
            # finished by the first run, so no later rising edge ever fired again.
            if time_inside:
                wkey = (_window_key.get(dkey) if was_inside else None) \
                    or f"always:{int(now.timestamp())}"
        else:
            time_inside = bool(entry.get("enabled") and cal_ok and state == "inside")
        entry["_wkey"], entry["_wend"] = wkey, wend
        if entry_ask(entry) and time_inside:
            _restore_ask(entry, store=store, gateway_id=gateway_id, wkey=wkey)
        exit_conds = entry.get("exit_conditions") or []
        exit_now = bool(exit_conds) and time_inside and evaluate(
            exit_conds, {**snapshot, **_ask_answer(entry, gateway_id)},
            entry.get("exit_match", "all"))
        effective_inside = time_inside and not exit_now

        # Exit edge: the window was open last tick and has now closed (time OR exit
        # condition) — fire the exit-tagged HA actions once (guarded), regardless of
        # whether the entry action ran, and release a force dispatch as a safety net.
        if was_inside and not effective_inside:
            asked = _asks.get(dkey) or {}
            if (asked.get("decided") or ("",))[0] == "skip" and any(
                    (ha.get("when") or "fire") in ("exit", "both") for ha in entry.get("ha_actions") or []):
                # Ask skipped this run: nothing started, so nothing ends (owner,
                # 2026-11-12: no conflicts between Ask and the notify rows).
                exit_res = []
                store.log_schedule_event(entry["id"], entry["name"], "skipped",
                                         "On exit actions not sent: Ask skipped this run",
                                         gateway_id=gateway_id or "")
            else:
                exit_res = _fire_ha_phase(
                    entry, "exit", settings=settings, client=client, store=store,
                    snapshot={**snapshot, **run_context(
                        {**entry, "_span": _window_span.get(dkey)}, gateway_id=gateway_id,
                        now=now, phase="exit", snapshot=snapshot)},
                    host=host, gateway_id=gateway_id)
            # BR-50: put back what this rule overrode. Opt-in, because "leave it where
            # the rule left it" is a legitimate intent and changing it under existing
            # rules would be a silent behaviour change.
            if entry.get("restore_on_exit"):
                restored = _restore_prior(entry, store=store, settings=settings,
                                          client=client, snapshot=snapshot, host=host,
                                          gateway_id=gateway_id,
                                          wkey=_window_key.get(dkey) or wkey)
                if restored:
                    exit_res.append(restored)
            # Release only the force this rule holds (#189): never one it did not start
            # (gated all window, or a refusal) or one another rule or client took over.
            if ((entry.get("action") or {}).get("kind")) == "force":
                if holds_dispatch(store, entry["id"], host):
                    exit_res.append(_force_dispatch(
                        entry["action"], host=host, window_min=0, gateway_id=gateway_id,
                        store=store, release=True, schedule_id=entry["id"]))
                else:
                    exit_res.append("no release: this schedule did not hold the force")
            why = ("exit condition met" if (time_inside and exit_now)
                   else "window closed")
            if time_inside and exit_now and entry.get("origin") == "smart_dispatch":
                why = "basis no longer holds: " + ("; ".join(
                    c.get("why") or c.get("sensor") for c in exit_conds
                    if not _is_tree(c) and evaluate([c], snapshot)) or "exit condition met")
            if exit_res or exit_now:
                store.log_schedule_event(entry["id"], entry["name"], "exit",
                                         (f"{why}: " + "; ".join(exit_res)) if exit_res else why,
                                         gateway_id=gateway_id or "")
            if time_inside and exit_now and entry.get("origin") == "smart_dispatch":
                # Its basis no longer holds (#876): say which part.
                gone = [c.get("why") or c.get("sensor") for c in exit_conds
                        if not _is_tree(c) and evaluate([c], snapshot)]
                notify_run(store, "smart_dispatch_ended", entry["name"], gateway_id,
                           "; ".join(gone) or "exit condition met")
            elif time_inside and exit_now:               # ended early (#581)
                notify_run(store, "schedule_aborted", entry["name"], gateway_id,
                           "ended early: exit condition met")
        _window_inside[dkey] = effective_inside
        if effective_inside:
            if _window_key.get(dkey) != (wkey or now.date().isoformat()):
                _window_span[dkey] = (_run_started_ts(entry, now, "fire"), entry.get("_wend"))
            _window_key[dkey] = wkey or now.date().isoformat()
        else:
            _window_key.pop(dkey, None)
            _window_span.pop(dkey, None)

        ok, reason = due(entry, now, snapshot, _last_fired(entry, store, gateway_id, wkey))
        # Do not START a dispatch that the exit gate says should already be closed.
        if ok and exit_now:
            ok, reason = False, "exit condition already holds"
        # 'always' fires on the rising edge only, not every tick while its conditions hold.
        if ok and tt == "always" and was_inside and not _asking(dkey, wkey):
            ok, reason = False, "already active"
        if not ok:
            mon[entry["id"]] = _monitor_state(entry, reason, snapshot, effective_inside,
                                              exit_now)
            _dwell_since.pop(dkey, None)     # a failing/idle gate resets the hold
            # Audit WHY it did nothing while its window is open — once per day.
            if reason == "entry conditions not met":
                day = now.date().isoformat()
                if _gated_day.get(dkey) != day:
                    _gated_day[dkey] = day
                    store.log_schedule_event(entry["id"], entry["name"], "gated",
                                             gate_reason(entry, snapshot),
                                             gateway_id=gateway_id or "")
            continue
        # Duration hold: conditions must stay true continuously for entry_hold_s.
        hold = int(entry.get("entry_hold_s") or 0)
        if hold > 0:
            started = _dwell_since.get(dkey)
            if started is None:
                started = _dwell_since[dkey] = now
                store.log_schedule_event(
                    entry["id"], entry["name"], "waiting",
                    f"conditions met — holding {hold}s before firing",
                    gateway_id=gateway_id or "")
            if (now - started).total_seconds() < hold:
                left = hold - int((now - started).total_seconds())
                mon[entry["id"]] = ("holding", f"{left}s left of the {hold}s hold")
                continue
            # Served: kept, so a retry after a failed attempt doesn't wait the hold again
            # (#203). It resets above once the conditions stop holding or the run is done.
        # Ready to fire — but hold for priority resolution (a higher-priority entry on
        # the same target may pre-empt this one within this same tick).
        mon[entry["id"]] = ("ready", "conditions met")
        ready.append(entry)

    # ── priority resolution ──────────────────────────────────────────────────
    # Entries with a gateway ACTION contend for their target (gateway_id, or the
    # default); the highest priority wins the target for the day, the rest are
    # deferred. Notify-only entries never contend — they always fire.
    contenders: dict[str, list[dict]] = {}
    to_fire: list[dict] = []
    for e in ready:
        # An all-scope rule claims THIS tick's gateway, not the one it is nominally
        # bound to — otherwise every gateway would contend for a single resource and
        # all but one would be deferred against a battery they were never driving.
        claim_gw = gateway_id if e.get("_scope_all") else (e.get("gateway_id") or gateway_id)
        res = resource_for(e.get("action"), claim_gw)
        if res:
            e["_resource"] = res
            contenders.setdefault(res, []).append(e)
        else:
            to_fire.append(e)                       # claims nothing: never contends
    # A wildcard circuit claim overlaps every specific circuit on its gateway, so those
    # groups are merged before a winner is picked — otherwise two rules that genuinely
    # fight would each "win" their own group and both dispatch.
    for key in sorted(contenders, key=lambda k: (not k.endswith(":*"), k)):
        if key.endswith(":*"):
            for other in [k for k in contenders if k != key and resources_contend(key, k)]:
                contenders[key] += contenders.pop(other)
    # (1) same-tick priority: one winner per target; the rest are skipped WITH A REASON.
    winners: list[dict] = []
    for tgt, group in contenders.items():
        if len(group) > 1:
            group.sort(key=winner_key)
            top = group[0]
            for loser in group[1:]:
                detail = (f"deferred — '{top['name']}' (priority {int(top.get('priority') or 0)}) "
                          f"holds {tgt.partition('/')[2] or tgt} this occurrence; this rule "
                          f"is priority {int(loser.get('priority') or 0)}")
                # Record it on the occurrence rather than only marking the day fired:
                # "why didn't mine run" must be answerable from the run itself, and a
                # loser is `skipped`, not `failed` — nothing went wrong, it was outranked.
                _settle_loser(loser, store=store, gateway_id=gateway_id, now=now,
                              reason=detail)
                store.log_schedule_event(loser["id"], loser["name"], "deferred", detail,
                                         gateway_id=gateway_id or "")
                notify_run(store, "schedule_aborted", loser["name"], gateway_id, detail)
                mon[loser["id"]] = ("skipped", detail)
        winners.append(group[0])
    # (2) conflict with an ACTIVE dispatch already held by ANOTHER schedule (a force
    # dispatch from a previous tick still running). Only force actions hold control.
    try:
        active_owners = {d.get("schedule_id") for d in store.active_dispatches(host=host)}
    except Exception:                                # noqa: BLE001
        active_owners = set()
    active_owners.discard(None)
    for w in winners:
        others = active_owners - {w["id"]}
        if (w.get("action") or {}).get("kind") == "force" and others:
            # Priority holds across ticks (#196): a running force is not taken over by a
            # rule of lower priority, whatever its If busy setting.
            holder = next((h for h in (store.schedule(o) for o in sorted(others))
                           if h and int(h.get("priority") or 0) > int(w.get("priority") or 0)),
                          None)
            if holder is not None:
                detail = (f"deferred — '{holder['name']}' (priority "
                          f"{int(holder.get('priority') or 0)}) is running a force on this "
                          f"battery; this rule is priority {int(w.get('priority') or 0)}")
                _settle_loser(w, store=store, gateway_id=gateway_id, now=now, reason=detail)
                store.log_schedule_event(w["id"], w["name"], "deferred", detail,
                                         gateway_id=gateway_id or "")
                notify_run(store, "schedule_aborted", w["name"], gateway_id, detail)
                mon[w["id"]] = ("skipped", detail)
                continue
            pol = (w.get("conflict") or "override").lower()
            if pol == "defer":
                # Settled on this gateway's run, so a scope-"all" rule defers per gateway.
                _settle_loser(w, store=store, gateway_id=gateway_id, now=now,
                              reason="deferred — the battery is already under another "
                                     "dispatch (conflict=defer)")
                store.log_schedule_event(w["id"], w["name"], "deferred",
                    "deferred — the battery is already under another dispatch (conflict=defer)",
                    gateway_id=gateway_id or "")
                notify_run(store, "schedule_aborted", w["name"], gateway_id,
                           "deferred — the battery is already under another dispatch")
                mon[w["id"]] = ("deferred", "the battery is already under another dispatch "
                                            "(conflict=defer)")
                continue
            if pol == "wait":
                store.log_schedule_event(w["id"], w["name"], "waiting",
                    "waiting — battery busy with another dispatch (conflict=wait); will retry",
                    gateway_id=gateway_id or "")
                mon[w["id"]] = ("deferred", "waiting — the battery is busy with another "
                                            "dispatch (conflict=wait)")
                continue                             # not marked fired -> retries next tick
            # override: fall through and take control
        to_fire.append(w)

    for entry in to_fire:
        # Register the run BEFORE attempting it. This is what makes a failure that
        # never produces a log line still visible afterwards: the row exists whether
        # or not anything happens next, so "nothing in the history" stops meaning
        # "we cannot tell".
        occ = _claim_run(entry, store=store, gateway_id=gateway_id, now=now)
        if occ is not None:
            if occ.get("status") in store.OCC_TERMINAL:
                mon[entry["id"]] = ("done", f"this occurrence is settled ({occ.get('status')})")
                continue                       # already settled this occurrence
            if occ.get("status") == "paused":  # held by the user until Resume (#200)
                mon[entry["id"]] = ("paused", "paused by user; Resume to run it again")
                continue
            now_ts = now.timestamp()
            if occ.get("status") == "failed" and not retry_due(occ, now_ts):
                n = int(occ.get("attempts") or 0)
                wait = retry_delay_s(n) - (now_ts - float(occ.get("last_attempt_ts") or now_ts))
                mon[entry["id"]] = ("retrying", f"{n} attempt(s); last: "
                                    f"{occ.get('reason') or 'failed'}; next try in {wait:.0f}s")
                continue                       # backing off; the window is still open
        # A force that comes due while the Modbus client is paused is missed, not
        # retried (#1024): the run is settled, so Resume brings no catch-up burst.
        why_paused = _force_paused(entry, host)
        if why_paused:
            if occ is not None:
                store.finish_occurrence(occ["id"], status="missed", reason=why_paused,
                                        now=now.timestamp())
            store.mark_schedule_fired(entry["id"], entry.get("_wkey")
                                      or now.date().isoformat(), why_paused)
            store.log_schedule_event(entry["id"], entry["name"], "missed", why_paused,
                                     gateway_id=gateway_id or "")
            mon[entry["id"]] = ("skipped", why_paused)
            continue
        if entry_ask(entry):
            step, detail = _ask_step(entry, store=store, gateway_id=gateway_id, now=now,
                                     snapshot=snapshot, occ=occ)
            if step == "wait":
                mon[entry["id"]] = ("holding", detail)
                continue
            if step == "skip":
                if occ is not None:
                    store.finish_occurrence(occ["id"], status="skipped", reason=detail)
                store.mark_schedule_fired(entry["id"], entry.get("_wkey")
                                          or now.date().isoformat(), detail)
                mon[entry["id"]] = ("skipped", detail)
                continue
        if occ is not None:
            now_ts = now.timestamp()
            entry["_occ_id"] = occ["id"]
            entry["_occ_attempts"] = int(occ.get("attempts") or 0) + 1
            store.occurrence_attempt(occ["id"], now=now_ts)
            # BR-50: capture BEFORE the write, and only on the first attempt — a retry
            # would otherwise capture the value this rule itself just set, and "restore"
            # the override instead of undoing it.
            if entry.get("restore_on_exit") and not occ.get("prior_state"):
                prior = capture_prior(entry.get("action"), snapshot)
                if prior is not None:
                    try:
                        store.set_prior_state(occ["id"], prior)
                    except Exception as e:  # noqa: BLE001
                        log.warning("Could not record the prior state for %s: %s",
                                    entry.get("id"), e)
        res = _fire_entry(entry, settings=settings, client=client, store=store,
                          snapshot=snapshot, host=host, gateway_id=gateway_id, now=now)
        if entry_ask(entry):
            _asks[f"{gateway_id or ''}:{entry['id']}"]["open"] = False
        fired.append(res)
        mon[entry["id"]] = (("running", f"fired: {res.get('result')}") if res.get("ok")
                            else ("retrying", f"attempt {int(entry.get('_occ_attempts') or 1)}"
                                              f" failed: {res.get('result')}"))
    _monitor_observe(seen, mon, snapshot=snapshot, gateway_id=gateway_id, now=now)
    return fired


def _force_paused(entry: dict, host: str | None) -> str:
    """Why this run is missed: its action is a force and the Modbus client (this bridge)
    is paused for its gateway; '' otherwise."""
    if ((entry.get("action") or {}).get("kind")) != "force":
        return ""
    from . import battery_control
    rec = battery_control.pause_for(host)
    if rec is None:
        return ""
    return (f"{battery_control.PAUSED_PHRASE} until {battery_control.hhmm(rec['until'], host)}"
            + (f" ({rec['reason']})" if rec.get("reason") else ""))


def _monitor_state(entry: dict, reason: str, snapshot: dict, inside: bool,
                   exit_now: bool) -> tuple[str, str]:
    """Monitor state for a schedule that did not fire this tick (#345)."""
    if reason == "entry conditions not met":
        return "blocked", gate_reason(entry, snapshot)
    if reason == "exit condition already holds":
        return "blocked", reason
    if reason in ("already fired this occurrence", "already active"):
        if str(entry.get("last_result") or "").startswith("deferred"):
            return "skipped", "deferred this occurrence: another rule or dispatch held the target"
        if "skipped this run" in str(entry.get("last_result") or ""):
            return "skipped", entry["last_result"]          # Ask before continuing (#374 P4)
        if inside and not exit_now:
            return "running", ("fired; the exit conditions are not met yet"
                               if entry.get("exit_conditions") else "fired; the window is open")
        return "done", "finished this occurrence"
    return "idle", reason


def _monitor_observe(seen: list[dict], mon: dict, *, snapshot: dict,
                     gateway_id: str | None, now: dt.datetime) -> None:
    """Write this tick's lines to the debug monitor. Never raises into the tick."""
    try:
        from . import sched_monitor
        ts = now.timestamp()
        for e in seen:
            state, detail = mon.get(e["id"], ("idle", ""))
            sched_monitor.record(gateway_id=gateway_id, entry=e, state=state,
                                 detail=detail, snapshot=snapshot, now=ts)
    except Exception as e:  # noqa: BLE001
        log.debug("Scheduler monitor failed: %s", e)


#: What each action actually DRIVES. Exclusivity is per RESOURCE, not per gateway —
#: the lesson the Modbus Bridge paid for and wrote down (RUNTIME_DESIGN §6.6): before
#: this split, an entry that commanded nothing on the battery still held the gateway
#: and "starved every schedule on that gateway while dispatching nothing itself".
#:
#: `force`, `set_mode` and `reserve_soc` are one resource because they are one
#: behaviour — a mode change during a force dispatch is a genuine fight over the same
#: battery. `offgrid` throws the transfer switch, which is different hardware.
#: `smart_circuit` is scoped to the individual circuit, so two rules driving two
#: different circuits do not contend at all.
ACTION_RESOURCE: dict[str, str] = {
    "force": "battery",
    "set_mode": "battery",
    "reserve_soc": "battery",
    "offgrid": "grid",
    "smart_circuit": "circuit",
    "notify": "",            # commands nothing on the gateway; never contends
}


def resource_for(action: dict | None, gateway_id: str | None) -> str:
    """The exclusive resource this action claims, or '' if it claims nothing.

    An unrecognised kind claims a resource named after ITSELF rather than the battery:
    a future action that drives something new must contend with its own kind, not
    block the battery by default. Guessing wide here is what caused the starvation.
    """
    kind = (action or {}).get("kind") or ""
    if not kind:
        return ""
    res = ACTION_RESOURCE.get(kind, f"other:{kind}")
    if not res:
        return ""
    gw = gateway_id or "_default"
    if res == "circuit":
        circuit = (action or {}).get("circuit")
        # No circuit named = we cannot tell which one, so claim them all rather than
        # claim none; an unscoped circuit write is the broader claim, not the narrower.
        res = f"circuit:{circuit}" if circuit not in (None, "") else "circuit:*"
    return f"{gw}/{res}"


def resources_contend(a: str, b: str) -> bool:
    """Do two resource claims collide? Identical claims do; so does a wildcard
    circuit claim against any specific circuit on the same gateway."""
    if not a or not b:
        return False
    if a == b:
        return True
    ga, _, ra = a.partition("/")
    gb, _, rb = b.partition("/")
    if ga != gb:
        return False
    if ra.startswith("circuit:") and rb.startswith("circuit:"):
        return ra.endswith(":*") or rb.endswith(":*")
    return False


#: Settings a rule can override and put back (BR-50). A value is captured at the
#: moment of override and replayed at exit. Only the operating mode is here: it is the
#: one overridable setting the poller's snapshot carries, so it is the one whose prior
#: value can be read without an extra gateway round-trip at the worst possible moment.
#: Smart circuits and off-grid are overridable too but are NOT in the snapshot — see
#: FEAT-RESTORE-CIRCUIT-OFFGRID. `force` needs none of this: it auto-releases.
RESTORABLE: dict[str, str] = {"set_mode": "mode.name"}


def capture_prior(action: dict | None, snapshot: dict) -> dict | None:
    """What this action is about to overwrite, or None if nothing restorable.

    Captured BEFORE the write, from the live snapshot. A capture that cannot read the
    old value returns None rather than a guess — restoring to a guessed setting is
    worse than leaving the override in place, because it looks deliberate.
    """
    kind = (action or {}).get("kind") or ""
    key = RESTORABLE.get(kind)
    if not key:
        return None
    was = snapshot.get(key)
    if was in (None, ""):
        return None
    return {"kind": kind, "key": key, "value": was}


def _restore_prior(entry: dict, *, store, settings, client, snapshot: dict,
                   host: str | None, gateway_id: str | None, wkey: str) -> str:
    """Put back what this run overrode. Never raises — a failed restore is reported,
    not propagated, or one stuck device would stop the whole exit path."""
    try:
        prior = store.prior_state(schedule_id=entry["id"],
                                  gateway_id=gateway_id or "",
                                  occurrence_key=wkey)
    except Exception as e:  # noqa: BLE001
        log.warning("Could not read the prior state for %s: %s", entry.get("id"), e)
        return ""
    if not prior:
        return ""
    want = prior.get("value")
    if snapshot.get(prior.get("key")) == want:
        return ""                     # already back where it was; say nothing
    try:
        out = run_action({"kind": prior["kind"], "mode": want}, settings=settings,
                         client=client, store=store, snapshot=snapshot, host=host,
                         gateway_id=gateway_id, schedule_id=entry["id"],
                         schedule_name=entry.get("name"))
        return f"restored {prior['key']} -> {want} ({out})"
    except Exception as e:  # noqa: BLE001
        return f"could NOT restore {prior['key']} to {want}: {e}"


def winner_key(entry: dict):
    """Sort key for conflict resolution: highest priority, then OLDEST.

    Tie-breaking on `created_at` rather than on name matters more than it looks. Sorting
    by name meant renaming a rule could change which of two equal-priority rules won the
    battery — a conflict resolved by a cosmetic edit. Age is stable, and it encodes the
    right intent: a rule added later does not displace an established one (BR-46).
    """
    return (-int(entry.get("priority") or 0),
            float(entry.get("created_at") or 0.0),
            str(entry.get("id") or ""))


def _settle_loser(entry: dict, *, store, gateway_id, now, reason: str) -> None:
    """Close out a rule that lost a conflict: skipped, with the winner named.

    The OCCURRENCE status is `skipped` — nothing malfunctioned, it was outranked, and
    the state set has no `deferred`. The user-facing word stays "deferred" in the log
    and in `last_result`, because that is what it has always been called here and
    renaming it would churn vocabulary for no gain. Terminal for this occurrence, which
    preserves the existing once-per-day behaviour while finally recording WHY.

    Never raises.
    """
    try:
        occ = _claim_run(entry, store=store, gateway_id=gateway_id, now=now)
        if occ is not None and occ.get("status") not in store.OCC_TERMINAL:
            store.finish_occurrence(occ["id"], status="skipped", reason=reason)
        store.mark_schedule_fired(entry["id"], entry.get("_wkey")
                                  or now.date().isoformat(), "deferred")
    except Exception as e:  # noqa: BLE001
        log.warning("Could not record the skipped run for %s: %s", entry.get("id"), e)


def _claim_run(entry: dict, *, store, gateway_id: str | None, now: dt.datetime):
    """Record this run as expected, and return it. Never raises: a scheduler that
    cannot write its queue must still dispatch, or a bookkeeping fault becomes an
    outage."""
    try:
        wend = entry.get("_wend")
        if wend is None:
            wend = _window_end_ts(entry, now)
        occ = store.claim_occurrence(
            schedule_id=entry["id"], name=entry.get("name") or "",
            gateway_id=gateway_id or "",
            occurrence_key=entry.get("_wkey") or now.date().isoformat(),
            due_ts=now.timestamp(), window_end_ts=wend, now=now.timestamp())
        if occ is not None:
            # `coalesce`: a backlog left by downtime collapses into this run rather
            # than replaying window by window into conditions that have moved on.
            for old in store.coalesce_occurrences(
                    schedule_id=entry["id"], gateway_id=gateway_id or "",
                    keep_id=occ["id"], keep_due_ts=float(occ["due_ts"]),
                    now=now.timestamp()):
                log.info("Schedule %r: run %s coalesced into %s",
                         entry.get("name"), old.get("occurrence_key"),
                         occ.get("occurrence_key"))
                try:
                    store.log_schedule_event(
                        entry["id"], entry.get("name") or "", "coalesced",
                        f"run {old.get('occurrence_key')} was still open and was "
                        f"collapsed into {occ.get('occurrence_key')}",
                        gateway_id=gateway_id or "")
                except Exception:  # noqa: BLE001
                    pass
        return occ
    except Exception as e:  # noqa: BLE001
        log.warning("Could not record the run for %s: %s", entry.get("id"), e)
        return None


#: Retry backoff for a failed run, within its own window. The scheduler ticks every
#: 15s, so retrying on every tick would hammer an unreachable gateway 360 times in a
#: 90-minute window and fill the history with noise. Grows from half a minute to ten.
RETRY_BASE_S = 30.0
RETRY_CAP_S = 600.0


def retry_delay_s(attempts: int) -> float:
    """How long to wait after `attempts` failures before trying again."""
    if attempts <= 0:
        return 0.0
    return min(RETRY_CAP_S, RETRY_BASE_S * (2 ** (attempts - 1)))


def retry_due(occ: dict, now_ts: float) -> bool:
    """Is a previously-failed run ready for another attempt?"""
    last = occ.get("last_attempt_ts")
    if not last:
        return True
    return (now_ts - float(last)) >= retry_delay_s(int(occ.get("attempts") or 0))


def _hhmm(ts: float | None, now: dt.datetime) -> str | None:
    """Epoch seconds as HH:MM on ``now``'s clock (the gateway's, in the tick)."""
    if ts is None:
        return None
    return dt.datetime.fromtimestamp(float(ts), now.tzinfo or dt.timezone.utc).strftime("%H:%M")


def _run_started_ts(entry: dict, now: dt.datetime, phase: str) -> float | None:
    """When this run's window opened: an Always run when it activated, a timed window its
    end less its length; else, as it fires, now. None when it can't be told."""
    wkey = str(entry.get("_wkey") or "")
    if wkey.startswith("always:"):
        try:
            return float(wkey.split(":", 1)[1])
        except ValueError:
            pass
    wend, dur = entry.get("_wend"), int(entry.get("duration_min") or 0)
    if wend is not None and dur > 0:
        return float(wend) - dur * 60
    return now.timestamp() if phase == "fire" else None


def held_conditions(entry: dict, snapshot: dict) -> str:
    """The entry conditions that hold, as the audit writes a failing one:
    ``battery.soc_pct < 50 (live=41.6)``. Empty with no conditions."""
    trace: list[dict] = []
    evaluate(entry.get("conditions") or [], snapshot, entry.get("match", "all"), trace)
    def fmt(r: dict) -> str:
        rhs = r.get("value_sensor") if r.get("value_kind") == "sensor" else r.get("value")
        if r.get("op") == "between":
            rhs = f"{r.get('value')}..{r.get('value2')}"
        return f"{r.get('sensor')} {r.get('op')} {rhs} (live={r.get('live_value')})"
    return "; ".join(fmt(r) for r in trace if r.get("result"))


def run_context(entry: dict, *, gateway_id: str | None, now: dt.datetime,
                phase: str, snapshot: dict | None = None) -> dict[str, Any]:
    """`%run.*%` / `%schedule.*%` variables for a templated message.

    Sensor values alone cannot say what HAPPENED: "SoC is 38%" is not "the overnight
    charge is on its third attempt". These live in the same `%name%` namespace as the
    sensors, so a message mixes both without a second syntax to learn.

    ``schedule.reason`` is a Smart Dispatch plan's why (the text its "started. Why: …"
    notification sends), else the entry conditions that hold in ``snapshot``.
    """
    reason = entry.get("origin_reason") or held_conditions(entry, snapshot or {})
    span = entry.get("_span") or (_run_started_ts(entry, now, phase), entry.get("_wend"))
    return {
        "schedule.started_at": _hhmm(span[0], now),
        "schedule.ends_at": _hhmm(span[1], now),
        "schedule.reason": reason,
        "schedule.name": entry.get("name") or "",
        "schedule.id": entry.get("id") or "",
        "schedule.priority": int(entry.get("priority") or 0),
        "schedule.action": (entry.get("action") or {}).get("kind") or "none",
        "gateway.id": gateway_id or "",
        "run.phase": phase,
        "run.occurrence": entry.get("_wkey") or now.date().isoformat(),
        "run.attempt": int(entry.get("_occ_attempts") or 1),
        "run.at": now.strftime("%Y-%m-%d %H:%M"),
        "run.resource": (entry.get("_resource") or "").partition("/")[2],
        **_ask_answer(entry, gateway_id),
    }


def _fire_entry(entry: dict, *, settings, client, store, snapshot: dict,
                host: str | None, gateway_id: str | None, now: dt.datetime) -> dict:
    """Run one entry's gateway action + fire-phase HA actions, mark it fired, and log
    the outcome. Returns the fired-record for the tick's return list."""
    results: list[str] = []
    action = entry.get("action") or {}
    # The run's own context joins the sensor namespace for this entry only — a copy,
    # so one rule's variables can never leak into the next rule's message.
    snapshot = {**snapshot, **run_context(entry, gateway_id=gateway_id, now=now,
                                          phase="fire", snapshot=snapshot)}
    outcome: resilience.Outcome | None = None
    if action.get("kind"):
        outcome = run_action_outcome(
            action, settings=settings, client=client, store=store, snapshot=snapshot,
            host=host, window_min=int(entry.get("duration_min") or 0),
            gateway_id=gateway_id, schedule_id=entry["id"], schedule_name=entry["name"],
            window_end_ts=entry.get("_wend") if entry.get("_wend") is not None else _window_end_ts(entry, now))
        results.append(outcome.detail or outcome.render())
    # The On entry messages go once per run: a failed action is retried each tick, and
    # its messages would go again every time (owner, 2026-11-12: no conflicts).
    # The run's attempt count is on its occurrence row, so this holds across a restart.
    if int(entry.get("_occ_attempts") or 1) <= 1:
        results += _fire_ha_phase(entry, "fire", settings=settings, client=client,
                                  store=store, snapshot=snapshot, host=host,
                                  gateway_id=gateway_id)
    summary = "; ".join(results) or "nothing to do"
    # Decide on the VERDICT, not on the words. This used to be
    # `"failed" not in r`, so an action whose failure text did not happen to
    # contain that substring was recorded as a success — and an UNKNOWN write
    # was indistinguishable from a clean one (RUNTIME_DESIGN phase 3).
    ha_ok = all("failed" not in r and "NOT confirmed" not in r
                for r in results[1 if outcome is not None else 0:])
    if outcome is None:
        ok_all, unknown = ha_ok, False
    else:
        unknown = outcome.verdict is resilience.Verdict.UNKNOWN
        ok_all = ha_ok and outcome.verdict in (resilience.Verdict.OK,
                                               resilience.Verdict.SKIPPED)

    # Mark the occurrence fired ONLY on success. This is the fix for the defect that
    # started this work: the old code called mark_schedule_fired unconditionally, and
    # due() then refused to re-enter ("already fired this occurrence") — so a two-second
    # Wi-Fi blip at the moment a window opened burned the whole occurrence silently.
    # Leaving it unmarked is the entire retry mechanism: the next tick re-evaluates it,
    # bounded by the window, and sweep_missed closes it out if the window shuts first.
    occ_id = entry.get("_occ_id")
    # UNKNOWN is never treated as a failure to retry: the write may have landed,
    # and a retry would dispatch twice. It settles the occurrence and is reported
    # LOUDER than a failure, because nobody can say what the battery is doing.
    if unknown:
        if occ_id is not None:
            store.finish_occurrence(occ_id, status="unknown", reason=summary)
        store.mark_schedule_fired(entry["id"], entry.get("_wkey")
                                  or now.date().isoformat(), summary)
        # Severity comes from the store's status map (LOG_SEVERITY), so the
        # classification lives in one place rather than at every call site.
        store.log_schedule_event(entry["id"], entry["name"], "unknown", summary,
                                 gateway_id=gateway_id or "")
        log.warning("[%s] Schedule %r outcome unknown — the write may have landed; "
                    "NOT retrying: %s", gateway_id or "-", entry.get("name"), summary)
        return {"id": entry["id"], "name": entry["name"], "result": summary,
                "ok": False, "unknown": True}
    if ok_all:
        store.mark_schedule_fired(
            entry["id"], entry.get("_wkey") or now.date().isoformat(), summary)
        if occ_id is not None:
            store.finish_occurrence(occ_id, status="ok", outcome=summary)
        if entry.get("origin") == "smart_dispatch" and entry.get("origin_reason"):
            # Why the plan made it (#876): in the log, and pushed as it starts.
            summary = f"{summary} — why: {entry['origin_reason']}"
            notify_run(store, "smart_dispatch_started", entry["name"], gateway_id,
                       entry["origin_reason"])
        store.log_schedule_event(entry["id"], entry["name"], "fired", summary,
                                 gateway_id=gateway_id or "")
    else:
        if occ_id is not None:
            store.finish_occurrence(occ_id, status="failed", reason=summary)
        attempts = int(entry.get("_occ_attempts") or 1)
        store.log_schedule_event(
            entry["id"], entry["name"], "error",
            f"{summary} — attempt {attempts}; retrying in "
            f"{retry_delay_s(attempts):.0f}s while the window is open",
            gateway_id=gateway_id or "")
        # SCHEDULE_FAILED (#271). Retries inside the window merge into the same alert.
        alerts.raise_event(
            store, gateway_id, "SCHEDULE_FAILED",
            f"Schedule '{entry['name']}' failed on {actionable.gateway_name(gateway_id)} "
            f"(attempt {attempts}): {summary}. It is retried while its window is open.")
    return {"id": entry["id"], "name": entry["name"], "result": summary,
            "ok": ok_all}


def notify_run(store, event: str, name: str, gateway_id: str | None, detail: str, *,
               device_ids: list[str] | None = None) -> None:
    """A run that missed, was aborted or got no reply (#581): one app-log warning, and the
    push under its Scheduler trigger (switch and Send to), both in the same words and
    naming the gateway. ``device_ids``: the devices to tell instead of the trigger's
    Send to. Never raises."""
    from . import notify_engine
    gw = actionable.gateway_name(gateway_id)
    try:
        _, msg = actionable.templates().render(event, gateway=gw, schedule=name, detail=detail)
    except Exception:  # noqa: BLE001
        msg = f"Schedule '{name}' [{gw}]: {detail}"
    log.warning("%s", msg)
    if store is None:
        return
    try:
        notify_engine.fire(store, event, gateway=gw, device_ids=device_ids, logged=True,
                           schedule=name, detail=detail)
    except Exception as e:  # noqa: BLE001 — a notification never breaks the run
        log.warning("Notify [%s] failed: %s", event, e)


# ── "Ask before continuing" (#374 P4) ─────────────────────────────────────────
ASK_EVENT = "schedule_ask"
actionable.templates().register(Event(
    ASK_EVENT, "{schedule} ({gateway})", "{question}", variables=("schedule", "question"),
    description="A schedule's Ask before continuing step"))

#: Most buttons a question can offer.
ASK_MAX_CHOICES = 4

#: The question asked for each schedule's current run, keyed like the window state
#: (gateway:schedule). The answer's future runs on the Notifier's event loop; the tick only
#: checks whether it is done, so a schedule waiting for a reply never holds up the others.
#: ``open`` stays True until the answer has been acted on; ``answer`` is what
#: ``ask.answer`` reads for the rest of the run.
#:
#: The question's request id and the decision are also kept on the run (the occurrence
#: row), and the Notifier keeps its requests in the database, so after a restart a run
#: still holding finds its question again (:func:`_reattach`) and a decided run is never
#: decided twice (:func:`_restore_ask`).
_asks: dict[str, dict] = {}


def _asking(dkey: str, wkey: str | None) -> bool:
    held = _asks.get(dkey)
    return bool(held and held["wkey"] == wkey and held["open"])


def _ask_answer(entry: dict, gateway_id: str | None) -> dict[str, Any]:
    """``{"ask.answer": …}`` for this run of ``entry`` once its question is answered,
    else empty. Read by the exit conditions, the HA action guards and message templates.
    The run is the one now open, or the one whose window is closing on this tick."""
    dkey = f"{gateway_id or ''}:{entry.get('id')}"
    held = _asks.get(dkey)
    if not held or held.get("answer") is None:
        return {}
    if held["wkey"] not in (entry.get("_wkey"), _window_key.get(dkey)):
        return {}
    return {"ask.answer": held["answer"]}


def _ask_choices(ask: dict) -> list[dict]:
    """The step's buttons as ``{verb, label, then, reply}``. Without its own choices the
    question offers Yes (runs the action) and No (skips this run)."""
    choices = ask.get("choices") or []
    if not choices:
        return [{"verb": YES, "label": "Yes", "then": "run", "reply": False},
                {"verb": NO, "label": "No", "then": "skip", "reply": False}]
    return [{"verb": REPLY if c.get("reply") else f"CHOICE_{i}",
             "label": str(c["label"]).strip(), "then": c["then"],
             "reply": bool(c.get("reply"))}
            for i, c in enumerate(choices, 1)]


def _ask_targets(store, send_to: dict | None = None) -> list[Target]:
    """The enabled notification devices, or with ``send_to`` ``{type: device, ids}`` the
    enabled ones among those chosen (#281), on enabled HA instances (actionable.targets).
    Only ``mobile_app_*`` ones can show the buttons."""
    ids = (send_to or {}).get("ids") if (send_to or {}).get("type") == "device" else None
    if ids is None:
        found = actionable.targets(store)
    else:
        on = {d["id"] for d in store.notify_devices() if d.get("enabled")}
        found = actionable.targets(store, [i for i in ids if i in on])
    # Only a Companion app shows the buttons; anything else would get a question it
    # cannot answer (owner, 2026-11-12).
    return [t for t in found if t.buttons]


async def _ask(targets: list[Target], buttons: list[Button], timeout_s: int, gateway: str,
               *, remember=None, run: str | None = None, on_tap: dict | None = None,
               **values):
    """Ask, record the request on the run (``remember(request_id)``), then wait.
    Returns ``(answer, delivered)``. ``run`` names the run on the request (its meta),
    so a restart before ``remember`` still finds it (:func:`_open_question`). ``on_tap``:
    the row's "On tap, open"."""
    from . import notify_links
    n = actionable.notifier()
    # By default Open bridge after the choices; no tap target (it has answer buttons).
    kw, links = notify_links.scheduled(ASK_EVENT, on_tap, button=True, answers=True)
    req = await n.ask(ASK_EVENT, targets, [*buttons, *links],
                      ttl_s=timeout_s, gateway=gateway,
                      meta={"run": run} if run else None, **kw, **values)
    if req is None:
        return Answer(None, timed_out=True), False
    if remember is not None:
        try:
            await asyncio.to_thread(remember, req.id)
        except Exception as e:  # noqa: BLE001 — the wait goes on; only a restart loses it
            log.warning("Could not record the question on the run: %s", e)
    return await n.wait(req, timeout_s), True


async def _rewait(request, timeout_s: int):
    """The waiting half again, after a restart: what is left of the request's time.
    A request answered before the restart, and not yet acted on, returns its answer at
    once; one that expired unanswered times out at once. A tap made while the bridge was
    down never arrives: Home Assistant does not resend events to a listener that was not
    connected."""
    return await actionable.notifier().wait(request, timeout_s), True


def _restore_ask(entry: dict, *, store, gateway_id: str | None, wkey: str | None) -> None:
    """After a restart, put back what this run decided, so the decision is not taken
    twice and ``ask.answer`` still reads the answer. Nothing to do when it is held."""
    dkey = f"{gateway_id or ''}:{entry['id']}"
    held = _asks.get(dkey)
    if not wkey or (held is not None and held["wkey"] == wkey):
        return
    try:
        _, decided = store.occurrence_ask(schedule_id=entry["id"], gateway_id=gateway_id or "",
                                          occurrence_key=wkey)
    except Exception:  # noqa: BLE001 — a store without the columns: nothing to restore
        return
    if decided:
        _asks[dkey] = {"wkey": wkey, "fut": None, "open": decided["step"] != "skip",
                       "decided": (decided["step"], decided["detail"]),
                       "answer": decided.get("answer")}


def _reattach(request_id: str | None):
    """The question a run asked before a restart: still open or answered before the
    restart (``pending``), or expired while the bridge was down (so ``wait`` records it as
    no reply). None when it is gone, or nothing is running to find it with."""
    n = actionable.notifier()
    if not request_id or n is None:
        return None
    return (next((r for r in n.pending(ASK_EVENT) if r.id == request_id), None)
            or n.requests.get(request_id))


def _open_question(run: str) -> str | None:
    """The id of the open question this run sent, found by its ``run`` meta: for a restart
    after the send but before the run recorded the id. None when there is none."""
    n = actionable.notifier()
    if n is None:
        return None
    return next((r.id for r in n.pending(ASK_EVENT) if (r.meta or {}).get("run") == run),
                None)


def _ask_step(entry: dict, *, store, gateway_id: str | None,
              now: dt.datetime, snapshot: dict | None = None,
              occ: dict | None = None) -> tuple[str, str]:
    """``("wait" | "fire" | "skip", why)`` for a schedule with an Ask before continuing
    step. Asks once per run; each button runs the action or skips this run as the step
    maps it (Yes and No by default), and no reply (or nobody could be asked) follows the
    step's "if no reply" rule. The question takes ``%sensor.id%`` values.

    ``occ`` is this run's row: the question and the decision are recorded on it, so a
    restart waits for the same question for the time it has left, applies "if no reply"
    once if it expired meanwhile, and never decides the run twice."""
    ask = entry_ask(entry)
    dkey = f"{gateway_id or ''}:{entry['id']}"
    wkey = entry.get("_wkey") or now.date().isoformat()
    timeout_min = int(ask["timeout_min"])
    gid = gateway_id or ""
    choices = _ask_choices(ask)
    occ_id = (occ or {}).get("id")
    held = _asks.get(dkey)
    asked = (occ or {}).get("ask_request_id")
    run = f"{dkey}|{wkey}"
    if (held is None or held["wkey"] != wkey) and not asked:
        # Sent before a restart that came before the run recorded it.
        asked = _open_question(run)
        if asked and occ_id is not None:
            store.set_occurrence_ask(occ_id, request_id=asked)
    if (held is None or held["wkey"] != wkey) and asked:
        # Asked before a restart: wait for that question rather than asking again.
        req = _reattach(asked)
        fut = actionable.submit(_rewait(req, timeout_min * 60)) if req is not None else None
        held = _asks[dkey] = {"wkey": wkey, "fut": fut, "open": True, "decided": None,
                              "answer": None, "lost": fut is None}
        if fut is not None and req.answer is None and req.expires_at > time.time():
            left = int((req.expires_at - time.time()) // 60)
            store.log_schedule_event(
                entry["id"], entry["name"], "asking",
                f"still waiting for the reply after a restart ({left} min left)",
                gateway_id=gid)
    if held is None or held["wkey"] != wkey:
        gw = _state.get_gateway(gateway_id) if gateway_id else None
        question = substitute(ask["question"], {
            **(snapshot or {}), **run_context(entry, gateway_id=gateway_id, now=now,
                                              phase="fire", snapshot=snapshot)})
        targets = _ask_targets(store, ask.get("send_to"))
        fut = actionable.submit(_ask(
            targets, [Button(c["verb"], c["label"], c["reply"]) for c in choices],
            timeout_min * 60, getattr(gw, "label", None) or gid,
            remember=(None if occ_id is None else
                      lambda rid: store.set_occurrence_ask(occ_id, request_id=rid)),
            run=run, on_tap=ask.get("on_tap"), schedule=entry.get("name") or "",
            question=f"{question} (reply within {timeout_min} min)"))
        held = _asks[dkey] = {"wkey": wkey, "fut": fut, "open": True, "decided": None,
                              "answer": None}
        if fut is not None:
            store.log_schedule_event(
                entry["id"], entry["name"],
                "asking", f"asked \"{question}\" on "
                f"{', '.join(t.label for t in targets) or 'no device that shows the buttons'}; "
                f"waiting up to {timeout_min} min for a reply", gateway_id=gid)
    if held["decided"] is not None:
        return held["decided"]
    fut = held["fut"]
    if fut is not None and not fut.done():
        return "wait", f"asked; waiting up to {timeout_min} min for a reply"
    answer = None
    if fut is None:
        why = ("the question was lost in a restart" if held.get("lost")
               else "notifications are not running, so nobody could be asked")
    else:
        try:
            answer, delivered = fut.result()
            why = (f"no reply in {timeout_min} min" if delivered
                   else "the question could not be delivered to any phone")
        except Exception as e:  # noqa: BLE001 — recorded as a run nobody answered
            why = f"the question could not be sent: {e}"
    chosen = next((c for c in choices if answer is not None and c["verb"] == answer.verb),
                  None)
    if chosen is not None:
        said = chosen["label"]
        if chosen["reply"]:
            held["answer"] = answer.reply or ""
            said = f"{said}: \"{held['answer']}\""
        else:
            held["answer"] = chosen["label"]
        if chosen["then"] == "run":
            step, detail = "fire", f"answered {said}"
        else:
            step, detail = "skip", f"answered {said}: skipped this run"
    elif ask["if_no_reply"] == "continue":
        step, detail = "fire", f"{why}: continuing (if no reply: continue)"
    else:
        step, detail = "skip", f"{why}: skipped this run (if no reply: skip)"
    held["decided"] = (step, detail)
    if step == "skip":
        held["open"] = False
    if occ_id is not None:
        try:
            store.set_occurrence_ask(occ_id, decision={"step": step, "detail": detail,
                                                       "answer": held["answer"]})
        except Exception as e:  # noqa: BLE001
            log.warning("Could not record the answer on the run: %s", e)
    store.log_schedule_event(entry["id"], entry["name"],
                             "continuing" if step == "fire" else "skipped", detail,
                             gateway_id=gid)
    if chosen is None:
        # No reply (#581): told to the devices that were asked.
        send_to = ask.get("send_to") or {}
        notify_run(store, "schedule_no_reply", entry["name"], gateway_id, detail,
                   device_ids=send_to.get("ids") if send_to.get("type") == "device" else None)
    return step, detail


# Templates in the one notify shape (#576): their asks are Actionable notify rows.
for _p in PRESETS:
    _p["spec"] = normalize_spec(_p["spec"])
