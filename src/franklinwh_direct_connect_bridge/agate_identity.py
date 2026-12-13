"""What identifies each aGate, where we and users can collect it (#1189).

The serial (Direct Connect firmware read, ``IBG_SN``) is what identifies an aGate. The
bridge also records how each gateway was found: a scan, its address typed in, or
Home Assistant's discovery, with what Home Assistant saw (the mDNS hostname and service
type). The aGate's mDNS name (``imx6ull14x14evk``) is the NXP board's Yocto default,
observed on one aGate only, so it is evidence to collect, never an identity.

Where it shows:

- the Bridge log, one line per aGate when its poller starts (bridge start, a gateway
  added or restarted): model, firmware, the serial's last 4, how it was found;
- Settings → Support info: model, firmware and how it was found, with what Home
  Assistant saw. Never the serial.

Stored in ``app_config`` under ``gateway_found:<gateway id>`` (no schema change). A
gateway added before 0.5.89 has no record: "not recorded".
"""
from __future__ import annotations

import json
import time
from typing import Any

#: How a gateway was found -> the words the log and Support info use.
FOUND_BY = {
    "scan": "found by a scan",
    "address": "added by its address",
    "ha_discovery": "discovered by Home Assistant",
}
NOT_RECORDED = "how it was found was not recorded"
#: Longest stored text from a discovery (hostname, service type).
_MAX = 80
_KEY = "gateway_found:"


def _clean_discovery(d: Any) -> dict | None:
    """Only the mDNS hostname and service type, as short strings; never an address."""
    if not isinstance(d, dict):
        return None
    out = {k: str(d[k])[:_MAX] for k in ("hostname", "type") if d.get(k)}
    return out or None


def note_found(store, gateway_id: str, found_by: str | None,
               discovery: dict | None = None, *, now: float | None = None) -> dict | None:
    """Record how ``gateway_id`` was found. Unknown ``found_by`` values are not stored."""
    if store is None or not gateway_id or found_by not in FOUND_BY:
        return None
    rec = {"found_by": found_by, "ts": float(now if now is not None else time.time())}
    disc = _clean_discovery(discovery) if found_by == "ha_discovery" else None
    if disc:
        rec["discovery"] = disc
    store.set_config(_KEY + gateway_id, json.dumps(rec))
    return rec


def found(store, gateway_id: str) -> dict | None:
    """The record for ``gateway_id``, or None (added before 0.5.89, or a mock)."""
    if store is None or not gateway_id:
        return None
    raw = store.get_config(_KEY + gateway_id)
    if not raw:
        return None
    try:
        rec = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return rec if isinstance(rec, dict) and rec.get("found_by") in FOUND_BY else None


def found_text(rec: dict | None) -> str:
    return FOUND_BY.get((rec or {}).get("found_by"), NOT_RECORDED)


def log_line(*, model: str | None, firmware: str | None, serial: str | None,
             rec: dict | None) -> str:
    """"aGate identity: aGate X (…), firmware V10R01B04D00, serial …1234, found by a
    scan". The serial's last 4 only: the Bridge log is exported and pasted into issues."""
    tail = f"…{serial[-4:]}" if serial and len(serial) >= 4 else "unknown"
    parts = [f"aGate identity: {model or 'model unknown'}",
             f"firmware {firmware or 'unknown'}", f"serial {tail}", found_text(rec)]
    disc = (rec or {}).get("discovery") or {}
    if disc:
        parts.append("Home Assistant saw " + ", ".join(f"{k} {v}" for k, v in disc.items()))
    return ", ".join(parts)


def support_view(rec: dict | None) -> dict:
    """For Support info: how it was found and what Home Assistant saw. No serial."""
    out: dict = {"found_by": (rec or {}).get("found_by") or None, "found": found_text(rec)}
    if (rec or {}).get("discovery"):
        out["discovery"] = dict(rec["discovery"])
    return out
