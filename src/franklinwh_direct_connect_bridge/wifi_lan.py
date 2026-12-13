"""Put the aGate back on Wi-Fi over the LAN (#999): Direct Connect, no cloud account.

Everything that decides goes through the library's ``network`` module
(franklinwh-direct-connect-api 0.10.0): ``network_state``, ``scan_wifi`` (1109),
``network_write_preflight`` and ``switch_to_wifi`` (1111 ``opt:1``, then its own
verification, up to 3 minutes). The bridge adds only what the dialog shows: when the check
passed, when the write went, and when the aGate had joined with an address, noted from the
library's own reads as they pass (:class:`_Steps`), plus one attempt per gateway at a time
(``troubleshoot.start``).

Passwords: ``switch_to_wifi(use_stored=True)`` reads the saved password from the aGate
(1111) and sends it straight back. A password typed in Choose another network is passed to
the library in the same way. Either is held in memory for that one call: never stored,
logged, audited, returned or put in an error message (:func:`_scrub`).
"""
from __future__ import annotations

import threading
import time
from typing import Any

from franklinwh_direct_connect_api import network as dcnet

from . import client, troubleshoot

#: The library's verification limit, as the dialog shows it (3:00).
TIMEOUT_S = 180
#: The library's signal floor for a network to choose (franklinwh-cloud's default).
MIN_SIGNAL_PCT = dcnet.DEFAULT_MIN_RSSI

#: The last aGate scan per gateway, in memory only: {"ts", "scan"}.
_scans: dict[str, dict] = {}
_lock = threading.Lock()


def reset() -> None:
    """Test hook."""
    with _lock:
        _scans.clear()
        _names.clear()
        _joining.clear()


def _state_view(st: dict) -> dict:
    """What the UI needs from ``network_state``: no addresses."""
    a = st.get("active") or {}
    return {"active": {"key": a.get("key"), "label": troubleshoot.LABELS.get(a.get("key") or "")},
            "available": list(st.get("available_transports") or []),
            "linked": list(st.get("linked_transports") or [])}


def _pre_view(pre: dict) -> dict:
    return {k: pre.get(k) for k in ("passed", "fallback", "fallbacks", "target_signal_pct",
                                    "reasons")} | {"min_signal_pct": MIN_SIGNAL_PCT}


#: The Wi-Fi network each aGate is set to join (1111 ``wifi_SSID``), from the poller's
#: network read, the Network tab's read and a confirmed join (#1183), and the network a
#: join is under way to: {gateway_id: name}. Names only; never a password.
_names: dict[str, str | None] = {}
_joining: dict[str, str] = {}


def note_name(gateway_id: str, ssid: str | None) -> None:
    """1111 answered: this is the network the aGate is set to join (None: none saved)."""
    with _lock:
        _names[gateway_id] = ssid or None


def note_read(gateway_id: str, ssid: str | None) -> None:
    """A 1111 read outside a join. Ignored while a join is being checked: 1111 already
    names the new network then, before the aGate has joined it."""
    with _lock:
        if gateway_id in _joining:
            return
        _names[gateway_id] = ssid or None


def name(gateway_id: str) -> dict:
    """``{"ssid", "joining"}`` for the top bar and the Network tabs. ``ssid`` is None until
    1111 has been read; ``joining`` is the network a join is being checked for, if any."""
    with _lock:
        return {"ssid": _names.get(gateway_id), "joining": _joining.get(gateway_id)}


def last_scan(gateway_id: str) -> dict | None:
    with _lock:
        return _scans.get(gateway_id)


def saved(s, host: str, gateway_id: str) -> dict:
    """The saved network's name (1111, the password dropped as it is read), the state, and
    whether another link takes over if Wi-Fi fails (the library's check for target Wi-Fi)."""
    with client._client(s, host) as c:
        c.login()
        ssid = (c.wifi_config() or {}).get("wifi_SSID") or None
        st = dcnet.network_state(c)
    note_read(gateway_id, ssid)
    pre = dcnet.network_write_preflight(st, "wifi")
    sc = last_scan(gateway_id)
    scan = None
    if sc:
        seen = next((n for n in sc["scan"]["networks"] if n["ssid"] == ssid), None)
        scan = {"ts": sc["ts"], "saved_signal_pct": seen["signal_pct"] if seen else None}
    return {"ssid": ssid, **_state_view(st), "preflight": _pre_view(pre), "scan": scan}


def saved_ssid(s, host: str) -> str | None:
    """Only the saved network's name, for Troubleshoot's LAN route."""
    with client._client(s, host) as c:
        c.login()
        return (c.wifi_config() or {}).get("wifi_SSID") or None


def scan(s, host: str, gateway_id: str) -> dict:
    """One aGate scan (1109, 12-15 s), kept in memory for the check before a write."""
    with client._client(s, host) as c:
        c.login()
        got = dcnet.scan_wifi(c)
    ts = time.time()
    with _lock:
        _scans[gateway_id] = {"ts": ts, "scan": got}
    return {"ts": ts, "scan_seconds": got.get("scan_seconds"), "networks": got["networks"],
            "warnings": got.get("warnings") or [], "result": got.get("result"),
            "min_signal_pct": MIN_SIGNAL_PCT}


def preflight(s, host: str, gateway_id: str, ssid: str) -> dict | None:
    """The library's check for writing ``ssid``, against the last scan. None: no scan yet."""
    sc = last_scan(gateway_id)
    if sc is None:
        return None
    with client._client(s, host) as c:
        c.login()
        st = dcnet.network_state(c)
    return _pre_view(dcnet.network_write_preflight(st, "wifi", ssid=ssid, scan=sc["scan"]))


class _Steps:
    """The client, passed through unchanged, noting the progress the dialog shows from the
    library's own calls: the 1111 write (sent, or sent with no reply), then the first poll
    where Wi-Fi holds an address and 1111 names the requested network (joined). Only times,
    a flag and the address are kept; the 1111 read's password is passed back untouched."""

    def __init__(self, c, ssid: str, note, gateway_id: str | None = None):
        self._c, self._ssid, self._note, self._gid = c, ssid, note, gateway_id
        self._sent = self._joined = False
        self._ip = None

    def __getattr__(self, name):
        return getattr(self._c, name)

    def call(self, cmd, data=None):
        write = int(cmd) == 1111 and isinstance(data, dict) and data.get("opt") == 1
        if write and self._gid:
            with _lock:
                _joining[self._gid] = self._ssid     # "joining <name>" until it's checked
        try:
            reply = self._c.call(cmd, data)
        except Exception as e:  # noqa: BLE001 — noted, then raised on to the library
            if write:
                self._sent = True
                self._note(sent_ts=time.time(), sent_unconfirmed=True)
            raise e
        if write:
            self._sent = True
            self._note(sent_ts=time.time(), sent_unconfirmed=False)
        return reply

    def network_interfaces(self):
        got = self._c.network_interfaces()
        if self._sent:
            ip = (got or {}).get("wifiStaticIP")
            self._ip = None if ip in dcnet.UNASSIGNED_IPS else ip
        return got

    def wifi_config(self):
        got = self._c.wifi_config()
        if self._sent and not self._joined and self._ip \
                and (got or {}).get("wifi_SSID") == self._ssid:
            self._joined = True
            self._note(joined_ts=time.time(), ip=self._ip)
            if self._gid:
                note_name(self._gid, self._ssid)     # joined, with an address (#1183)
        return got


class _Failed(RuntimeError):
    """The attempt failed; the message has been scrubbed of the password."""


def _scrub(text: str, password: str | None) -> str:
    return text.replace(password, "***") if password else text


def _run(s, host: str, gateway_id: str, ssid: str, password: str | None, scan: dict | None):
    note = lambda **kw: troubleshoot.progress(gateway_id, **kw)  # noqa: E731
    try:
        with client._client(s, host) as c:
            c.login()
            st = dcnet.network_state(c)
            pre = dcnet.network_write_preflight(st, "wifi", ssid=ssid, scan=scan)
            note(checked_ts=time.time(), fallback=pre.get("fallback"), passed=pre["passed"])
            if not pre["passed"]:
                return {"preflight": pre, "write_ack": None,
                        "verification": {"state": "skipped", "reason": "preflight refused"}}
            return dcnet.switch_to_wifi(_Steps(c, ssid, note, gateway_id), ssid, password,
                                        use_stored=password is None, scan=scan,
                                        timeout_s=TIMEOUT_S)
    except ValueError:
        raise                       # the library's own refusal; its message names no secret
    except Exception as e:  # noqa: BLE001 — shown in the dialog, scrubbed first
        raise _Failed(_scrub(f"{type(e).__name__}: {e}", password)) from None
    finally:
        with _lock:
            _joining.pop(gateway_id, None)       # checked: joined, or not


def start(s, host: str, gateway_id: str, ssid: str, password: str | None = None,
          on_done=None, scan: dict | None = None) -> bool:
    """Start one attempt: the saved network (``password`` None) or a chosen one, which
    needs a scan first. ``scan``: the scan to check against (an automatic try's own,
    #999 Phase 2). False while another attempt runs for this gateway."""
    sc = last_scan(gateway_id) if password is not None and scan is None else None
    scan_used = scan if scan is not None else (sc["scan"] if sc else None)
    return troubleshoot.start(
        gateway_id, lambda: _run(s, host, gateway_id, ssid, password, scan_used),
        on_done=on_done, route="lan")


def result_extra(res: dict) -> dict[str, Any]:
    """The address the aGate holds once confirmed, for the result card."""
    after = (res.get("verification") or {}).get("after") or {}
    return {"ip": after.get("ip")}
