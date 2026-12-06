"""This bridge's connections to the aGate, over time and by the part that opened them (#1095).

Owner, 2026-12-06: *"I think we need the TCP Connection Monitor - I suspect we are having
too many connections to the aGate - the BMS battery scheduler and other accumulative traffic
is all contributing."*

Recorded where the bridge opens them, in-process (so on every install type, not only in a
container):

* Direct Connect: each client made by :func:`client._client`, through the library's
  ``on_event`` hook (every socket opened and closed, failed attempts, timeouts, late replies);
* the Modbus client (this bridge): ``battery_control._connect`` / ``_close``;
* the Health check's TCP probe to the Direct Connect port.

The part is the bridge module that asked for the connection, read from the call stack when
it opens. A sample every SAMPLE_S keeps the open count per aGate address for KEEP_S.

Only this bridge's own connections: other clients (the FranklinWH app on the LAN, another
integration, a bridge on another machine) are not visible here. How many connections the
aGate accepts at once has not been measured.
"""
from __future__ import annotations

import collections
import contextvars
import itertools
import sys
import threading
import time
import weakref

SAMPLE_S = 10
KEEP_S = 24 * 3600

#: Bridge module -> the part's name on the page. Modules that only pass a connection on
#: (client, battery_control, this one) are skipped to find who asked.
PARTS = {
    "poller": "Poller", "bms_record": "BMS recording", "scheduler": "Scheduler",
    "scheduler_worker": "Scheduler", "smart_dispatch": "Smart Dispatch",
    "app": "Web UI / API", "ha_commands": "Home Assistant", "actionable": "Home Assistant",
    "wifi_lan": "Wi-Fi reconnect", "wifi_auto": "Wi-Fi reconnect",
    "troubleshoot": "Troubleshoot", "diagnostics": "Health check",
    "system_setup": "System Setup", "setup_wizard": "Setup wizard",
    "firmware_watch": "Firmware check", "cloud_status": "Cloud status",
    "alerts": "Alerts", "notify_buttons": "Notifications", "site_time": "Site clock",
}

#: The part a task is working for, set by long-running tasks (the poller, the scheduler).
#: asyncio.to_thread copies it, so a connection opened in a worker thread is still theirs;
#: the call stack can't see that (only client.* and the thread pool are on it).
_part: contextvars.ContextVar[str | None] = contextvars.ContextVar("fwh_conn_part", default=None)


def set_part(name: str) -> None:
    """For the rest of this task (and the threads it starts with to_thread), connections
    are counted as ``name``."""
    _part.set(name)
_SKIP = {"client", "battery_control", "conn_monitor"}
_PKG = "franklinwh_direct_connect_bridge."

#: The clock; a test replaces it.
clock = time.time

_lock = threading.Lock()
_ids = itertools.count(1)
_open: dict[int, dict] = {}                       # id -> {host, port, kind, part, since}
_samples: dict[str, collections.deque] = {}       # host -> (ts, total, {part: n})
_opened: dict[str, collections.deque] = {}        # host -> (ts, part, kind, open_then) per open
_events: dict[str, collections.deque] = {}       # host -> (ts, part, name) per library event
_sampler: threading.Thread | None = None


def part_of_caller() -> str:
    """The part this connection is for: the task's own (:func:`set_part`), else the bridge
    module that asked for it, from the call stack."""
    p = _part.get()
    if p:
        return p
    f = sys._getframe(1)
    while f is not None:
        mod = f.f_globals.get("__name__", "")
        if mod.startswith(_PKG):
            short = mod[len(_PKG):].split(".")[-1]
            if short not in _SKIP:
                return PARTS.get(short, short)
        f = f.f_back
    return "Other"


def opened(host: str, port: int, kind: str, part: str | None = None) -> int:
    """A connection to the aGate opened. Returns its id for :func:`closed`."""
    now = clock()
    cid = next(_ids)
    p = part or part_of_caller()
    with _lock:
        _open[cid] = {"host": host, "port": int(port), "kind": kind, "part": p, "since": now}
        # How many were open at this moment: exact peaks, since most last under a second
        # and a 10 s sample would never see them.
        at_once = sum(1 for o in _open.values() if o["host"] == host)
        _opened.setdefault(host, collections.deque()).append((now, p, kind, at_once))
        _trim(host, now)
    _ensure_sampler()
    return cid


def closed(cid: int | None) -> None:
    if cid is None:
        return
    with _lock:
        _open.pop(cid, None)


def track_dc(c, host: str, port: int):
    """Record a Direct Connect client's sockets as they open and close. Returns ``c``.

    Uses the library's ``on_event`` hook where it has one (franklinwh-direct-connect-api
    0.10.1 and later), which reports every socket, including the reconnects and drops
    inside a request, plus failed attempts, timeouts and stale replies. On 0.10.0 it wraps
    the transport's connect() and close() instead. The part is the one that made the
    client, captured here: the hook runs on whatever thread is using it.
    """
    t = getattr(c, "transport", None)
    if t is None or getattr(t, "_fwh_tracked", False):
        return c
    part = part_of_caller()
    slot = {"id": None}

    def on_event(name, _transport):
        try:
            if name == "connect":
                if slot["id"] is not None:          # never two open for one transport
                    closed(slot["id"])
                slot["id"] = opened(host, port, "Direct Connect", part=part)
            elif name == "close":
                closed(slot["id"])
                slot["id"] = None
            elif name in EVENT_NAMES:
                event(host, part, name)
        except Exception:  # noqa: BLE001 — the monitor never breaks a request
            pass

    if hasattr(t, "on_event"):              # franklinwh-direct-connect-api >= 0.10.1
        t.on_event = on_event
    else:
        # 0.10.0 has no hook: wrap its connect() and close(), which there are the only
        # places a socket opens and closes (it reconnects through connect()). No counts of
        # failed attempts, timeouts or late replies on that version.
        orig_connect, orig_close = t.connect, t.close

        def connect():
            had = getattr(t, "_sock", None) is not None
            orig_connect()
            if not had and getattr(t, "_sock", None) is not None:
                on_event("connect", t)

        def close():
            had = getattr(t, "_sock", None) is not None
            try:
                orig_close()
            finally:
                if had:
                    on_event("close", t)

        t.connect, t.close = connect, close
    t._fwh_tracked = True
    # A client dropped without close(): count it closed when it is collected.
    try:
        weakref.finalize(c, lambda: closed(slot["id"]))
    except TypeError:          # an object that can't be weakly referenced: close() still counts
        pass
    return c


#: Library events counted (besides open and close), with their name on the page.
EVENT_NAMES = {"connect_failed": "Failed attempts", "timeout": "Timeouts",
               "stale_frame": "Late replies discarded", "relogin": "Re-logins"}


def events_supported() -> bool:
    """Whether the installed library reports failed attempts, timeouts and late replies."""
    try:
        from franklinwh_direct_connect_api import transport
        return hasattr(transport, "EVENTS")
    except Exception:  # noqa: BLE001
        return False


def event(host: str, part: str, name: str) -> None:
    """A failed attempt, timeout, late reply or re-login on a connection to ``host``."""
    now = clock()
    with _lock:
        _events.setdefault(host, collections.deque()).append((now, part, name))
        _trim(host, now)


def sample(now: float | None = None) -> None:
    """One sample of what is open now, per aGate address."""
    ts = float(now if now is not None else clock())
    with _lock:
        hosts = {o["host"] for o in _open.values()} | set(_samples)
        for h in hosts:
            parts: dict[str, int] = {}
            for o in _open.values():
                if o["host"] == h:
                    parts[o["part"]] = parts.get(o["part"], 0) + 1
            _samples.setdefault(h, collections.deque()).append((ts, sum(parts.values()), parts))
            _trim(h, ts)


def _trim(host: str, now: float) -> None:
    for d in (_samples.get(host), _opened.get(host), _events.get(host)):
        while d and d[0][0] < now - KEEP_S:
            d.popleft()


def _ensure_sampler() -> None:
    global _sampler
    if _sampler is not None and _sampler.is_alive():
        return

    def run():
        while True:
            time.sleep(SAMPLE_S)
            try:
                sample()
            except Exception:  # noqa: BLE001 — the monitor never breaks the bridge
                pass

    _sampler = threading.Thread(target=run, daemon=True, name="conn-monitor")
    _sampler.start()


def snapshot(hosts: list[str], now: float | None = None) -> dict:
    """What the page shows for one gateway's addresses."""
    ts = float(now if now is not None else clock())
    hs = {h for h in hosts if h}
    with _lock:
        cur = [o for o in _open.values() if o["host"] in hs]
        by_part: dict[str, int] = {}
        for o in cur:
            by_part[o["part"]] = by_part.get(o["part"], 0) + 1
        samples = [s for h in hs for s in _samples.get(h, ())]
        events = [e for h in hs for e in _opened.get(h, ())]
        lib = [e for h in hs for e in _events.get(h, ())]

    def peak(within: float) -> int:
        vals = ([n for t, n, _ in samples if t >= ts - within]
                + [e[3] for e in events if e[0] >= ts - within] + [len(cur)])
        return max(vals)

    opened_1h: dict[str, int] = {}
    for t, p, _k, _n in events:
        if t >= ts - 3600:
            opened_1h[p] = opened_1h.get(p, 0) + 1
    oldest = min((o["since"] for o in cur), default=None)
    return {
        "open_now": len(cur),
        "by_part": dict(sorted(by_part.items(), key=lambda kv: (-kv[1], kv[0]))),
        "by_kind": {k: sum(1 for o in cur if o["kind"] == k) for k in sorted({o["kind"] for o in cur})},
        "longest_open_s": round(ts - oldest) if oldest is not None else None,
        "peak_1h": peak(3600), "peak_24h": peak(KEEP_S),
        "opened_1h": dict(sorted(opened_1h.items(), key=lambda kv: (-kv[1], kv[0]))),
        "opened_1h_total": sum(opened_1h.values()),
        "events_supported": events_supported(),
        "events_1h": {EVENT_NAMES[n]: sum(1 for t, _p, m in lib if m == n and t >= ts - 3600)
                      for n in EVENT_NAMES},
        "series": [[round(t), n] for t, n, _ in samples if t >= ts - 3600],
        "sample_s": SAMPLE_S, "kept_s": KEEP_S,
        "scope": "This bridge's own connections only; other clients are not visible here.",
    }


def reset() -> None:
    """Test hook."""
    with _lock:
        _open.clear()
        _samples.clear()
        _opened.clear()
        _events.clear()
