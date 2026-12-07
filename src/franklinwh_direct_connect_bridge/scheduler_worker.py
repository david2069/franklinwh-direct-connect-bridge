"""The scheduler as a component, not a passenger (RUNTIME_DESIGN phase 1).

`scheduler.tick` used to run inside the gateway poll loop. That had two consequences,
neither intended:

* the scheduler **inherited the poll interval** as its resolution, so a schedule could
  not react faster than the bridge happened to read the gateway;
* it **died with its host** — one gateway's poller ending stopped *all* scheduling,
  silently, because nothing supervised either of them.

It now runs on its own fixed cadence, evaluating every gateway each tick from the
snapshot that gateway's poller last wrote.

Decoupling introduces a hazard that the coupled version could not have: a scheduler
outliving its poller would keep evaluating conditions against a snapshot that stopped
being updated hours ago — a schedule firing on a stale SoC. So freshness is enforced
here from the start, rather than waiting for the full capability-health model in phase 4:
a gateway whose snapshot has aged out is **skipped with a reason**, never evaluated.
"""
from __future__ import annotations

import asyncio
import logging
import time

from . import actionable, alerts
from . import scheduler as _sched
from . import workers as _workers
from .config import Settings
from .db import get_store
from .state import gateways as get_gateways

log = logging.getLogger(__name__)

WORKER_NAME = "scheduler"

#: How late is still worth running (APScheduler calls this `misfire_grace_time`). A
#: window that shut moments ago may still be catchable; one that shut an hour ago is a
#: missed run, and pretending otherwise fires a rule into conditions that have moved on.
MISFIRE_GRACE_S = 120.0

#: Schedule windows are MINUTE-resolution — `_window_phase` compares
#: `hour * 60 + minute`, and a zero duration means "inside for exactly that minute".
#: So the shortest window a user can express is 60s, and the cadence must be at most
#: that for every expressible window to be observable. Decision 2 anticipated needing a
#: stated minimum *window*; the window granularity is fixed by the UI, so the constraint
#: actually belongs on the cadence — which is better, because a user cannot express a
#: window that is unschedulable, and does not have to understand why.
MIN_WINDOW_S = 60.0
MIN_TICK_S = 5
MAX_TICK_S = 60


def cadence_for(settings: Settings) -> int:
    """The tick interval, clamped so no expressible window can be missed.

    A misconfigured cadence is corrected loudly rather than accepted, because the
    failure it would cause — a schedule that silently never fires — is exactly the
    class this work exists to remove.
    """
    want = int(getattr(settings, "scheduler_tick_s", 15) or 15)
    got = max(MIN_TICK_S, min(MAX_TICK_S, want))
    if got != want:
        log.warning(
            "Scheduler_tick_s=%ss is outside [%s, %s] and was clamped to %ss. Above %ss a "
            "one-minute schedule window could be stepped over entirely and never fire.",
            want, MIN_TICK_S, MAX_TICK_S, got, MAX_TICK_S)
    return got


def window_is_observable(duration_min: int, cadence_s: int) -> bool:
    """Can a window of this length be seen by a tick at this cadence?

    A zero duration is not an error — it means the window is that single minute, which
    is still 60s of opportunity.
    """
    window_s = MIN_WINDOW_S if int(duration_min or 0) <= 0 else int(duration_min) * 60.0
    return window_s >= cadence_s

#: A snapshot older than this is not a basis for deciding anything. Generous — three
#: poll intervals, floored — because a single slow poll is normal and refusing to
#: schedule is itself a failure.
def staleness_limit_s(settings: Settings) -> float:
    return max(90.0, float(getattr(settings, "poll_interval", 30) or 30) * 3.0)


def snapshot_age_s(gw, now: float | None = None) -> float:
    """Age of this gateway's state snapshot. A gateway that has never polled is
    infinitely old, not fresh — the absence of data is not evidence of health."""
    if not getattr(gw, "state_ts", 0):
        return float("inf")
    return (now if now is not None else time.time()) - gw.state_ts


def eligible(gw, settings: Settings, now: float | None = None) -> tuple[bool, str]:
    """May this gateway's schedules be evaluated right now? Returns (ok, reason)."""
    if not getattr(gw, "enabled", True):
        return False, "gateway disabled"
    age = snapshot_age_s(gw, now)
    if age == float("inf"):
        return False, "no state snapshot yet"
    limit = staleness_limit_s(settings)
    if age > limit:
        return False, f"snapshot is {age:.0f}s old (limit {limit:.0f}s) — not evaluating"
    return True, ""


def _context(gw) -> dict:
    """What `scheduler.tick` needs about one gateway. Mocks have no Modbus, so the
    ratings read is skipped by passing an empty modbus host."""
    known_host = getattr(gw, "active_host", None) or getattr(gw, "configured_host", None)
    return {
        "state": gw.last_state or {},
        "host": known_host,
        "modbus_host": "" if getattr(gw, "is_mock", False) else known_host,
        "gateway_id": gw.id,
    }


def sweep(settings: Settings, *, now: float | None = None) -> list[dict]:
    """Close out runs whose window shut without success, and report them.

    Runs on every tick rather than on a timer of its own, because the condition it
    detects is the ABSENCE of an event: there is nothing to hook, so it has to be
    looked for. Never raises — detection failing must not stop dispatching.
    """
    store = get_store(settings)
    if store is None:
        return []
    try:
        missed = store.sweep_missed(grace_s=MISFIRE_GRACE_S, now=now)
    except Exception as e:  # noqa: BLE001
        log.warning("Missed-run sweep failed: %s", e)
        return []
    for m in missed:
        name = m.get("name") or m.get("schedule_id")
        detail = f"{m.get('attempts') or 0} attempt(s), none succeeded"
        # WARNING, not info: a schedule that did not run is the thing the owner wanted
        # to be told about. The app log and the push say the same (#581).
        _sched.notify_run(store, "schedule_missed", name, m.get("gateway_id") or "", detail)
        try:
            store.log_schedule_event(
                m["schedule_id"], m.get("name") or "", "missed",
                f"window closed with {m.get('attempts') or 0} attempt(s) and no success",
                gateway_id=m.get("gateway_id") or "")
        except Exception:  # noqa: BLE001
            pass
        # SCHEDULE_MISSED (#581): a warning of its own, not SCHEDULE_FAILED.
        alerts.raise_event(
            store, m.get("gateway_id") or "", "SCHEDULE_MISSED",
            f"Schedule '{name}' missed its window on "
            f"{actionable.gateway_name(m.get('gateway_id') or '')}: {detail}.")
    return missed


def bms_schedule_tick(settings: Settings, *, now=None) -> list[dict]:
    """Start a scheduled battery recording that is due (owner, 2026-11-11). ``now`` is a
    naive datetime on the site's clock; by default the site timezone's, else the host's.
    One a day per schedule; while another recording runs it is skipped and logged.
    Never raises."""
    import datetime as _dt
    from . import bms_record, setup_wizard
    from . import client as _client
    from .state import get_gateway
    store = get_store(settings)
    if store is None:
        return []
    try:
        if now is None:
            name = setup_wizard.site_timezone(store)
            if name:
                from zoneinfo import ZoneInfo
                now = _dt.datetime.now(ZoneInfo(name)).replace(tzinfo=None)
            else:
                now = _dt.datetime.now()
        due = bms_record.due(store.bms_schedules(), now)
    except Exception as e:  # noqa: BLE001
        log.warning("Scheduled recordings: check failed: %s", e)
        return []
    started = []
    today = now.strftime("%Y-%m-%d")
    for sc in due:
        store.set_bms_schedule_ran(sc["id"], today)
        rec = bms_record.get_recorder()
        if rec.status()["active"]:
            log.info("Scheduled recording %s at %s skipped: a recording is already running",
                     sc["id"], sc["at"])
            continue
        gw = get_gateway(sc.get("gateway_id") or "")
        if gw is None:
            log.warning("Scheduled recording %s skipped: gateway %s is not configured",
                        sc["id"], sc.get("gateway_id"))
            continue
        host = gw.active_host or gw.configured_host
        dev = int(sc.get("dev_id") or 1)
        try:
            rec.start(store, lambda h=host, d=dev: _client.battery(settings, h, d).get("cells"),
                      samples=sc["samples"], interval_s=float(sc["interval_s"]),
                      gateway_id=gw.id, dev_id=dev, label=f"Scheduled {sc['at']}",
                      purge=(settings.bms_keep_days, settings.bms_max_mb),
                      by=f"scheduled recording {sc['id']}")
            log.info("Scheduled recording %s started: %d sample(s) every %gs",
                     sc["id"], sc["samples"], float(sc["interval_s"]))
            started.append(sc)
        except Exception as e:  # noqa: BLE001
            log.warning("Scheduled recording %s could not start: %s", sc["id"], e)
    return started


def smart_dispatch_tick(settings: Settings, *, now: float | None = None) -> None:
    """Smart Dispatch's Auto (#612 phase 2), about hourly per gateway whose readings are
    fresh: Shadow logs, On creates its Scheduler tasks. Never raises."""
    from . import smart_dispatch
    store = get_store(settings)
    if store is None:
        return
    for gw in get_gateways():
        if not eligible(gw, settings, now)[0]:
            continue
        try:
            smart_dispatch.auto_tick(store, settings, gw.id, now)
        except Exception as e:  # noqa: BLE001
            log.warning("[%s] Smart Dispatch Auto failed: %s", gw.id, e)


def tick_once(settings: Settings, *, client, now: float | None = None) -> list[dict]:
    """Evaluate every eligible gateway once. Never raises: one gateway's failure must
    not stop the others, which was the whole problem with the coupled version."""
    store = get_store(settings)
    if store is None:
        return []
    sweep(settings, now=now)
    bms_schedule_tick(settings)
    smart_dispatch_tick(settings, now=now)
    fired: list[dict] = []
    for gw in get_gateways():
        ok, why = eligible(gw, settings, now)
        if not ok:
            log.debug("[%s] Schedules not evaluated: %s", gw.id, why)
            continue
        try:
            fired += [dict(f, gateway_id=gw.id) for f in _sched.tick(
                settings=settings, client=client, store=store, **_context(gw))]
        except Exception as e:  # noqa: BLE001 — one gateway must not stop the rest
            log.warning("[%s] Scheduler tick failed: %s", gw.id, e)
            # An unhandled failure in the tick is the bridge misbehaving, not a rule
            # being gated — it belongs in the `exception` class, which has its own
            # budget and cannot be evicted by routine chatter.
            try:
                store.log_schedule_event(
                    "_scheduler", "scheduler", "exception",
                    f"tick for gateway {gw.id} raised {type(e).__name__}: {e}",
                    severity="exception", gateway_id=gw.id)
            except Exception:  # noqa: BLE001
                pass
    return fired


async def run(settings: Settings, stop: asyncio.Event, *, client) -> None:
    """The scheduler worker loop. Registered and supervised like any other worker."""
    from . import conn_monitor
    conn_monitor.set_part("Scheduler")   # its reads in to_thread count as the scheduler's (#1095)
    cadence = cadence_for(settings)
    w = _workers.registry.register(_workers.Worker(
        name=WORKER_NAME,
        concern="evaluate schedules and run due work",
        cadence_s=float(cadence),
        restart_class=_workers.RestartClass.FREE,
        kind="task",
    ))
    w.state = _workers.WorkerState.READY
    # A pause is intent held by a running process. This process is new, so nobody is
    # holding those places any more (BR-18) — resolve them before the first tick, or a
    # paused run would sit forever as an occurrence nobody can account for.
    try:
        store = get_store(settings)
        if store is not None:
            for r in store.resolve_paused_on_boot():
                log.warning("Schedule %r was paused when the bridge stopped — "
                            "resolved to stopped", r.get("name"))
    except Exception as e:  # noqa: BLE001
        log.warning("Could not resolve paused runs at startup: %s", e)
    log.info("Scheduler worker started (every %ds, independent of poll interval)", cadence)
    try:
        while not stop.is_set():
            w.beat(state=_workers.WorkerState.RUNNING)
            try:
                for f in await asyncio.to_thread(tick_once, settings, client=client):
                    log.info("[%s] Schedule '%s' fired: %s",
                             f.get("gateway_id", "?"), f["name"], f["result"])
            except Exception as e:  # noqa: BLE001 — never let one bad tick kill the loop
                log.warning("Scheduler tick failed: %s", e)
            try:
                await asyncio.wait_for(stop.wait(), timeout=cadence)
            except asyncio.TimeoutError:
                pass
    except asyncio.CancelledError:
        raise
    finally:
        w.mark_stopped()
        _workers.registry.unregister(WORKER_NAME)
        log.info("Scheduler worker stopped")


async def stop_then_release(stop: asyncio.Event, task: asyncio.Task, *,
                            timeout: float = 5.0, release=None, store=None) -> None:
    """Shutdown order (#367): stop the scheduler and wait for its tick to finish, THEN
    release the forces this bridge holds. A tick still running could otherwise arm a
    force after the release had read the held hosts, and it would run on. Waits at most
    ``timeout`` (Home Assistant stops an add-on 10 s after asking); the release runs
    either way. With a ``store``, whether the scheduler stopped is recorded in the Audit
    trail, and so is each release."""
    stop.set()
    result, ok = "stopped", True
    try:
        await asyncio.wait_for(task, timeout)
    except asyncio.TimeoutError:
        log.warning("Scheduler still running after %.0f s at shutdown; releasing anyway",
                    timeout)
        result, ok = (f"still running after {timeout:.0f} s; its action in flight was "
                      "not waited for"), False
    except Exception as e:  # noqa: BLE001 — never block the release
        log.warning("Scheduler ended with %s at shutdown", e)
        result, ok = f"ended with {type(e).__name__}: {e}", False
    if store is not None:
        store.log_control_event("scheduler_stop", source="shutdown",
                                detail="scheduler stop requested", result=result, ok=ok)
    if release is None:
        from . import battery_control

        def release(reason):
            battery_control.release_held(reason, store=store)
    release("shutdown")
