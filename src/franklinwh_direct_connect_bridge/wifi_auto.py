"""Automatic Wi-Fi tries while the aGate is still on 4G (#999 Phase 2), with back-off.

The owner's rules (issue #999, 2026-12-04):

* **First try** when "aGate still on 4G" is bad (AGATE_STILL_ON_4G, the gateway's
  threshold, 30 min by default). Then **30 min, 1 h, 2 h, 4 h** between tries; at most
  **4 tries a day** (the bridge host's local day).
* **Each try scans first** (1109). Nothing is sent when the scan finds no networks, the
  saved network isn't in it, or it is under 30 %; the library's check runs before any
  write. A send is the Phase 1 LAN reconnect: once, never resent.
* **Pause until someone acts** (never at midnight): 3 scan failures in a row, or 2 sends
  in a row that didn't connect. One notification says why.
* **Resets** to the first step: back on Wi-Fi by any route, a manual reconnect or choose
  that succeeds, Resume, or a different saved network.
* **Not today** stops tries until the next local midnight.
* **Never** on a 4G-only site (#944) or without a saved network; off for a mock gateway
  unless turned on.

The state is kept in the store (``wifi_auto``), so a restart keeps a pause and the count.
:func:`tick` runs from the alert monitor; a try runs in its own thread.
"""
from __future__ import annotations

import json
import logging
import threading
import time

log = logging.getLogger(__name__)

#: Waits after the 1st, 2nd, 3rd and later tries of a run.
BACKOFF_S = (30 * 60, 60 * 60, 2 * 3600, 4 * 3600)
MAX_PER_DAY = 4
SCAN_FAILS_TO_PAUSE = 3
SEND_FAILS_TO_PAUSE = 2
#: No saved network, or the aGate didn't answer the try: look again after this.
RECHECK_S = 30 * 60
#: A try that connected counts only once the aGate is still on Wi-Fi this long after
#: (#1079: it went back to 4G minutes after a "connected" try). Then one confirm read.
HOLD_S = 5 * 60
#: The confirm read after the hold: wait this long for an answer, then "couldn't confirm".
CONFIRM_WAIT_S = 10 * 60
HISTORY = 10
CONFIG_KEY = "wifi_auto"
SCAN_KINDS = ("not_seen", "too_weak", "no_networks")

#: The clock; a test replaces it.
clock = time.time

_lock = threading.RLock()
_state: dict | None = None
_busy: set[str] = set()


# ── state ─────────────────────────────────────────────────────────────────────
def _store_default():
    from . import db
    from .config import get_settings
    return db.get_store(get_settings())


def _load(store) -> dict:
    global _state
    if _state is None:
        raw = None
        try:
            raw = store.get_config(CONFIG_KEY) if store is not None else None
        except Exception:  # noqa: BLE001
            raw = None
        try:
            v = json.loads(raw) if raw else {}
        except ValueError:
            v = {}
        _state = v if isinstance(v, dict) else {}
    return _state


def _save(store) -> None:
    if store is None or _state is None:
        return
    try:
        store.set_config(CONFIG_KEY, json.dumps(_state))
    except Exception as e:  # noqa: BLE001 — state is best kept, never fatal
        log.debug("Wi-Fi auto state not saved: %s", e)


def _gw(store, gid: str) -> dict:
    st = _load(store).setdefault(gid, {})
    for k, v in (("enabled", None), ("tries", 0), ("next_ts", None), ("day", ""),
                 ("today", 0), ("scan_streak", []), ("send_streak", 0), ("paused", None),
                 ("not_today_until", None), ("ssid", None), ("history", []),
                 ("asked", False), ("now", False), ("no_saved", False), ("on4g_since", None),
                 ("hold", None)):
        st.setdefault(k, v)
    return st


def reset(store=None) -> None:
    """Test hook: forget everything, in memory and in the store."""
    global _state
    with _lock:
        _state = {}
        _busy.clear()
        if store is not None:
            _save(store)


def forget_memory() -> None:
    """Test hook: as after a restart; the store still holds the state."""
    global _state
    with _lock:
        _state = None


def _day(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def _next_midnight(ts: float) -> float:
    lt = time.localtime(ts)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + 1, 0, 0, 0, 0, 0, -1))


def _hist(st: dict, ts: float, text: str) -> None:
    st["history"] = ([{"ts": ts, "text": text}] + list(st.get("history") or []))[:HISTORY]


def _restart_run(st: dict) -> None:
    """Back to the first step: no wait, no streaks, no pause."""
    st.update(tries=0, next_ts=None, scan_streak=[], send_streak=0, paused=None,
              asked=False, now=False, hold=None)


def _audit(store, gid: str, detail: str, result: str, ok: bool | None) -> None:
    log.log(logging.INFO if ok is not False else logging.WARNING,
            "[%s] automatic Wi-Fi try: %s → %s", gid, detail, result)
    if store is not None:
        store.log_control_event("wifi_auto", gateway_id=gid, source="auto", detail=detail,
                                result=result, ok=ok)


def _enabled(st: dict, gid: str) -> bool:
    if st.get("enabled") is not None:
        return bool(st["enabled"])
    from . import state
    gw = state.get_gateway(gid)
    return gw is not None and not gw.is_mock      # on by default for a real gateway


def _four_g_only(gid: str) -> bool:
    from . import troubleshoot
    return troubleshoot.four_g_settings(gid)["only"]


def _fact(gid: str, code: str) -> dict | None:
    from . import alerts
    return alerts.facts().get((gid, code))


# ── what the Wi-Fi tab shows ─────────────────────────────────────────────────
def status(store, gid: str) -> dict:
    from . import troubleshoot
    with _lock:
        st = _gw(store, gid)
        now = clock()
        if st["day"] != _day(now):
            today = 0
        else:
            today = st["today"]
        enabled = _enabled(st, gid)
        still = bool((_fact(gid, "AGATE_STILL_ON_4G") or {}).get("bad"))
        if _four_g_only(gid):
            code, text = "four_g_only", "This site uses 4G only: automatic Wi-Fi tries are off"
        elif not enabled:
            code, text = "off", "Off: the bridge doesn't try by itself."
        elif st["no_saved"]:
            code, text = "no_saved", ("The aGate has no saved Wi-Fi network, so automatic tries "
                                      "don't run.")
        elif st["paused"]:
            code, text = "paused", st["paused"]["text"]
        elif st["not_today_until"] and now < st["not_today_until"]:
            code, text = "not_today", "Not today: no more tries until midnight."
        elif gid in _busy or troubleshoot.job(gid).get("state") == "running":
            code, text = "trying", "Trying now."
        elif st["hold"]:
            code, text = "checking", ("Connected: checking it stays on Wi-Fi for "
                                      f"{HOLD_S // 60} min.")
        elif still and today >= MAX_PER_DAY and not st["now"]:
            code, text = "limit", f"{MAX_PER_DAY} tries today: the next is tomorrow."
        elif still:
            code, text = "scheduled", ""
        else:
            code, text = "waiting", ""
        return {"gateway": gid, "enabled": enabled, "state": code, "text": text,
                "after_min": troubleshoot.four_g_settings(gid)["after_min"],
                "next_ts": st["next_ts"], "tries_today": today, "max_per_day": MAX_PER_DAY,
                "paused": st["paused"], "not_today_until": st["not_today_until"],
                "history": list(st["history"]), "ssid": st["ssid"]}


# ── actions ──────────────────────────────────────────────────────────────────
def set_enabled(store, gid: str, on: bool) -> dict:
    with _lock:
        st = _gw(store, gid)
        st["enabled"] = bool(on)
        if on:
            _restart_run(st)
        _save(store)
    return status(store, gid)


def resume(store, gid: str, by: str = "ui") -> dict:
    """Resume automatic tries: the pause and Not today end, back to the first step."""
    with _lock:
        st = _gw(store, gid)
        _restart_run(st)
        st["not_today_until"] = None
        st["no_saved"] = False
        _hist(st, clock(), "Automatic tries resumed")
        _save(store)
    return status(store, gid)


def not_today(store, gid: str) -> dict:
    with _lock:
        st = _gw(store, gid)
        st["not_today_until"] = _next_midnight(clock())
        _hist(st, clock(), "Not today: paused until midnight")
        _save(store)
    return status(store, gid)


def reconnect_now(store, gid: str) -> dict:
    """The notification's Reconnect now: one try at the next tick, whatever the wait,
    the day's count or a pause (someone acted)."""
    with _lock:
        st = _gw(store, gid)
        st.update(paused=None, not_today_until=None, now=True, scan_streak=[], send_streak=0)
        _save(store)
    return status(store, gid)


def on_manual_result(gid: str, res: dict, store=None) -> None:
    """A Reconnect or Choose pressed by someone: when it worked, back to the first step."""
    if not (res or {}).get("ok"):
        return
    store = store if store is not None else _store_default()
    with _lock:
        st = _gw(store, gid)
        _restart_run(st)
        st["next_ts"] = clock() + RECHECK_S
        _hist(st, clock(), "Reconnected by hand")
        _save(store)


def note_ssid(gid: str, ssid: str | None, store=None) -> None:
    """The saved network as last read. A different one starts over."""
    if not ssid:
        return
    store = store if store is not None else _store_default()
    with _lock:
        st = _gw(store, gid)
        st["no_saved"] = False
        if st["ssid"] and st["ssid"] != ssid:
            _restart_run(st)
            _hist(st, clock(), f"Saved network changed to {ssid}")
        st["ssid"] = ssid
        _save(store)


# ── notifications ────────────────────────────────────────────────────────────
def _notify_started(store, gid: str, ssid: str) -> None:
    from . import notify_buttons, troubleshoot
    notify_buttons.ask_wifi_auto(store, gid, ssid, troubleshoot.four_g_settings(gid)["after_min"])


def _notify_paused(store, gid: str, text: str) -> None:
    from . import notify_engine
    from .actionable import gateway_name
    notify_engine.fire(store, "wifi_auto_paused", gateway=gateway_name(gid), gateway_id=gid,
                       reason=text)


def _pause_text(kinds: list[str], ssid: str) -> str:
    head = "Automatic Wi-Fi tries paused: "
    if all(k == "no_networks" for k in kinds):
        return head + "the aGate's scan found no Wi-Fi networks 3 times. Is the router on?"
    if all(k == "not_seen" for k in kinds):
        return head + f"{ssid} not seen in 3 scans"
    if all(k == "too_weak" for k in kinds):
        return head + f"{ssid} too weak in 3 scans"
    return head + f"{ssid} not seen or too weak in 3 scans"


def _pause(store, gid: str, st: dict, text: str, now: float) -> None:
    st["paused"] = {"text": text, "since": now}
    st["next_ts"] = None
    _hist(st, now, text)
    log.warning("[%s] %s", gid, text)
    try:
        _notify_paused(store, gid, text)
    except Exception as e:  # noqa: BLE001 — a notification never breaks the tries
        log.warning("[%s] Pause notification not sent: %s", gid, e)


# ── the hold after a connected try (#1079) ───────────────────────────────────
def _check_hold(store, gw, st: dict, on4g: dict | None, now: float, sync: bool) -> bool:
    """True while the hold decides this tick (nothing else runs); False once it has ended
    without an answer, so the normal tick carries on."""
    gid, h = gw.id, st["hold"]
    read_ts = getattr(gw, "net_read_ts", None) or 0
    back_on_4g = on4g is not None and on4g["bad"] and (
        on4g["since"] >= h["since"]                                # moved after connecting
        or (h["checked"] is not None and read_ts >= h["checked"]))  # the confirm read: 4G
    if back_on_4g:
        at = max(on4g["since"], h["since"])
        mins = max(1, round(((read_ts if on4g["since"] < h["since"] else at) - h["since"]) / 60))
        st["hold"] = None
        st["on4g_since"] = on4g["since"]
        st["send_streak"] = int(st["send_streak"]) + 1
        _hist(st, now, f"Back on 4G {mins} min after connecting: counted as a failed try")
        _audit(store, gid, h["said"] + "; connected, then back on 4G", "fell_back", False)
        if st["send_streak"] >= SEND_FAILS_TO_PAUSE:
            _pause(store, gid, st, f"Automatic Wi-Fi tries paused: {st['ssid']} didn't stay "
                                   "connected twice", now)
        _save(store)
        return True
    if now < h["until"]:
        return True
    if h["checked"] is None:
        # One light network read (read-only) for the aGate's own currentNetType.
        h["checked"] = now
        _save(store)
        from . import troubleshoot
        if sync:
            troubleshoot.confirm_read(gid)
        else:
            threading.Thread(target=troubleshoot.confirm_read, args=(gid,), daemon=True,
                             name=f"wifi-auto-confirm-{gid}").start()
        return True
    if read_ts >= h["checked"] and on4g is not None and not on4g["bad"]:
        st["hold"] = None
        _hist(st, now, f"Stayed on Wi-Fi for {HOLD_S // 60} min: reconnected")
        _audit(store, gid, h["said"] + "; stayed on Wi-Fi", "connected", True)
        _restart_run(st)
        st["on4g_since"] = None
        _save(store)
        return True
    if now < h["checked"] + CONFIRM_WAIT_S:
        return True
    st["hold"] = None
    _hist(st, now, "Couldn't confirm it stayed on Wi-Fi: the aGate didn't answer the "
                   "network read")
    _audit(store, gid, h["said"] + "; not confirmed", "unconfirmed", None)
    _save(store)
    return False


# ── the tick ─────────────────────────────────────────────────────────────────
def tick(store=None, *, sync: bool = False) -> None:
    """Look at every gateway once; start a try where one is due. Never raises."""
    from . import state
    store = store if store is not None else _store_default()
    for gw in state.gateways():
        try:
            _tick_one(store, gw, sync)
        except Exception as e:  # noqa: BLE001 — one gateway never stops the others
            log.warning("[%s] Automatic Wi-Fi tick failed: %s", gw.id, e)


def _tick_one(store, gw, sync: bool) -> None:
    from . import troubleshoot
    gid, now = gw.id, clock()
    with _lock:
        st = _gw(store, gid)
        if st["day"] != _day(now):
            st["day"], st["today"] = _day(now), 0
        on4g = _fact(gid, "AGATE_ON_4G")
        if st["hold"] and _check_hold(store, gw, st, on4g, now, sync):
            return
        if on4g is not None and not on4g["bad"]:
            if st["tries"] or st["paused"] or st["scan_streak"] or st["send_streak"] \
                    or st["on4g_since"]:
                _restart_run(st)
                st["on4g_since"] = None
                _hist(st, now, "Back on Wi-Fi")
                _save(store)
            return
        if on4g is not None and on4g["bad"] and st["on4g_since"] != on4g["since"]:
            st["on4g_since"] = on4g["since"]
            _hist(st, on4g["since"], "Moved to 4G (aGate report)")
            _save(store)
        if _four_g_only(gid) or not _enabled(st, gid):
            return
        if not (_fact(gid, "AGATE_STILL_ON_4G") or {}).get("bad"):
            return
        if gid in _busy:
            return
        forced = st["now"]
        if not forced:
            if st["paused"] or (st["not_today_until"] and now < st["not_today_until"]):
                return
            if st["today"] >= MAX_PER_DAY:
                return
            if st["next_ts"] and now < st["next_ts"]:
                return
        if troubleshoot.job(gid).get("state") == "running":
            return
        if not troubleshoot.lan_state(store, gid).get("up"):
            return              # Direct Connect only: the aGate must answer on the LAN
        _busy.add(gid)
    host = gw.active_host or gw.configured_host
    if sync:
        _try(store, gid, host)
    else:
        threading.Thread(target=_try, args=(store, gid, host), daemon=True,
                         name=f"wifi-auto-{gid}").start()


def _try(store, gid: str, host: str) -> None:
    from . import wifi_lan
    from .config import get_settings
    s = get_settings()
    started = False
    try:
        try:
            ssid = wifi_lan.saved_ssid(s, host)
        except Exception as e:  # noqa: BLE001 — not counted: no try was made
            with _lock:
                st = _gw(store, gid)
                st["next_ts"], st["now"] = clock() + RECHECK_S, False
                _hist(st, clock(), "Not tried: the aGate didn't answer")
                _save(store)
            log.info("[%s] Automatic Wi-Fi try skipped: %s", gid, type(e).__name__)
            return
        with _lock:
            st = _gw(store, gid)
            if not ssid:
                st["no_saved"] = True
                st["next_ts"], st["now"] = clock() + RECHECK_S, False
                _save(store)
                return
            st["no_saved"] = False
        note_ssid(gid, ssid, store)
        with _lock:
            st = _gw(store, gid)
            if not st["asked"]:
                st["asked"] = True
                _save(store)
                try:
                    _notify_started(store, gid, ssid)
                except Exception as e:  # noqa: BLE001
                    log.warning("[%s] Still-on-4G notification not sent: %s", gid, e)
        try:
            scan = wifi_lan.scan(s, host, gid)
        except Exception as e:  # noqa: BLE001 — not counted: no scan came back
            with _lock:
                st = _gw(store, gid)
                st["next_ts"], st["now"] = clock() + RECHECK_S, False
                _hist(st, clock(), "Not tried: the aGate didn't answer the scan")
                _save(store)
            log.info("[%s] Automatic Wi-Fi scan failed: %s", gid, type(e).__name__)
            return
        now = clock()
        nets = scan.get("networks") or []
        seen = next((n for n in nets if n.get("ssid") == ssid), None)
        min_pct = scan.get("min_signal_pct") or 30
        with _lock:
            st = _gw(store, gid)
            st["today"] += 1
            st["tries"] += 1
            st["now"] = False
            st["next_ts"] = now + BACKOFF_S[min(st["tries"] - 1, len(BACKOFF_S) - 1)]
            if not nets:
                kind, said = "no_networks", "Scan: no Wi-Fi networks found"
            elif seen is None:
                kind, said = "not_seen", f"Scan: {ssid} not seen"
            elif (seen.get("signal_pct") or 0) < min_pct:
                kind, said = "too_weak", f"Scan: {ssid} at {seen['signal_pct']} %, too weak"
            else:
                kind, said = None, f"Scan: {ssid} seen at {seen['signal_pct']} %"
            if kind:
                st["send_streak"] = 0
                st["scan_streak"] = (list(st["scan_streak"]) + [kind])[-SCAN_FAILS_TO_PAUSE:]
                _hist(st, now, said + "; nothing sent")
                _audit(store, gid, said + "; nothing sent", kind, False)
                if len(st["scan_streak"]) >= SCAN_FAILS_TO_PAUSE:
                    _pause(store, gid, st, _pause_text(st["scan_streak"], ssid), now)
                _save(store)
                return
            st["scan_streak"] = []
            _save(store)

        def _done(res: dict) -> None:
            _sent_result(store, gid, ssid, said, res)

        started = wifi_lan.start(s, host, gid, ssid, on_done=_done, scan=scan)
        if not started:
            with _lock:
                st = _gw(store, gid)
                _hist(st, clock(), "Not sent: another reconnect was running")
                _save(store)
    finally:
        with _lock:
            _busy.discard(gid)


def _sent_result(store, gid: str, ssid: str, said: str, res: dict) -> None:
    now = clock()
    with _lock:
        st = _gw(store, gid)
        outcome = res.get("outcome") or "error"
        if res.get("ok"):
            secs = round(float(res.get("elapsed_s") or 0))
            # Not a success yet (#1079): it counts once the aGate is still on Wi-Fi after
            # HOLD_S. Until then the run's counters stand and no new try starts.
            _audit(store, gid, said + "; sent", "connected, checking it stays", None)
            st["hold"] = {"since": now, "until": now + HOLD_S, "secs": secs,
                          "said": said, "checked": None}
            st["next_ts"] = now + RECHECK_S
            _hist(st, now, f"Connected in {secs} s · checking it stays on Wi-Fi for "
                           f"{HOLD_S // 60} min")
            _save(store)
            return
        what = {"refused": "not sent: the check refused it",
                "timeout": "sent, not confirmed in 3 minutes",
                "unconfirmed": "sent, not confirmed",
                "ssid_changed": "not sent: the saved network changed"}.get(outcome,
                                                                         "didn't complete")
        _audit(store, gid, said + "; " + what, outcome, False)
        _hist(st, now, f"{said}; {what}")
        st["send_streak"] = int(st["send_streak"]) + 1
        if st["send_streak"] >= SEND_FAILS_TO_PAUSE:
            _pause(store, gid, st, f"Automatic Wi-Fi tries paused: {ssid} didn't connect twice",
                   now)
        _save(store)
