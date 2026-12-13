"""Battery dispatch through the FranklinWH extension registers 17022-17027 (#1167).

Control → Modbus extensions. FranklinWH does not document these registers; franklinwh-modbus
measured them on V12R02B60D00 and V12R02B65D00 (``docs/BATTERY_DISPATCH_17000.md``,
``firmware_quirks.json`` behaviour ``disp_battery_dispatch``).

Owner, 2026-12-11: shown for the firmware the library cites "and greater". The floor and the
comparison are the library's (``firmware_quirks.dispatch_support``); the bridge keeps no list.
"""
from __future__ import annotations

import re

#: The backend names ``battery_control.execute`` takes (the library's own).
SUNSPEC = "sunspec"
EXT = "17000"
BACKENDS = (SUNSPEC, EXT)

#: How the extensions path is named to people.
NAME = "Modbus extensions"

_FW = re.compile(r"V\d+R\d+B\d+D\d+", re.I)


def fw_token(firmware: str | None) -> str | None:
    """The ``VxxRxxBxxDxx`` part of an aGate firmware string, or None. IBG_VER carries a
    build suffix ("V12R02B65D00_261113") that the library's parser does not accept."""
    m = _FW.match((firmware or "").strip())
    return m.group(0).upper() if m else None


def firmware_of(gw) -> str | None:
    """The aGate firmware the poller last read for ``gw`` (no I/O)."""
    summ = getattr(gw, "last_summary", None) or {}
    return (summ.get("firmware") or {}).get("IBG_VER") or getattr(gw, "firmware", None)


def support(firmware: str | None) -> dict:
    """``{"supported", "firmware", "floor", "reason"}`` for one aGate firmware. Supported
    means at or above the lowest firmware the library records a measurement for. Unknown or
    unreadable firmware is not supported until it is read."""
    tok = fw_token(firmware)
    try:
        from franklinwh_modbus.firmware_quirks import dispatch_support
        d = dispatch_support(tok)
    except Exception as e:  # noqa: BLE001 — no library, or an older one
        return {"supported": False, "firmware": tok, "floor": None,
                "reason": f"franklinwh-modbus has no dispatch record ({type(e).__name__})"}
    floor = d.get("floor")
    if tok is None:
        return {"supported": False, "firmware": None, "floor": floor,
                "reason": "aGate firmware not read yet"}
    if d.get("at_or_above_floor") is True:
        return {"supported": True, "firmware": tok, "floor": floor, "reason": ""}
    return {"supported": False, "firmware": tok, "floor": floor,
            "reason": f"aGate firmware {tok} is older than {floor}"}


def supported(firmware: str | None) -> bool:
    return bool(support(firmware)["supported"])
