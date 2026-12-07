"""Control Lock: a master enforcement switch with per-category locks, for Home Assistant.

Copied from the FranklinWH HA Integrator (``services/control_lock.py``): its names,
defaults and behaviour. A touch screen makes an accidental tap easy, and the go off-grid
switch opens the grid relay on one tap. The web UI asks for confirmation; Home Assistant
has these locks instead.

* **Control Lock** (master): while ON, enforcement is active. Turning it OFF suspends every
  category for :data:`UNLOCK_TTL_SECONDS`, then it re-arms itself and the switch is
  published ON again ("unlock, act, forget about it").
* **Per-category locks**: Grid (going off-grid only; reconnecting is never locked),
  operating mode (the mode select) and Battery Dispatch (running a Battery Command; staging
  a number is not a dispatch). Each says whether that category is guarded while the master
  is on.

Defaults guard the grid and nothing else, as FWHAI's: locking mode or dispatch by default
would break existing automations, and neither opens the grid relay.

Per gateway, kept in the database (``control_locks``, owner 2026-12-05): each lock's state
and when it last changed, and the master's re-arm deadline, so a restart inside the
5-minute window still re-arms on time (at once if the deadline passed while the bridge was
down). No row: the defaults. Applies to Home Assistant commands only; the web UI keeps its
own confirmations.
"""
from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger("franklinwh_direct_connect_bridge.control_lock")

#: How long turning the master off suspends enforcement before it re-arms.
UNLOCK_TTL_SECONDS = 300

#: category -> {control key: matching payloads (upper case), or None for "any value"}
CATEGORIES: dict[str, dict[str, set[str] | None]] = {
    "grid": {"off_grid": {"ON"}},
    "operating_mode": {"operating_mode": None},
    "battery_dispatch": {"battery_command": None},
}

#: Which categories are guarded out of the box.
DEFAULT_LOCKED = {"grid": True, "operating_mode": False, "battery_dispatch": False}

#: The switch key for each category, and the master's.
SLUGS = {"grid": "lock_grid", "operating_mode": "lock_operating_mode",
         "battery_dispatch": "lock_battery_dispatch"}
MASTER_SLUG = "control_lock"
#: Every lock switch key: the master first.
KEYS = (MASTER_SLUG, *SLUGS.values())
_CATEGORY_OF = {v: k for k, v in SLUGS.items()}

#: The Home Assistant switch names (Title Case), as FWHAI's: from the entity definitions.
def _names() -> dict:
    from .publish import entities
    return {c["key"]: c["name"] for c in entities.CONTROLS if c["key"] in KEYS}


NAMES = _names()

#: Last Command Result for a refusal: a short sentence naming the switch to turn off.
LOCKED_MESSAGE = {
    "grid": f"Grid disconnect locked: turn off {NAMES['lock_grid']}",
    "operating_mode": f"Operating mode locked: turn off {NAMES['lock_operating_mode']} to switch",
    "battery_dispatch": f"Battery dispatch locked: turn off {NAMES['lock_battery_dispatch']}",
}

_lock = threading.RLock()
#: gateway id -> {"on": {key: bool}, "ts": {key: float | None}, "rearm_at": float}
_gw: dict[str, dict] = {}
#: gateway id -> called with the state payload whenever a lock changes (the poller publishes)
_listeners: dict[str, object] = {}
_timers: dict[str, threading.Timer] = {}


def reset() -> None:
    """Forget everything held in memory (tests, a clean start). The database is untouched."""
    with _lock:
        for t in _timers.values():
            t.cancel()
        _timers.clear()
        _gw.clear()
        _listeners.clear()


def _defaults() -> dict:
    on = {MASTER_SLUG: True}
    on.update({SLUGS[c]: v for c, v in DEFAULT_LOCKED.items()})
    return {"on": on, "ts": {k: None for k in KEYS}, "rearm_at": 0.0}


def _load(store, gid: str) -> dict:
    """This gateway's locks, read once from the database (defaults where it has no row)."""
    with _lock:
        if gid in _gw:
            return _gw[gid]
        rec = _defaults()
        rows = {}
        if store is not None:
            try:
                rows = store.control_locks(gid) or {}
            except Exception as e:  # noqa: BLE001 — unreadable: the defaults, which guard the grid
                log.warning("[%s] Control locks not read (%s): defaults in force", gid, e)
        for key, row in rows.items():
            if key in KEYS:
                rec["on"][key] = bool(row.get("on"))
                rec["ts"][key] = row.get("updated_ts")
                if key == MASTER_SLUG:
                    rec["rearm_at"] = float(row.get("rearm_at") or 0.0)
        _gw[gid] = rec
        return rec


def _save(store, gid: str, key: str, rec: dict) -> None:
    if store is None:
        return
    try:
        store.set_control_lock(gid, key, rec["on"][key], rec["ts"][key],
                               rearm_at=rec["rearm_at"] if key == MASTER_SLUG else None)
    except Exception as e:  # noqa: BLE001 — in force now; lost on a restart
        log.warning("[%s] Control lock %s not saved: %s", gid, key, e)


def _notify(gid: str, store) -> None:
    fn = _listeners.get(gid)
    if fn is None:
        return
    try:
        fn(payload(gid, store))
    except Exception as e:  # noqa: BLE001 — publishing never breaks a lock change
        log.debug("[%s] Control lock state not published: %s", gid, e)


def subscribe(gid: str, fn, store=None, now: float | None = None) -> None:
    """Publish this gateway's lock state through ``fn`` from now on. Loads the saved state,
    re-arms a master whose deadline passed while the bridge was down (or schedules the
    re-arm still to come) and publishes the state once at once."""
    with _lock:
        _listeners[gid] = fn
    load(store, gid, now)
    _notify(gid, store)


def unsubscribe(gid: str) -> None:
    with _lock:
        _listeners.pop(gid, None)


def load(store, gid: str, now: float | None = None) -> dict:
    """Load this gateway's locks and settle the master's re-arm: at once when it is
    overdue, else a timer for the time left. Returns the state payload."""
    now = time.time() if now is None else now
    rec = _load(store, gid)
    if not rec["on"][MASTER_SLUG]:
        if not rearm_due(store, gid, now):
            _schedule(store, gid, rec["rearm_at"] - now)
    return payload(gid, store)


def _schedule(store, gid: str, delay: float) -> None:
    with _lock:
        old = _timers.pop(gid, None)
        if old is not None:
            old.cancel()
        t = threading.Timer(max(0.0, delay) + 0.05, lambda: rearm_due(store, gid))
        t.daemon = True
        _timers[gid] = t
        t.start()


def rearm_due(store, gid: str, now: float | None = None) -> bool:
    """Re-arm the master if its window is over: switch it ON, save, publish. True if it
    re-armed now."""
    now = time.time() if now is None else now
    with _lock:
        rec = _load(store, gid)
        if rec["on"][MASTER_SLUG] or now < rec["rearm_at"]:
            return False
        rec["on"][MASTER_SLUG] = True
        rec["ts"][MASTER_SLUG] = now
        rec["rearm_at"] = 0.0
        _save(store, gid, MASTER_SLUG, rec)
        t = _timers.pop(gid, None)
        if t is not None:
            t.cancel()
    from .durations import fmt_duration
    log.info("[%s] Control lock: re-armed after %s; locked categories are guarded again",
             gid, fmt_duration(UNLOCK_TTL_SECONDS))
    _notify(gid, store)
    return True


def set_lock(store, gid: str, key: str, on: bool, now: float | None = None) -> None:
    """Switch one lock (``control_lock`` or a ``lock_*`` key) and publish the new state.
    The master switched off suspends enforcement for UNLOCK_TTL_SECONDS, then re-arms."""
    if key not in KEYS:
        raise ValueError(f"unknown lock {key!r}")
    now = time.time() if now is None else now
    with _lock:
        rec = _load(store, gid)
        rec["on"][key] = bool(on)
        rec["ts"][key] = now
        if key == MASTER_SLUG:
            rec["rearm_at"] = 0.0 if on else now + UNLOCK_TTL_SECONDS
        _save(store, gid, key, rec)
    if key == MASTER_SLUG:
        if on:
            with _lock:
                t = _timers.pop(gid, None)
                if t is not None:
                    t.cancel()
            log.info("[%s] Control lock: master ON; locked categories are guarded", gid)
        else:
            _schedule(store, gid, UNLOCK_TTL_SECONDS)
            from .durations import fmt_duration
            log.warning("[%s] Control lock: master off; locked commands are allowed for %s, "
                        "then it re-arms itself", gid, fmt_duration(UNLOCK_TTL_SECONDS))
    else:
        log.info("[%s] Control lock: %s %s", gid, NAMES[key], "on" if on else "off")
    _notify(gid, store)


def is_enforcing(store, gid: str, now: float | None = None) -> bool:
    rec = _load(store, gid)
    if rec["on"][MASTER_SLUG]:
        return True
    return (time.time() if now is None else now) >= rec["rearm_at"]


def category_for(key: str, payload) -> str | None:
    """The category this HA command belongs to, or None if no lock covers it."""
    for category, commands in CATEGORIES.items():
        if key not in commands:
            continue
        allowed = commands[key]
        if allowed is None or str(payload).strip().upper() in allowed:
            return category
    return None


def check(store, gid: str, key: str, payload, now: float | None = None) -> dict | None:
    """None if the command may go ahead, else ``{"category", "message", "detail"}``:
    the short sentence for Last Command Result and the full reason."""
    category = category_for(key, payload)
    if category is None or not is_enforcing(store, gid, now):
        return None
    if not _load(store, gid)["on"][SLUGS[category]]:
        return None
    switch = NAMES[SLUGS[category]]
    extra = " It disconnects the site from the grid." if category == "grid" else ""
    return {"category": category, "message": LOCKED_MESSAGE[category],
            "detail": (f"{key}={payload} refused: the Control Lock is on and {switch} is on."
                       f"{extra} Turn off {switch}, or turn off Control Lock for "
                       f"{UNLOCK_TTL_SECONDS // 60} minutes (it turns itself back on).")}


def _iso(ts) -> str | None:
    if not ts:
        return None
    from datetime import datetime, timezone
    return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat(timespec="seconds")


def payload(gid: str, store=None) -> dict:
    """What the lock switches' topic carries: ``ON``/``OFF`` per key and
    ``<key>_updated`` (ISO, None until first changed)."""
    rec = _load(store, gid)
    out: dict = {}
    for k in KEYS:
        out[k] = "ON" if rec["on"][k] else "OFF"
        out[f"{k}_updated"] = _iso(rec["ts"][k])
    return out
