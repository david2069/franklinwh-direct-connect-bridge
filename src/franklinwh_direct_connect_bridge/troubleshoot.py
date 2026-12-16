"""Troubleshoot an aGate that is unreachable or on 4G (#614).

A LAN check alone cannot see "the aGate is on 4G": on 2026-11-13 the aGate kept answering
on :9000 the whole time its internet went over 4G (Wi-Fi associated, gateway 0.0.0.0). Two
sources together localise it:

* the aGate's own report over the LAN, 1118 ``currentNetType`` — read by the poller every
  ``NET_EVERY_S`` (:func:`note_local_network`), and at once by the Network tab's probe and
  ``CONFIRM_READ_S`` after a reconnect reports connected (:func:`note_fresh_network`);
* the FranklinWH cloud, asked on demand by the Troubleshoot panel
  (``cloud_status.read_connectivity`` → the library's ``get_network_state()``).

Either one publishes the ``AGATE_ON_4G`` fact; the alert monitor applies the thresholds.
Reconnect to Wi-Fi over the cloud is the library's ``switch_to_wifi(ssid, password=None)``:
the bridge never holds, logs or shows a Wi-Fi password. Over the LAN (#999, ``wifi_lan``)
the Direct Connect library reads the stored password and sends it straight back, in memory
only; the job below runs either route, one attempt per gateway at a time.
"""
from __future__ import annotations

import logging
import threading
import time

from . import alerts

log = logging.getLogger(__name__)

#: The library's interface keys, as the panel names them.
LABELS = {"wifi": "Wi-Fi", "eth0": "Ethernet", "eth1": "Ethernet", "4g": "4G"}


def gateway_name(gateway_id: str) -> str:
    """The gateway as the user knows it (#361)."""
    from .actionable import gateway_name as _name
    return _name(gateway_id)


def the_agate(gateway_id: str) -> str:
    """"The aGate House", or "The aGate 1234" when the gateway's own name already starts
    with "aGate" (not "The aGate aGate 1234", owner screenshot 2026-12-16)."""
    name = gateway_name(gateway_id)
    return f"The {name}" if name.lower().startswith("agate") else f"The aGate {name}"


def on_4g_detail(gateway_id: str) -> str:
    """AGATE_ON_4G in plain words (owner 2026-12-02), the same whichever source saw it."""
    return (f"{the_agate(gateway_id)} answers locally, and reaches the internet "
            "over 4G for now. Allow some time for it to reconnect over its usual Wi-Fi or "
            "Ethernet. See Network in the sidebar for troubleshooting.")


#: Per-gateway 4G settings (#944), from the ``agate_4g`` config: gateway id ->
#: {"only": bool, "after_min": int}. "only": the site has no other uplink.
FOUR_G_AFTER_MIN = 30
_FOUR_G: dict = {}


def set_4g_settings(cfg: dict) -> None:
    _FOUR_G.clear()
    _FOUR_G.update({str(k): dict(v) for k, v in (cfg or {}).items() if isinstance(v, dict)})


def four_g_settings(gateway_id: str) -> dict:
    v = _FOUR_G.get(gateway_id or "", {})
    return {"only": bool(v.get("only")), "after_min": int(v.get("after_min") or FOUR_G_AFTER_MIN)}


def suggest_4g_only(net_state: dict | None) -> bool:
    """Looks like a 4G-only site: Wi-Fi off or down and no Ethernet up (#944). A
    suggestion for the owner to confirm, never applied by itself."""
    n = net_state or {}
    if not n:
        return False
    eth_up = any(n.get(k) in ("Active", "Available") for k in ("net_if_eth0", "net_if_eth1"))
    return n.get("net_if_wifi") in ("Off", "Down") and not eth_up


def on_4g_since(gateway_id: str) -> float | None:
    """When the aGate's current run on 4G began, for Network's link history (#944)."""
    f = alerts.facts().get((gateway_id or "", "AGATE_ON_4G"))
    return f["since"] if f and f["bad"] else None


def _still_on_4g_detail(gateway_id: str, net: dict, after_min: int) -> str:
    wifi, sig = net.get("net_if_wifi"), net.get("net_wifi_signal")
    eth = any(net.get(k) in ("Active", "Available") for k in ("net_if_eth0", "net_if_eth1"))
    if wifi in ("Active", "Available"):
        other = "Its Wi-Fi is available" + (f" (signal {sig})" if sig is not None else "") + \
                " but it hasn't switched back."
    elif eth:
        other = "Its Ethernet is available but it hasn't switched back."
    else:
        other = "Neither Wi-Fi nor Ethernet is available."
    return (f"{the_agate(gateway_id)} has been on 4G for more than {after_min} min. "
            f"{other} Reconnect it in the FranklinWH app. If this site has only 4G, turn on "
            "\"This site uses 4G only\" in Network.")


def note_local_network(gateway_id: str, lan_ok: bool, net_state: dict | None,
                       now: float | None = None) -> None:
    """The poller's local network read: on 4G while the poll answers is the warning.
    With the LAN down this is not the fault (GATEWAY_UNREACHABLE is), so the fact is
    good: one fault, one alert."""
    via = (net_state or {}).get("net_cloud_via")
    if lan_ok and net_state:
        try:                               # #1183: a different link or cloud state
            from . import net_changes
            net_changes.observe(gateway_id, net_state, now=now)
        except Exception:  # noqa: BLE001
            pass
    cfg = four_g_settings(gateway_id)
    if cfg["only"]:
        # A 4G-only site (#944): 4G is expected, so neither 4G alert; 4G down is the fault.
        alerts.set_condition(gateway_id, "AGATE_ON_4G", False, now=now)
        alerts.set_condition(gateway_id, "AGATE_STILL_ON_4G", False, now=now)
        if lan_ok and net_state:
            down = (net_state or {}).get("net_if_4g") != "Active"
            alerts.set_condition(gateway_id, "AGATE_4G_DOWN", down, now=now, detail=(
                f"{the_agate(gateway_id)} is set as 4G only, and its 4G isn't "
                "active, so it has no way to the internet. Check the SIM and the 4G signal in "
                "the FranklinWH app.") if down else "")
        return
    alerts.set_condition(gateway_id, "AGATE_4G_DOWN", False, now=now)
    if lan_ok and via is None:
        return                       # not read this cycle: the last fact stands
    alerts.set_condition(gateway_id, "AGATE_ON_4G", bool(lan_ok and via == "4G"), now=now,
                         detail=on_4g_detail(gateway_id))
    # Still on 4G past the threshold (#944): measured from the 4G fact's own start.
    ts = float(now if now is not None else time.time())
    since = on_4g_since(gateway_id)
    still = bool(lan_ok and via == "4G" and since is not None
                 and ts - since >= cfg["after_min"] * 60)
    alerts.set_condition(gateway_id, "AGATE_STILL_ON_4G", still, now=now,
                         detail=_still_on_4g_detail(gateway_id, net_state or {}, cfg["after_min"])
                         if still else "")


def net_state_from_reads(nb: dict | None) -> dict:
    """The ``net_*`` keys from one session's network reads (1113, 1118, 1119, 1121), as
    ``client.network_light`` / ``network_bundle`` return them. The transport comes only
    from 1118 ``currentNetType`` (``net_cloud_via``), never from the status flags."""
    from .cloud_compat import network_from_interfaces as _nfi
    from .publish.network import network_state as _ns
    nb = nb or {}
    raw = nb.get("interfaces_raw")
    return _ns(nb.get("connectivity"), _nfi(raw) if isinstance(raw, dict) else None,
               nb.get("switches"), nb.get("cloud"))


def note_fresh_network(gw, net_state: dict | None, now: float | None = None) -> bool:
    """A network read outside the poller's NET_EVERY_S (the Network tab's probe, the read
    that confirms a reconnect): the same facts as the poller's read, at once, and the
    gateway's cached network state, so the poller, Home Assistant and Link history stop
    showing the old link. False when there is nothing to note (no reading)."""
    if gw is None or not net_state:
        return False
    ts = float(now if now is not None else time.time())
    gw.net_state = dict(net_state)       # the poller adopts it on its next cycle
    gw.net_read_ts = ts                  # the 4G verdict's reading time (#728)
    gw.last_state = {**(gw.last_state or {}), **net_state}
    note_local_network(gw.id, True, net_state, now=now)
    return True


#: After a reconnect reports connected, one network read this long after confirms the
#: link from the aGate's own 1118 currentNetType: the write's success never clears a fact.
CONFIRM_READ_S = 45


def confirm_read(gateway_id: str) -> bool:
    """One light network read (no ping, no :502) for this gateway, noted as a fresh
    reading. Never for a mock, as the poller's read. Never raises."""
    from . import state
    gw = state.get_gateway(gateway_id)
    if gw is None or getattr(gw, "is_mock", False):
        return False
    try:
        from . import client
        from .config import get_settings
        nb = client.network_light(get_settings(), gw.active_host or gw.configured_host)
        if "wifi_ssid" in (nb or {}):            # 1111 answered (#1183)
            from . import wifi_lan
            wifi_lan.note_read(gw.id, nb["wifi_ssid"])
        return note_fresh_network(gw, net_state_from_reads(nb))
    except Exception as e:  # noqa: BLE001 — the poller's next read still comes
        log.debug("[%s] Confirming network read failed: %s", gateway_id, e)
        return False


def schedule_confirm_read(gateway_id: str, delay_s: float | None = None):
    """Read the aGate's network once, CONFIRM_READ_S after a reconnect reported connected."""
    t = threading.Timer(CONFIRM_READ_S if delay_s is None else delay_s, confirm_read,
                        args=(gateway_id,))
    t.daemon = True
    t.start()
    return t


def fresh(last_ok_ts, poll_interval_s: float, now: float | None = None) -> bool:
    """A last good poll recent enough to call the link answering: the card and the
    health check's "Last good poll" use this one rule (#728)."""
    ts = float(now if now is not None else time.time())
    return bool(last_ok_ts) and ts - float(last_ok_ts) <= max(3 * float(poll_interval_s or 30), 120)


def lan_state(store, gateway_id: str, poll_interval_s: float | None = None,
              now: float | None = None) -> dict:
    """The bridge's own link to the aGate on :9000, as the poller recorded it. The record
    stays "up" until LINK_STRIKES failed probes; with ``poll_interval_s`` an "up" whose last
    good poll is no longer fresh is "stale", not answering (#728)."""
    row = None
    if store is not None:
        try:
            row = store.link_state(gateway_id)
        except Exception:  # noqa: BLE001 — a missing record is "unknown", not an error
            row = None
    st = (row or {}).get("state") or "unknown"
    if st == "up" and poll_interval_s is not None and \
            not fresh((row or {}).get("last_ok_ts"), poll_interval_s, now):
        st = "stale"
    return {"state": st, "up": st == "up", "last_ok_ts": (row or {}).get("last_ok_ts"),
            "down_since_ts": (row or {}).get("down_since_ts"),
            "last_error": (row or {}).get("last_error") or None}


def cloud_block(got: dict | None, *, reason: str | None = None, asked: bool = False) -> dict:
    """The cloud's answer, trimmed to what the panel shows: no MAC, no IP, no password.
    ``asked``: the cloud was asked and the call failed, as opposed to not asked (#728)."""
    if got is None:
        return {"available": False, "reason": reason, "reachable": None, "connection": None,
                "label": None, "fallbacks": [], "asked": asked}
    if not got.get("reachable"):
        return {"available": True, "reason": None, "reachable": False, "connection": None,
                "label": None, "fallbacks": [], "detail": got.get("detail")}
    net = got.get("network") or {}
    key = (net.get("active") or {}).get("key")
    conn = "ethernet" if key in ("eth0", "eth1") else key
    return {"available": True, "reason": None, "reachable": True, "connection": conn,
            "label": LABELS.get(key or "", None),
            "fallbacks": [LABELS.get(k, k) for k in (net.get("available_transports") or [])
                          if k != key]}


def verdict(lan: dict, cloud: dict, local_via: str | None = None,
            local_ts: float | None = None, now: float | None = None) -> dict:
    """One sentence for the banner and the panel, from the LAN and the cloud together, with
    whose reading it rests on (``source``: cloud / agate) and, for the aGate's, when.
    ``local_via`` is the aGate's own 1118 report (read at ``local_ts``), used while the
    cloud is not available, and only while it is no older than two network reads (#728)."""
    v = _verdict(lan, cloud, local_via, local_ts, now)
    if cloud.get("available") and cloud.get("reachable") is not None:
        v["source"] = "cloud"
    elif v.get("_local"):
        v["source"], v["as_of_ts"] = "agate", local_ts
    v.pop("_local", None)
    return v


def _verdict(lan: dict, cloud: dict, local_via, local_ts, now) -> dict:
    from .poller import NET_EVERY_S
    ts = float(now if now is not None else time.time())
    if not local_ts or ts - float(local_ts) > 2 * NET_EVERY_S:
        local_via = None                 # no reading time, or too old to speak for now
    up = bool(lan.get("up"))
    conn = cloud.get("connection")
    local = False
    if cloud.get("available") and cloud.get("reachable") is False:
        if up:
            return {"code": "no_cloud", "severity": "warning",
                    "text": "aGate answers on your LAN, but the FranklinWH cloud can't reach "
                            "it — check your internet connection."}
        return {"code": "offline", "severity": "critical",
                "text": "aGate is offline everywhere: not on your LAN and not on the "
                        "FranklinWH cloud. Check its power, then your internet."}
    if conn is None and up and local_via == "4G":
        conn, local = "4g", True
    if conn == "4g":
        if up:
            return {"code": "on_4g", "severity": "warning", "_local": local,
                    "text": "aGate is using 4G — Wi-Fi is on standby. The bridge still "
                            "reaches it on your LAN."}
        return {"code": "left_wifi", "severity": "critical",
                "text": "aGate is online via 4G (cloud) but not on your LAN — it has left "
                        "Wi-Fi."}
    if conn in ("wifi", "ethernet"):
        how = LABELS["wifi" if conn == "wifi" else "eth0"]
        if up:
            return {"code": "online", "severity": "ok",
                    "text": f"aGate is online on your LAN, via {how}."}
        return {"code": "lan_only", "severity": "critical",
                "text": f"aGate is online via {how} (cloud), but the bridge can't reach it "
                        "on your LAN — check its address and the bridge's network."}
    if up:
        return {"code": "online_lan", "severity": "ok",
                "text": "aGate answers on your LAN."}
    return {"code": "unreachable", "severity": "critical",
            "text": "aGate isn't answering on your LAN. Without the FranklinWH cloud the "
                    "bridge can't tell whether it left Wi-Fi or lost power."}


def note_cloud_verdict(gateway_id: str, v: dict, cloud: dict) -> None:
    """The cloud's answer publishes the same fact as the poller's local read — only when
    the cloud actually answered."""
    if cloud.get("reachable"):
        alerts.set_condition(gateway_id, "AGATE_ON_4G", v["code"] == "on_4g",
                             detail=on_4g_detail(gateway_id))


def health(check: dict, lan: dict, poll_interval_s: float, now: float | None = None,
           port: int = 9000) -> list[dict]:
    """The panel's four pass/fail rows from :func:`client.link_check` and the link record.
    ``ok`` None is "not known", shown as such rather than as a failure."""
    aws = check.get("aws_status")
    last = lan.get("last_ok_ts")
    ok_now = fresh(last, poll_interval_s, now)
    return [
        {"key": "lan", "label": "LAN reachability (ping)", "ok": bool(check.get("ping")),
         "detail": "answers ping" if check.get("ping") else "no ping reply"},
        # The protocol's name, not its port (#936); the port is in the detail.
        {"key": "local_api", "label": "Direct Connect", "ok": bool(check.get("local_api")),
         "detail": (f"signed in, {check['latency_ms']} ms" if check.get("local_api")
                    else f"no answer on port {port} — {check.get('error') or 'unreachable'}")},
        {"key": "cloud_link", "label": "Cloud link (aGate's own report)",
         "ok": None if aws is None else aws == 1,
         "detail": ("not read — the local API didn't answer" if aws is None
                    else "connected to the FranklinWH cloud" if aws == 1
                    else "not connected to the FranklinWH cloud")},
        {"key": "last_good", "label": "Last good poll", "ok": ok_now, "ts": last,
         "detail": "never" if not last else ("recent" if ok_now else "not recent")},
    ]


# ── Reconnect to Wi-Fi: one job per gateway, run off the request ─────────────────
#: The library's verify loop waits up to 180 s, longer than a proxy may hold a request,
#: so the switch runs in a thread and the dialog polls for its result.
_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


def reset() -> None:
    """Test hook."""
    with _jobs_lock:
        _jobs.clear()


def job(gateway_id: str) -> dict:
    with _jobs_lock:
        return dict(_jobs.get(gateway_id) or {"state": "idle", "result": None})


def outcome(res: dict, route: str = "cloud") -> dict:
    """The library's section 5.3 result as the dialog shows it. A refused preflight and a
    verify timeout come back, not raised; both send the user to the app. ``route`` "lan"
    (#999) adds the address the aGate holds and words the timeout as the LAN dialog does."""
    pre = res.get("preflight") or {}
    ver = res.get("verification") or {}
    if not pre.get("passed", False):
        return {"ok": False, "outcome": "refused", "use_app": True,
                "reasons": list(pre.get("reasons") or []),
                "message": "Not sent: the check before writing refused it, so nothing was "
                           "changed on the aGate."}
    if ver.get("state") == "connected":
        out = {"ok": True, "outcome": "connected", "use_app": False,
               "elapsed_s": ver.get("elapsed_s"),
               "message": f"The aGate is back on Wi-Fi (confirmed after "
                          f"{round(float(ver.get('elapsed_s') or 0))} s)."}
        if route == "lan":
            out["ip"] = (ver.get("after") or {}).get("ip")
        return out
    out = {"ok": False, "outcome": "timeout" if ver.get("state") == "timeout" else "unconfirmed",
           "use_app": True, "elapsed_s": ver.get("elapsed_s"),
           "message": "The aGate accepted the change, but it was not confirmed back on Wi-Fi. "
                      "It keeps 4G meanwhile; it was not retried."}
    if route == "lan":
        out["message"] = ("Not confirmed in 3 minutes. The aGate may still be joining. Check "
                          "again, or follow the FranklinWH app steps. It was not resent.")
    return out


def progress(gateway_id: str, **steps) -> None:
    """A step of the running attempt, for the LAN dialog (#999): times only."""
    with _jobs_lock:
        j = _jobs.get(gateway_id)
        if j is not None and j.get("state") == "running":
            j["steps"] = {**(j.get("steps") or {}), **steps}


def start(gateway_id: str, run, on_done=None, route: str = "cloud") -> bool:
    """Start ``run()`` (which returns the library result) for this gateway; ``on_done``
    gets the shown result. False while one is already running, whichever route it took:
    the cloud (#614) or the LAN (#999)."""
    with _jobs_lock:
        if (_jobs.get(gateway_id) or {}).get("state") == "running":
            return False
        _jobs[gateway_id] = {"state": "running", "result": None, "started_ts": time.time(),
                             "route": route, "steps": {}}

    def _go():
        try:
            res = outcome(run(), route)
        except ValueError as e:
            msg = str(e)
            if any(k in msg for k in ("passphrase", "hex key", "empty password")):
                # #1106: the library's password check (0.10.3), before anything is sent.
                # Its message never contains the password.
                res = {"ok": False, "outcome": "refused", "use_app": False,
                       "message": f"Not sent: {msg[:1].upper()}{msg[1:]}."}
            else:
                # The library's refusal to reuse a password for any other network.
                res = {"ok": False, "outcome": "ssid_changed", "use_app": True,
                       "message": "The Wi-Fi network stored on the aGate has changed, so "
                                  "there is no stored password to reuse. Nothing was sent."}
        except Exception as e:  # noqa: BLE001 — shown in the dialog, never raised
            res = {"ok": False, "outcome": "error", "use_app": True,
                   "message": (f"The aGate didn't complete it: {e}" if route == "lan" else
                               f"The FranklinWH cloud didn't complete it: {type(e).__name__}: {e}")}
        log.log(logging.INFO if res["ok"] else logging.WARNING,
                "[%s] Reconnect to Wi-Fi: %s", gateway_id, res["outcome"])
        with _jobs_lock:
            _jobs[gateway_id] = {**_jobs[gateway_id], "state": "done", "result": res,
                                 "ended_ts": time.time()}
        try:                               # #1183: the Network tab's probes are now out of date
            from . import net_changes
            net_changes.note(gateway_id, "a Wi-Fi change" + (" (connected)" if res["ok"] else " (not confirmed)"))
        except Exception:  # noqa: BLE001
            pass
        if res["ok"]:
            # Connected, by the write's own check: the 4G facts change only from a
            # reading of 1118 currentNetType, so read it once shortly after.
            try:
                schedule_confirm_read(gateway_id)
            except Exception as e:  # noqa: BLE001 — the poller's next read still comes
                log.debug("[%s] Confirming network read not scheduled: %s", gateway_id, e)
        if on_done is not None:
            try:
                on_done(res)
            except Exception as e:  # noqa: BLE001 — bookkeeping never loses the result
                log.debug("[%s] Reconnect to Wi-Fi: not recorded: %s", gateway_id, e)

    threading.Thread(target=_go, name=f"wifi-reconnect-{gateway_id}", daemon=True).start()
    return True
