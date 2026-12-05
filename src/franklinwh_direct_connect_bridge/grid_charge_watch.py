"""Battery charging from the grid in Self-Consumption, unexplained (#1047).

The local fallback for Storm Hedge, which needs no cloud. On 2026-12-04 (#420), from
23:02, the battery charged at about 5.0 kW with about 5.47 kW imported while the 1726
mode read Self-Consumption; only the FranklinWH app said why. Self-Consumption does not
charge from the grid by itself, so a sustained grid charge there is worth saying, when
nothing the bridge knows of explains it:

* a TOU charge window (the cloud schedule copy's current block is dispatch 8, "aPower
  charges from solar/grid");
* a force this bridge holds (Battery Control, WSet over the Modbus client);
* VPP: the 1707 programme id is 9, which any remote controller sets (vpp_monitor);
* a bridge schedule's active dispatch.

Each poll publishes a fact; the alert monitor opens :data:`CODE` once it has held for
10 minutes and resolves it after 2 minutes without. The message names a likely cause
without asserting it, or says that the cloud reports an active storm when it does.
"""
from __future__ import annotations

import datetime as dt
import logging

from . import alerts

log = logging.getLogger(__name__)

CODE = "GRID_CHARGE_SELF_CONSUMPTION"
#: Both the battery's charge and the grid import must exceed this, in W.
THRESHOLD_W = 1000
#: 1726 scheduling_type of Self-Consumption.
SELF_WORKMODE = 2
#: TOU dispatch ids that charge from the grid (cloud_tou.DISPATCH: 8).
TOU_GRID_CHARGE = frozenset({8})


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _workmode(summ: dict) -> int | None:
    active = next((m for m in (summ.get("mode") or {}).get("modes") or []
                   if m.get("active")), None)
    wm = (active or {}).get("workmode")
    return wm if isinstance(wm, int) else None


def unexplained(summ: dict, *, force: bool = False, scheduled: bool = False,
                tou_charge: bool = False) -> bool | None:
    """True: grid charging in Self-Consumption that nothing explains. None: the poll did
    not read enough to say."""
    if not summ or not summ.get("ok"):
        return None
    p = summ.get("power") or {}
    bw, gw = _num(p.get("battery_w")), _num(p.get("grid_w"))
    wm = _workmode(summ)
    if bw is None or gw is None or wm is None:
        return None
    if wm != SELF_WORKMODE:
        return False
    # Negative battery power is charging; positive grid power is import.
    if not (-bw > THRESHOLD_W and gw > THRESHOLD_W):
        return False
    return not (p.get("vpp") or force or scheduled or tou_charge)


def message(battery_w: float, grid_w: float, storm: bool | None) -> str:
    """The alert's text, in kW as the Dashboard gives them."""
    what = (f"The battery is charging at {abs(battery_w) / 1000:.1f} kW with "
            f"{grid_w / 1000:.2f} kW from the grid in Self-Consumption, and no TOU charge "
            "window, force, VPP or bridge schedule explains it.")
    if storm:
        return what + " The FranklinWH cloud reports an active storm (Storm Hedge)."
    return what + " This is possibly Storm Hedge or a remote command."


def check(gateway_id: str, summ: dict, *, force: bool = False, scheduled: bool = False,
          tou_charge: bool = False, storm: bool | None = None,
          now: float | None = None) -> bool | None:
    """Publish this poll's fact. Nothing is published when the poll could not say, so a
    missed reading neither opens nor resets an episode."""
    bad = unexplained(summ, force=force, scheduled=scheduled, tou_charge=tou_charge)
    if bad is None:
        return None
    detail = ""
    if bad:
        p = summ["power"]
        detail = message(float(p["battery_w"]), float(p["grid_w"]), storm)
    alerts.set_condition(gateway_id, CODE, bad, now=now, detail=detail)
    return bad


def tou_charging(copy: dict | None, now: dt.datetime) -> bool:
    """Whether the FranklinWH TOU schedule copy has a grid-charge block running now."""
    if not copy or not copy.get("schedule"):
        return False
    from . import cloud_tou
    runs = cloud_tou._runs(copy["schedule"], now, days=1)
    cur = next((r for r in runs if r["_s"] <= now < r["_e"]), None)
    return bool(cur and cur.get("dispatch_id") in TOU_GRID_CHARGE)


def explanations(store, gw, host: str | None) -> dict:
    """What the bridge knows that could explain a grid charge on this gateway: its
    force, a schedule's active dispatch and a TOU charge window. Never raises."""
    out = {"force": False, "scheduled": False, "tou_charge": False}
    try:
        from . import battery_control
        out["force"] = bool(host and battery_control.holds_force(host))
    except Exception as e:  # noqa: BLE001
        log.debug("grid charge check: force state not read: %s", e)
    if store is None:
        return out
    try:
        out["scheduled"] = bool(host and store.active_dispatches(host=host))
    except Exception as e:  # noqa: BLE001
        log.debug("grid charge check: dispatches not read: %s", e)
    try:
        from . import cloud_tou, site_time
        out["tou_charge"] = tou_charging(cloud_tou.latest(store, gw.id),
                                         site_time.now_known(host))
    except Exception as e:  # noqa: BLE001
        log.debug("grid charge check: TOU schedule not read: %s", e)
    return out
