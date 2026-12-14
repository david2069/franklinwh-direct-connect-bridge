"""VPP dispatch monitor.

Watches the aGate's WSet/VPP (force) state over Modbus and:
  - logs when a battery dispatch STARTS and STOPS (from ANY source — this bridge,
    the Modbus bridge, the official app / cloud VPP),
  - on startup, if VPP is already active and this bridge did not start it, raises a
    WARNING "VPP-at-boot" event (a dispatch active at startup that this bridge did not start —
    because the aGate's hardware revert timer is cosmetic),
  - notifies the user's ENABLED HA notify devices (so they choose the targets), and
    records each event in the schedule activity log.

It never releases anything itself — detection + alert only — so it is safe to run
alongside another controller (respects the two-masters rule). The user acts via the
top-nav Release button.
"""
from __future__ import annotations

import logging
import time

log = logging.getLogger(__name__)

# Last observed VPP state PER aGate host, so we only fire on transitions (None = not yet
# observed), and when its current dispatch was first seen, for its duration. One shared
# state would report one gateway's change against another's (#379).
_last: dict[str, dict] = {}


def reset() -> None:
    _last.clear()


def _metrics(snap: dict) -> str:
    """What the site was doing at the transition, from the poller's snapshot (#300).
    A value the poll did not carry is left out, not shown as 0."""
    parts = [f"{label} {snap[k]:.0f} W" for k, label in (
        ("battery_w", "battery"), ("grid_w", "grid"), ("solar_w", "solar"), ("load_w", "load"))
        if isinstance(snap.get(k), (int, float))]
    if isinstance(snap.get("soc"), (int, float)):
        parts.append(f"SoC {snap['soc']:.1f}%")
    return ", ".join(parts) or "no power reading"


def _log_event(store, status: str, detail: str) -> None:
    try:
        store.log_schedule_event("_vpp", "Battery dispatch (VPP)", status, detail)
    except Exception:                                           # noqa: BLE001
        pass


def check(host: str, store, *, boot: bool = False, notify: bool = True,
          snapshot: dict | None = None, label: str | None = None) -> dict:
    """One monitor pass. Returns {vpp, changed, event}. Never raises.

    Reads VPP from the LOCAL channel, not Modbus. `snapshot` is the poller's cached
    power block, which already carries `vpp` and `programme_id` from cmdType 1707 —
    the local equivalent of the cloud's `tou_mode`, where 9 means VPP.

    This used to open a Modbus connection per pass to read the M704 WSet bit. That was
    unnecessary: the vendor reference states that ANY remote client taking direct
    control puts the gateway in VPP Mode, and the aGate reports that on the local
    channel. Measured 2026-10-12 — during a Modbus force, 1707 `ibgRunStatus` read 9
    while 1301 `run_status` stayed 2. See docs/RUN_STATUS_AND_MODE.md.
    """
    from . import actionable, battery_control
    from . import notify_engine   # dispatch notifications flow through the trigger engine
    snap = snapshot or {}
    if snap.get("vpp") is None:
        # No local reading yet (first poll, or the gateway did not answer). Report
        # "unknown" rather than "not dispatching" — absence of data is not evidence
        # that the battery is idle.
        return {"vpp": None, "changed": False, "reason": "no local programme reading yet"}

    vpp = bool(snap.get("vpp"))
    ours = battery_control.current(host).get("active") not in (None, "Not Active")
    # Programme 9 on Direct Connect also means a force set in the aGate's registers, by
    # whoever (measured 2026-12-14, one site: a 17000 force reads 9 in 1301, 1707 and 1835).
    # When it isn't ours, one short read says which path (#1216): at most once a minute,
    # never while nothing is dispatching.
    rf = None
    if vpp and not ours:
        try:
            src = battery_control.dispatch_source(host)
            rf = src if src and src.get("kind") in battery_control.FORCE_KINDS else None
        except Exception:                                       # noqa: BLE001
            rf = None
    elif not vpp:
        battery_control.forget_dispatch_source(host)
    last = _last.setdefault(host, {"vpp": None, "since": None})
    who = f"{label}: " if label else ""     # which gateway, in every message
    gw_name = label or host                 # the same, for the notification (#361)
    render = actionable.templates().render
    # Actual battery power, which is what is HAPPENING — better than the commanded
    # WSet percentage this used to report, which was only what was asked for.
    prev = last["vpp"]
    last["vpp"] = vpp
    now = time.time()
    if vpp and prev is False:          # a start we saw; one already running has no known start
        last["since"] = now

    # VPP active at startup, not started by us. This is NORMAL when enrolled in a VPP
    # (the utility programme, the app, or the Modbus bridge dispatches on its own); it is
    # only an "orphan" if a prior run of THIS bridge left it — which we cannot distinguish
    # here (our in-memory 'current' is cleared on restart). So: WARNING, not CRITICAL.
    if boot and vpp and not ours:
        vals = {"metrics": _metrics(snap)}
        title, msg = render("dispatch_at_boot", gateway=gw_name, **vals)
        log.warning(msg)
        _log_event(store, "vpp-at-boot", msg)
        if notify:
            from . import notify_buttons
            # With Release / Keep buttons when a phone can show them (#374), else plain.
            if not (notify_engine._enabled(notify_engine.config(store), "dispatch")
                    and notify_buttons.ask_release(store, host, title, msg,
                                                     about=notify_buttons.VPP)):
                notify_engine.fire(store, "dispatch_at_boot", gateway=gw_name, **vals)
        return {"remote_force": rf, "vpp": vpp, "changed": True, "event": "vpp-at-boot"}

    if prev is None:
        return {"remote_force": rf, "vpp": vpp, "changed": False, "event": "observed"}

    if vpp and not prev:
        src = ("this bridge" if ours else battery_control.source_text(rf)
               or "an external controller (Modbus bridge / app / cloud VPP)")
        vals = {"source": src, "metrics": _metrics(snap)}
        msg = render("dispatch_start", gateway=gw_name, **vals)[1]
        log.warning(msg)
        _log_event(store, "vpp-start", msg)
        # Ours too (#173): the trigger is "VPP / force", and a force is this bridge's.
        if notify:
            notify_engine.fire(store, "dispatch_start", gateway=gw_name, **vals)
        return {"remote_force": rf, "vpp": vpp, "changed": True, "event": "start"}

    if prev and not vpp:
        since, last["since"] = last["since"], None
        from .durations import fmt_duration       # "1h 39m 1s", not "5941 s" (owner 2026-12-07)
        took = f" after {fmt_duration(now - since)}" if since else ""
        # How it ended (#1181), when this bridge ended it: "stopped by admin from the
        # Scheduler", "ran to the end (…)". Nothing is said when another controller did.
        ended = battery_control.ended_how(host, now=now)
        how = f", {ended}" if ended else ""
        msg = (f"{who}battery dispatch ended{took}{how} — VPP mode cleared, battery back to "
               f"normal ({_metrics(snap)}).")
        log.info(msg)
        _log_event(store, "vpp-stop", msg)
        if notify:                         # #173: "started / ended" sends both
            notify_engine.fire(store, "dispatch_end", gateway=gw_name, took=took, how=how,
                               metrics=_metrics(snap))
        return {"remote_force": rf, "vpp": vpp, "changed": True, "event": "stop"}

    return {"remote_force": rf, "vpp": vpp, "changed": False}
