"""Direct-Modbus battery force control.

Reuses the proven ``franklinwh-modbus`` library (``FranklinWHController`` + WSet
Model 704) to drive the aGate's power setpoint directly over Modbus TCP —
independent of the modbus-bridge SERVICE. Force writes MOVE the battery. The
hardware WSetRvrtTms is cosmetic on this firmware and the library is given no
duration, so this module's own watchdog is the only safety; always release when done.
"""
from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger(__name__)

MODBUS_PORT = 502   # the default of the ``modbus_port`` setting


def default_port() -> int:
    """The Modbus TCP Server port from the settings (``modbus_port``, default 502)."""
    try:
        from .config import get_settings
        return int(get_settings().modbus_port or MODBUS_PORT)
    except Exception:  # noqa: BLE001 - settings unreadable: the documented default
        return MODBUS_PORT
UNIT_ID = 2  # FranklinWH default (per the library)
#: Each gateway's own Modbus unit id (#937), set on the Control tab; any other gateway
#: uses UNIT_ID. gateway id -> unit id (1–247).
_UNITS: dict[str, int] = {}


def set_unit_ids(units: dict) -> None:
    """Replace the per-gateway unit ids (from the ``modbus_unit_ids`` config)."""
    _UNITS.clear()
    _UNITS.update({str(k): int(v) for k, v in (units or {}).items() if 1 <= int(v) <= 247})


def unit_ids() -> dict:
    return dict(_UNITS)


def unit_id_for(host: str | None) -> int:
    """The unit id for the gateway at ``host`` (its own, or UNIT_ID)."""
    from . import state
    want = _host_part(host or "")
    for g in state.gateways():
        if g.id in _UNITS and want in {_host_part(h) for h in (g.active_host, g.configured_host) if h}:
            return _UNITS[g.id]
    return UNIT_ID

# In-memory record of the forces WE started, one per aGate (#194), keyed by host part, so
# the bridge owns each one's watchdog and Release, independent of any per-request Modbus
# connection. Each record carries its own stop event, SoC reader and event sink, so a
# force on a second gateway never ends or rewires the first one's.
_active: dict[str, dict] = {}  # host part -> {command, watts, host, started, duration_s,
                               #   target_soc, key, stop, soc_getter, on_event}
_lock = threading.Lock()

#: How long a Modbus client connection waits for its turn on an aGate (#1099 B5).
MODBUS_WAIT_S = 30.0
_modbus_locks: dict[str, threading.RLock] = {}
_modbus_locks_guard = threading.Lock()


def _modbus_lock(host: str) -> threading.RLock:
    """One Modbus client (this bridge) connection per aGate at a time (#1099 B5): the
    watchdog's release, the poller's ratings read, the web UI's status and the scheduler's
    commands each opened their own connection to the Modbus TCP Server (aGate :502), at
    the same time. Re-entrant in one thread, so a caller holding it can connect."""
    with _modbus_locks_guard:
        lk = _modbus_locks.get(host)
        if lk is None:
            lk = _modbus_locks[host] = threading.RLock()
        return lk


def _view(rec: dict) -> dict:
    rem = None
    if rec.get("duration_s"):
        rem = max(0, int(rec["duration_s"] - (time.time() - rec["started"])))
    return {"active": rec["command"], "watts": rec.get("watts"),
            "duration_s": rec.get("duration_s"), "target_soc": rec.get("target_soc"),
            "remaining_s": rem, "host": rec.get("host"),
            "backend": rec.get("backend", "sunspec")}


def current(host: str | None = None) -> dict:
    """The force this bridge is holding on ``host`` (fast; no Modbus). Empty = Not Active.
    Without a host: the most recent force on any aGate."""
    with _lock:
        if host:
            rec = _active.get(_host_part(host))
        else:
            rec = max(_active.values(), key=lambda r: r["started"], default=None)
        return _view(rec) if rec else {"active": "Not Active"}


def force_id(host: str) -> str | None:
    """Which force this bridge holds on ``host``, as a string that changes with every new
    force; None when it holds none (fast; no Modbus). A notification's Release keeps it, so
    a late tap never releases a force started after the question was asked."""
    with _lock:
        rec = _active.get(_host_part(host))
        return f"{rec['command']}@{rec['started']!r}" if rec else None


def held_hosts() -> list[str]:
    """Every host this bridge is holding a force on (fast; no Modbus)."""
    with _lock:
        return [r["host"] for r in _active.values()]


def holds_force(*hosts) -> bool:
    """True when this bridge is holding a force on one of ``hosts`` (fast; no Modbus).
    The dashboard shows FORCE only for these; any other remote controller is VPP (#333)."""
    with _lock:
        held = set(_active)
    return bool(held & {_host_part(h) for h in hosts if h})


#: How the last force on each host ended (#1181): {host: (ts, how)}, e.g. "stopped by
#: admin from the Scheduler" or "released by the watchdog (duration 600s reached)". Read
#: once by the VPP monitor when it sees the dispatch end, for its notification.
_ended: dict[str, tuple[float, str]] = {}
#: A note older than this is not about the dispatch end the monitor sees now.
ENDED_NOTE_S = 600


def note_end(host: str, how: str) -> None:
    """Say how the force on ``host`` ended, for the dispatch-end notification (#1181)."""
    if host and how:
        with _lock:
            _ended[_host_part(host)] = (time.time(), how)


def ended_how(host: str, *, now: float | None = None) -> str | None:
    """How the last force on ``host`` ended, once, if it was noted in the last
    ENDED_NOTE_S; None when this bridge didn't end it (another controller did)."""
    with _lock:
        got = _ended.pop(_host_part(host), None) if host else None
    if not got:
        return None
    ts, how = got
    return how if (now if now is not None else time.time()) - ts <= ENDED_NOTE_S else None


def _fire(status: str, detail: str, rec: dict | None = None, sink=None) -> None:
    """Record a dispatch event with the force's own sink, else the caller's (#355)."""
    sink = (rec or {}).get("on_event") or sink
    if sink:
        try:
            sink(status, detail)
        except Exception:                                       # noqa: BLE001
            pass


def _release_now(host: str, key: float, reason: str) -> None:
    try:
        c, _ = _connect(host)
        try:
            c.reset_control_state()
        finally:
            _close(c)
    except Exception as e:                                       # noqa: BLE001
        log.error("Battery force auto-release failed (%s): %s", reason, e)
    with _lock:
        rec = _active.get(_host_part(host))
        if rec and rec["key"] == key:
            del _active[_host_part(host)]
    log.warning("Battery force: released on %s (%s)", _host_part(host), reason)
    note_end(host, f"ran to the end ({reason})" if reason.startswith("duration")
             else f"released by the watchdog: {reason}")
    _fire("dispatch-end", f"released — {reason}", rec)


def _watchdog_loop(host: str, key: float, duration_s: int, target_soc: int, watts) -> None:
    """Enforce Duration AND Target SoC (charge stops at SoC>=target, discharge at
    SoC<=target). SoC comes from the poller's cache via the force's own SoC reader — no
    extra Modbus read. Ends the moment a newer command on the same aGate supersedes it.

    Beats the ``dispatch-watchdog`` worker while a force is active and parks it as
    PAUSED when the last one ends, so an idle watchdog is never reported as failed (#93)."""
    try:
        _beat(running=True)
        _watch(host, key, duration_s, target_soc, watts)
    finally:
        with _lock:
            idle = not _active
        if idle:
            _beat(running=False)


def _beat(*, running: bool) -> None:
    try:
        from .workers import registry, WorkerState
        registry.beat("dispatch-watchdog",
                      state=WorkerState.RUNNING if running else WorkerState.PAUSED,
                      detail="force active" if running else "no force active")
    except Exception:  # noqa: BLE001 — observing must never break enforcing
        pass


def _watch(host: str, key: float, duration_s: int, target_soc: int, watts) -> None:
    hp = _host_part(host)
    with _lock:
        rec = _active.get(hp)
        if not rec or rec["key"] != key:
            return
        stop, soc_getter = rec["stop"], rec.get("soc_getter")
    while not stop.wait(5.0):
        _beat(running=True)
        with _lock:
            rec = _active.get(hp)
            if not rec or rec["key"] != key:
                return
            started = rec["started"]
        if duration_s and (time.time() - started) >= duration_s:
            _release_now(host, key, f"duration {duration_s}s reached"); return
        if target_soc and soc_getter:
            try:
                soc = soc_getter()
            except Exception:                                   # noqa: BLE001
                soc = None
            if soc is not None:
                if watts > 0 and soc >= target_soc:
                    _release_now(host, key, f"target reached (SoC {soc}% ≥ {target_soc}%)")
                    return
                if watts < 0 and soc <= target_soc:
                    _release_now(host, key, f"target reached (SoC {soc}% ≤ {target_soc}%)")
                    return


def _arm_watchdog(host: str, command: str, watts, duration_s: int, target_soc: int, *,
                  soc_getter=None, on_event=None, backend: str = "sunspec") -> None:
    """Hold a force on ``host``: replaces only that aGate's earlier force, if any. The SoC
    reader and event sink are this call's own, never shared state, so two gateways'
    forces armed at the same moment can't swap them (#355)."""
    hp = _host_part(host)
    with _lock:
        key = time.monotonic()
        old = _active.get(hp)
        _active[hp] = {"command": command, "watts": watts, "host": host,
                       "started": time.time(), "duration_s": int(duration_s or 0),
                       "target_soc": int(target_soc or 0), "key": key,
                       "stop": threading.Event(), "soc_getter": soc_getter,
                       "on_event": on_event, "backend": backend}
    if old:
        old["stop"].set()             # end that aGate's prior loop; others keep running
    t = threading.Thread(target=_watchdog_loop,
                         args=(host, key, int(duration_s or 0), int(target_soc or 0), watts),
                         daemon=True)
    t.start()


def _clear_active(host: str | None = None) -> None:
    """Forget the force on ``host``, or every force when no host is given."""
    with _lock:
        recs = ([_active.pop(_host_part(host))] if host and _host_part(host) in _active
                else [] if host else list(_active.values()))
        if not host:
            _active.clear()
    for r in recs:
        r["stop"].set()


def _hhmm(ts) -> str:
    try:
        return time.strftime("%H:%M", time.localtime(float(ts)))
    except Exception:                                           # noqa: BLE001
        return "?"


def _ext_force_state(host: str) -> str:
    """'on' (17022 = 1, or Model 704 WSet on), 'off' (both read and off) or 'unknown'
    (not read), from one fresh read-only ``dispatch_source`` (#1222)."""
    forget_dispatch_source(host)
    src = dispatch_source(host)
    if not src or src.get("kind") == "unknown":
        return "unknown"
    return "off" if src.get("kind") is None else "on"


def reconcile_interrupted(store, host: str, policy: str, *, soc_getter=None,
                          on_event=None, notify=None) -> list[dict]:
    """On boot, reconcile scheduled dispatches the DB still marks 'active' — i.e. a
    force a bridge restart interrupted before a clean release — per the user's policy:

      * none    — record it; no alert, no battery action.
      * notify  — alert the user's devices; never touch the battery (two-masters safe).
      * release — if the window has ended and the battery is still forced, RELEASE; if
                  still inside the window, re-arm the watchdog so it releases at window
                  end (never kills a still-valid dispatch, never re-forces).
      * resume  — like release, plus: if the battery is no longer forced and the window
                  is still open, RE-FORCE for the remaining time.

    Returns a list of {name, action, detail}. Never raises. Only release/resume ever
    command the battery.
    """
    policy = (policy or "notify").lower()
    try:
        rows = store.active_dispatches(host=host)
    except Exception as e:                                       # noqa: BLE001
        return [{"action": "error", "detail": str(e)}]
    if not rows:
        return []
    try:
        st = status(host)
    except Exception as e:                                       # noqa: BLE001
        st = {"available": False, "reason": str(e)}
    forced = bool(st.get("vpp_active"))
    now = time.time()
    results: list[dict] = []
    for d in rows:
        name = d.get("name") or d.get("schedule_id") or "dispatch"
        sid = d.get("schedule_id") or "_batt"
        end_ts = d.get("window_end_ts") or 0
        ended = (now >= end_ts) if end_ts else True
        remaining = max(0, int(end_ts - now)) if end_ts else 0
        when = f"window ended {_hhmm(end_ts)}" if ended else f"window ends {_hhmm(end_ts)}"
        watts = int(d.get("watts") or 0)
        tgt = int(d.get("target_soc") or 0)
        cmd = ("Force Charge" if watts > 0 else
               "Force Discharge" if watts < 0 else "Force Standby")
        action, detail = "recorded", ""
        # A force through the extensions (#1167): WSet does not show it, and the aGate holds
        # it until its own timeout, which is the window end. Treated as still forced, so it
        # is released or re-armed, and never re-forced.
        is_ext = name == EXT_SOURCE_NAME
        forced = bool(st.get("vpp_active")) or is_ext

        if policy == "none":
            store.end_dispatch(d["id"], status="interrupted")
            action = "recorded"
            detail = f"'{name}' interrupted ({when}); policy=none — no action."

        elif policy == "notify":
            store.end_dispatch(d["id"], status="interrupted")
            action = "notified"
            detail = (f"Scheduled dispatch '{name}' was interrupted by a bridge restart "
                      f"({when}). Battery is {'STILL FORCED' if forced else 'not forced'}. "
                      f"No automatic action (policy=notify).")

        elif policy in ("release", "resume"):
            if forced and ended:
                # #1222: the aGate's own timeout ends an extensions force by clearing 17022
                # (17023-17027 keep the last command), so read it before saying the battery
                # was still forced. The Release is sent either way: it puts the block at rest.
                ext_state = _ext_force_state(host) if is_ext and not st.get("vpp_active") else "on"
                execute("Release", host=host, ended_by="released after a bridge restart")
                store.end_dispatch(d["id"], status="released")
                action = "released"
                if ext_state == "off":
                    detail = (f"'{name}' {when}; the aGate's own timeout had already ended the "
                              f"force — Modbus extensions put back at rest (RELEASED, "
                              f"policy={policy}).")
                elif ext_state == "unknown":
                    detail = (f"'{name}' {when}; whether the force was still on could not be "
                              f"read — RELEASED (policy={policy}).")
                else:
                    detail = (f"'{name}' {when}; battery was still forced — RELEASED "
                              f"(policy={policy}).")
            elif forced and not ended:
                _arm_watchdog(host, current(host).get("active") or cmd, watts, remaining, tgt,
                              soc_getter=soc_getter, on_event=on_event,
                              backend="17000" if is_ext else "sunspec")
                store.record_dispatch(
                    schedule_id=d.get("schedule_id"), name=name, gateway_id=d.get("gateway_id"),
                    host=host, direction=d.get("direction"), watts=watts,
                    power_mode=d.get("power_mode") or "w",
                    target_soc=tgt, window_start_ts=now, window_end_ts=end_ts)
                action = "re-armed"
                detail = (f"'{name}' still forced; re-armed auto-release for the remaining "
                          f"{remaining // 60} min ({when}) (policy={policy}).")
            elif policy == "resume" and not ended:
                pmode = (d.get("power_mode") or "w")
                r = (execute(cmd, host=host, power_pct=abs(watts), power_mode="pct",
                             duration_s=remaining, target_soc=tgt) if pmode == "pct"
                     else execute(cmd, host=host, power_w=abs(watts), power_mode="w",
                                  duration_s=remaining, target_soc=tgt))
                if r.get("ok"):
                    store.end_dispatch(d["id"], status="resumed")
                    store.record_dispatch(
                        schedule_id=d.get("schedule_id"), name=name, gateway_id=d.get("gateway_id"),
                        host=host, direction=d.get("direction"), watts=watts,
                        power_mode=d.get("power_mode") or "w",
                        target_soc=tgt, window_start_ts=now, window_end_ts=end_ts)
                    action = "resumed"
                    detail = (f"'{name}' RESUMED for the remaining {remaining // 60} min "
                              f"({when}); {r.get('result','')}")
                else:
                    store.end_dispatch(d["id"], status="interrupted")
                    action = "resume-failed"
                    detail = f"'{name}' resume FAILED ({when}): {r.get('result','')}"
            else:
                store.end_dispatch(d["id"], status="interrupted")
                action = "cleared"
                detail = (f"'{name}' interrupted; battery no longer forced ({when}) — "
                          f"nothing to do (policy={policy}).")
        else:
            store.end_dispatch(d["id"], status="interrupted")
            action = "recorded"
            detail = f"'{name}' interrupted ({when}); unknown policy '{policy}'."

        try:
            store.log_schedule_event(sid, f"Battery dispatch (reconcile)", action, detail)
        except Exception:                                       # noqa: BLE001
            pass
        if notify and policy != "none" and action != "recorded":
            title = f"FranklinWH — scheduled dispatch {action}"
            try:
                # Still forced and left alone: ask Release / Keep (#374), else plain.
                from . import notify_buttons
                if not (action == "notified" and forced
                        and notify_buttons.ask_release(store, host, title, detail)):
                    notify(action, detail, d.get("gateway_id"))
            except Exception:                                   # noqa: BLE001
                pass
        results.append({"name": name, "action": action, "detail": detail})
    return results


def release_held(reason: str, *, store=None) -> None:
    """Release every force this bridge holds, each on its own aGate (#192). With a
    ``store``, each release is recorded in the Audit trail with its outcome: confirmed by
    the aGate's read-back, sent but not confirmed, or failed."""
    for host in held_hosts():
        active = current(host).get("active")
        log.warning("Battery force: releasing %s on %s (%s)", active, host, reason)
        try:
            out = execute("Release", host=host, ended_by=f"released by the bridge ({reason})")
        except Exception as e:                                   # noqa: BLE001
            out = {"ok": False, "result": f"{type(e).__name__}: {e}"}
        log.warning("Battery force: release on %s: %s", host, out.get("result"))
        if store is None:
            continue
        if out.get("ok") and out.get("confirmed", True):
            result, ok = "released (confirmed by read-back)", True
        elif out.get("ok"):
            result, ok = out.get("result") or "release sent; not confirmed", None
        else:
            result, ok = f"not released: {out.get('result', '')}", False
        store.log_control_event("release", gateway_id=_gateway_id(host), source=reason,
                                detail=f"{active} on {host} ({reason})",
                                result=result, ok=ok)


def _gateway_id(host: str) -> str | None:
    """The id of the gateway on ``host``, for the Audit trail."""
    try:
        from . import state
        hp = _host_part(host)
        for gw in state.gateways():
            if hp in {_host_part(h) for h in (gw.active_host, gw.configured_host) if h}:
                return gw.id
    except Exception:                                           # noqa: BLE001
        pass
    return None


def _gateway_soc(host: str):
    """A SoC reader for the gateway on ``host``, from its poller's cache (no Modbus)."""
    def _soc():
        try:
            from . import state
            hp = _host_part(host)
            for gw in state.gateways():
                if hp in {_host_part(h) for h in (gw.active_host, gw.configured_host) if h}:
                    return (getattr(gw, "last_state", {}) or {}).get("soc")
        except Exception:                                       # noqa: BLE001
            pass
        return None
    return _soc


def reconcile_all(store, policy: str, *, notify=None) -> list[dict]:
    """Boot reconcile on every aGate with an open dispatch row (#192), each with its own
    gateway's SoC reader. Never raises."""
    try:
        hosts = sorted({d.get("host") for d in store.active_dispatches() if d.get("host")})
    except Exception as e:                                       # noqa: BLE001
        return [{"action": "error", "detail": str(e)}]
    out: list[dict] = []
    for h in hosts:
        out += reconcile_interrupted(store, h, policy, soc_getter=_gateway_soc(h),
                                     notify=notify)
    return out


def _lib():
    """Import the library lazily so a bridge without it still runs (feature off)."""
    from franklinwh_modbus import BatteryCommand
    from franklinwh_modbus.controller import FranklinWHController
    return FranklinWHController, BatteryCommand


#: User master switch for the Modbus client (this bridge) — ratings AND force dispatch.
#: Toggled from Settings → Integrations → Modbus client (persisted as the ``modbus_enabled`` config); applied at
#: startup. Default OFF (#88): a new install opts in; an existing one keeps its setting
#: (app._modbus_client_enabled). When off, ``available()`` reports disabled and every
#: caller falls back (ratings → user constant; dispatch → 503).
_ENABLED = False


def set_enabled(on: bool) -> None:
    global _ENABLED
    _ENABLED = bool(on)


def is_enabled() -> bool:
    return _ENABLED


# ── Pause with an expiry (#1024) ──────────────────────────────────────────────────────
#: A temporary state on top of the switch: while paused nothing opens the Modbus TCP
#: Server (aGate :502), and the pause ends by itself at its time. ``ALL`` is the
#: all-gateways pause; any other key is one gateway's id. Each record is
#: {"until": epoch s, "reason", "by", "since"}. Stored by ``save_pauses`` so a restart
#: stays paused until the time.
ALL = ""
_PAUSES: dict[str, dict] = {}
_pause_lock = threading.Lock()
#: The clock the pauses run on; tests inject one (no real sleeps).
_clock = time.time
#: Called as ``sink(scope, record)`` when a pause ends by itself (the app stores the
#: change and records it in the Audit trail).
_pause_sink = None

PAUSED_PHRASE = "Modbus client paused"


class PausedError(ConnectionError):
    """Raised by ``_connect`` while the Modbus client is paused: :502 is never opened."""


def set_clock(fn=None) -> None:
    global _clock
    _clock = fn or time.time


def _now() -> float:
    return float(_clock())


def set_pause_sink(fn) -> None:
    global _pause_sink
    _pause_sink = fn


def reset_pauses() -> None:
    with _pause_lock:
        _PAUSES.clear()


def _host_of(gateway_id: str | None) -> str | None:
    from . import state
    gw = state.get_gateway(gateway_id) if gateway_id else state.default_gateway()
    return (gw.active_host or gw.configured_host) if gw is not None else None


def site_tz(host: str | None):
    """The gateway's clock (its last-read UTC offset), as the scheduler uses it."""
    from . import site_time
    return site_time.now_known(host).tzinfo


def hhmm(ts: float, host: str | None = None) -> str:
    """``ts`` as HH:MM on the gateway's clock."""
    import datetime as _dt
    return _dt.datetime.fromtimestamp(float(ts), site_tz(host)).strftime("%H:%M")


def _expire() -> None:
    """Drop every pause whose time has come, telling the sink once for each."""
    now = _now()
    with _pause_lock:
        ended = [(k, _PAUSES.pop(k)) for k in [k for k, r in _PAUSES.items()
                                               if float(r["until"]) <= now]]
    for scope, rec in ended:
        log.info("Modbus client (this bridge): the pause %s ended at its time",
                 "for all gateways" if scope == ALL else f"for gateway {scope}")
        if _pause_sink:
            try:
                _pause_sink(scope, rec)
            except Exception:                                   # noqa: BLE001
                pass


def pause(*, until: float, reason: str = "", by: str = "", gateway: str | None = None) -> dict:
    """Pause the Modbus client until ``until`` (epoch seconds), for all gateways or one."""
    rec = {"until": float(until), "reason": (reason or "").strip()[:200], "by": by or "",
           "since": _now()}
    with _pause_lock:
        _PAUSES[gateway or ALL] = rec
    return dict(rec)


def resume(gateway: str | None = None) -> list[str]:
    """End a pause now. Without a gateway every pause ends (all gateways and each one's);
    with one, only that gateway's own. Returns the scopes that were paused."""
    with _pause_lock:
        keys = list(_PAUSES) if gateway is None else [k for k in (gateway,) if k in _PAUSES]
        for k in keys:
            _PAUSES.pop(k, None)
    return keys


def pauses() -> dict[str, dict]:
    """Every pause in force now, by scope."""
    _expire()
    with _pause_lock:
        return {k: dict(v) for k, v in _PAUSES.items()}


def pause_for(host: str | None = None, gateway: str | None = None) -> dict | None:
    """The pause covering ``host`` or ``gateway`` (the all-gateways one first), with its
    ``scope``; None when it is not paused. Without either, only the all-gateways pause."""
    p = pauses()
    if ALL in p:
        return {**p[ALL], "scope": ALL}
    gid = gateway or (_gateway_id(host) if host else None)
    if gid and gid in p:
        return {**p[gid], "scope": gid}
    return None


def paused_text(rec: dict, host: str | None = None) -> str:
    """"paused until HH:MM (reason)", on the gateway's clock."""
    return (f"paused until {hhmm(rec['until'], host)}"
            + (f" ({rec['reason']})" if rec.get("reason") else ""))


def client_state(gateway: str | None = None) -> dict:
    """``{state, until, reason, by}``: on / paused / off (#1024, shared with the Modbus
    Bridge). Without a gateway, the all-gateways state."""
    rec = pause_for(gateway=gateway) if gateway else pause_for()
    if not _ENABLED:
        return {"state": "off", "until": None, "reason": "", "by": ""}
    if rec is None:
        return {"state": "on", "until": None, "reason": "", "by": ""}
    return {"state": "paused", "until": rec["until"], "reason": rec.get("reason", ""),
            "by": rec.get("by", ""), "scope": "all" if rec["scope"] == ALL else "gateway",
            "text": paused_text(rec, _host_of(gateway))}


def ha_client_status() -> tuple[str | None, float | None]:
    """The Modbus client (this bridge) for the bridge's own Home Assistant device: (``Off``,
    ``Paused`` (all gateways), ``Connected`` when every gateway's last real connection read
    SunSpec, ``Error`` when one didn't, or None with no connection made yet; when a
    connection last read SunSpec). No socket is opened: last results only (#221)."""
    ok_ts = max((r["ts"] for r in list(_LAST.values()) if r.get("state") == "ready"),
                default=None)
    st = client_state()["state"]
    if st == "off":
        return "Off", ok_ts
    if st == "paused":
        return "Paused", ok_ts
    results = [r for r in list(_LAST.values()) if r.get("state")]
    if not results:
        return None, ok_ts
    return ("Connected" if all(r["state"] == "ready" for r in results) else "Error"), ok_ts


def save_pauses(store) -> None:
    """Store the pauses: the all-gateways one as ``modbus_pause_until`` / ``_reason`` /
    ``_by``, each gateway's in ``modbus_pause_gateways``."""
    import json
    with _pause_lock:
        p = {k: dict(v) for k, v in _PAUSES.items()}
    a = p.pop(ALL, None) or {}
    store.set_config("modbus_pause_until", str(a["until"]) if a else "")
    store.set_config("modbus_pause_reason", a.get("reason", ""))
    store.set_config("modbus_pause_by", a.get("by", ""))
    store.set_config("modbus_pause_gateways", json.dumps(p) if p else "")


def load_pauses(store) -> None:
    """Load the stored pauses (at start-up); one already over ends as if it had run out."""
    import json
    loaded: dict[str, dict] = {}
    try:
        until = store.get_config("modbus_pause_until", "") or ""
        if until:
            loaded[ALL] = {"until": float(until),
                           "reason": store.get_config("modbus_pause_reason", "") or "",
                           "by": store.get_config("modbus_pause_by", "") or "", "since": None}
        for k, v in (json.loads(store.get_config("modbus_pause_gateways", "") or "{}")
                     or {}).items():
            if k and isinstance(v, dict) and v.get("until"):
                loaded[str(k)] = {"until": float(v["until"]), "reason": v.get("reason", ""),
                                  "by": v.get("by", ""), "since": v.get("since")}
    except Exception as e:                                       # noqa: BLE001
        log.warning("Modbus client (this bridge): stored pause unreadable: %s", e)
    with _pause_lock:
        _PAUSES.clear()
        _PAUSES.update(loaded)
    _expire()


def _gate(host: str | None) -> tuple[bool, str]:
    """``available()``, plus the pause of ``host``'s own gateway. Kept apart so a caller
    that replaces ``available`` (tests, a test bridge) still gets the gateway's pause."""
    ok, why = available()
    if ok and host:
        rec = pause_for(host)
        if rec is not None:
            return False, f"Modbus client (this bridge) {paused_text(rec, host)}"
    return ok, why


def available(host: str | None = None) -> tuple[bool, str]:
    """Whether the Modbus client may connect: switched on, not paused (for ``host``'s
    gateway, or all gateways), and the library installed."""
    if not _ENABLED:
        return False, "This bridge's Modbus client is off (Settings → Integrations → Modbus client); the aGate's Modbus TCP Server is not affected"
    rec = pause_for(host)
    if rec is not None:
        return False, f"Modbus client (this bridge) {paused_text(rec, host)}"
    try:
        _lib()
    except Exception as e:                                       # noqa: BLE001
        return False, f"franklinwh-modbus library not installed ({type(e).__name__})"
    return True, ""


#: Optional persisted host/port override (Control tab). Blank host = auto-derive from the
#: gateway. Applied centrally in effective_target so EVERY Modbus path (ratings via the
#: scheduler tick, force dispatch, VPP monitor) honours it, not just the API endpoints.
_HOST_OVERRIDE = ""     # host part only (no port)
_PORT_OVERRIDE = 0      # 0 = use default_port()


def set_host_override(host: str = "", port: int = 0) -> None:
    """Set the Modbus host/port override. A host may itself carry ``:port`` (that wins);
    a blank host clears the override (back to auto-derive from the gateway)."""
    global _HOST_OVERRIDE, _PORT_OVERRIDE
    from .client import _split_hostport
    host = (host or "").strip()
    if not host:
        _HOST_OVERRIDE, _PORT_OVERRIDE = "", 0
        return
    h, p = _split_hostport(host, port or default_port())
    _HOST_OVERRIDE = h
    _PORT_OVERRIDE = p if (":" in host or port) else 0


def host_override() -> dict:
    """The persisted override, for display/persistence. ``port`` None = the ``modbus_port`` setting."""
    return {"host": _HOST_OVERRIDE, "port": _PORT_OVERRIDE or None}


def _is_default_host(host: str | None) -> bool:
    """True when ``host`` is the default gateway's, or there is only one gateway."""
    from . import state
    gws = state.gateways()
    default = state.default_gateway()
    if len(gws) <= 1 or not host or default is None:
        return True
    mine = {h for h in (default.active_host, default.configured_host) if h}
    if host in mine:
        return True
    others = {_host_part(h) for g in gws if g is not default
              for h in (g.active_host, g.configured_host) if h}
    return _host_part(host) in {_host_part(h) for h in mine} and _host_part(host) not in others


def _override_for(host: str | None) -> tuple | None:
    """The (host, port) to use instead of ``host``: the persisted override. It applies only
    to the DEFAULT gateway; every other gateway keeps its own host, so one setting can't
    send every gateway's force to one aGate (#354). ``FWH_MODBUS_HOST`` is gone (#379):
    every gateway's Modbus client connects to its own host."""
    if not _HOST_OVERRIDE:
        return None
    target = (_HOST_OVERRIDE, _PORT_OVERRIDE or default_port())
    return target if _is_default_host(host) else None


def effective_target(host: str | None) -> tuple:
    """The (host, port) actually used for Modbus: the override for the default gateway when
    one is set, else the gateway's host with the ``modbus_port`` setting. A port in the
    gateway's host is its Direct Connect port, never its Modbus port: a gateway emulator
    added as ``host:port`` keeps its Modbus TCP Server on the Modbus port (owner,
    2026-11-11). This is the single source of truth for the target."""
    ov = _override_for(host)
    if ov:
        return ov
    return _host_part(host), default_port()


def _no_connect_writes(c) -> None:
    """Stop the library writing to the aGate as a side effect of connecting (#224).

    franklinwh-modbus 0.9.5 ``connect()`` runs ``_test_extension_writability()``, which
    writes a test value to 15507 OnGridMode, 15508 SelfReserve and 15509 TOUReserve and
    then restores the original, on EVERY connect. Where those registers are writable, a
    connect would switch the mode and reserves, and leave them wrong if the restore never
    arrived. This bridge connects for every force, release and availability check, so the
    test is replaced on the instance with one that writes nothing. Harmless on a library
    version that no longer runs it.
    """
    def _skipped():
        return {"skipped": "write test disabled by franklinwh-direct-connect-bridge (#224)"}
    c._test_extension_writability = _skipped


def _host_part(host: str | None) -> str:
    from .client import _split_hostport
    return _split_hostport(host or "", default_port())[0]


def is_mock_target(host: str | None) -> bool:
    """True when ``host`` is a mock gateway's, which has no Modbus to reach (#95).

    Matched on the full host and on its host part, because some callers pass the host
    without its port. A host part shared with a real gateway (an emulator on 127.0.0.1)
    is not treated as a mock. An explicit Modbus host override always wins: the user
    pointed the client somewhere real (default gateway only, #354)."""
    if not host or _override_for(host):
        return False
    try:
        from . import state
        gws = state.gateways()
    except Exception:                                           # noqa: BLE001
        return False
    hp = _host_part(host)
    mock_hosts, real_parts = set(), set()
    for gw in gws:
        hosts = {h for h in (gw.active_host, gw.configured_host) if h}
        if gw.is_mock:
            mock_hosts |= hosts
        else:
            real_parts |= {_host_part(h) for h in hosts}
    if host in mock_hosts:
        return True
    return hp in {_host_part(h) for h in mock_hosts} and hp not in real_parts


MOCK_REASON = "a mock gateway has no Modbus TCP Server to reach"

#: The outcome of the last REAL connection per target host (#221, #223). Status and
#: reachability are read from here, so showing them never opens a socket.
#: host part -> {"state", "reachable", "ts", "source", "reason"}
_LAST: dict[str, dict] = {}


def _record(host: str | None, state: str, source: str, reason: str = "") -> None:
    eff_host, _ = effective_target(host)
    if not eff_host:
        return
    _LAST[eff_host] = {"state": state, "source": source, "reason": reason,
                       # The socket opened in both of these; "ready" also means SunSpec
                       # answered. This is what modbus_502 has always meant.
                       "reachable": state in ("ready", "no_sunspec"),
                       "ts": time.time()}


def last_result(host: str | None) -> dict | None:
    """The last real connection's outcome for this target, or None if none was made."""
    eff_host, _ = effective_target(host)
    hit = _LAST.get(eff_host) if eff_host else None
    return dict(hit) if hit else None


def _monitor_failed(conn_monitor, host: str) -> None:
    """A failed connect to the Modbus TCP Server (aGate :502), for the monitor (#1095)."""
    try:
        conn_monitor.event(host, conn_monitor.part_of_caller(), "connect_failed", kind="Modbus")
    except Exception:  # noqa: BLE001 — the monitor never breaks a connection
        pass


def _connect(host: str):
    # The last line of the pause (#1024): whatever the caller, :502 is not opened.
    rec = pause_for(host)
    if rec is not None:
        raise PausedError(f"Modbus client (this bridge) {paused_text(rec, host)}")
    FranklinWHController, BatteryCommand = _lib()
    eff_host, eff_port = effective_target(host)
    # Every _connect holds this aGate's lock until its _close (#1099).
    lk = _modbus_lock(eff_host)
    t0 = time.monotonic()
    if not lk.acquire(timeout=MODBUS_WAIT_S):
        raise ConnectionError(f"the Modbus client (this bridge) is busy with another request "
                              f"to {eff_host} (waited {MODBUS_WAIT_S:.0f} s)")
    if time.monotonic() - t0 >= 1.0:
        log.info("Modbus client: waited %.1f s for its turn on %s", time.monotonic() - t0,
                 eff_host)
    from . import conn_monitor
    try:
        # #1099: persistent=True keeps one socket open across the library calls this
        # operation makes, and _close's disconnect() closes it, so the aGate's Modbus TCP
        # Server is still free between operations (#895). Measured on the reference aGate
        # 2026-12-15 (franklinwh-modbus 0.20.0, read-only): 5-9 connects per operation
        # with persistent=False, 3 with this on 0.20.0 (all inside connect()), and 1 with
        # franklinwh-modbus 0.20.1 (2026-12-16, its #201).
        c = FranklinWHController(eff_host, port=eff_port, unit_id=unit_id_for(host),
                                 persistent=True)
        _no_connect_writes(c)
        try:
            ok = c.connect()
        except Exception as e:                                   # noqa: BLE001
            _record(host, "unreachable", "connect", str(e))
            _monitor_failed(conn_monitor, eff_host)
            raise
        if not ok:
            _record(host, "unreachable", "connect", "connect failed")
            _monitor_failed(conn_monitor, eff_host)
            raise ConnectionError(f"could not connect to aGate Modbus at {eff_host}:{eff_port}")
    except BaseException:
        lk.release()
        raise
    c._fwh_lock = lk
    try:                                   # recorded with the part that asked (#1095)
        c._fwh_conn_id = conn_monitor.opened(eff_host, eff_port, "Modbus")
    except Exception:  # noqa: BLE001 — the monitor never breaks a connection
        pass
    return c, BatteryCommand


#: The four states a dispatch path can be in. They are distinguished because the remedy
#: differs in each case, and a single "unavailable" sends people to the wrong one.
#:
#:   not_configured — nothing to reach (no host), or the client is switched off here
#:   unreachable    — the socket did not open. Firewall, wrong host, gateway down
#:   no_sunspec     — the socket opened but SunSpec did not answer. Almost always the
#:                    gateway's own SunSpec Modbus setting (1205 sunsMdEn) being off
#:   ready          — a SunSpec read SUCCEEDED. Only this state may dispatch
#:
#: A socket that opens is NOT a dispatch path. :502 answering proves a listener exists,
#: nothing more — the same mistake as probing a secured REST API with an unauthenticated
#: health endpoint and calling it available (#56).
STATES = ("not_configured", "unreachable", "no_sunspec", "ready")

CAPABILITY_HINTS = {
    "not_configured": "Set the gateway host, and switch the Modbus client on in Settings "
                      "→ Integrations.",
    "unreachable": "Nothing answered on the Modbus TCP Server port. Check the address, the gateway, and "
                   "anything filtering the port.",
    "no_sunspec": "The port answered but SunSpec did not. Turn on SunSpec Modbus on the "
                  "gateway — the Device tab's der_comms (1205) read shows sunsMdEn.",
    "ready": "",
}


def capability(host: str | None) -> dict:
    """``{"state", "reason", "hint", "ready"}`` — confirmed, not assumed.

    Confirmation is a SunSpec read that returns, because that is the only evidence that a
    dispatch would land. Nothing here writes.
    """
    pre = _not_configured(host)
    if pre:
        return _cap_out("not_configured", pre)
    try:
        c, _ = _connect(host)
    except Exception as e:                                       # noqa: BLE001
        return _cap_out("unreachable", str(e))
    try:
        return _confirm(c, host)
    finally:
        _close(c)


def _cap_out(state: str, reason: str = "") -> dict:
    return {"state": state, "reason": reason, "hint": CAPABILITY_HINTS.get(state, ""),
            "ready": state == "ready"}


def _not_configured(host: str | None) -> str:
    """Why there is nothing to connect to, or "" when there is."""
    if not host:
        return "no gateway host to reach over Modbus"
    ok, why = _gate(host)
    if not ok:
        return why
    if is_mock_target(host):
        return MOCK_REASON
    return ""


def _confirm(c, host: str) -> dict:
    """A real SunSpec read on an open connection: the only confirmation that a dispatch
    would land. Nothing here writes."""
    try:
        c.read_control_status()
    except Exception as e:                                       # noqa: BLE001
        _record(host, "no_sunspec", "capability", f"{type(e).__name__}: {e}")
        return _cap_out("no_sunspec", f"{type(e).__name__}: {e}")
    _record(host, "ready", "capability")
    _note_nameplate(c, host)
    return _cap_out("ready")


#: SunSpec Model 1 nameplate per Modbus target (#1189 item 4): read once, on a connection
#: the bridge has already opened for its own check, never on one of its own. No serial is
#: kept: the Bridge log and Support info are pasted into public issues.
#: host part -> {"manufacturer", "model", "version", "options", "ts"}
_NAMEPLATE: dict[str, dict] = {}
_NAMEPLATE_FIELDS = ("manufacturer", "model", "version", "options")


def _note_nameplate(c, host: str | None) -> None:
    eff_host, _ = effective_target(host)
    if not eff_host or eff_host in _NAMEPLATE:
        return
    try:
        np = c.read_nameplate() or {}
    except Exception as e:                                       # noqa: BLE001
        log.debug("Modbus client: nameplate (Model 1) not read on %s: %s", eff_host, e)
        return
    rec = {k: str(np.get(k) or "") for k in _NAMEPLATE_FIELDS}
    if not any(rec.values()):
        return
    _NAMEPLATE[eff_host] = {**rec, "ts": time.time()}
    log.info("aGate nameplate (SunSpec Model 1) on %s: %s", eff_host,
             ", ".join(f"{k} {v}" for k, v in rec.items() if v))


#: Which path another controller is forcing through (#1216): franklinwh-modbus
#: ``dispatch_source()``, read only while Direct Connect reports programme 9 and this bridge
#: holds no force, at most once a minute per aGate. host part -> (ts, result or None).
_SOURCE: dict[str, tuple] = {}
SOURCE_MIN_GAP_S = 60.0
#: The kinds that mean a force is set in the aGate's registers.
FORCE_KINDS = ("sunspec", "17000", "both")


def dispatch_source(host: str | None, *, now: float | None = None) -> dict | None:
    """``{"kind", "mode", "w", "target_soc_pct", "ts"}`` from one read, or None when the
    Modbus client (this bridge) is off, paused, has nothing to reach, or the read failed.
    Reads the aGate at most once per ``SOURCE_MIN_GAP_S``; between reads the last answer is
    returned. The library reports; naming the sender is the caller's job."""
    if _not_configured(host):
        return None
    eff_host, _ = effective_target(host)
    now = time.time() if now is None else now
    hit = _SOURCE.get(eff_host)
    if hit and now - hit[0] < SOURCE_MIN_GAP_S:
        return hit[1]
    out = None
    try:
        c, _ = _connect(host)
    except Exception as e:                                       # noqa: BLE001
        log.debug("Modbus client: dispatch source not read on %s: %s", eff_host, e)
        _SOURCE[eff_host] = (now, None)
        return None
    try:
        d = c.dispatch_source() or {}
        out = {"kind": d.get("kind"), "mode": d.get("mode"), "w": d.get("w"),
               "target_soc_pct": d.get("target_soc_pct"), "ts": now}
    except Exception as e:                                       # noqa: BLE001
        log.debug("Modbus client: dispatch source read failed on %s: %s", eff_host, e)
    finally:
        _close(c)
    _SOURCE[eff_host] = (now, out)
    return out


def forget_dispatch_source(host: str | None) -> None:
    """Drop the last answer, so the next dispatch is read afresh."""
    eff_host, _ = effective_target(host)
    _SOURCE.pop(eff_host, None)


def source_text(src: dict | None) -> str | None:
    """"another controller, through Modbus extensions: Force Charge 5000 W, target 80%"."""
    if not src or src.get("kind") not in FORCE_KINDS:
        return None
    path = {"17000": "Modbus extensions", "sunspec": "Modbus SunSpec",
            "both": "Modbus SunSpec and Modbus extensions"}[src["kind"]]
    what = {"charge": "Force Charge", "discharge": "Force Discharge"}.get(src.get("mode") or "")
    bits = [what] if what else []
    if isinstance(src.get("w"), (int, float)) and src["w"]:
        bits.append(f"{abs(src['w']):.0f} W")
    tgt = src.get("target_soc_pct")
    if src["kind"] == "17000" and isinstance(tgt, (int, float)) and what:
        bits.append(f"target {tgt:g}%")
    return f"another controller, through {path}" + (": " + " ".join(bits[:2]) if bits else "") \
        + (f", {bits[2]}" if len(bits) > 2 else "")


def nameplate(host: str | None) -> dict | None:
    """The Model 1 nameplate read for this target, or None if none has been read yet."""
    eff_host, _ = effective_target(host)
    hit = _NAMEPLATE.get(eff_host) if eff_host else None
    return dict(hit) if hit else None


def status(host: str) -> dict:
    """Read-only probe: is the WSet path reachable, and what is running now."""
    ok, why = _gate(host)
    if not ok:
        return {"available": False, "reason": why,
                "state": "not_configured", "hint": CAPABILITY_HINTS["not_configured"]}
    if is_mock_target(host):
        return {"available": False, "reason": MOCK_REASON,
                "state": "not_configured", "hint": CAPABILITY_HINTS["not_configured"]}
    try:
        c, _ = _connect(host)
    except Exception as e:                                       # noqa: BLE001
        return {"available": False, "reason": str(e),
                "state": "unreachable", "hint": CAPABILITY_HINTS["unreachable"]}
    try:
        cs = c.read_control_status()
        active = "Not Active"
        if cs.get("wset_enabled"):
            # franklinwh-modbus 0.10.1 writes the force as watts (WSetMod=1 + WSet) and no
            # longer sets WSetPct, which then reads 0 and made a running discharge show as
            # "Force Standby". Read the field the active mode uses; same sign either way
            # (negative = charge).
            val = (cs.get("wset_watts") if cs.get("wset_mode") == 1 else cs.get("wset_pct")) or 0
            active = ("Force Charge" if val < 0
                      else "Force Discharge" if val > 0 else "Force Standby")
        rated = _ratings(c)
        _record(host, "ready", "status")
        # The bridge's regular check is this one, not capability(): read the nameplate here
        # too, on this same connection (#1189; 0.5.92 pre-release fix).
        _note_nameplate(c, host)
        return {"available": True, "reason": "", "active": active,
                "state": "ready", "hint": "",
                "vpp_active": bool(cs.get("wset_enabled")),
                "max_charge_w": rated[0], "max_discharge_w": rated[1], "wset": cs}
    except Exception as e:                                       # noqa: BLE001
        # The socket opened and SunSpec did not answer: a different problem, and a
        # different remedy, from "could not connect".
        _record(host, "no_sunspec", "status", f"{type(e).__name__}: {e}")
        return {"available": False, "reason": f"{type(e).__name__}: {e}",
                "state": "no_sunspec", "hint": CAPABILITY_HINTS["no_sunspec"]}
    finally:
        _close(c)


def _ratings(c) -> tuple[int, int]:
    """The charge/discharge ratings the LIBRARY will clamp against (#213).

    Always read from the controller's own attributes, even when discovery fails: a
    fallback number of our own that is higher than the library's would pass the bridge's
    clamp and reach the library's, which (0.9.5) inverts the direction."""
    try:
        c.discover_ratings()
    except Exception:                                           # noqa: BLE001
        pass
    return (int(getattr(c, "RATED_MAX_CHARGE_W", 5000) or 5000),
            int(getattr(c, "RATED_MAX_DISCHARGE_W", 5000) or 5000))


#: host -> (expires_at_monotonic, (max_charge_w, max_discharge_w) | (None, None)).
#: Ratings are static hardware specs, so a long TTL is fine; failures are cached too
#: so an unreachable/absent Modbus is attempted at most once per TTL (bounded latency).
_RATINGS_CACHE: dict[str, tuple[float, tuple]] = {}
_RATINGS_TTL = 3600.0


def cached_ratings(host: str) -> tuple:
    """Max charge/discharge W from Modbus SunSpec 702, cached ~1 h. Returns
    ``(max_charge_w, max_discharge_w)`` or ``(None, None)`` when Modbus is not
    available/reachable — the caller then falls back (e.g. to the user constant)."""
    import time as _t
    ok, _why = _gate(host)
    if not ok or not host or is_mock_target(host):
        return (None, None)
    now = _t.monotonic()
    hit = _RATINGS_CACHE.get(host)
    if hit and hit[0] > now:
        return hit[1]
    # Callers that arrive together wait for one read instead of each connecting (#1099).
    lk = _modbus_lock(effective_target(host)[0])
    if not lk.acquire(timeout=MODBUS_WAIT_S):
        return (None, None)
    try:
        hit = _RATINGS_CACHE.get(host)
        if hit and hit[0] > _t.monotonic():
            return hit[1]
        result: tuple = (None, None)
        try:
            c, _ = _connect(host)
            try:
                result = _ratings(c)            # (chg, dis); (5000,5000) if discover fails
            finally:
                _close(c)
        except Exception:                                       # noqa: BLE001
            result = (None, None)                # unreachable → fall back
        _RATINGS_CACHE[host] = (_t.monotonic() + _RATINGS_TTL, result)
        return result
    finally:
        lk.release()


def execute(command: str, *, host: str, power_w: int = 0, power_pct: int = 0,
            power_mode: str = "pct", duration_s: int = 0, target_soc: int = 0,
            soc_getter=None, on_event=None, dry_run: bool = False,
            ended_by: str | None = None, backend: str = "sunspec",
            active_mode: str | None = None) -> dict:
    """Run a Battery Command. ``power_mode`` ('pct'|'w') = last-set-wins. A successful
    force arms the bridge's own watchdog which enforces BOTH ``duration_s`` and
    ``target_soc`` (charge stops at SoC>=target, discharge at SoC<=target), using
    ``soc_getter`` for live SoC. ``on_event(status, detail)`` records dispatch
    start/end to the activity log. ``dry_run`` computes without writing. ``ended_by``:
    for a Release, who or what ended the force ("stopped by admin from the Scheduler"),
    for the History line and the dispatch-end notification (#1181). ``backend``: "sunspec"
    (Model 704, the default) or "17000" (registers 17022-17027, Control → Modbus extensions,
    #1167); ``active_mode`` is the aGate's mode as the bridge reads it, for the 17000 check.
    """
    cmd = (command or "").strip()
    from . import dispatch_ext
    if backend not in dispatch_ext.BACKENDS:
        return {"ok": False, "result": f"unknown backend '{backend}'"}
    ext = backend == dispatch_ext.EXT
    how = ended_by or "manual (Release)"
    # The UI disables the controls, but the UI is not the gate — the API is. A force
    # first confirms the path is ready, on the same connection as the command (#1099: it
    # used to connect and scan twice). A release skips that check (refusing to STOP a
    # dispatch because the path looks unhealthy is the wrong way round), but it still
    # needs a connection, so it cannot run with the Modbus client switched off (#174).
    force = cmd not in ("Release", "Not Active")
    if force and ext:
        if cmd == "Force Standby":
            # 0 W on 17022-17027 releases the dispatch; it does not hold the battery.
            return {"ok": False, "result": "Force Standby is not available through "
                    f"{dispatch_ext.NAME}: use Modbus SunSpec, or Release"}
        if active_mode == "Smart Energy Dispatch":
            # Over Modbus Smart Energy Dispatch reads as Self-Consumption (franklinwh-modbus
            # #164), so the library cannot see it: the bridge's own reading can.
            return {"ok": False, "result": f"{dispatch_ext.NAME} needs another Operating "
                    "mode: switch Smart Energy Dispatch off first"}
    if force:
        pre = _not_configured(host)
        if pre:
            return {"ok": False, "result": pre, "state": "not_configured",
                    "hint": CAPABILITY_HINTS["not_configured"]}
    else:
        ok, why = _gate(host)
        if not ok:
            held = current(host).get("active")
            if held not in (None, "Not Active"):
                why = (f"{why}. The {held} this bridge started is still active on the aGate: "
                       "switch the Modbus client on in Settings → Integrations → Modbus client, then Release.")
            return {"ok": False, "result": why, "state": "not_configured"}
        if is_mock_target(host):
            return {"ok": False, "result": MOCK_REASON, "state": "not_configured"}
    try:
        c, BatteryCommand = _connect(host)
    except Exception as e:                                       # noqa: BLE001
        if force:
            return {"ok": False, "result": str(e), "state": "unreachable",
                    "hint": CAPABILITY_HINTS["unreachable"]}
        return {"ok": False, "result": str(e)}
    try:
        if force:
            cap = _confirm(c, host)
            if not cap["ready"]:
                return {"ok": False, "result": cap["reason"] or cap["state"],
                        "state": cap["state"], "hint": cap["hint"]}
        if cmd in ("Release", "Not Active"):
            if dry_run:
                return {"ok": True, "result": "[dry-run] release", "active": "Not Active"}
            was = current(host).get("active")
            with _lock:
                held = _active.get(_host_part(host))     # its own event sink, for the end
            c.reset_control_state()
            # Report what the aGate says, not what was sent (#174). After a force through
            # the extensions, 17022 must be off as well (#1167).
            via_ext = ext or (held or {}).get("backend") == dispatch_ext.EXT
            try:
                still = bool(c.read_control_status().get("wset_enabled"))
                if via_ext and not still:
                    still = bool(c.read_battery_dispatch_status().get("enabled"))
            except Exception as e:                               # noqa: BLE001
                _clear_active(host)
                if was not in (None, "Not Active"):
                    if ended_by:
                        note_end(host, ended_by)
                    _fire("dispatch-end", f"released — {how}, not confirmed", held,
                          on_event)
                return {"ok": True, "confirmed": False, "active": "Not Active",
                        "result": f"release sent; not confirmed (read-back failed: "
                                  f"{type(e).__name__})"}
            _record(host, "ready", "release")
            if still:
                log.warning("Battery release: the aGate still reports the force enabled")
                return {"ok": False, "confirmed": True, "active": was or "Not Active",
                        "result": "release sent, but the aGate still reports a force "
                                  "enabled (" + ("WSetEna or 17022 on" if via_ext
                                                 else "WSetEna on") + ")"}
            _clear_active(host)
            if was not in (None, "Not Active"):
                if ended_by:
                    note_end(host, ended_by)
                _fire("dispatch-end", f"released — {how}", held, on_event)
            return {"ok": True, "confirmed": True, "result": "released",
                    "active": "Not Active"}

        max_ch, max_dis = _ratings(c)
        clamp_note = ""
        # Last-set-wins: use watts OR percent of the rated rate for the direction.
        if cmd == "Force Standby":
            watts = 0
        elif cmd in ("Force Charge", "Force Discharge"):
            limit = max_ch if cmd == "Force Charge" else max_dis
            if power_mode == "w":
                base = abs(int(power_w or 0))
            else:
                base = int(limit * min(max(int(power_pct or 0), 0), 100) / 100)
            # Never hand the library more than the rating (#213). franklinwh-modbus 0.9.5's
            # own clamp returns the limit with the OPPOSITE sign, so an over-rating Force
            # Charge was sent as a full-rate DISCHARGE (and vice versa). Clamp here, keeping
            # the direction, and say so.
            if base > limit:
                clamp_note = f" (requested {base}W, limited to the {limit}W rating)"
                log.warning("Battery %s: %sW exceeds the %sW rating — limited to %sW",
                            cmd, base, limit, limit)
                base = limit
            watts = base if cmd == "Force Charge" else -base
        else:
            return {"ok": False, "result": f"unknown command '{cmd}'"}

        # We own the timer via _arm_watchdog, so don't hand the library a duration
        # whose thread would die with this request.
        if ext:
            # The aGate always gets a device timeout on this path: the Duration, else the
            # library's default; the bridge's watchdog runs to the same end (#1167).
            dflt = int(getattr(c, "DISP_DEFAULT_TIMEOUT_S", 600))
            cap = int(getattr(c, "DISP_MAX_TIMEOUT_S", 86400))
            duration_s = min(int(duration_s or 0) or dflt, cap)
            okc, msg = c.send_command(BatteryCommand(power_watts=watts), dry_run=dry_run,
                                      backend=dispatch_ext.EXT, duration_s=duration_s,
                                      target_soc=target_soc or None)
            # The library's own timer would fire on a closed connection: the bridge's
            # watchdog ends the force, as on SunSpec.
            try:
                c.cancel_command_timer()
            except Exception:                                    # noqa: BLE001
                pass
        else:
            okc, msg = c.send_command(BatteryCommand(power_watts=watts), dry_run=dry_run)
        if okc:
            _record(host, "ready", "force")
        if okc and not dry_run:
            _arm_watchdog(host, cmd, watts, duration_s, target_soc,
                          soc_getter=soc_getter, on_event=on_event, backend=backend)
            # The watts sent; in percent mode, what was asked as well (#1181: the line said
            # "5000W … power_mode=pct", which read as if percent had been sent).
            asked = (f" ({min(max(int(power_pct or 0), 0), 100)} % of the "
                     f"{max_ch if cmd == 'Force Charge' else max_dis} W rating)"
                     if power_mode != "w" and cmd != "Force Standby" else "")
            _fire("dispatch-start",
                  f"{cmd}{' (' + dispatch_ext.NAME + ')' if ext else ''} — {abs(watts)} W{asked} "
                  f"({'charge' if watts > 0 else 'discharge' if watts < 0 else 'hold'}), "
                  f"duration={duration_s or 'none'}s, "
                  f"target_soc={str(target_soc) + '%' if target_soc else 'off'}",
                  sink=on_event)
        active = None if dry_run else (cmd if okc else "Not Active")
        return {"ok": bool(okc), "result": (("[dry-run] " + msg) if dry_run else msg) + clamp_note,
                "active": active, "watts": watts}
    except Exception as e:                                       # noqa: BLE001
        return {"ok": False, "result": f"{type(e).__name__}: {e}"}
    finally:
        _close(c)


def _close(c) -> None:
    try:
        c.disconnect()
    except Exception:                                           # noqa: BLE001
        pass
    finally:
        from . import conn_monitor
        conn_monitor.closed(getattr(c, "_fwh_conn_id", None))
        lk = getattr(c, "_fwh_lock", None)
        if lk is not None:
            c._fwh_lock = None
            lk.release()



# ── Control → Registers (#1209): what the aGate holds for each dispatch path, read on
#    request only. Names and decoding are franklinwh-modbus's; nothing here writes. ──
def _reg_row(addr: str, name: str, raw, value) -> dict:
    return {"addr": addr, "name": name, "raw": raw, "value": value}


def _ext_rows(c) -> list[dict]:
    from franklinwh_modbus.constants import EXTENSION_REGISTRY
    d = c.read_battery_dispatch_status()
    if not d:
        raise ConnectionError("the 17000 dispatch block did not answer")
    a = c.read_registers(17010, 5)
    b = c.read_registers(17022, 6)
    op = c.read_registers(15016, 1)[0]
    op_sym = (EXTENSION_REGISTRY.get(15016) or {}).get("symbols", {})
    return [
        _reg_row("17022", "Dispatch enable", b[0], "On" if d["enabled"] else "Off"),
        _reg_row("17023", "Dispatch mode", b[1], d["mode_name"]),
        _reg_row("17024", "Dispatch power", b[2], f"{d['power_w']} W"),
        _reg_row("17025-17026", "Device timeout", [b[3], b[4]],
                 "At rest" if d["timeout_s"] is None else f"{d['timeout_s']} s"),
        _reg_row("17027", "Target SoC", b[5], f"{d['target_soc_pct']:g}%"),
        _reg_row("17010", "Battery power", a[0], f"{d['battery_power_w']} W"),
        _reg_row("17013", "Battery SoC", a[3], f"{d['battery_soc_pct']:g}%"),
        _reg_row("17014", "Battery state", a[4], d["battery_state_name"]),
        _reg_row("15016", "Operating status", op, op_sym.get(op, f"Unknown ({op})")),
    ]


#: Solar beside either path (owner, 2026-12-14): it changes what a force does to the grid.
#: 15502 is always shown; the per-input ones only when they read non-zero. Names follow
#: franklinwh-modbus ``ext_15502_15505_pv_power``: total, proximal, remote 1 and 2.
_SOLAR = ((15502, "Solar power (total)"), (15503, "Solar power (proximal)"),
          (15504, "Solar power (remote 1)"), (15505, "Solar power (remote 2)"))


def _solar_rows(c) -> list[dict]:
    try:
        v = c.read_registers(15502, 4)
    except Exception:                                            # noqa: BLE001
        return [_reg_row("15502", "Solar power (total)", None, "Not read")]
    return [_reg_row(str(a), n, raw, f"{raw} W") for (a, n), raw in zip(_SOLAR, v)
            if a == 15502 or raw]


def _sunspec_rows(c) -> list[dict]:
    from franklinwh_modbus.constants import PICS_ENUMS
    st = c.read_control_status()
    if not st:
        raise ConnectionError("Model 704 did not answer")
    m = c.get_model(704)
    raw = {p: getattr(m, p).value for p in ("WSetEna", "WSetMod", "WSet", "WSetPct",
                                             "WSetRvrtRem")}
    en = PICS_ENUMS.get(704, {})
    return [
        _reg_row("M704 WSetEna", "Setpoint enable", raw["WSetEna"],
                 {"ENABLED": "On", "DISABLED": "Off"}.get(
                     en.get("WSetEna", {}).get(raw["WSetEna"]), f"Unknown ({raw['WSetEna']})")),
        _reg_row("M704 WSetMod", "Setpoint mode", raw["WSetMod"],
                 {"W_MAX_PCT": "% of WMax", "WATTS": "Watts"}.get(
                     en.get("WSetMod", {}).get(raw["WSetMod"]), f"Unknown ({raw['WSetMod']})")),
        _reg_row("M704 WSet", "Power setpoint", raw["WSet"], f"{st['wset_watts']:g} W"),
        _reg_row("M704 WSetPct", "Power setpoint %", raw["WSetPct"], f"{st['wset_pct']:g}%"),
        _reg_row("M704 WSetRvrtRem", "Revert time left", raw["WSetRvrtRem"],
                 "Not set" if st.get("wset_revert_remain_s") is None
                 else f"{st['wset_revert_remain_s']} s"),
    ]


def register_view(host: str | None, backend: str = "sunspec") -> dict:
    """The registers one dispatch path uses, read now (#1209): ``{"ok", "backend",
    "read_at", "rows"}`` or ``{"ok": False, "reason"}``. One connection, reads only;
    refused while the Modbus client (this bridge) is off, paused or has nothing to reach."""
    from . import dispatch_ext
    if backend not in dispatch_ext.BACKENDS:
        raise ValueError(f"unknown backend '{backend}'")
    pre = _not_configured(host)
    if pre:
        return {"ok": False, "backend": backend, "reason": pre}
    try:
        c, _ = _connect(host)
    except Exception as e:                                       # noqa: BLE001
        return {"ok": False, "backend": backend, "reason": str(e)}
    try:
        rows = _ext_rows(c) if backend == dispatch_ext.EXT else _sunspec_rows(c)
        rows += _solar_rows(c)
    except Exception as e:                                       # noqa: BLE001
        return {"ok": False, "backend": backend, "reason": str(e) or type(e).__name__}
    finally:
        _close(c)
    return {"ok": True, "backend": backend, "read_at": time.time(), "rows": rows}

# ── Battery Command staging, shared by the Battery tab and Home Assistant (#705) ──────
#: The staged values the next Battery Command uses, and its last result. One set per
#: bridge, as the Battery tab has always had; Home Assistant's numbers stage into it too.
STAGED_DEFAULTS = {"power_w": 0, "power_pct": 100, "power_mode": "pct",
                   "duration_s": 0, "target_soc": 0, "active": "Not Active", "result": ""}
STAGED: dict = dict(STAGED_DEFAULTS)

#: Parameter slug -> (staged field, power_mode it sets). The Modbus Bridge's slugs.
_STAGE_SLUGS = {"battery_command_power": ("power_w", "w"),
                "battery_command_power_pct": ("power_pct", "pct"),
                "battery_command_duration": ("duration_s", None),
                "battery_command_target_soc": ("target_soc", None)}

#: The commands a Battery Command can run.
COMMANDS = ("Not Active", "Force Charge", "Force Discharge", "Force Standby", "Release")

#: Who ran a Battery Command -> its dispatch row's name.
_SOURCE_NAME = {"widget": "Battery Control (widget)", "ha": "Battery Control (Home Assistant)"}
#: A force through Control → Modbus extensions (#1167). The boot reconcile knows it by this
#: name: the aGate's own timeout ends it, and status() (WSet) cannot see it.
EXT_SOURCE_NAME = "Battery Control (Modbus extensions)"


def reset_staged() -> None:
    """Back to the defaults (a new app, or a test)."""
    STAGED.clear()
    STAGED.update(STAGED_DEFAULTS)


def stage(slug: str, value) -> dict | None:
    """Store a parameter slug's value for the next command; None when ``slug`` is not one.
    Power in watts or in % is last-set-wins, as the Battery tab's."""
    hit = _STAGE_SLUGS.get(slug)
    if hit is None:
        return None
    field, mode = hit
    STAGED[field] = int(float(value or 0))
    if mode:
        STAGED["power_mode"] = mode
    return {"ok": True, "result": {"power_w": "power set", "power_pct": "power% set",
                                   "duration_s": "duration set",
                                   "target_soc": "target set"}[field]}


def run_command(value: str, *, host: str, gateway_id: str | None, soc_getter=None,
                store=None, dry_run: bool = False, source: str = "widget",
                ended_by: str | None = None, backend: str = "sunspec",
                active_mode: str | None = None) -> dict:
    """Run a Battery Command with the staged values: ``execute``, then record the dispatch
    so the boot reconcile covers it, and log its start and end. The Battery tab's route and
    Home Assistant's Battery Command both come here (#705). Never raises for the record."""
    def _log(status, detail):
        if store is None:
            return
        try:
            store.log_schedule_event("_batt", "Battery dispatch", status, detail)
            # A clean end closes the persisted row so a later boot reconcile does
            # not treat this dispatch as interrupted.
            if status == "dispatch-end" and hasattr(store, "end_active_dispatches"):
                store.end_active_dispatches(host=host, status="ended")
        except Exception:  # noqa: BLE001
            pass
    out = execute(
        value, host=host, power_w=STAGED["power_w"], power_pct=STAGED["power_pct"],
        power_mode=STAGED["power_mode"], duration_s=STAGED["duration_s"],
        target_soc=STAGED["target_soc"], soc_getter=soc_getter, on_event=_log,
        dry_run=dry_run, ended_by=ended_by, backend=backend, active_mode=active_mode)
    # Persist a force so it, too, is covered by the boot reconcile policy (an
    # interrupted one no longer falls to the generic orphan alert).
    dirn = {"Force Charge": "charge", "Force Discharge": "discharge",
            "Force Standby": "standby"}.get(value)
    try:
        if store is not None and out.get("ok") and not dry_run and dirn \
                and hasattr(store, "record_dispatch"):
            mode = STAGED["power_mode"]
            mag = int(STAGED["power_w"] if mode == "w" else STAGED["power_pct"])
            signed = (abs(mag) if dirn == "charge"
                      else -abs(mag) if dirn == "discharge" else 0)
            dur = int(STAGED["duration_s"] or 0)
            if backend == "17000":           # the aGate always times this path out (#1167)
                dur = int((current(host) or {}).get("duration_s") or dur)
            store.record_dispatch(
                schedule_id="_widget",
                name=(EXT_SOURCE_NAME if backend == "17000"
                      else _SOURCE_NAME.get(source, _SOURCE_NAME["widget"])),
                gateway_id=gateway_id or None,
                host=host, direction=dirn, watts=signed, power_mode=mode,
                target_soc=int(STAGED["target_soc"] or 0), window_start_ts=time.time(),
                window_end_ts=(time.time() + dur) if dur else None)
        elif store is not None and out.get("ok") and not dry_run \
                and value in ("Release", "Not Active") and hasattr(store, "end_active_dispatches"):
            store.end_active_dispatches(host=host, status="ended")
    except Exception:  # noqa: BLE001
        pass
    if out.get("active"):
        STAGED["active"] = out["active"]
    STAGED["result"] = out.get("result", "")
    return out


def ha_state(host: str | None) -> dict:
    """The Battery Command entities' state for Home Assistant (#705): the force this bridge
    holds on ``host`` and the staged values (no Modbus)."""
    return {"battery_command_state": (current(host) if host else {}).get("active", "Not Active"),
            "battery_command_power_w": STAGED["power_w"],
            "battery_command_power_pct": STAGED["power_pct"],
            "battery_command_duration_s": STAGED["duration_s"],
            "battery_command_target_soc": STAGED["target_soc"]}


#: The force-feedback sensors (#1030), for a republish that starts from the last state.
FEEDBACK_KEYS = ("force_result", "force_elapsed_s",
                 "force_setpoint_w")


def force_feedback(host: str | None) -> dict:
    """What this bridge knows of its own force on ``host``, for Home Assistant (#1030): the
    last Battery Command result, and while it holds a force, the seconds since it started
    and its setpoint in W (positive charges, as sent). In memory, no Modbus. A value it
    doesn't have is left out, so HA shows unknown."""
    out: dict = {}
    res = str(STAGED.get("result") or "").strip()
    if res:
        out["force_result"] = (res[:1].upper() + res[1:])[:255]
    with _lock:
        rec = _active.get(_host_part(host)) if host else None
        if rec:
            out["force_elapsed_s"] = max(0, int(time.time() - rec["started"]))
            if rec.get("watts") is not None:
                out["force_setpoint_w"] = rec["watts"]
    return out


def ha_ratings(host: str | None) -> dict:
    """Max charge and discharge W for Home Assistant (#1030): the Modbus client's ratings
    (SunSpec 702, ``cached_ratings``), only while the client is on. Empty otherwise, never
    a Direct Connect guess. May connect once an hour, so it runs off the poll's thread."""
    if not is_enabled() or not host or is_mock_target(host):
        return {}
    chg, dis = cached_ratings(_host_part(host))
    return {k: v for k, v in (("max_charge_w", chg), ("max_discharge_w", dis)) if v}
