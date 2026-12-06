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
import re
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


#: The web UI / API request a connection was opened for ("GET /api/summary"), set by the
#: app's middleware (phase 0, #1095): which pages make the load. Starlette copies the
#: context into the thread a sync endpoint runs in, so it reaches the client code.
_endpoint: contextvars.ContextVar[str | None] = contextvars.ContextVar("fwh_conn_endpoint", default=None)


def set_endpoint(name: str | None) -> None:
    _endpoint.set(name)


_ID_SEGMENT = re.compile(r"^(?=.*\d)[0-9A-Za-z]{10,}$")


def endpoint_name(path: str) -> str:
    """A request path with ids taken out, so one page counts as one row whatever gateway
    it was for: /api/gateways/2a23132ac681/summary -> /api/gateways/{id}/summary."""
    return "/".join("{id}" if _ID_SEGMENT.match(seg) else seg for seg in path.split("/"))


#: The kind recorded at each open -> (machine key, label, port). The recorded kinds stay
#: "Direct Connect" and "Modbus" (by_kind, released in 0.5.80); the keys are new.
KINDS = {"Direct Connect": ("direct_connect", "Direct Connect", 9000),
         "Modbus": ("modbus_tcp", "Modbus TCP", 502)}
_SKIP = {"client", "battery_control", "conn_monitor"}
_PKG = "franklinwh_direct_connect_bridge."

#: The clock; a test replaces it.
clock = time.time

_lock = threading.Lock()
_ids = itertools.count(1)
_open: dict[int, dict] = {}                       # id -> {host, port, kind, part, since}
_samples: dict[str, collections.deque] = {}       # host -> (ts, total, {part: n})
_opened: dict[str, collections.deque] = {}        # host -> (ts, part, kind, open_then) per open
_events: dict[str, collections.deque] = {}       # host -> (ts, part, name, kind, endpoint)
_durations: dict[str, collections.deque] = {}    # host -> (ts closed, kind, seconds open)
_trail: dict[str, collections.deque] = {}        # host -> black-box events, last BOX_BEFORE_S
_waits: dict[str, collections.deque] = {}        # host -> (ts, part, seconds, gave_up) (#1098)
_sampler: threading.Thread | None = None

#: The black box (phase 0, #1095): what this bridge did to the aGate in the minutes before
#: a drop-out, frozen when the link goes down and completed when it recovers.
BOX_BEFORE_S = 900
BOX_KEEP = 20
_boxes: dict[str, dict] = {}                      # gateway id -> the box being filled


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
    ep = _endpoint.get()
    with _lock:
        _open[cid] = {"host": host, "port": int(port), "kind": kind, "part": p, "since": now,
                      "endpoint": ep}
        # How many were open at this moment: exact peaks, since most last under a second
        # and a 10 s sample would never see them. Per kind too.
        at_once = sum(1 for o in _open.values() if o["host"] == host)
        kind_once = sum(1 for o in _open.values() if o["host"] == host and o["kind"] == kind)
        _opened.setdefault(host, collections.deque()).append((now, p, kind, at_once, ep, kind_once))
        _note(host, now, kind, p, ep, "opened")
        _trim(host, now)
    _ensure_sampler()
    return cid


def closed(cid: int | None) -> None:
    if cid is None:
        return
    now = clock()
    with _lock:
        o = _open.pop(cid, None)
        if o is not None:
            dur = max(0.0, now - o["since"])
            _durations.setdefault(o["host"], collections.deque()).append((now, o["kind"], dur))
            _note(o["host"], now, o["kind"], o["part"], o.get("endpoint"), "closed", open_s=dur)


def _note(host: str, ts: float, kind: str, part: str, endpoint: str | None, what: str,
          open_s: float | None = None) -> None:
    """One black-box event (held under _lock)."""
    e = {"ts": round(ts, 3), "kind": KINDS.get(kind, (kind,))[0], "part": part, "what": what}
    if endpoint:
        e["endpoint"] = endpoint
    if open_s is not None:
        e["open_s"] = round(open_s, 2)
    d = _trail.setdefault(host, collections.deque())
    d.append(e)
    while d and d[0]["ts"] < ts - BOX_BEFORE_S:
        d.popleft()
    for box in _boxes.values():                   # a drop-out being recorded: keep adding
        if host in box["hosts"] and box.get("ended") is None:
            box["events"].append(e)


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


#: Library event -> the black box's word for it.
_WHAT = {"connect_failed": "connect_failed", "timeout": "timeout", "stale_frame": "late_reply",
         "relogin": "relogin"}


def event(host: str, part: str, name: str, kind: str = "Direct Connect") -> None:
    """A failed attempt, timeout, late reply or re-login on a connection to ``host``."""
    now = clock()
    ep = _endpoint.get()
    with _lock:
        _events.setdefault(host, collections.deque()).append((now, part, name, kind, ep))
        _note(host, now, kind, part, ep, _WHAT.get(name, name))
        _trim(host, now)


#: A wait shorter than this isn't counted as waiting for a turn: it's the lock itself.
WAIT_COUNTED_S = 0.1


def waited(host: str, seconds: float, gave_up: bool = False, part: str | None = None) -> None:
    """A Direct Connect session waited its turn on this aGate (#1098), or gave up."""
    if seconds < WAIT_COUNTED_S and not gave_up:
        return
    now = clock()
    p = part or part_of_caller()
    with _lock:
        _waits.setdefault(host, collections.deque()).append((now, p, float(seconds), bool(gave_up)))
        _note(host, now, "Direct Connect", p, _endpoint.get(), "gave_up" if gave_up else "waited")
        _trim(host, now)


def sample(now: float | None = None) -> None:
    """One sample of what is open now, per aGate address."""
    ts = float(now if now is not None else clock())
    with _lock:
        hosts = {o["host"] for o in _open.values()} | set(_samples)
        for h in hosts:
            parts: dict[str, int] = {}
            kinds: dict[str, int] = {}
            for o in _open.values():
                if o["host"] == h:
                    parts[o["part"]] = parts.get(o["part"], 0) + 1
                    kinds[o["kind"]] = kinds.get(o["kind"], 0) + 1
            _samples.setdefault(h, collections.deque()).append((ts, sum(parts.values()), parts, kinds))
            _trim(h, ts)


def _trim(host: str, now: float) -> None:
    for d in (_samples.get(host), _opened.get(host), _events.get(host), _durations.get(host),
              _waits.get(host)):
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

        durs = [d for h in hs for d in _durations.get(h, ())]
        waits = [w for h in hs for w in _waits.get(h, ())]

    def peak(within: float) -> int:
        vals = ([s_[1] for s_ in samples if s_[0] >= ts - within]
                + [e[3] for e in events if e[0] >= ts - within] + [len(cur)])
        return max(vals)

    opened_1h: dict[str, int] = {}
    for e in events:
        if e[0] >= ts - 3600:
            opened_1h[e[1]] = opened_1h.get(e[1], 0) + 1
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
        "events_1h": {EVENT_NAMES[n]: sum(1 for e in lib if e[2] == n and e[0] >= ts - 3600)
                      for n in EVENT_NAMES},
        "series": [[round(s_[0]), s_[1]] for s_ in samples if s_[0] >= ts - 3600],
        **_per_kind(ts, cur, samples, events, lib, durs, waits),
        "sample_s": SAMPLE_S, "kept_s": KEEP_S,
        "scope": "This bridge's own connections only; other clients are not visible here.",
    }


#: When counting started (the process): the page says "since".
STARTED = time.time()


def _per_kind(ts: float, cur: list, samples: list, events: list, lib: list, durs: list,
              waits: list | None = None) -> dict:
    """The phase-0 view (#1095): per kind (Direct Connect, Modbus TCP), per part and per web
    UI endpoint, with failures. Keys are machine values; labels are for display."""
    hour, day = ts - 3600, ts - KEEP_S
    kinds: dict[str, dict] = {}
    for rec, (key, label, port) in KINDS.items():
        k_open = [o for o in cur if o["kind"] == rec]
        k_events = [e for e in events if e[2] == rec]
        k_lib = [e for e in lib if (e[3] if len(e) > 3 else "Direct Connect") == rec]
        k_durs = sorted(d for t, k, d in durs if k == rec and t >= hour)

        def peak(since: float) -> int:
            vals = ([(s_[3] if len(s_) > 3 else {}).get(rec, 0) for s_ in samples if s_[0] >= since]
                    + [(e[5] if len(e) > 5 else 0) for e in k_events if e[0] >= since] + [len(k_open)])
            return max(vals)

        def lib_n(name: str) -> int | None:
            # Not measured is None, not 0: Modbus TCP reports only failed connects here
            # (no login, replies matched by transaction id), and a Direct Connect library
            # before 0.10.1 reports none of these.
            if rec == "Direct Connect" and not events_supported():
                return None
            if rec == "Modbus" and name != "connect_failed":
                return None
            return sum(1 for e in k_lib if e[2] == name and e[0] >= hour)

        oldest = min((o["since"] for o in k_open), default=None)
        kinds[key] = {
            "label": label, "port": port, "open_now": len(k_open),
            "peak_1h": peak(hour), "peak_24h": peak(day),
            "opened_1h": sum(1 for e in k_events if e[0] >= hour),
            "opened_24h": sum(1 for e in k_events if e[0] >= day),
            "failed_attempts_1h": lib_n("connect_failed"), "timeouts_1h": lib_n("timeout"),
            "late_replies_1h": lib_n("stale_frame"), "relogins_1h": lib_n("relogin"),
            "longest_open_s": round(ts - oldest) if oldest is not None else None,
            "median_open_s_1h": round(k_durs[len(k_durs) // 2], 2) if k_durs else None,
        }
        if rec == "Direct Connect":                  # #1098: one session per aGate
            w = [x for x in (waits or []) if x[0] >= hour]
            kinds[key].update({
                "waited_1h": sum(1 for x in w if not x[3]),
                "longest_wait_s_1h": round(max((x[2] for x in w), default=0.0), 2) if w else None,
                "gave_up_1h": sum(1 for x in w if x[3]),
            })
        else:
            kinds[key].update({"waited_1h": None, "longest_wait_s_1h": None, "gave_up_1h": None})
    parts: dict[tuple, dict] = {}
    for e in events:
        if e[0] >= hour:
            r = parts.setdefault((e[1], e[2]), {"part": e[1], "kind": KINDS.get(e[2], (e[2],))[0],
                                                "opened_1h": 0, "failed_attempts_1h": 0, "timeouts_1h": 0})
            r["opened_1h"] += 1
    for e in lib:
        if e[0] >= hour and e[2] in ("connect_failed", "timeout"):
            kind = e[3] if len(e) > 3 else "Direct Connect"
            r = parts.setdefault((e[1], kind), {"part": e[1], "kind": KINDS.get(kind, (kind,))[0],
                                                "opened_1h": 0, "failed_attempts_1h": 0, "timeouts_1h": 0})
            r["failed_attempts_1h" if e[2] == "connect_failed" else "timeouts_1h"] += 1
    eps: dict[tuple, int] = {}
    for e in events:
        if e[0] >= hour and len(e) > 4 and e[4]:
            k = (e[4], KINDS.get(e[2], (e[2],))[0])
            eps[k] = eps.get(k, 0) + 1
    return {
        "since": round(STARTED),
        "kinds": kinds,
        "parts": sorted(parts.values(), key=lambda r: (-r["opened_1h"], r["part"])),
        "endpoints": [{"endpoint": ep, "kind": k, "opened_1h": n}
                      for (ep, k), n in sorted(eps.items(), key=lambda kv: (-kv[1], kv[0]))[:10]],
        "series_kinds": [[round(s_[0])] + [(s_[3] if len(s_) > 3 else {}).get(rec, 0) for rec in KINDS]
                         for s_ in samples if s_[0] >= hour],
    }


# ── the black box ──────────────────────────────────────────────────────────────
def _box_dir():
    from pathlib import Path
    from . import environment
    return Path(environment.DATA_DIR) / "connection-blackbox"


def _box_counts(events: list) -> dict:
    out: dict[str, dict] = {}
    for e in events:
        c = out.setdefault(e["kind"], {})
        c[e["what"]] = c.get(e["what"], 0) + 1
    return out


def _box_save(box: dict) -> None:
    import json
    try:
        d = _box_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{box['id']}.json").write_text(json.dumps(box))
        files = sorted(d.glob("*.json"))
        for f in files[:-BOX_KEEP]:
            f.unlink(missing_ok=True)
    except Exception:  # noqa: BLE001 — the monitor never breaks the bridge
        pass


def box_open(gateway_id: str, hosts: list[str], reason: str = "", network: dict | None = None,
             now: float | None = None) -> str:
    """The link to this gateway's aGate went down: freeze the last BOX_BEFORE_S of this
    bridge's connections to it, and keep recording until :func:`box_close`."""
    ts = float(now if now is not None else clock())
    hs = [h for h in hosts if h]
    with _lock:
        before = sorted((e for h in hs for e in _trail.get(h, ())), key=lambda e: e["ts"])
        box = {"id": f"{gateway_id}-{int(ts)}", "gateway": gateway_id, "hosts": hs,
               "started": round(ts), "ended": None, "outage_s": None,
               "reason": str(reason)[:300], "network": network or None,
               "before_s": BOX_BEFORE_S, "events": list(before)}
        _boxes[gateway_id] = box
        snap = {**box, "counts": _box_counts(box["events"])}
    _box_save(snap)
    return box["id"]


def box_close(gateway_id: str, outage_s: float | None = None, now: float | None = None) -> None:
    """The link recovered: complete the open box with the outage and save it."""
    ts = float(now if now is not None else clock())
    with _lock:
        box = _boxes.pop(gateway_id, None)
        if box is None:
            return
        box["ended"] = round(ts)
        box["outage_s"] = round(outage_s) if outage_s is not None else round(ts - box["started"])
        snap = {**box, "counts": _box_counts(box["events"])}
    _box_save(snap)


def boxes(gateway_id: str) -> list[dict]:
    """This gateway's black boxes, newest first, without their events."""
    import json
    out = []
    try:
        for f in sorted(_box_dir().glob(f"{gateway_id}-*.json"), reverse=True):
            b = json.loads(f.read_text())
            out.append({k: b.get(k) for k in ("id", "started", "ended", "outage_s", "reason", "counts")}
                       | {"events": len(b.get("events") or [])})
    except Exception:  # noqa: BLE001
        pass
    return out


def box(gateway_id: str, box_id: str) -> dict | None:
    import json
    if not box_id.startswith(f"{gateway_id}-") or "/" in box_id or ".." in box_id:
        return None
    f = _box_dir() / f"{box_id}.json"
    try:
        return json.loads(f.read_text())
    except Exception:  # noqa: BLE001
        return None


def reset() -> None:
    """Test hook."""
    with _lock:
        _open.clear()
        _samples.clear()
        _opened.clear()
        _events.clear()
        _durations.clear()
        _trail.clear()
        _boxes.clear()
        _waits.clear()
