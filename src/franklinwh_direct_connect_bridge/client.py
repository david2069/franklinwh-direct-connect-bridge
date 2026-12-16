"""Thin adapter over the franklinwh-direct-connect-api library for the bridge's reads.

Composes the library primitives (DirectConnectClient, discover) into the shapes the REST API
and (later) MQTT publisher need. Read-only here; keeps the library the single source of
truth for the protocol.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import logging

from franklinwh_direct_connect_api import catalog, discover
from franklinwh_direct_connect_api.client import DirectConnectClient
from franklinwh_direct_connect_api.transport import EmptyReply, GatewayRejected, TransportError

try:  # franklinwh-direct-connect-api >= 0.7: accessory writes refused while not installed
    from franklinwh_direct_connect_api import AccessoryNotInstalled
except ImportError:  # older library never raises it
    class AccessoryNotInstalled(RuntimeError):
        pass

from .config import Settings

log = logging.getLogger("franklinwh_direct_connect_bridge.client")

#: The programme id the aGate reports while under external control. The vendor
#: reference is explicit that ANY remote client taking direct control — Modbus
#: TCP or the cloud API — puts the gateway in "VPP Mode", so this covers a
#: utility dispatch, the app, the Modbus bridge and our own force alike.
VPP_PROGRAMME_ID = 9

#: RUN_STATUS 8 — a FranklinWH remote-support session. Worth surfacing: it means
#: a third party is connected to the gateway.
DEBUG_RUN_STATUS = 8


def _need_host(host: str | None) -> str:
    """Every aGate call names its gateway's host; there is no default to fall back to
    (#379). An empty host is a caller bug, raised before any I/O."""
    if not host:
        raise ValueError("no aGate host: the caller must name the gateway (#379)")
    return host


def _split_hostport(h: str | None, default_port: int) -> tuple[str, int]:
    """Split an optional ``host:port`` into ``(host, port)``. A bare host keeps the
    default port. In-process mock gateways address themselves as ``127.0.0.1:<ephemeral>``
    so the whole gateway plumbing (which only threads a host string) still reaches them —
    the split happens here rather than adding a port to every read signature. IPv6 (more
    than one colon) is left alone."""
    if h and h.count(":") == 1:
        host, _, port = h.rpartition(":")
        if port.isdigit():
            return host, int(port)
    return (h or ""), default_port


def _gateway_port(host: str, default_port: int) -> int:
    """The port the roster set for the gateway at ``host`` (#364). The default (9000)
    leaves the global setting in charge, so an install that set only FWH port keeps it."""
    from . import state
    for gw in state.gateways():
        if host in (gw.active_host, gw.configured_host) and gw.port and gw.port != 9000:
            return int(gw.port)
    return default_port


def _client(s: Settings, host: str | None = None) -> DirectConnectClient:
    host = _need_host(host)
    h, port = _split_hostport(host, s.fwh_port)
    if h == host:                        # no port in the host string
        port = _gateway_port(h, port)
    from . import conn_monitor
    # Every Direct Connect socket the bridge opens is recorded with the part that asked (#1095).
    c = conn_monitor.track_dc(DirectConnectClient(h, port, timeout=s.fwh_timeout,
                                                  retries=s.fwh_retries), h, port)
    return _OneAtATime(c, h)


#: How long a session waits for its turn on an aGate before giving up (#1098).
SESSION_WAIT_S = 30.0
_session_locks: dict[str, threading.RLock] = {}
_session_locks_guard = threading.Lock()


def _session_lock(host: str) -> threading.RLock:
    with _session_locks_guard:
        lk = _session_locks.get(host)
        if lk is None:
            lk = _session_locks[host] = threading.RLock()
        return lk


class _OneAtATime:
    """One Direct Connect session per aGate at a time (#1098).

    Measured 2026-12-06 on the reference aGate with the connection monitor: up to 7
    sessions at once from the poller, the web UI and System Setup, with replies stamped
    with other sessions' numbers. ``with`` takes this aGate's lock before the session opens
    and releases it when it closes. Re-entrant in one thread, so nesting can't deadlock. A
    session that waits SESSION_WAIT_S without its turn raises a TransportError instead of
    hanging, and every wait is reported to the monitor.
    """

    def __init__(self, c, host: str):
        self._c, self._host, self._held = c, host, False

    def __getattr__(self, name):
        return getattr(self._c, name)

    def __enter__(self):
        from . import conn_monitor
        lk = _session_lock(self._host)
        t0 = time.monotonic()
        got = lk.acquire(timeout=SESSION_WAIT_S)
        conn_monitor.waited(self._host, time.monotonic() - t0, gave_up=not got)
        if not got:
            raise TransportError(f"the aGate at {self._host} is busy with another request "
                                 f"(waited {SESSION_WAIT_S:.0f} s)")
        self._held = True
        try:
            self._c.__enter__()
        except BaseException:
            self._held = False
            lk.release()
            raise
        return self

    def __exit__(self, *exc):
        try:
            return self._c.__exit__(*exc)
        finally:
            if self._held:
                self._held = False
                _session_lock(self._host).release()


# Every one-call DirectConnectClient read method the bridge exposes 1:1 at /api/cmd/<name>.
# NOTE: grid_profile fans out ~25 cmdTypes (SLOW) and wifi_scan is slow — these are
# on-demand only; never auto-poll them.

#: Reads not backed by a catalog entry, so they must be named explicitly.
_EXTRA_READS = frozenset({
    "firmware",      # from the 1101 login manifest, not its own cmdType
    "grid_profile",  # convenience fan-out over ~25 grid-compliance cmdTypes (SLOW)
})

#: Catalog entries that are NOT exposed as an on-demand read endpoint.
_EXCLUDED_READS = frozenset({
    "login",         # the handshake; performed implicitly by every read
})


def _read_methods() -> set[str]:
    """Read endpoints, DERIVED from the library catalog.

    Every catalog entry that ``DirectConnectClient`` implements as a callable is exposed
    as ``/api/cmd/<name>``. Deriving rather than listing keeps this in step with
    the library automatically — the hand-maintained version had fallen 7 methods
    behind (battery_cells, power_electronics, device_firmware, device_states,
    device_check, agate_serial, energy_history), which is the same drift the
    library itself hit and fixed the same way.

    Methods taking only defaulted arguments (``battery_cells(dev_id=1)``,
    ``energy_history(date=None)``) are callable with no arguments, which is how
    :func:`read` invokes them.
    """
    names = {i.name for i in catalog.CATALOG.values()
             if callable(getattr(DirectConnectClient, i.name, None))}
    return (names - _EXCLUDED_READS) | _EXTRA_READS


READ_METHODS = _read_methods()


def read(s: Settings, name: str, host: str | None = None) -> Any:
    """Run one DirectConnectClient read method by name within a single login session.

    ``name`` must be in :data:`READ_METHODS` (raises ValueError otherwise). This is the
    generic backing for the /api/cmd/<name> surface — a fair 1:1 with the library.
    ``host`` is the gateway's host; it is required (#379).
    """
    if name not in READ_METHODS:
        raise ValueError(f"unknown read '{name}'")
    return read_with_request(s, name, host=host)[0]


def read_with_request(s: Settings, name: str,
                      host: str | None = None) -> tuple[Any, dict | None]:
    """Like :func:`read`, but also returns the frame that was ACTUALLY sent.

    The bridge shows that frame beside every reading so a reader can verify the
    request rather than trust a reconstruction of it — which matters because the
    read payload is NOT uniform: 1725 reads with ``opt:1``, several commands need
    an ``id``, and 1303 needs a date.
    """
    if name not in READ_METHODS:
        raise ValueError(f"unknown read '{name}'")
    with _client(s, host) as c:
        c.login()
        payload = getattr(c, name)()
    return payload, getattr(c.transport, "last_request", None)


def call(s: Settings, cmd: int, data_area: dict | None = None,
         host: str | None = None) -> dict[str, Any]:
    """Generic passthrough — issue any request cmdType and return its response dataArea."""
    with _client(s, host) as c:
        c.login()
        return c.call(cmd, data_area)


#: der_comms (1205) is the installer's SunSpec Modbus / IEEE 2030.5 switch: it rarely
#: changes, so summary() reads it at most every DER_COMMS_EVERY_S per gateway, and again
#: after a reconnect or the bridge's own change (owner 2026-12-04; api#73: a 1205 read went
#: unanswered just before an aGate dropped).
DER_COMMS_EVERY_S = 600
_der_cache: dict[str, tuple[float, dict]] = {}
_der_now = time.monotonic


def _der_cached(host: str) -> dict | None:
    hit = _der_cache.get(host)
    if hit and _der_now() - hit[0] < DER_COMMS_EVERY_S:
        return hit[1]
    return None


def forget_der_comms(host: str | None = None) -> None:
    """Read der_comms afresh on the next summary: for ``host``, or for every gateway."""
    if host is None:
        _der_cache.clear()
    else:
        _der_cache.pop(host, None)


#: The last 1726 mode_list reading that named the active mode, per gateway (owner
#: 2026-12-06). Minutes after a restart a real aGate (V12R02B65D00) sometimes answered
#: 1726 without naming the active mode; summary() then showed the 1301 power-flow name,
#: which for TOU is the plan's own name ("Solar & Battery Plan"), so the mode label
#: flapped against "Time-of-Use" and "Operating mode changed" fired four times while the
#: mode never changed. Such a poll keeps this reading for up to MODE_LIST_KEEP_S; the
#: 1301 name is never a mode. Modes come from mode_list.
MODE_LIST_KEEP_S = 900
_mode_cache: dict[str, tuple[float, Any, list]] = {}
_mode_now = time.monotonic

#: How often summary() reads the 1725 mode list (#1107, owner 2026-12-06: "I don't agree
#: with constant polling of the modes"). Also read at the first poll, straight after a
#: change the bridge makes (:func:`set_mode`) and after a drop-out (:func:`mode_list_due`).
#: Between reads the poll uses the last reading. A read that fails never fails the poll:
#: the last known mode is kept, with its age. Before this, 1725 was read on every poll and
#: a timeout failed it (library 0.10.1-0.10.3 could time out 1725, measured 2026-12-06).
MODE_LIST_EVERY_S = 300
_mode_tried: dict[str, float] = {}


def forget_mode_list(host: str | None = None) -> None:
    """Drop the kept mode_list reading: for ``host``, or for every gateway."""
    if host is None:
        _mode_cache.clear()
        _mode_tried.clear()
    else:
        _mode_cache.pop(host, None)
        _mode_tried.pop(host, None)


def mode_list_due(host: str | None = None) -> None:
    """Read the mode list at the next poll (after a mode change or a drop-out), keeping the
    last reading in case that read fails."""
    if host is None:
        _mode_tried.clear()
    else:
        _mode_tried.pop(host, None)


def _read_mode_list(c, host: str) -> tuple[Any, list, dict | None, float | None]:
    """``(current_id, modes, active, age_s)`` for summary(): a fresh 1725 read when one is
    due, else (or when it fails) the last reading and how old it is."""
    now = _mode_now()
    tried = _mode_tried.get(host)
    if tried is None or now - tried >= MODE_LIST_EVERY_S:
        _mode_tried[host] = now
        try:
            ml = c.mode_list()
        except (OSError, TransportError, TimeoutError, ValueError) as e:
            log.info("Mode list not read (%s): the last reading is kept", e)
        else:
            cur, modes, active = _resolve_mode_list(host, ml)
            hit = _mode_cache.get(host)
            return cur, modes, active, (now - hit[0]) if hit else None
    hit = _mode_cache.get(host)
    if hit is None:
        return None, [], None, None
    return hit[1], hit[2], next((m for m in hit[2] if m["active"]), None), now - hit[0]


def _resolve_mode_list(host: str, ml: Any) -> tuple[Any, list, dict | None]:
    """``(current_id, modes, active)`` from this 1726 reply, or from the last reply that
    named the active mode when this one does not (a refusal, an empty list, or a
    current_id that is not in the list)."""
    ml = ml if isinstance(ml, dict) else {}
    cur = ml.get("current_id")
    modes = modes_from_list(ml)
    active = next((m for m in modes if m["active"]), None)
    if active:
        _mode_cache[host] = (_mode_now(), cur, modes)
        return cur, modes, active
    hit = _mode_cache.get(host)
    if hit and _mode_now() - hit[0] < MODE_LIST_KEEP_S:
        log.debug("1726 mode_list named no active mode (%s); kept the last reading",
                  _refusal(ml) or f"current_id {cur}, {len(modes)} modes")
        return hit[1], hit[2], next((m for m in hit[2] if m["active"]), None)
    return cur, modes, None


#: The 1701 grid limits and the 1709 relays (#1030): installer settings and relays that
#: rarely change, so summary() reads them at most every SLOW_READS_EVERY_S per gateway, as
#: der_comms, and again after a reconnect. Never per poll: the aGate is sensitive to load.
SLOW_READS_EVERY_S = 600
_slow_cache: dict[str, tuple[float, dict]] = {}
_slow_now = time.monotonic
#: The 1701 fields Home Assistant shows (#1030). gridImportLimit is firmware-dependent.
GRID_LIMIT_FIELDS = ("gridSoftLimit", "gridHardLimit", "gridImportLimit",
                     "gridExportEnable", "isPcsDischgEn")


def forget_slow_reads(host: str | None = None) -> None:
    """Read the 1701 limits and 1709 relays afresh on the next summary."""
    if host is None:
        _slow_cache.clear()
    else:
        _slow_cache.pop(host, None)


def _slow_reads(c, host: str) -> dict:
    """``{"grid_limits": …, "relay_status": …}`` from the cache, or read now on the open
    session (1701 install_profile, 1709 relay_status). A read that fails is left out and
    tried again at the next window, so a gateway that never answers adds no per-poll load."""
    hit = _slow_cache.get(host)
    if hit and _slow_now() - hit[0] < SLOW_READS_EVERY_S:
        return hit[1]
    out: dict[str, Any] = {}
    try:
        prof = c.install_profile() or {}
        out["grid_limits"] = {k: prof[k] for k in GRID_LIMIT_FIELDS if k in prof}
    except (OSError, TransportError, TimeoutError, ValueError):
        pass
    try:
        rel = c.relay_status() or {}
        out["relay_status"] = {k: rel[k] for k in ("genRelayOpen",) if k in rel}
    except (OSError, TransportError, TimeoutError, ValueError):
        pass
    _slow_cache[host] = (_slow_now(), out)
    return out


def set_der_comms(s: Settings, sunspec_modbus: bool | None = None,
                  ieee2030_5: bool | None = None,
                  host: str | None = None) -> dict[str, Any]:
    """Write DER comms toggles (1205 opt:1, full-block RMW). Delayed-apply — the reply is
    NOT proof; verify at the interface level (:502 / status2030_5). ``ieee2030_5`` maps to
    the library's SEP2 ``enable`` field."""
    with _client(s, host) as c:
        c.login()
        try:
            return c.set_der_comms(sunspec_modbus=sunspec_modbus, sep2=ieee2030_5)
        finally:
            forget_der_comms(host)


def reboot(s: Settings, host: str | None = None) -> dict[str, Any]:
    """DESTRUCTIVE — reboot the aGate (1721 opt:1). Drops the connection while it restarts
    and may trigger 4G failover; a dropped socket is expected and returns dropped=True."""
    with _client(s, host) as c:
        c.login()
        return c.reboot()


def still_at_address(host: str | None) -> bool:
    """Does the gateway still answer at its known address — ping OR a TCP connect to
    :9000? Either means it has not moved, so a network sweep would only add load (#123).
    Never touches :502."""
    if not host:
        return False
    h = host.split(":")[0]
    try:
        if discover.ping(h, timeout=1.0):
            return True
    except Exception:  # noqa: BLE001
        pass
    try:
        return bool(discover.port_open(h, discover.PORT_SENDMQTT, timeout=2.0))
    except Exception:  # noqa: BLE001
        return False


def rediscover(s: Settings, host: str | None = None,
               serial: str | None = None, taken: set[str] | frozenset[str] = frozenset()
               ) -> str | None:
    """Scan the subnet for the aGate (it can move IP on reboot / DHCP). Adopt only the host
    whose serial is this gateway's own, and never one in ``taken`` (hosts other registered
    gateways use) (#356). Returns the new host (or None); the caller adopts it. ``host``
    is required (#379); a gateway whose serial was never read has nothing to match, so it
    does not sweep (#356)."""
    target = _need_host(host)
    known_serial = serial
    if not known_serial:
        log.warning("Not re-discovering %s: its serial has not been read yet", target)
        return None
    subnet = s.fwh_subnet or (target.rsplit(".", 1)[0] + ".0/24")
    try:
        targets = discover.expand_targets(subnet)
    except ValueError:
        return None
    log.info("Re-discovering aGate on %s ...", subnet)
    # Direct Connect :9000 ONLY. The library's default also probes :502 — that swept the
    # aGate Modbus TCP Server (single client) and :502 on every host of the /24, once a
    # minute during an outage (#123).
    results = discover.scan(targets, ports=(discover.PORT_SENDMQTT,), timeout=1.0, probe=True)
    hits = [r for r in results if getattr(r, "sendmqtt_confirmed", False)]
    taken_ips = {h.split(":")[0] for h in taken if h}
    chosen = next((r.host for r in hits
                   if (r.manifest or {}).get("IBG_SN") == known_serial
                   and r.host.split(":")[0] not in taken_ips), None)
    if chosen and chosen != target:
        log.warning("aGate moved: %s → %s", target, chosen)
    return chosen


def health(s: Settings, host: str | None = None) -> dict[str, Any]:
    """Interface-level health: ping (informational) + a real sendMqtt round-trip with
    latency + :502 (Modbus) + der_comms config. Mirrors the CLI ``health`` command."""
    host = _need_host(host)
    out: dict[str, Any] = {
        "host": host,
        "ping": discover.ping(host, timeout=1.0),
        "sendmqtt_9000": False,
        "latency_ms": None,
        # The Modbus client's last real result, not a fresh probe (#221; and #32 before
        # it). None = not measured; the UI renders that as "Not probed", not as "Down"
        # (#30). A deliberate check is POST /api/modbus/test.
        "modbus_502": _probe_modbus(host),
        "sunsMdEn": None,
    }
    try:
        with _client(s, host) as c:
            t0 = time.time()
            c.login()
            out["latency_ms"] = round((time.time() - t0) * 1000, 1)
            out["sendmqtt_9000"] = True
            try:
                out["sunsMdEn"] = c.der_comms().get("sunsMdEn")
            except (OSError, TransportError, TimeoutError):
                pass
    except (OSError, TransportError, TimeoutError) as e:
        out["error"] = str(e)
    out["ok"] = out["sendmqtt_9000"]
    return out


def link_check(s: Settings, host: str | None = None) -> dict[str, Any]:
    """Troubleshoot's health check (#614): ping (LAN), a login on the local API (:9000) with
    its latency, and the aGate's own cloud link from 1118 ``awsStatus`` (the one the Network
    tab trusts) with ``currentNetType``. Never touches the Modbus TCP Server (aGate :502):
    not a probe, not even the Modbus client's last result."""
    host = _need_host(host)
    out: dict[str, Any] = {"host": host, "ping": discover.ping(host, timeout=1.0),
                           "local_api": False, "latency_ms": None, "error": None,
                           "aws_status": None, "net_type": None}
    try:
        with _client(s, host) as c:
            t0 = time.time()
            c.login()
            out["latency_ms"] = round((time.time() - t0) * 1000, 1)
            out["local_api"] = True
            try:
                from .cloud_compat import network_from_interfaces
                ifc = network_from_interfaces(c.network_interfaces())
                out["aws_status"], out["net_type"] = ifc.get("awsStatus"), ifc.get("currentNetType")
            except (OSError, TransportError, TimeoutError):
                pass
    except (OSError, TransportError, TimeoutError) as e:
        out["error"] = str(e)
    return out


def network_bundle(s: Settings, host: str | None = None) -> dict[str, Any]:
    """All local network diagnostics in ONE aGate session: reachability (ping/:9000/:502 +
    login latency), connectivity (1113 router/net/aws), interfaces (1118), interface switches
    (1119), and the AWS-IoT cloud config (1121). Each block is best-effort — a failed sub-read
    is left None so a partial view still returns. Credentials are redacted by the caller."""
    host = _need_host(host)
    _mb = _modbus_last(host)                 # last real result, no socket (#221, #32)
    reach: dict[str, Any] = {
        "host": host,
        "ping": discover.ping(host, timeout=1.0),
        "sendmqtt_9000": False,
        "latency_ms": None,
        "modbus_502": None if _mb is None else bool(_mb.get("reachable")),
        # When it was measured: the diagram judges it against the link's uptime (#617).
        "modbus_502_at": None if _mb is None else _mb.get("ts"),
    }
    out: dict[str, Any] = {"host": host, "reachability": reach,
                           "connectivity": None, "interfaces_raw": None,
                           "switches": None, "cloud": None}
    try:
        with _client(s, host) as c:
            t0 = time.time()
            c.login()
            reach["latency_ms"] = round((time.time() - t0) * 1000, 1)
            reach["sendmqtt_9000"] = True
            for key, fn in (("connectivity", c.connectivity),
                            ("interfaces_raw", c.network_interfaces),
                            ("switches", c.network_switches),
                            ("cloud", c.cloud_config)):
                try:
                    out[key] = fn()
                except (OSError, TransportError, TimeoutError):
                    pass
    except (OSError, TransportError, TimeoutError) as e:
        out["error"] = str(e)
    reach["ok"] = reach["sendmqtt_9000"]
    return out


def device_alarms(s: Settings, host: str | None = None, *, events: bool = True) -> dict[str, Any]:
    """System view → Alarms (owner, 2026-11-11), in ONE aGate session: each aPower's
    ``alarmLevel`` from 1705 battery_cells (0 = none, as franklinwh-direct-connect-api's
    bms.py prints it) and its ``batSoh`` from the same read, and with ``events`` the
    aGate's 1829 event_block ``num``. Only the
    count: the catalogue says the entries' request shape is unknown, so they aren't read.
    A unit whose read fails is left out; the event count is left out when unread."""
    out: dict[str, Any] = {"apower": {}, "soh": {}}
    with _client(s, host) as c:
        c.login()
        for dev_id in c.device_ids():
            try:
                cells = c.battery_cells(dev_id) or {}
            except Exception:  # noqa: BLE001 — one unit's failed read must not hide the others
                continue
            lvl = cells.get("alarmLevel")
            if isinstance(lvl, int) and not isinstance(lvl, bool):
                out["apower"][dev_id] = lvl
            # The same read carries the unit's state of health (the weekly battery report).
            soh = cells.get("batSoh")
            if isinstance(soh, (int, float)) and not isinstance(soh, bool) and 0 < soh <= 100:
                out["soh"][dev_id] = float(soh)
        if not out["soh"]:
            del out["soh"]                      # left out when no unit reported one
        if events:
            try:
                num = (c.event_block() or {}).get("num")
                if isinstance(num, int) and not isinstance(num, bool):
                    out["events"] = num
            except Exception:  # noqa: BLE001
                pass
    return out


def network_light(s: Settings, host: str | None = None) -> dict[str, Any]:
    """The network reads for Home Assistant (#134) in ONE session — connectivity (1113),
    interfaces (1118), switches (1119), cloud endpoint (1121), and the Wi-Fi network's name
    from 1111 (#1183). Unlike network_bundle: no ping and NO :502 probe (this runs in the
    background, every few minutes).

    ``wifi_ssid`` is present only when 1111 answered (None: no network saved). The rest of
    the 1111 reply, the Wi-Fi password included, is dropped here and never returned."""
    out: dict[str, Any] = {"connectivity": None, "interfaces_raw": None,
                           "switches": None, "cloud": None}
    with _client(s, host) as c:
        c.login()
        for key, fn in (("connectivity", c.connectivity),
                        ("interfaces_raw", c.network_interfaces),
                        ("switches", c.network_switches),
                        ("cloud", c.cloud_config)):
            try:
                out[key] = fn()
            except (OSError, TransportError, TimeoutError):
                pass
        try:
            out["wifi_ssid"] = (c.wifi_config() or {}).get("wifi_SSID") or None
        except (OSError, TransportError, TimeoutError):
            pass
    return out


def power(s: Settings, host: str | None = None) -> dict[str, Any]:
    with _client(s, host) as c:
        c.login()
        return c.power_flow()


def der_comms(s: Settings, host: str | None = None) -> dict[str, Any]:
    with _client(s, host) as c:
        c.login()
        return c.der_comms()


def cloud_stats(s: Settings, host: str | None = None) -> dict[str, Any]:
    """Read power_flow + smart_circuits in ONE aGate session and translate to the
    franklinwh-cloud ``Stats`` shape (see :mod:`cloud_compat`). One login round-trip
    on the flaky local link instead of two. Smart-circuit switch states are best-effort
    — a failed 1409 read still yields valid stats (switch_*_state stay at default)."""
    from . import cloud_compat
    with _client(s, host) as c:
        c.login()
        pf = c.power_flow()
        try:
            sw = c.smart_circuits()
        except (OSError, TransportError, TimeoutError):
            sw = None
    return cloud_compat.stats_from_power_flow(pf, sw_payload=sw)


def reserve_for_workmode(s: Settings, workmode: int, host: str | None = None) -> int | None:
    """The reserve the aGate reports for one mode (1726 ``mode_list``, read-only): the
    read-back after a cloud reserve write (#846). None when the mode is not listed."""
    with _client(s, host) as c:
        c.login()
        ml = c.mode_list()
    if workmode == 7:
        # Smart Energy Dispatch (#1111): its local scheduling_type is not the cloud's 7
        # (library session, 2026-12-06), so it is found by the name the dashboard uses.
        m = next((x for x in ml.get("list", [])
                  if catalog.mode_label(x) == "Smart Energy Dispatch"), None)
    else:
        m = next((x for x in ml.get("list", []) if x.get("scheduling_type") == workmode), None)
    return m.get("reserved_soc") if m else None


def cloud_reserves(s: Settings, host: str | None = None) -> list[dict[str, Any]]:
    """Read mode_list + mode_soc in ONE aGate session and translate to the
    franklinwh-cloud ``get_all_mode_soc`` shape (list of per-mode reserve dicts; see
    :mod:`cloud_compat`). One login round-trip instead of two. mode_soc is best-effort
    — a failed 1406 read still yields reserves (min/maxSoc fall back to 0/100)."""
    from . import cloud_compat
    with _client(s, host) as c:
        c.login()
        ml = c.mode_list()
        try:
            soc = c.mode_soc()
        except (OSError, TransportError, TimeoutError):
            soc = None
    return cloud_compat.reserves_from_mode_list(ml, soc)


def cloud_tou(s: Settings, host: str | None = None) -> dict[str, Any]:
    """Read mode_list + tou_schedule in ONE aGate session and translate to the
    franklinwh-cloud ``get_gateway_tou_list`` envelope ({code, message, result}; see
    :mod:`cloud_compat`). mode_list (1726) is the primary source for result.currendId +
    result.list; tou_schedule (1408) is best-effort enrichment — a failed 1408 read
    still yields the mode list."""
    from . import cloud_compat
    with _client(s, host) as c:
        c.login()
        ml = c.mode_list()
        try:
            ts = c.tou_schedule()
        except (OSError, TransportError, TimeoutError):
            ts = None
    return cloud_compat.tou_from_mode_list(ml, ts)


def cloud_mode(s: Settings, requested_workmode: int | None = None,
               host: str | None = None) -> dict[str, Any]:
    """Read power_flow + mode_list (+ mode_soc, and tou_schedule only for TOU) in ONE
    aGate session and translate to the franklinwh-cloud ``get_mode`` flat dict. Returns
    the active mode when ``requested_workmode`` is None."""
    from . import cloud_compat
    with _client(s, host) as c:
        c.login()
        pf = c.power_flow()
        ml = c.mode_list()
        try:
            ms = c.mode_soc()
        except (OSError, TransportError, TimeoutError):
            ms = None
        # Only TOU needs the schedule detail; determine the target's workMode first.
        target_wm = requested_workmode
        if target_wm is None:
            cur = ml.get("current_id")
            entry = next((e for e in ml.get("list", []) or [] if e.get("id") == cur), None)
            target_wm = entry.get("scheduling_type") if entry else None
        ts = None
        if target_wm == 1:
            try:
                ts = c.tou_schedule()
            except (OSError, TransportError, TimeoutError):
                ts = None
    return cloud_compat.mode_from_reads(pf, ml, ms, ts, requested_workmode)


def firmware(s: Settings, host: str | None = None) -> dict[str, Any]:
    with _client(s, host) as c:
        return c.firmware()


def writes_enabled(s: Settings) -> bool:
    """Global write-gate dropped (FEAT-WRITE-CONFIRM): reversible writes just work.
    The genuinely consequential actions (operating-mode change, off-grid) are guarded
    at the endpoint by an explicit ``confirm`` (HTTP 428) instead — see app._guard_consequential.
    The legacy ``allow_writes`` setting is retained for back-compat but no longer blocks."""
    return True


class UnknownMode(ValueError):
    """The caller asked for a mode this aGate's mode list doesn't have (#1170): a bad
    request, not a failed aGate. Nothing was written."""


def set_mode(s: Settings, mode: str, host: str | None = None) -> dict[str, Any]:
    """Switch operating mode (1727) — accepts id / full name / alias (tou/self/backup),
    the same convention as the CLI and franklinwh-cloud. Verified by the current_id change.

    Never Smart Energy Dispatch: Direct Connect has no reliable switch to it (#1015), so it
    goes through the cloud (:mod:`.sed_switch`, #1145) and is refused here."""
    from .sed_switch import NO_CLOUD, is_sed
    if is_sed(mode):
        raise ValueError(NO_CLOUD)
    with _client(s, host) as c:
        c.login()
        before = c.mode_list().get("current_id")
        # Resolve first, so an unknown name is told apart from a transport failure (#1170).
        # The id is then passed on, so set_mode reads no second mode list.
        try:
            mode_id = c.resolve_mode_id(mode)
        except ValueError as e:
            raise UnknownMode(str(e)) from e
        reply = c.set_mode(mode_id)                     # DirectConnectClient.set_mode
        after = c.mode_list().get("current_id")
        mode_list_due(host)                             # the next poll reads it (#1107)
        return {"ok": reply.get("result") == 0, "result": reply.get("result"),
                "current_id_before": before, "current_id_after": after}


def mode_now(s: Settings, host: str | None = None) -> tuple[Any, str | None]:
    """``(current_id, active mode's canonical name or None)`` from one 1726 read: the
    read-back after a cloud switch (#1145). Raises on a transport failure."""
    with _client(s, host) as c:
        c.login()
        ml = c.mode_list()
    ml = ml if isinstance(ml, dict) else {}
    act = next((m for m in modes_from_list(ml) if m["active"]), None)
    return ml.get("current_id"), (act or {}).get("name")


def set_offgrid(s: Settings, on: bool, soc: int = 5,
                host: str | None = None) -> dict[str, Any]:
    """Go off-grid / reconnect (1723)."""
    with _client(s, host) as c:
        c.login()
        reply = c.set_offgrid(on, soc)
        return {"ok": reply.get("result") == 0, "result": reply.get("result")}


class NotInstalledError(RuntimeError):
    """Raised when a write targets hardware the gateway does not report."""


def circuits(s: Settings, host: str | None = None,
             override: str = "auto") -> dict[str, Any]:
    """Smart-circuit config (1409) + metering (1411) in ONE aGate session.

    Metering is best-effort: a failed 1411 still yields the config, with electricals
    reported as ``None`` rather than a misleading zero.
    """
    from . import circuits as _circuits, devicedb
    with _client(s, host) as c:
        manifest = c.login()          # SyHdVersion rides along free with every login
        cfg = c.smart_circuits()
        try:
            mtr = c.smart_circuit_meter()
        except (OSError, TransportError, TimeoutError):
            mtr = None
    model = devicedb.describe(manifest)
    view = _circuits.build(cfg, mtr, override=override,
                           expected=model.get("expected_circuits"))
    view["gateway"] = model
    return view


def set_circuit_schedule(s: Settings, circuit: int, windows: list[dict],
                         today: str, host: str | None = None) -> dict[str, Any]:
    """Attempt a smart-circuit schedule write — delegates to the library.

    The protocol recipe and its hardware findings live in
    ``franklinwh_direct_connect_api.client.set_circuit_schedule``; this only turns the bridge's
    two-window editor shape into the firmware's four slots.

    **The aGate discards these on FW V12R02B30D06** (live-tested 2026-09-14, five
    payload shapes, control ruled out the transport). ``discarded`` flags the
    accepted-but-ignored case so ``result: 0`` cannot read as success.
    """
    from . import circuits as _circuits
    if circuit not in range(1, _circuits.MAX_CIRCUITS + 1):
        raise ValueError(f"circuit must be 1..{_circuits.MAX_CIRCUITS}")

    with _client(s, host) as c:
        c.login()
        patch = _circuits.build_schedule_write(c.smart_circuits(), circuit,
                                               windows, today)
        out = c.set_circuit_schedule(circuit, patch[f"Sw{circuit}Time"],
                                     patch[f"Sw{circuit}TimeEn"])
    out["hardware_verified"] = False
    out["hardware_note"] = out.pop(
        "note", "schedule writes are discarded on the observed firmware")
    return out


def set_generator_window(s: Settings, window: int, enabled: bool,
                         start: str | None = None, end: str | None = None,
                         host: str | None = None) -> dict[str, Any]:
    """Set one generator operating window (1901). Hardware-verified 2026-09-14."""
    with _client(s, host) as c:
        c.login()
        return c.set_generator_window(window, enabled, start, end)


def set_generator_exercise(s: Settings, host: str | None = None,
                           **changes: Any) -> dict[str, Any]:
    """Set the generator maintenance/exercise run (1901)."""
    with _client(s, host) as c:
        c.login()
        return c.set_generator_exercise(**changes)


def set_generator_soc(s: Settings, start_below: int, stop_above: int,
                      host: str | None = None) -> dict[str, Any]:
    """Set generator auto start/stop SoC thresholds (1901)."""
    with _client(s, host) as c:
        c.login()
        return c.set_generator_soc(start_below, stop_above)


#: cmdTypes whose WRITE half is destructive or hard to undo. Not blocked — this is a
#: diagnostic console for the gateway's owner — but the caller is told, so "send" is
#: never an accident. Read (``opt:0``) on any of these is harmless.
DANGEROUS_WRITES: dict[int, str] = {
    1721: "device_control — reboot / reset / update. 'reset' is almost certainly a "
          "factory reset and has never been tested.",
    1501: "firmware_deliver — writing pushes a firmware file.",
    1503: "firmware_upgrade — writing triggers an OTA upgrade.",
    1723: "offgrid — islands the house (or reconnects it).",
    1727: "mode_page — opt:3 SWITCHES THE ACTIVE OPERATING MODE.",
    1111: "wifi_config — can move the gateway onto a different network, or off it.",
    1205: "der_comms — SunSpec Modbus / IEEE 2030.5 toggles; hands dispatch to a DERMS.",
    1701: "install_profile grid power-plane — gridSoftLimit/gridHardLimit/gridExportEnable/"
          "isPcsDischgEn. UNVERIFIED local write: may be silently ignored, OR may stop grid "
          "export/discharge. Full-block RMW + read-back verify; test booleans last.",
}


def raw_command(s: Settings, cmd: int, data: dict | None = None,
                host: str | None = None) -> dict[str, Any]:
    """Send ONE arbitrary cmdType and return the request and raw response verbatim.

    The point is fidelity, not convenience: the ``dataArea`` sent and the reply received
    are returned exactly as they went over the wire, with nothing normalised, scaled or
    renamed. That is what makes it usable for protocol work — a decoded view hides
    precisely the detail you are looking for.

    Read-only by default: anything other than ``opt:0`` is a write and is gated by the
    caller. See :data:`DANGEROUS_WRITES` for the codes worth a second look.
    """
    from franklinwh_direct_connect_api import catalog
    import time as _time

    # `data or default` is WRONG here: {} is falsy, so an explicitly empty dataArea
    # silently became the command's read payload — choosing "no opt" in the console
    # actually sent {"opt":1} for 1725. Only a MISSING dataArea may take the default.
    payload = dict(catalog.read_payload(int(cmd)) if data is None else data)
    info = catalog.CATALOG.get(int(cmd))
    is_write = payload.get("opt") != catalog.read_payload(int(cmd)).get("opt")
    t0 = _time.monotonic()
    with _client(s, host) as c:
        c.login()
        reply = c.call(int(cmd), payload)
    elapsed = round((_time.monotonic() - t0) * 1000)

    return {
        "request": {"cmdType": int(cmd), "dataArea": payload},
        "response": reply,
        "elapsed_ms": elapsed,
        "catalog": ({"name": info.name, "description": info.description,
                     "response_cmd": info.response}
                    if info else None),
        # result != 0 means the gateway REFUSED the frame. result == 0 means it parsed
        # it — NOT that a setting was applied; several commands accept and discard.
        "accepted": reply.get("result") == 0,
        # Read vs write is per COMMAND, not "opt == 0": 1725 reads with opt:1.
        "is_write": is_write,
        "warning": DANGEROUS_WRITES.get(int(cmd)) if is_write else None,
    }


def firmware_all(s: Settings, host: str | None = None) -> dict[str, Any]:
    """Gateway firmware (1101 manifest) plus PER-DEVICE firmware (1833), in one session.

    The manifest alone is gateway-level. Several of its fields are arrays with one
    entry per aPower (``FHP_SN``, ``BMS_VER``, ``INV_VER`` …) but nothing labels which
    battery each entry belongs to, and it omits ``ibg_iot`` / ``ibg_local`` / ``pe_ver``
    entirely. 1833 fills both gaps, keyed by device id.
    """
    from franklinwh_direct_connect_api import catalog
    out: dict[str, Any] = {"gateway": {}, "devices": []}
    with _client(s, host) as c:
        manifest = c.login()
        out["gateway"] = {k: manifest.get(k) for k in c.FIRMWARE_FIELDS
                          if k in manifest}
        try:
            modules = c.battery_modules()
            ids = [d.get("id") for d in (modules.get("devMap") or []) if d.get("id")]
        except (OSError, TransportError, TimeoutError):
            ids = [1]
        for dev_id in ids or [1]:
            try:
                out["devices"].append(c.device_firmware(dev_id))
            except (OSError, TransportError, TimeoutError) as e:
                out["devices"].append({"id": dev_id, "error": str(e)})
    return out


def apower_firmware(s: Settings, host: str | None, ids) -> dict[int, str]:
    """Each aPower's own firmware, in ONE session: 1833 ``device_firmware(id)`` ``bms_ver``,
    the value the Battery tab shows as Firmware. id -> version; a unit whose read fails or
    that reports none is left out (unknown, never a guess). Read rarely by the poller
    (APOWER_FW_EVERY_S), for each aPower's Home Assistant device."""
    out: dict[int, str] = {}
    with _client(s, host) as c:
        c.login()
        for dev_id in ids:
            try:
                ver = (c.device_firmware(dev_id) or {}).get("bms_ver")
            except Exception:  # noqa: BLE001 — one unit's failed read must not hide the others
                continue
            if isinstance(ver, str) and ver.strip():
                out[dev_id] = ver.strip()
    return out


def device_model(s: Settings, host: str | None = None) -> dict[str, Any]:
    """Identify the gateway from the 1101 login manifest (``SyHdVersion``)."""
    from . import devicedb
    with _client(s, host) as c:
        return devicedb.describe(c.login())


def solar(s: Settings, host: str | None = None) -> dict[str, Any]:
    """Solar config (1903) + live flow (1301) in ONE aGate session.

    Live flow is best-effort: a failed 1301 still yields the config, with live
    power reported as ``None`` rather than a misleading zero.
    """
    from . import solar as _solar
    with _client(s, host) as c:
        c.login()
        cfg = c.solar_pv()
        try:
            flow = c.power_flow()
        except (OSError, TransportError, TimeoutError):
            flow = None
        try:
            run = c.ibg_run_status()      # 1707 carries the per-relay states
        except (OSError, TransportError, TimeoutError):
            run = None
    return _solar.build(cfg, flow, run)


def generator(s: Settings, host: str | None = None) -> dict[str, Any]:
    """Generator config + state (1901) in ONE aGate session."""
    from . import generator as _gen
    with _client(s, host) as c:
        c.login()
        return _gen.build(c.generator())


def set_smart_circuit(s: Settings, circuit: int, on: bool,
                      host: str | None = None) -> dict[str, Any]:
    """Turn a smart circuit on/off (1409 full-block RMW) in ONE aGate session. Returns the
    library's read-back-verified dict ({ok, result, before, after, confirmed, ...}); ``ok``
    is True only when the re-read confirms. NOT yet hardware-verified — the read-back is the
    safety net."""
    with _client(s, host) as c:
        c.login()
        return c.set_smart_circuit(circuit, on)


#: The 1701 install_profile fields that make up the grid import/export power plane.
#: -1 = unlimited (kwRatePower/gridSoftLimit/gridHardLimit); the two *Enable fields are 0/1.
GRID_LIMIT_WRITABLE = frozenset(
    {"kwRatePower", "gridSoftLimit", "gridHardLimit", "gridExportEnable", "isPcsDischgEn"})


def set_grid_limits(s: Settings, changes: dict[str, Any], host: str | None = None,
                    dry_run: bool = False) -> dict[str, Any]:
    """Write the 1701 grid power-plane limits by full-block read-modify-write, in ONE aGate
    session, with a self-verifying read-back.

    **This is an UNVERIFIED write path.** No one has proven the aGate applies a local 1701
    write — on this firmware a command can be ACKed (``result:0``) and silently ignored (as
    reserved SoC is). The re-read is the ONLY safety net: ``ok`` is True only when every
    changed field reads back as asked. ``gridExportEnable``/``isPcsDischgEn`` can stop grid
    export/discharge entirely, so the caller gates this behind an explicit confirm and the
    UI tests those booleans last.

    ``dry_run`` reads the block and returns the EXACT frame that WOULD be sent, without
    sending. Returns ``{ok, result, reason, requested, before, after, confirmed, mismatched,
    frame}`` (or ``{dry_run, frame, before, requested}``).
    """
    unknown = set(changes) - GRID_LIMIT_WRITABLE
    if unknown:
        raise ValueError(f"not writable on 1701 grid plane: {sorted(unknown)}")
    if not changes:
        raise ValueError("no grid-limit fields to change")
    with _client(s, host) as c:
        c.login()
        prior = c.install_profile()
        block = {k: v for k, v in prior.items() if k not in ("opt", "result", "reason")}
        before = {k: prior.get(k) for k in changes}
        block.update(changes)
        block["opt"] = 1
        frame = {"cmdType": int(1701), "dataArea": block}
        if dry_run:
            return {"dry_run": True, "frame": frame, "before": before,
                    "requested": dict(changes)}
        reply = c.call(1701, block)
        post = c.install_profile()
        after = {k: post.get(k) for k in changes}
        mismatched = {k: {"requested": v, "actual": after.get(k)}
                      for k, v in changes.items() if after.get(k) != v}
        return {
            "ok": bool(reply.get("result") in (0, None) and not mismatched),
            "result": reply.get("result"),
            "reason": reply.get("reason"),
            "requested": dict(changes),
            "before": before,
            "after": after,
            "confirmed": not mismatched,
            "mismatched": mismatched,
            "frame": frame,
        }


def battery(s: Settings, host: str | None = None, dev_id: int = 1) -> dict[str, Any]:
    """Full BMS view in ONE aGate session: per-cell telemetry + electrical + states.

    Combines 1705 (cells), 1703 (grid/DC bus), 1835 (states), 1833 (serials/firmware)
    and 1105 (unit list). Hitting the four /api/cmd/* endpoints separately would open
    four sessions against a device that is slow and on flaky wifi; this opens one.

    Each block is best-effort — a failed sub-read yields ``None`` for that block with
    the reason recorded, rather than failing the whole view. Partial telemetry beats
    none when the link is marginal.
    """
    out: dict[str, Any] = {"id": dev_id, "ok": False, "error": None}
    blocks = {}
    try:
        with _client(s, host) as c:
            c.login()
            for key, fn in (("cells", lambda: c.battery_cells(dev_id)),
                            ("electrical", lambda: c.power_electronics(dev_id)),
                            ("states", lambda: c.device_states(dev_id)),
                            ("firmware", lambda: c.device_firmware(dev_id)),
                            ("units", c.device_check)):
                try:
                    blocks[key] = fn()
                except Exception as e:  # noqa: BLE001 — partial view beats none
                    blocks[key] = None
                    blocks.setdefault("errors", {})[key] = str(e)
            st = blocks.get("states") or {}
            if st:
                # Decode the state codes rather than showing bare integers — the
                # enums match franklinwh_cloud.const.states exactly.
                from franklinwh_direct_connect_api import catalog as _cat
                st["bmsState_desc"] = _cat.bms_state_desc(st.get("bmsState"))
                st["peState_desc"] = _cat.pcs_state_desc(st.get("peState"))
            # DCDCStatus (from 1703 electrical) is the charge-state field. Live-verified
            # on this firmware against bmsState + current direction: 4=Standby, 6=Charging,
            # 7=Discharging — matches franklinwh_cloud.const.DCDC_STATE. runMode /
            # inverterStatus stay RAW: they held steady at 8 through standby/charge/
            # discharge, so they are NOT charge states and their domain is unproven.
            el = blocks.get("electrical") or {}
            if el and el.get("DCDCStatus") is not None:
                from franklinwh_direct_connect_api import catalog as _cat2
                el["DCDCStatus_desc"] = _cat2.DCDC_STATE.get(el.get("DCDCStatus"))
        out["ok"] = blocks.get("cells") is not None
    except (TransportError, OSError, TimeoutError, ValueError) as e:
        out["error"] = str(e)
    out.update(blocks)
    return out


def _tou_tiers_from_power_flow(pf: dict) -> dict:
    """The 1301 tariff-tier accumulator arrays, if present.

    Running daily totals (they reset at midnight) for sharp/peak/flat/valley.
    Whichever grew between two samples is the tier the device treated as active,
    which is the only way to observe when the tariff boundary moves — the gateway
    keeps only end-of-day totals, so unrecorded days cannot be recovered.
    """
    return {k: pf[k] for k in ("sharp", "peak", "flat", "valley")
            if isinstance(pf.get(k), list)}


def _battery_from_power_flow(pf: dict[str, Any] | None,
                             manifest: dict[str, Any] | None = None) -> dict[str, Any]:
    """Extract a battery summary block from a single ``power_flow`` (1301) payload — SoC,
    run status (+ label), ambient temp, module count and per-module rows. Pure + None-safe:
    missing/empty per-module arrays (``fhpSn``/``fhpSoc``/``fhpPower``) yield an empty
    ``modules`` list, never an error. NO device round-trip — the caller already has ``pf``.
    When 1301 carries no count, the login ``manifest``'s aPower serial list (``FHP_SN``)
    gives it (#703)."""
    pf = pf or {}
    sns = pf.get("fhpSn") or []
    socs = pf.get("fhpSoc") or []
    powers = pf.get("fhpPower") or []
    modules = []
    for i, sn in enumerate(sns):
        modules.append({
            "sn": sn,
            "soc": socs[i] if i < len(socs) else None,
            "power_kw": powers[i] if i < len(powers) else None,
        })
    fhp = (manifest or {}).get("FHP_SN")
    count = pf.get("devNum") or len(sns) or (len(fhp) if isinstance(fhp, list) else 0) or None
    rs = pf.get("run_status")
    return {
        "soc": pf.get("soc"),
        "run_status": rs,
        "run_status_desc": catalog.run_status_desc(rs) if rs is not None else None,
        "t_amb": pf.get("t_amb"),
        "count": count,
        "modules": modules,
    }


def _energy_today_from_power_flow(pf: dict[str, Any] | None) -> dict[str, Any]:
    """Extract today's kWh totals from a single ``power_flow`` (1301) payload. Pure,
    None-safe, rounded to 2 dp. Missing keys → None (the emulator omits these)."""
    pf = pf or {}

    def _kwh(key: str) -> float | None:
        v = pf.get(key)
        return round(v, 2) if isinstance(v, (int, float)) else None

    return {
        "solar": _kwh("kwh_sun"),
        "grid_in": _kwh("kwh_uti_in"),
        "grid_out": _kwh("kwh_uti_out"),
        "charged": _kwh("kwh_fhp_chg"),
        "discharged": _kwh("kwh_fhp_di"),
        "home": _kwh("kwh_load"),
        "generator": _kwh("kwh_gen"),
    }


def _probe_modbus(host: str, *, mock: bool = False) -> bool | None:
    """Was the gateway's :502 reachable at the Modbus client's last REAL connection?

    This opens no socket (#221). The Modbus TCP Server (aGate :502) serves one client
    at a time, and probing it on every poll made this bridge a second client every 30 s
    beside the Modbus Bridge. The answer comes from the last force, release, ratings
    read, availability check or user-started test instead.

    Three states, not two: True reachable, False tried and refused, None not measured
    (Modbus client off here, a mock with no Modbus, or no connection made yet). The
    distinction matters — the same rule the link history uses for a leg nobody measured.
    """
    last = _modbus_last(host, mock=mock)
    return None if last is None else bool(last.get("reachable"))


def _modbus_last(host: str, *, mock: bool = False) -> dict | None:
    """The Modbus client's last real result for ``host``, or None (see _probe_modbus)."""
    if mock:
        return None
    try:
        from . import battery_control
        if not battery_control.is_enabled() or battery_control.is_mock_target(host):
            return None
        return battery_control.last_result(host)
    except Exception:  # noqa: BLE001 — never fail a poll over the probe
        return None


def modbus_502_state(ok: bool | None, at: float | None, *, link_up: bool,
                     up_since: float | None) -> str | None:
    """What the diagram may say about :502, given only the last REAL result (#617).

    The bridge never probes :502 (#221), so a success from before an outage would
    otherwise keep the line green while the aGate is unreachable. ``up_since`` is when
    the aGate's LAN link (:9000) last came up — the end of its last recorded outage.

    None not measured; "up" a success since the link came up, with the link up now;
    "down" the last attempt failed (since the link came up); "unknown" anything older,
    or a success while the link is down.
    """
    if ok is None:
        return None
    stale = up_since is not None and (at is None or float(at) < float(up_since))
    if stale:
        return "unknown"
    if ok:
        return "up" if link_up else "unknown"
    return "down"


#: Off-grid run_status codes. Kept because the enum IS right — what is wrong is the
#: assumption that 1301 emits them. On V12R02B30D06 it does not; see #45.
OFF_GRID_RUN_STATUS = (5, 6, 7)


def _agate_starting(p: dict) -> bool:
    """An all-zero 1301 frame: the aGate's EMS still starting after a reboot (#288).

    Seen on HA Live 2026-10-21, a minute after a reboot: soc 0, every power flow 0,
    run_status 0 and main_sw [0,0,0] — while the aPower itself reported 99% and the grid
    voltage was present. Read literally it says "off-grid, battery empty". It is neither:
    it is no reading yet."""
    keys = ("soc", "grid_w", "solar_w", "battery_w", "load_w")
    vals = [p.get(k) for k in keys]
    return (all(v is not None for v in vals) and all(float(v) == 0 for v in vals)
            and p.get("run_status") in (0, None))


#: 1301 values a start-up frame reports as 0 that are not readings (#309).
_STARTING_BLANK_POWER = ("soc", "grid_w", "solar_w", "battery_w", "load_w", "generator_w",
                         "run_status_desc", "kwh_sun", "kwh_load", "kwh_uti_in",
                         "kwh_uti_out", "kwh_fhp_chg", "kwh_fhp_di", "kwh_gen")


def _blank_starting_frame(out: dict[str, Any]) -> None:
    """Blank every value an all-zero start-up frame carries (#309).

    Seen on HA Live 2026-10-23 after a Wi-Fi outage: for two minutes after the reconnect
    1301 read 0 for SoC and every flow, and the dashboard and history showed 0 W. None is
    "no reading", which the UI shows as "--" and the history does not record. The
    per-aPower values come from the same read but were real (91 %, 180-198 W), so they
    are kept."""
    p = out.get("power") or {}
    for k in _STARTING_BLANK_POWER:
        if k in p:
            p[k] = None
    b = out.get("battery")
    if isinstance(b, dict):
        for k in ("soc", "t_amb", "run_status_desc"):
            if k in b:
                b[k] = None
    if isinstance(out.get("energy_today"), dict):
        out["energy_today"] = {k: None for k in out["energy_today"]}
    if "tou_tiers" in out:
        out["tou_tiers"] = None


def _apply_off_grid(out: dict[str, Any]) -> None:
    """Decide off-grid from EVERY signal, and record which ones fired.

    docs/OFFGRID_DESIGN.md §2 called for exactly this and only the run_status disjunct was
    implemented — the one that does not work. Measured during a real island on 2026-10-15
    (aGate X-01-AU, V12R02B30D06): offgridState 1, main_sw [0,0,1], mainRelay1/2Status 0,
    dspRunstatus 5 — while 1301 run_status read 0 and 1709 gridRelayOpen read 0.

    So: `offgridState` is primary, the main relays corroborate, and `run_status` is kept as
    a disjunct because the enum is real even though this firmware does not use it.
    `gridRelayOpen` is deliberately absent — it read 0 throughout a real island, so it is
    not evidence of anything.

    Disagreement is preserved rather than averaged into one boolean, because WHICH signal
    fired is the diagnostic.
    """
    p = out.get("power") or {}
    sig: dict[str, Any] = {}

    st = p.get("offgrid_state")
    if st is not None:
        sig["offgrid_state"] = bool(int(st) == 1)

    rs = p.get("run_status")
    if rs is not None:
        sig["run_status"] = bool(rs in OFF_GRID_RUN_STATUS)

    dsp = p.get("dsp_run_status")
    if dsp is not None:
        sig["dsp_run_status"] = bool(dsp in OFF_GRID_RUN_STATUS)

    sw = p.get("main_sw")
    if isinstance(sw, (list, tuple)) and sw:
        sig["grid_relay"] = bool(int(sw[0]) == 0)          # 0 = open = islanded

    relays = out.get("relays") or {}
    m1, m2 = relays.get("mainRelay1Status"), relays.get("mainRelay2Status")
    if m1 is not None and m2 is not None:
        sig["main_relays"] = bool(int(m1) == 0 and int(m2) == 0)

    if sig:
        # 1723 offgridState decides when it was read: it was the one signal that was simply
        # correct during the real island. The relays and the run statuses CORROBORATE —
        # on their own an all-zero start-up frame reads as "relays open" (#288, 2026-10-21).
        if "offgrid_state" in sig:
            p["off_grid"] = sig["offgrid_state"]
        else:
            p["off_grid"] = bool(sig.get("run_status") or sig.get("dsp_run_status")
                                 or (sig.get("grid_relay") and sig.get("main_relays")))
        if _agate_starting(p):
            # No evidence either way: not off-grid, and not a 0% battery.
            p["off_grid"] = False
            p["agate_starting"] = True
            _blank_starting_frame(out)
        p["off_grid_signals"] = sig
        p["off_grid_disagreement"] = bool(any(sig.values()) and not all(sig.values()))
        p["off_grid_kind"] = _off_grid_kind(p)
        gp = grid_present(p)
        if gp is not None:
            p["grid_present"] = gp


def _off_grid_kind(p: dict) -> str | None:
    """'simulated' (someone asked for this) vs 'outage' (the grid went away), or None.

    docs/OFFGRID_DESIGN.md §3: there is no reason code, but there is a field PAIR whose
    divergence is the answer. ``offgridSet`` is what was REQUESTED, ``offgridState`` is what
    IS. Islanded with a request is a deliberate test; islanded WITHOUT one is a real outage,
    and the two warrant very different words on screen.

    §3 was written as a hypothesis because both flags read 0 on a grid-connected system and
    nothing had been measured. The 2026-10-15 island confirms the requested case: offgridSet
    1 with offgridState 1 throughout a deliberate test, returning to offgridSet 0 on the
    write. The OUTAGE row (0, 1) remains unconfirmed — it needs the grid to actually fail,
    which is not something to arrange — so 'outage' is reported but should be read as "not a
    request we know about" rather than as a positively identified outage.
    """
    if not p.get("off_grid"):
        return None
    req = p.get("offgrid_requested")
    if req is None:
        return None          # 1723 unread — say nothing rather than guess which it is
    return "simulated" if int(req) == 1 else "outage"


#: Below this, a grid leg is not carrying utility voltage. Well under any nominal leg
#: (120 V split or 230 V single) and well above sensor noise on a dead line.
GRID_LEG_DEAD_V = 40.0


def grid_present(p: dict) -> bool | None:
    """Is utility voltage present on the grid side of the main relay? None = not measured.

    Measured during the 2026-10-15 requested island: both legs held ~120 V with ~0 A for
    two hours while the relay was open. The utility was present; we were not connected to
    it.

    Reported, not interpreted. Whether a real outage reads differently here has not been
    measured.
    """
    legs = p.get("grid_leg_v")
    if not legs:
        return None
    return any(float(v) >= GRID_LEG_DEAD_V for v in legs)


def _refusal(reply: Any) -> str | None:
    """"result N, reason M" when the aGate answered with a refusal, else None (#426).
    The library returns read replies unchecked, so a refusal looks like a reply with
    every value missing."""
    if not isinstance(reply, dict) or reply.get("result") in (0, None):
        return None
    return f"result {reply.get('result')}, reason {reply.get('reason')}"


def _apower_reads(c) -> list[dict[str, Any]]:
    """Each aPower's SoC, state of health, current and BMS state, with the Battery tab's
    reads (1705 battery_cells, 1835 device_states), for the System view (#703). The current
    is its size; the BMS state says which way. A read that fails leaves its values None."""
    from franklinwh_direct_connect_api import catalog as _cat
    out = []
    # Each aPower's serial (1105 devMap[].devSN), for its own Home Assistant device.
    serials: dict[int, str] = {}
    try:
        for d in (c.device_check() or {}).get("devMap") or []:
            if isinstance(d, dict) and isinstance(d.get("id"), int) and d.get("devSN"):
                serials[d["id"]] = str(d["devSN"])
    except Exception:  # noqa: BLE001 — the serial is a label; its absence is the fallback
        pass
    for dev_id in c.device_ids():
        u: dict[str, Any] = {"id": dev_id, "serial": serials.get(dev_id), "soc_pct": None,
                             "soh_pct": None, "current_a": None, "status": None,
                             "voltage_v": None, "temp_max_c": None, "temp_min_c": None}
        try:
            cells = c.battery_cells(dev_id) or {}
            for key, src in (("soc_pct", "batSoc"), ("soh_pct", "batSoh"), ("current_a", "currGrp"),
                             ("voltage_v", "batTotalVolt")):
                v = cells.get(src)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    u[key] = abs(float(v)) if key == "current_a" else float(v)
            # The hottest and coolest cell of the per-cell batTemp[] (degC), for HA (#1030).
            temps = [float(t) for t in (cells.get("batTemp") or [])
                     if isinstance(t, (int, float)) and not isinstance(t, bool)]
            if temps:
                u["temp_max_c"], u["temp_min_c"] = max(temps), min(temps)
        except (OSError, TransportError, TimeoutError, ValueError):
            pass
        try:
            code = (c.device_states(dev_id) or {}).get("bmsState")
            if isinstance(code, int) and not isinstance(code, bool):
                u["status"] = _cat.bms_state_desc(code)
        except (OSError, TransportError, TimeoutError, ValueError):
            pass
        out.append(u)
    return out


def device_extras(c, s: Settings, manifest: dict | None, cfg: dict | None) -> dict[str, Any]:
    """Smart-circuit and V2L metering (1411) and the generator (1901), for the scheduler
    (#698), and each aPower (#703), on an open session. Best-effort: a read that fails is
    None, never raised."""
    from . import circuits as _circuits, devicedb, generator as _gen
    out: dict[str, Any] = {"meter": None, "carsw": None, "circuit_count": None,
                           "generator": None, "apowers": None}
    try:
        mtr = c.smart_circuit_meter() or {}
    except (OSError, TransportError, TimeoutError, ValueError):
        mtr = None
    if mtr is not None:
        out["meter"] = {n: _circuits.meter(mtr, n) for n in (1, 2, 3)}
        out["carsw"] = _circuits.carsw(mtr, cfg)
        if cfg is not None:
            out["circuit_count"] = _circuits.build(
                cfg, mtr, override=getattr(s, "smart_circuit_count", "auto"),
                expected=devicedb.describe(manifest or {}).get("expected_circuits"))["count"]
    try:
        out["generator"] = _gen.build(c.generator() or {})
    except (OSError, TransportError, TimeoutError, ValueError):
        pass
    try:
        out["apowers"] = _apower_reads(c)
    except Exception:  # noqa: BLE001 — the unit list is extra; it must never fail the poll
        pass
    return out


#: The FranklinWH app's order of the modes, by 1726 ``scheduling_type`` (TOU=1, Self=2,
#: Backup=3). Gateways send the list in their own order; the emulator's differs.
APP_MODE_ORDER = (1, 2, 3)


def modes_from_list(ml: dict) -> list[dict]:
    """The dashboard's modes from a 1726 ``mode_list`` reply, in the app's order."""
    cur = ml.get("current_id")
    modes = []
    for m in ml.get("list", []):
        label = catalog.mode_label(m)          # canonical, e.g. "Time-of-Use"
        raw = m.get("name", "")                # site tariff, e.g. "Ausgrid EA11 TOU"
        modes.append({
            "name": label,
            "tariff": raw if raw and raw != label else None,
            "reserved_soc": m.get("reserved_soc"),
            "workmode": m.get("scheduling_type"),
            "active": m.get("id") == cur,
        })
    rank = {w: i for i, w in enumerate(APP_MODE_ORDER)}
    return sorted(modes, key=lambda m: rank.get(m["workmode"], len(rank)))


class _StopAtFirstFailure:
    """The poll's session stops at its first connection failure (#1097 B6).

    A best-effort read that fails is caught and the poll goes on, but each later read on
    the same session used to pay the full connect-and-retry cycle again against an aGate
    that had just stopped answering. After a timeout, a refused or dropped socket or any
    other TransportError, every later call raises at once, sends nothing, and lands in the
    same ``except`` the caller already has. An empty reply or an error frame is the aGate
    answering, so the session goes on.
    """

    def __init__(self, c):
        self._c, self.failed = c, None

    def __getattr__(self, name):
        v = getattr(self._c, name)
        if not callable(v):
            return v

        def call(*a, **k):
            if self.failed is not None:
                raise TransportError(f"{name} not sent: this session already failed "
                                     f"({self.failed})")
            try:
                return v(*a, **k)
            except (EmptyReply, GatewayRejected):
                raise
            except (TransportError, OSError) as e:      # TimeoutError is an OSError
                self.failed = e
                raise
        return call


def summary(s: Settings, host: str | None = None, *, mock: bool = False,
            extras: bool = False) -> dict[str, Any]:
    """Everything the dashboard needs in ONE aGate session (one login) — efficient on the
    flaky local link vs. five separate connect/login round-trips. Reads ``host`` when given
    (multi-gateway); the caller (poller) stores serial/firmware/caches on its gateway — this
    function no longer mutates global state."""
    host = _need_host(host)
    out: dict[str, Any] = {
        "host": host, "ok": False, "latency_ms": None,
        "configured_host": s.fwh_host,
        "mqtt_enabled": s.mqtt_enabled, "read_only": s.read_only,
        "writes_enabled": writes_enabled(s),
    }
    if not host:
        # No gateway set up yet (#265): nothing to read, so don't try — an empty host only
        # produced "Name does not resolve" warnings on every page load of a fresh install.
        out["error"] = "no gateway configured"
        return out
    _ph, _pp = _split_hostport(host, s.fwh_port)
    # How many TCP connections this call made. Today it is always 1: `with _client(...)`
    # opens a fresh socket and logs in, every time. Reported by the code that actually
    # does the connecting rather than assumed by the caller, so when a held session
    # lands here this becomes 0 for a reused socket WITHOUT touching the telemetry.
    #
    # Reporting 0 while the truth is 1 would be exactly the misleading-diagnostic
    # failure the rest of this bridge keeps running into.
    out["connects"] = 0
    out["ping"] = discover.ping(_ph, timeout=1.0)
    # :502 is NOT probed here (#221). This used to be a real TCP connect, up to three,
    # on every poll: a second client on the single-client Modbus TCP Server (aGate :502)
    # every 30 s. It now reports the Modbus client's last real connection.
    #
    # None when the Modbus client is off, for mocks, or before any connection — "not
    # measured", which is NOT the same as False ("tried and failed") and must not be
    # rendered as "not reachable".
    _mb = _modbus_last(_ph, mock=mock)
    out["modbus_502"] = None if _mb is None else bool(_mb.get("reachable"))
    # When that result was measured, and by what, so nobody reads it as live (#221).
    out["modbus_502_at"] = None if _mb is None else _mb.get("ts")
    out["modbus_502_source"] = None if _mb is None else _mb.get("source")
    try:
        with _client(s, host) as _c:
            c = _StopAtFirstFailure(_c)
            t0 = time.time()
            manifest = c.login()
            out["connects"] = 1          # a fresh socket AND a fresh login, every poll
            out["latency_ms"] = round((time.time() - t0) * 1000, 1)
            # A refused login or power-flow read is a failed poll (#426): it used to be
            # ok with every value blank, so the gateway looked healthy and nothing logged.
            refused = _refusal(manifest)
            if refused:
                out["error"] = f"aGate refused the login (1101): {refused}"
                return out
            pf = c.power_flow()
            refused = _refusal(pf)
            if refused:
                out["error"] = f"aGate refused the power-flow read (1301): {refused}"
                return out
            out["ok"] = True
            out["power"] = {
                "soc": pf.get("soc"), "grid_w": pf.get("p_uti"), "solar_w": pf.get("p_sun"),
                "battery_w": pf.get("p_fhp"), "load_w": pf.get("p_load"),
                # Daily kWh counters (aGate resets at local midnight) — actual-vs-forecast + flow split
                "kwh_sun": pf.get("kwh_sun"), "kwh_load": pf.get("kwh_load"),
                "kwh_uti_in": pf.get("kwh_uti_in"), "kwh_uti_out": pf.get("kwh_uti_out"),
                "kwh_fhp_chg": pf.get("kwh_fhp_chg"), "kwh_fhp_di": pf.get("kwh_fhp_di"),
                "kwh_gen": pf.get("kwh_gen"),
                # The mode comes from 1726 mode_list, set below. Never the 1301
                # name: for TOU that is the site's plan ("Solar & Battery Plan"),
                # not a mode, and showing it made the mode label flap (2026-12-06).
                "generator_w": pf.get("p_gen"), "mode": None,
                "run_status": pf.get("run_status"),
                "run_status_desc": (catalog.run_status_desc(pf.get("run_status"))
                                    if pf.get("run_status") is not None else None),
                # Islanded. Provisional: 1301 alone cannot tell — on V12R02B30D06 it
                # never emits 5/6/7 while islanded (#45). _apply_off_grid() overwrites
                # this from every signal once 1707 and 1723 have been read in this same
                # session. Kept non-None here so a failed later read degrades to the old
                # behaviour rather than to nothing.
                "off_grid": pf.get("run_status") in OFF_GRID_RUN_STATUS,
                # The three main switches: grid, generator, solar. 0 = open. main_sw[0]
                # is physical corroboration of islanding, where 1709 gridRelayOpen is not.
                "main_sw": pf.get("main_sw"),
                # 8 = a FranklinWH remote-support session is active on this gateway.
                # Someone outside the household can see and change things, so it is
                # surfaced rather than left as an unexplained number.
                "debug": pf.get("run_status") == DEBUG_RUN_STATUS,
                # NB: `vpp` is NOT derived from run_status. That was a long-standing
                # defect — 1301 run_status never carries 9, it reports the battery's
                # direction and keeps doing so under VPP. The real source is the 1707
                # programme id, set further down. See docs/RUN_STATUS_AND_MODE.md.
            }
            # Richer, dashboard-parity blocks from the SAME power_flow read (no extra
            # device round-trip). power stays unchanged for back-compat.
            out["battery"] = _battery_from_power_flow(pf, manifest)
            out["energy_today"] = _energy_today_from_power_flow(pf)
            # Tariff-tier accumulators, from the SAME read. Kept out of "power"
            # (and therefore out of the MQTT state payload) — they exist to be
            # persisted for later analysis, not published every poll.
            out["tou_tiers"] = _tou_tiers_from_power_flow(pf)
            cur, modes, active, age = _read_mode_list(c, host)
            out["mode"] = {"current_id": cur, "modes": modes,
                           "read_age_s": None if age is None else round(age)}
            # canonical name of the active mode for the power card
            if active:
                out["power"]["mode"] = active["name"]
                out["power"]["tariff"] = active["tariff"]
            dc = _der_cached(host)
            if dc is None:
                try:
                    d = c.der_comms()
                    dc = {"sunsMdEn": d.get("sunsMdEn"), "sep2": d.get("enable")}
                    _der_cache[host] = (_der_now(), dc)
                except (OSError, TransportError, TimeoutError):
                    dc = None
            if dc is not None:
                out["der_comms"] = dict(dc)
            # Smart-circuit on/off state (1409), in the SAME session, for the Home Assistant
            # switches, which had no state source and always read "unknown" (C1,
            # docs/MQTT_CONTROLS_PLAN.md). Same reading the Smart Circuits tab uses
            # (circuits.build: Sw{n}Mode == 1). Best-effort: a failed read leaves the
            # switches as they were rather than failing the poll.
            sw = None
            try:
                sw = c.smart_circuits() or {}
                out["circuits_on"] = {n: sw.get(f"Sw{n}Mode") == 1
                                      for n in (1, 2, 3) if f"Sw{n}Mode" in sw}
                # and the names saved on the aGate (the app's), for the System view
                out["circuit_names"] = {n: str(sw.get(f"Sw{n}Name") or "").strip()
                                        for n in out["circuits_on"]}
                # the gateway model's circuit count, for the scheduler picker (#698)
                from . import devicedb as _ddb
                out["circuits_expected"] = _ddb.describe(manifest).get("expected_circuits")
                # the V2L car switch's enable flag rides in the same block (#698)
                if "CarSwConsSupEnable" in sw:
                    out["carsw_enabled"] = bool(sw.get("CarSwConsSupEnable"))
            except (OSError, TransportError, TimeoutError):
                pass
            # Metering and the generator for the scheduler, when the poller asks (every
            # 60 s), in the SAME session (#698). Never fails the poll.
            if extras:
                out["device_extras"] = device_extras(c, s, manifest, sw)
            # Grid voltage + frequency, inside the SAME session — one extra read, no
            # extra login. `gridLineVol` is the SERVICE voltage in tenths (2409 ->
            # 240.9 V): one reading of the thing itself, not gridVol1 + gridVol2,
            # which on a single-phase service are halves of nothing
            # (DEF-GRID-VOLTAGE-LEGS-AU). Optional: a gateway that cannot answer
            # records nothing rather than a guess.
            # NB: the client exposes each frame as a METHOD (c.ibg_run_status()),
            # there is no generic c.read(). Catching AttributeError here would hide
            # that kind of mistake entirely — which it did, silently, on the first
            # attempt: the column stayed NULL and nothing said why.
            try:
                run = c.ibg_run_status() or {}
                # ibgRunStatus is the LOCAL equivalent of the cloud's tou_mode: a
                # programme id, where 9 means VPP. It is NOT a RUN_STATUS key — normal
                # programmes use large arbitrary ids (85232 here; the cloud cookbook's
                # example is 29287). Test == 9 and nothing else; != 9 does not mean
                # "no programme". See docs/RUN_STATUS_AND_MODE.md.
                prog = run.get("ibgRunStatus")
                if prog is not None:
                    out["power"]["programme_id"] = prog
                    out["power"]["vpp"] = (int(prog) == VPP_PROGRAMME_ID)
                lv = run.get("gridLineVol")
                if lv not in (None, ""):
                    out["power"]["grid_voltage_v"] = round(float(lv) / 10.0, 1)
                fz = run.get("gridFreq")
                if fz not in (None, ""):
                    out["power"]["grid_freq_hz"] = round(float(fz), 2)
                # dspRunstatus is a SECOND run-status register and it is not the same
                # value as 1301's. During the 2026-10-15 island it read 5 (Off-Grid
                # Standby) while 1301 run_status read 0 (Standby) — the correct answer,
                # from a register docs/OFFGRID_DESIGN.md §2 did not list. Recorded as its
                # own field; the two are never merged.
                dsp = run.get("dspRunstatus")
                if dsp is not None:
                    out["power"]["dsp_run_status"] = dsp
                    out["power"]["dsp_run_status_desc"] = catalog.run_status_desc(dsp)
                # Grid-side voltage, measured on the UTILITY side of the main relay. In a
                # requested island this stays at nominal with ~0 current — the grid is
                # there, we are simply not connected to it. In a real outage it should
                # collapse. That makes it an independent check on "simulated vs outage",
                # from physics rather than from a request flag.
                gv = [run.get("gridVol1"), run.get("gridVol2")]
                if any(v is not None for v in gv):
                    out["power"]["grid_leg_v"] = [round(float(v), 1) for v in gv
                                                  if v is not None]
                for k in ("mainRelay1Status", "mainRelay2Status", "gridRelay2",
                          "solarRelayStatus", "pvRelay2", "blackStartRelay"):
                    if run.get(k) is not None:
                        out.setdefault("relays", {})[k] = run[k]
            except (OSError, TransportError, TimeoutError, ValueError) as e:
                log.debug("Grid voltage not read this cycle: %s", e)
            # 1723 — the gateway's OWN off-grid state, and the only signal that was
            # simply correct during the 2026-10-15 island (#45). One more cmdType inside
            # the session that is already open, not another connection.
            try:
                og = c.offgrid() or {}
                if og.get("offgridState") is not None:
                    out["power"]["offgrid_state"] = og.get("offgridState")
                    out["power"]["offgrid_requested"] = og.get("offgridSet")
                    out["power"]["offgrid_reconnect_soc"] = og.get("offgridSoc")
            except (OSError, TransportError, TimeoutError) as e:
                log.debug("Off-grid state not read this cycle: %s", e)
            # 1701 grid limits and 1709 relays for Home Assistant (#1030): from the
            # slow-read cache, read in this session only when it has run out.
            out.update(_slow_reads(c, host))
            _apply_off_grid(out)
            out["firmware"] = {k: manifest.get(k)
                               for k in ("IBG_VER", "APP_VER", "protocolVer", "IBG_SN",
                                         "FHP_NUM")
                               if k in manifest}
    except (OSError, TransportError, TimeoutError) as e:
        out["error"] = str(e)
    return out
