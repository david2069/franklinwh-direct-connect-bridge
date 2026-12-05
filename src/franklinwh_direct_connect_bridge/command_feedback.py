"""Home Assistant's "Last Command" and "Last Command Result" (owner 2026-12-05).

A control in Home Assistant used to give no answer: the result only reached the log, so a
tap that seemed to do nothing was tapped again. These two sensors on the aGate device say
what was last sent to it and what came of it, whoever sent it: Home Assistant, the web UI
or the scheduler.

The Audit trail (``Store.log_control_event``) is the one place commands are recorded; each
command row it records lands here too (:func:`recorded`). "Sent" is published the moment a
Home Assistant command arrives (:func:`sent`), before the write; a second identical tap is
answered at once (:func:`refused_duplicate`), not recorded as a command.

Last Command Result's state is a short sentence ("Confirmed: Self-Consumption"); the
``result`` attribute is one of :data:`RESULTS` for automations and ``detail`` the full
reason.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone

log = logging.getLogger("franklinwh_direct_connect_bridge.command_feedback")

#: The ``result`` attribute's values.
RESULTS = ("sent", "accepted", "confirmed", "refused", "failed")
#: Longest Last Command Result state, in characters.
MESSAGE_MAX = 64

#: Audit trail action -> what the command is called ("Operating mode → …").
LABELS = {
    "set_mode": "Operating mode",
    "go_off_grid": "Off-grid",
    "reconnect_grid": "Off-grid",
    "smart_circuit": "Smart circuit",
    "set_reserve": "Reserve",
    "battery_command": "Battery command",
    "set_grid_limits": "Grid limits",
    "der_comms": "DER communication",
    "reboot_gateway": "Restart aGate",
}
#: The Audit trail rows that are commands to the aGate (setup changes are not).
COMMAND_ACTIONS = frozenset(LABELS)

_MODE_NAMES = {"tou": "Time-of-Use", "self": "Self-Consumption", "backup": "Emergency Backup"}

_lock = threading.Lock()
#: gateway id -> the payload last published
_last: dict[str, dict] = {}
#: gateway id -> called with the payload whenever it changes (the poller publishes)
_listeners: dict[str, object] = {}


def reset() -> None:
    with _lock:
        _last.clear()
        _listeners.clear()


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat(timespec="seconds")


def _gid(gateway_id: str | None) -> str | None:
    if gateway_id:
        return gateway_id
    try:
        from .state import default_gateway
        gw = default_gateway()
        return gw.id if gw is not None else None
    except Exception:  # noqa: BLE001
        return None


def _short(text: str) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= MESSAGE_MAX else text[:MESSAGE_MAX - 1].rstrip() + "…"


def target(action: str, detail: str = "") -> str:
    """The value a command sets, as people say it: "Self-Consumption", "Circuit 1 on"."""
    d = str(detail or "").split(" · ", 1)[0]        # what follows " · " is context
    if action == "set_mode":
        v = d.split("mode=", 1)[1] if "mode=" in d else d
        return _MODE_NAMES.get(v.strip().lower(), v.strip())
    if action == "go_off_grid":
        return "Go off-grid"
    if action == "reconnect_grid":
        return "Reconnect"
    if action == "smart_circuit":
        return d.replace("circuit=", "Circuit ").strip() or "Circuit"
    if action == "set_reserve":
        mode = d.split("mode=", 1)[1].split()[0] if "mode=" in d else ""
        soc = d.split("soc=", 1)[1].split()[0] if "soc=" in d else ""
        name = {"tou": "TOU", "self": "Self-Consumption", "backup": "Backup"}.get(mode, mode)
        return " ".join(x for x in (name, "reserve", soc) if x) if (mode or soc) else d
    return d.strip()


def command_text(action: str, detail: str = "") -> str:
    """Last Command's state: "Operating mode → Self-Consumption"."""
    label = LABELS.get(action, action.replace("_", " ").capitalize())
    t = target(action, detail)
    return _short(f"{label} → {t}" if t else label)


def classify(ok: bool | None, result: str) -> str:
    """One of RESULTS from an Audit trail row's verdict and result text."""
    low = str(result or "").lower()
    if ok is False:
        return "refused" if "refused" in low else "failed"
    if "not confirmed" in low or "not yet confirmed" in low:
        return "accepted"
    if "confirmed" in low:
        return "confirmed"
    return "accepted"


def message(result: str, tgt: str) -> str:
    """Last Command Result's state: "Confirmed: Self-Consumption"."""
    return _short(f"{result.capitalize()}: {tgt}" if tgt else result.capitalize())


def subscribe(gateway_id: str, fn, store=None) -> None:
    """Publish this gateway's Last Command through ``fn`` from now on, starting with the
    latest command in the Audit trail (so a restart keeps showing it)."""
    with _lock:
        _listeners[gateway_id] = fn
    if gateway_id not in _last and store is not None:
        seed(store, gateway_id)
    p = _last.get(gateway_id)
    if p is not None:
        _emit(gateway_id, p)


def unsubscribe(gateway_id: str) -> None:
    with _lock:
        _listeners.pop(gateway_id, None)


def seed(store, gateway_id: str) -> dict | None:
    """The latest command row in the Audit trail for this gateway, as the payload."""
    try:
        rows = store.control_log(limit=200, gateway_id=gateway_id) or []
    except Exception:  # noqa: BLE001
        return None
    for r in rows:
        if r.get("action") in COMMAND_ACTIONS:
            ok = None if r.get("ok") is None else bool(r.get("ok"))
            p = _payload(r["action"], r.get("detail") or "", r.get("source") or "",
                         classify(ok, r.get("result") or ""), r.get("result") or "",
                         float(r.get("ts") or 0))
            with _lock:
                _last[gateway_id] = p
            return p
    return None


def _payload(action: str, detail: str, source: str, result: str, why: str, ts: float,
             msg: str | None = None) -> dict:
    t = _iso(ts)
    return {"command": command_text(action, detail), "time": t, "source": source,
            "message": _short(msg) if msg else message(result, target(action, detail)),
            "result": result, "detail": str(why or "")[:255], "result_time": t}


def _emit(gateway_id: str, p: dict) -> None:
    fn = _listeners.get(gateway_id)
    if fn is None:
        return
    try:
        fn(dict(p))
    except Exception as e:  # noqa: BLE001 — feedback never breaks a command
        log.debug("[%s] Last Command not published: %s", gateway_id, e)


def last(gateway_id: str) -> dict | None:
    p = _last.get(gateway_id)
    return dict(p) if p is not None else None


def sent(gateway_id: str, action: str, detail: str, source: str = "ha",
         now: float | None = None) -> dict:
    """A command arrived and is about to be written: "Sent: Self-Consumption…"."""
    ts = time.time() if now is None else now
    tgt = target(action, detail)
    p = _payload(action, detail, source, "sent", "", ts, msg=f"Sent: {tgt}…")
    with _lock:
        _last[gateway_id] = p
    _emit(gateway_id, p)
    return p


def refused_duplicate(gateway_id: str, now: float | None = None) -> dict:
    """A second identical tap while the first is still pending or running: ignored."""
    ts = time.time() if now is None else now
    with _lock:
        p = dict(_last.get(gateway_id) or {"command": None, "time": None, "source": "ha"})
        p.update(message="Already running: second tap ignored", result="refused",
                 detail="duplicate, already running: the same command is still pending "
                        "or running, so this one was ignored",
                 result_time=_iso(ts))
        _last[gateway_id] = p
    _emit(gateway_id, p)
    return p


def refused(gateway_id: str, msg: str, detail: str, source: str = "ha",
            now: float | None = None) -> dict:
    """A command refused before anything was written (writes switched off)."""
    ts = time.time() if now is None else now
    with _lock:
        p = dict(_last.get(gateway_id) or {"command": None, "time": None, "source": source})
        p.update(message=_short(msg), result="refused", detail=detail[:255],
                 result_time=_iso(ts))
        _last[gateway_id] = p
    _emit(gateway_id, p)
    return p


def recorded(action: str, *, gateway_id: str | None, source: str, detail: str,
             result: str, ok: bool | None, ts: float, outcome: dict | None = None) -> None:
    """An Audit trail row (Store.log_control_event). A command to the aGate becomes this
    gateway's Last Command and its result."""
    if action not in COMMAND_ACTIONS:
        return
    gid = _gid(gateway_id)
    if not gid:
        return
    o = outcome or {}
    res = o.get("result") or classify(ok, result)
    p = _payload(action, detail, source, res, o.get("detail") or result, ts,
                 msg=o.get("message"))
    with _lock:
        _last[gid] = p
    _emit(gid, p)


def outcome_of(res) -> dict | None:
    """The web UI's write outcome (app._outcome: ``ok``, ``confirmed``, ``detail``) as an
    Audit trail ``outcome``; None for anything else."""
    if not isinstance(res, dict) or "ok" not in res:
        return None
    if not res.get("ok"):
        r = "failed"
    elif res.get("confirmed") is True:
        r = "confirmed"
    else:
        r = "accepted"
    o = {"result": r}
    if res.get("detail"):
        o["detail"] = str(res["detail"])
    return o
