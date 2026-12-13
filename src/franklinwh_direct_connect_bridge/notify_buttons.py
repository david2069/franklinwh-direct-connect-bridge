"""Buttons on the bridge's notifications (#374 P3): Release, Acknowledge, Re-discover,
and the test round trip.

Each button calls the bridge's own existing command: Release is
``battery_control.execute("Release")``, as the top-bar Release; Acknowledge is
``alerts.ack`` with source ``ha``; Re-discover asks the gateway's poller for its own
re-discovery sweep. The asks ride on the notifications the bridge already sends; the
callers send the plain one only when the ask went nowhere.

Requests survive a restart (franklinwh-ha-notify#6), so a tap can arrive long after the
state it was asked about has changed. Each handler is therefore idempotent: releasing a
force that is no longer running, or acknowledging an alert already acknowledged, does
nothing and says so.
"""
from __future__ import annotations

import asyncio
import logging

from franklinwh_ha_notify import NO, YES, Button, Event

from . import actionable, notify_links

log = logging.getLogger(__name__)

FORCE_RUNNING = "force_running"
ALERT = "alert"
TEST = "test_buttons"
#: The Test critical alert from Settings (#464): the alert's path, with no alert record.
TEST_ALERT = "test_alert"
#: Its Home Assistant persistent notification.
TEST_ALERT_NID = "fwh_dc_alert_test"

RELEASE, ACK, REDISCOVER = "RELEASE", "ACK", "REDISCOVER"

RELEASE_TTL_S = 900
ALERT_TTL_S = 3600
TEST_TTL_S = 120
TEST_ALERT_TTL_S = 300
#: How long a worker thread waits for the send itself (not for a tap).
SEND_WAIT_S = 30

actionable.templates().register(
    Event(FORCE_RUNNING, "{title}", "{message}", ("title", "message"),
          "A battery force is still running: Release or Keep."),
    Event(ALERT, "{title}", "{message}", ("title", "message"),
          "A bridge alert: Acknowledge (and Re-discover when the aGate is unreachable)."),
    Event(TEST, "FranklinWH test", "Tap Yes or No to check buttons reach the bridge.", (),
          "The test with buttons from Settings."),
    Event(TEST_ALERT, "{title}", "{message}", ("title", "message"),
          "The Test critical alert from Settings: Acknowledge, as a real alert."),
)


def _store():
    from . import db
    from .config import get_settings
    return db.get_store(get_settings())


def _label_for_host(host: str) -> str | None:
    from . import battery_control, state
    hp = battery_control._host_part(host)
    for gw in state.gateways():
        if hp in {battery_control._host_part(h) for h in (gw.active_host, gw.configured_host) if h}:
            return gw.label or gw.id
    return None


def _ask_from_thread(store, event: str, buttons: list[Button], ttl_s: float, *,
                     gateway: str | None, meta: dict, ids=..., audio: bool = False,
                     link: dict | None = None, **values) -> bool:
    """Send an ask from a worker thread; True when it reached at least one target.
    ``ids``: who to ask, when not the event's own Send to. Audio devices only with
    ``audio`` (#881): a question nobody can answer by voice is not read out. The **Open
    bridge** button after ``buttons`` opens the bridge; a tap shows the buttons (no tap
    target on a notification with answer buttons, ``notify_links``)."""
    from . import notify_engine
    n = actionable.notifier()
    if n is None:
        return False
    # Its Send to setting (#281): all enabled devices, or the ones chosen.
    if ids is ...:
        ids = notify_engine.send_to_ids(store, event)
    link = link or {}
    fut = actionable.submit(n.ask(event, actionable.targets(store, ids, audio=audio),
                                  notify_links.with_link(buttons, event, **link), ttl_s=ttl_s,
                                  gateway=gateway, meta=meta, **notify_links.url_kw(event, buttons=buttons, **link),
                                  **values))
    if fut is None:
        return False
    try:
        return fut.result(timeout=SEND_WAIT_S) is not None
    except Exception as e:  # noqa: BLE001 - the caller falls back to its plain send
        log.warning("Notification with buttons not sent (%s): %s", event, e)
        return False


# ── Release / Keep ───────────────────────────────────────────────────────────────
#: What a Release / Keep question is about: a force seen over Modbus (the M704 WSet bit),
#: or a VPP seen on the local channel (1707 programme id 9, the VPP-at-boot ask), which
#: may be a remote controller that is not a WSet force.
FORCE, VPP = "force", "vpp"


def ask_release(store, host: str, title: str, message: str, *, about: str = FORCE) -> bool:
    """Ask Release / Keep about a force (or, ``about=VPP``, a VPP) running on ``host``.
    The question keeps which force this bridge held then, so a tap never releases a later
    one."""
    from . import battery_control
    return _ask_from_thread(store, FORCE_RUNNING, [Button(RELEASE, "Release"), Button(NO, "Keep")],
                            RELEASE_TTL_S, gateway=_label_for_host(host),
                            meta={"host": host, "about": about,
                                  "force": battery_control.force_id(host)},
                            title=title, message=message)


def _vpp_now(host: str) -> bool | None:
    """The gateway's VPP state from its last local reading (1707), None when unknown."""
    from . import battery_control, state
    hp = battery_control._host_part(host)
    for gw in state.gateways():
        if hp in {battery_control._host_part(h) for h in (gw.active_host, gw.configured_host) if h}:
            return gw.vpp_active
    return None


async def _on_release(request, answer) -> str:
    if answer.verb != RELEASE:
        return "kept"
    from . import battery_control
    host = request.meta["host"]
    # Not the force asked about: this bridge has started (or ended) one since.
    held = battery_control.force_id(host)
    if request.meta.get("force") != held:
        if held is not None:
            log.info("Release tapped for %s: a different force is running; left alone", host)
            return "not released: a different force is running"
        log.info("Release tapped for %s: the force asked about has ended; nothing to do", host)
        return "already released"
    vpp = _vpp_now(host) if request.meta.get("about") == VPP else None
    if vpp is False:
        log.info("Release tapped for %s: the VPP has ended; nothing to do", host)
        return "already released"
    now = await asyncio.to_thread(battery_control.status, host)
    if now.get("available") and not now.get("vpp_active"):
        if vpp:
            log.info("Release tapped for %s: the VPP is not a Modbus (WSet) force; "
                     "left alone", host)
            return "not released: the VPP is not a Modbus force this bridge can release"
        log.info("Release tapped for %s: no force is running there; nothing to do", host)
        return "already released"
    out = await asyncio.to_thread(battery_control.execute, "Release", host=host,
                                  ended_by="released from a notification")
    if not out.get("ok"):
        return f"not released: {out.get('result', '')}"
    st = _store()
    if st is not None:      # as the top-bar Release: close the open dispatch rows
        await asyncio.to_thread(st.end_active_dispatches, host=host, status="ended")
    return "released"


# ── Acknowledge / Re-discover ────────────────────────────────────────────────────
def ask_alert(store, row: dict) -> bool:
    """Ask Acknowledge (plus Re-discover for an unreachable aGate) about one alert. A
    failed schedule follows the Scheduler group's Run failed switch and Send to (#581);
    every other alert, Critical alerts' Send to."""
    from . import notify_engine, state
    key = ALERT
    if row.get("code") == "SCHEDULE_FAILED":
        key = "schedule_failed"
        if not notify_engine.config(store)["triggers"][key].get("enabled"):
            return False
    gid = row.get("gateway_id") or ""
    gw = state.get_gateway(gid) if gid else None
    buttons = [Button(ACK, "Acknowledge")]
    if row.get("code") == "GATEWAY_UNREACHABLE" and gw is not None:
        buttons.append(Button(REDISCOVER, "Re-discover"))
    return _ask_from_thread(store, ALERT, buttons, ALERT_TTL_S,
                            ids=notify_engine.send_to_ids(store, key),
                            gateway=(gw.label or gw.id) if gw else None,
                            meta={"alert_id": row["id"], "gateway_id": gid},
                            link={"code": row.get("code") or "", "gateway_id": gid},
                            title=row.get("title") or "", message=row.get("message") or "")


async def _on_alert(request, answer) -> str:
    if answer.verb == REDISCOVER:
        from . import state
        gw = state.get_gateway(request.meta["gateway_id"])
        if gw is None:
            return "gateway not found"
        gw.rediscover_requested = True
        return "re-discovery requested"
    from . import alerts
    st = _store()
    aid = request.meta["alert_id"]
    before = await asyncio.to_thread(st.alert, aid)
    if before is not None and before.get("acked_ts") is not None:
        log.info("Acknowledge tapped for alert #%s: already acknowledged by %s; nothing to do",
                 aid, before.get("acked_by"))
        return "already acknowledged"
    row = await asyncio.to_thread(alerts.ack, st, aid, "ha")
    return "acknowledged" if row else "alert not found"


# ── Turn off / Stop reminders (#763) ────────────────────────────────────────────
TURN_OFF, STOP = "TURN_OFF", "STOP_REMINDERS"
#: The triggers whose notifications carry a button, and its label.
TRIGGER_BUTTONS = {"mode_change": "Turn off", "agate_on_4g": "Turn off",
                   "agate_on_wifi": "Turn off", "off_grid_reminder": "Stop reminders"}
TRIGGER_TTL_S = 3600


def ask_trigger(store, event: str, trigger: str, device_ids, *, gateway: str | None = None,
                gateway_id: str | None = None, **values) -> bool:
    """Send a trigger's notification with its button, to ``device_ids`` (None: all enabled
    devices). True when it reached at least one."""
    verb = STOP if event == "off_grid_reminder" else TURN_OFF
    return _ask_from_thread(store, event, [Button(verb, TRIGGER_BUTTONS[event])], TRIGGER_TTL_S,
                            ids=device_ids, gateway=gateway, audio=True,
                            meta={"trigger": trigger, "gateway_id": gateway_id or ""}, **values)


async def _on_turn_off(request, answer) -> str:
    """Turn off: the trigger is switched off (Settings shows when). Tapping it twice is
    harmless."""
    if answer.verb != TURN_OFF:
        return "kept"
    from . import notify_engine
    key = request.meta.get("trigger")
    st = _store()
    if key not in notify_engine.DEFAULT_TRIGGERS or st is None:
        return "not found"
    if not notify_engine.config(st)["triggers"][key].get("enabled"):
        return "already off"
    await asyncio.to_thread(notify_engine.turn_off, st, key)
    log.info("Notifications '%s' turned off from a notification", key)
    return "turned off"


async def _on_stop_reminders(request, answer) -> str:
    """Stop reminders: none for this gateway until its off-grid ends."""
    if answer.verb != STOP:
        return "kept"
    from . import notify_engine
    st = _store()
    gid = request.meta.get("gateway_id") or ""
    if st is None or not gid:
        return "not found"
    await asyncio.to_thread(notify_engine.mute_reminders, st, gid)
    log.info("Off-grid reminders stopped for %s until back on-grid", gid)
    return "reminders stopped until back on-grid"


# ── Reconnect now / Not today (#999 Phase 2) ───────────────────────────────────
RECONNECT_NOW, NOT_TODAY = "RECONNECT_NOW", "NOT_TODAY"
WIFI_AUTO = "wifi_auto_started"
WIFI_AUTO_TTL_S = 4 * 3600


def wifi_auto_buttons() -> list[Button]:
    return [Button(RECONNECT_NOW, "Reconnect now"), Button(NOT_TODAY, "Not today")]


def ask_wifi_auto(store, gateway_id: str, ssid: str, minutes: int) -> bool:
    """"aGate still on 4G" as the automatic tries start, with Reconnect now / Not today;
    the plain one when the ask reached no one. Off with the ``wifi_auto`` trigger."""
    from . import notify_engine
    from .actionable import gateway_name
    cfg = notify_engine.config(store)
    if not notify_engine._enabled(cfg, "wifi_auto"):
        return False
    ids = notify_engine.target_ids(store, cfg["triggers"]["wifi_auto"].get("target") or {})
    values = {"minutes": minutes, "ssid": ssid}
    if _ask_from_thread(store, WIFI_AUTO, wifi_auto_buttons(), WIFI_AUTO_TTL_S, ids=ids,
                        gateway=gateway_name(gateway_id), meta={"gateway_id": gateway_id},
                        **values):
        return True
    return notify_engine.fire(store, WIFI_AUTO, gateway=gateway_name(gateway_id),
                              gateway_id=gateway_id, cfg=cfg, **values) > 0


async def _on_wifi_auto(request, answer) -> str:
    from . import wifi_auto
    gid = request.meta.get("gateway_id") or ""
    st = _store()
    if not gid or st is None:
        return "not found"
    if answer.verb == RECONNECT_NOW:
        await asyncio.to_thread(wifi_auto.reconnect_now, st, gid)
        log.info("[%s] Reconnect now tapped: one automatic Wi-Fi try at once", gid)
        return "trying now"
    if answer.verb == NOT_TODAY:
        await asyncio.to_thread(wifi_auto.not_today, st, gid)
        log.info("[%s] Not today tapped: no automatic Wi-Fi tries until midnight", gid)
        return "no more tries today"
    return "kept"


# ── test round trip ──────────────────────────────────────────────────────────────
async def _on_test(request, answer) -> str:
    said = "Yes" if answer.verb == YES else "No"
    from . import notify_checks          # the last result, for the Notifications check (#464)
    await asyncio.to_thread(notify_checks.test_tapped, _store(), request.id, said)
    return said


async def _on_test_alert(request, answer) -> str:
    """Acknowledge on the test alert: dismiss its Home Assistant notification, as a real
    acknowledgement does. There is no alert record to acknowledge."""
    from .config import get_settings
    from .notify import Notifier
    err = await asyncio.to_thread(Notifier(get_settings()).call_service,
                                  "persistent_notification", "dismiss",
                                  {"notification_id": TEST_ALERT_NID})
    return "acknowledged" if not err else f"acknowledged (dismiss: {err})"


def yes_no() -> list[Button]:
    return [Button(YES, "Yes"), Button(NO, "No")]


actionable.on(FORCE_RUNNING, _on_release)
actionable.on(ALERT, _on_alert)
actionable.on(TEST, _on_test)
actionable.on(TEST_ALERT, _on_test_alert)
for _ev in ("mode_change", "agate_on_4g", "agate_on_wifi"):
    actionable.on(_ev, _on_turn_off)
actionable.on("off_grid_reminder", _on_stop_reminders)
actionable.on(WIFI_AUTO, _on_wifi_auto)
