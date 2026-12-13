"""Background poller: read one aGate on an interval and publish to MQTT / HA.

One :func:`run_gateway` task runs per registered gateway. Each stores its identity, caches
and connectivity on its own :class:`~.state.GatewayState`, so multiple gateways never
collide (distinct serial → distinct HA device / node). Single-gateway is just one task
against the default gateway and behaves exactly as before.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time

from . import alerts
from . import client
from . import constants
from . import firmware_watch
from . import providers
from . import troubleshoot
from .config import Settings, metrics_active
from .db import get_store, maybe_maintain
from .notify import Notifier, transitions
from . import notify_engine
from . import solar_fill
from . import workers as _workers
from .publish import entities
from .publish.mqtt_publisher import MqttPublisher
from .state import GatewayState, gateways as _all_gateways

log = logging.getLogger("franklinwh_direct_connect_bridge.poller")

#: gateway id -> ts of the last Modbus client result recorded as a link sample (#221).
_MB_RECORDED: dict[str, float] = {}


def _record_modbus_leg(store, gw_id: str, summ: dict) -> bool:
    """Record the ``modbus_502`` link sample, once per new result. True if recorded.

    The summary carries the Modbus client's LAST real result, not a probe (#221).
    Recording it every poll would log one measurement as many fresh samples. None is
    "not measured" (client off, a mock, no connection yet): nothing is recorded, rather
    than inventing an outage out of our own configuration. The sample is dated when it
    was measured, with no expected cadence: these results are sparse by design, so the
    gaps between them are not missed polls."""
    mb = summ.get("modbus_502")
    mb_at = summ.get("modbus_502_at")
    if mb is None or not mb_at or mb_at == _MB_RECORDED.get(gw_id):
        return False
    _MB_RECORDED[gw_id] = mb_at
    from . import battery_control
    store.record_link_probe(gw_id, "ok" if mb else "failed", leg="modbus_502",
                            error="" if mb else f"port {battery_control.default_port()} not open", now=mb_at)
    return True


def ha_skip(settings: Settings, gw: GatewayState) -> frozenset:
    """The Home Assistant entities this gateway has no active source for (#711): the cloud
    ones unless the cloud can write it (C2), the Modbus ones unless this bridge's Modbus
    client is on, and what a mock has no source for. Cheap: no I/O, so it runs every cycle."""
    from . import battery_control
    mock = bool(getattr(gw, "is_mock", False))
    cloud = providers.cloud_can_write(settings, serial=gw.serial,
                                      serial_locked=bool(getattr(gw, "serial_locked", False)),
                                      is_mock=mock)
    skip = entities.source_skip(cloud=cloud, modbus=battery_control.is_enabled())
    # each aPower's entities only for the aPowers the gateway lists (#1030)
    skip |= entities.apower_skip(getattr(gw, "apower_ids", None))
    # Smart Dispatch's entities once it is set up for this gateway (one app_config read)
    skip |= entities.feature_skip(smart_dispatch=_smart_dispatch_set_up(settings, gw))
    # aPower S MPPT and remote solar only where System Setup has them (round 3)
    skip |= _install_skip(settings, gw)
    return skip | (entities.MOCK_ABSENT_KEYS if mock else frozenset())


def _install_skip(settings: Settings, gw: GatewayState) -> frozenset:
    """The MPPT and remote solar entities this install has no hardware for, from System
    Setup's aPower model and solar type: no I/O. Unreadable: neither published."""
    try:
        from . import system_setup
        host = gw.active_host or gw.configured_host
        return entities.install_skip(
            apower_model=_apower_model(settings, gw),
            solar_type=system_setup.cached_solar_type(get_store(settings), gw.id, host))
    except Exception:  # noqa: BLE001
        return entities.CLOUD_SOLAR_KEYS


def _site_payload(settings: Settings, gw: GatewayState, st: dict) -> dict:
    """Total / Available Capacity and Site Timezone (round 3), from System Setup, the
    site clock the scheduler last read and the site's zone: no I/O. Unknown: null."""
    from . import setup_wizard, site_time, system_setup
    host = gw.active_host or gw.configured_host
    store = get_store(settings)
    try:
        cap = system_setup.cached_capacity_kwh(store, gw.id, host)
    except Exception:  # noqa: BLE001
        cap = None
    try:
        zone = setup_wizard.site_timezone(store) or None
        zone_off = setup_wizard.tz_offset_minutes(zone) if zone else None
    except Exception:  # noqa: BLE001
        zone, zone_off = None, None
    return entities.site_payload(st, capacity_kwh=cap, offset_min=site_time.last_offset(host),
                                 zone=zone, zone_offset_min=zone_off)


def _smart_dispatch_set_up(settings: Settings, gw: GatewayState) -> bool:
    try:
        from . import smart_dispatch
        return smart_dispatch.set_up(get_store(settings), gw.id)
    except Exception:  # noqa: BLE001 — unreadable: not published, as before it was set up
        return False


def ha_facts(settings: Settings, gw: GatewayState) -> dict:
    """What Home Assistant discovery takes from this gateway's readings and setup: the
    operating mode select's options from its mode list (None before the first read: the three the
    bridge can switch to) and the configured currency for the price and money units."""
    try:
        from . import dynamic_price
        cur = dynamic_price.currency(get_store(settings), gw.id)
    except Exception:  # noqa: BLE001 — a unit is a label; without it, it is left out
        cur = None
    return {"mode_options": _ha_mode_options(settings, gw),
            "currency": cur, "price_unit": f"{cur}/kWh" if cur else None}


def _ha_mode_options(settings: Settings, gw: GatewayState) -> list[str] | None:
    """The aGate's own modes, without Smart Energy Dispatch when it can't be switched to:
    only the FranklinWH Cloud API switches to it, so without the Cloud API for this gateway
    the select doesn't offer it (owner 2026-12-10), as cloud entities aren't published
    without it (#711). Kept while it is the active mode, so the select's state is one of its
    options. No I/O."""
    from . import sed_switch
    opts = entities.mode_options(gw.last_summary)
    if not opts or sed_switch.NAME not in opts:
        return opts
    if entities.active_mode_name(gw.last_summary) == sed_switch.NAME:
        return opts
    try:
        why = sed_switch.refusal(settings, gw)
    except Exception:  # noqa: BLE001 — unknown: not offered, as a cloud entity isn't
        why = "unknown"
    return opts if not why else ([o for o in opts if o != sed_switch.NAME] or None)


def _apower_model(settings: Settings, gw: GatewayState) -> str | None:
    """The aPower model as System Setup has it (yours, else read): no I/O."""
    from . import system_setup
    return system_setup.cached_apower_model(get_store(settings), gw.id,
                                            gw.active_host or gw.configured_host)


def ha_apowers(settings: Settings, gw: GatewayState) -> dict:
    """What is known of each aPower the gateway lists, for its own Home Assistant device:
    id -> {"serial", "model", "firmware"}. Empty before the first device read. No I/O."""
    ids = [i for i in (getattr(gw, "apower_ids", None) or [])
           if isinstance(i, int) and not isinstance(i, bool)]
    if not ids:
        return {}
    try:
        model = _apower_model(settings, gw)
    except Exception:  # noqa: BLE001 — the model is a label; without it, it is left out
        model = None
    serials = getattr(gw, "apower_serials", None) or {}
    firmware = getattr(gw, "apower_firmware", None) or {}
    return {n: {"serial": serials.get(n), "model": model, "firmware": firmware.get(n)}
            for n in ids}


def refresh_apower_firmware(settings: Settings, gw: GatewayState, now: float) -> None:
    """Each aPower's own firmware (1833) for its Home Assistant device: read once the
    aPowers are listed, then every APOWER_FW_EVERY_S, never every poll (the aGate is
    sensitive to load, #123). A mock gateway answers from its emulator. A failed read
    keeps what was read before; it is tried again on the next slot."""
    ids = [i for i in (getattr(gw, "apower_ids", None) or [])
           if isinstance(i, int) and not isinstance(i, bool)]
    if not ids or (gw.apower_firmware_ts and now - gw.apower_firmware_ts < APOWER_FW_EVERY_S):
        return
    gw.apower_firmware_ts = now
    try:
        fw = client.apower_firmware(settings, gw.active_host or gw.configured_host, ids)
    except Exception as e:  # noqa: BLE001 — a firmware read never breaks the poll
        log.debug("[%s] aPower firmware read failed: %s", gw.id, e)
        return
    if fw:
        gw.apower_firmware = {**(gw.apower_firmware or {}), **fw}


def _fmt_outage(seconds: float | None) -> str:
    """An outage length in words. '4920s' is a number; '1h 22m' is an answer."""
    if seconds is None:
        return "an outage of unknown length"
    from .durations import fmt_duration
    return fmt_duration(seconds)


def _cache_summary(gw: GatewayState, summ: dict) -> None:
    """Cache one poll's summary for the REST layer. A good poll replaces the cache; a failed
    one keeps the last-good values but marks them: stale, last_good, and last_good_ts (when
    the gateway was last read), so the Dashboard can grey them out instead of showing them
    as live (#615). With no good reading yet, the failed summary is cached as it is."""
    prev = gw.last_summary
    if summ.get("ok") or not prev:
        gw.last_summary = summ
        return
    gw.last_summary = {**prev, "ok": False, "stale": True, "error": summ.get("error")}
    if prev.get("ok") or prev.get("last_good"):
        gw.last_summary.update(last_good=True, last_good_ts=gw.state_ts or None)


#: Re-discovery (#123): failed polls in a row before a sweep is even considered, and the
#: back-off between sweeps while the gateway stays gone.
REDISCOVER_AFTER_FAILS = 3
SWEEP_GAP_MIN_S = 300
SWEEP_GAP_MAX_S = 3600

#: Home Assistant marks the gateway's entities unavailable only after this many failed polls
#: in a row (#1163, owner 2026-12-10): a short aGate drop-out keeps the last good values.
HA_OFFLINE_AFTER_FAILS = 3


def ha_online(ok: bool, fail_streak: int, had_good: bool) -> bool:
    """Whether Home Assistant shows the gateway available after this poll (#1163): a good
    poll, or a failed one within the first HA_OFFLINE_AFTER_FAILS - 1 after a good one.
    ``fail_streak`` counts this poll when it failed."""
    return bool(ok) or (had_good and fail_streak < HA_OFFLINE_AFTER_FAILS)


#: How often the aGate's network state is read for Home Assistant (#134).
NET_EVERY_S = 600
#: How often each aPower's own firmware (1833) is re-read for its Home Assistant device.
APOWER_FW_EVERY_S = 3600
#: How often the home-load forecast is worked out and published to HA (#713). No aGate
#: read: hems on the stored history.
LOAD_FORECAST_EVERY_S = 1800
#: The TOU entities (#421) are worked out from the stored copy this often.
TOU_EVERY_S = 60
#: Import/Export Price Now and Tariff Type (owner 2026-12-05).
PRICES_EVERY_S = 60
#: Smart Dispatch's entities: its plan is kept 15 minutes (smart_dispatch.CACHE_S).
SMART_DISPATCH_EVERY_S = 300
#: System view → Alarms: how often each aPower's 1705 alarmLevel and the aGate's 1829
#: event count are read. Slow on purpose: the aGate is sensitive to load (#123).
APOWER_ALARM_EVERY_S = 300
#: Smart-circuit/V2L metering (1411) and the generator (1901) for the scheduler (#698,
#: owner 2026-11-17: every 60 s), in the poll's own session.
DEVICE_EXTRAS_EVERY_S = 60
EVENTS_EVERY_S = 900



def _with_today(settings, gw, extras: dict | None) -> dict | None:
    """Each circuit's energy today from its lifetime counter, counted from the first
    reading of the site day; the baseline is kept in the store, so a restart keeps it
    (#698). Never raises."""
    if not extras:
        return extras
    try:
        from . import circuits as _circuits, site_time
        from .db import get_store
        st = get_store(settings)
        key = f"circuit_kwh_day:{gw.id}"
        day = site_time.now_known(gw.active_host or gw.configured_host).date().isoformat()
        life = {str(n): (m or {}).get("energy_lifetime_kwh")
                for n, m in (extras.get("meter") or {}).items()}
        raw = st.get_config(key) if st is not None else None
        base, today = _circuits.today_kwh(json.loads(raw) if raw else None, day, life)
        if st is not None and life:
            st.set_config(key, json.dumps(base))
        extras["today_kwh"] = today
    except Exception as e:  # noqa: BLE001 — never break the poll loop
        log.debug("[%s] Circuit energy today not worked out: %s", gw.id, e)
    return extras

#: Seconds after an HA write before the early poll (ha_commands): HA catches up in seconds.
EARLY_POLL_S = 2.0


#: How often a gateway retries MQTT, and re-asks the Supervisor for the broker, while it
#: isn't connected (s).
MQTT_RETRY_S = 60


async def _wait_next(stop: asyncio.Event, wake: asyncio.Event, interval: float) -> None:
    """Wait for the next poll: ``interval`` seconds, or less when ``stop`` or ``wake`` (an
    early poll after an HA write) is set. Clears ``wake``."""
    waits = [asyncio.ensure_future(stop.wait()), asyncio.ensure_future(wake.wait())]
    try:
        await asyncio.wait(waits, timeout=interval, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for w in waits:
            w.cancel()
        wake.clear()


async def run_gateway(settings: Settings, gw: GatewayState, stop: asyncio.Event) -> None:
    """Resolve THIS gateway from its firmware manifest, (optionally) connect MQTT, then
    read state every ``poll_interval`` until ``stop`` is set — publishing to MQTT when
    enabled and recording a history sample (tagged with this gateway's serial) when metrics
    are enabled. All blocking library/MQTT/DB calls run in a thread so the event loop stays
    free. MQTT is optional: if it's off (or fails to connect) the loop still runs to collect
    metrics. Crash-proof — a read/DB/MQTT error never kills the loop."""
    from . import conn_monitor
    conn_monitor.set_part("Poller")      # its reads in to_thread count as the poller's (#1095)
    node, serial, fw = "agate", "", None
    notifier = Notifier(settings)
    _wname = f"poller:{gw.id}"

    async def _identity_ok(reported: str) -> bool:
        """The aGate's serial is locked to this gateway the first time it is reported
        (#381). A serial another gateway owns, or one different from the locked serial,
        stops this gateway: its readings are not recorded or published and nothing is
        written to it, because it is not the aGate this gateway is. Logged and notified."""
        if not reported:
            return True
        if gw.serial_locked and (gw.serial or "").upper() == reported.upper():
            return True
        store = get_store(settings)
        outcome, detail = await asyncio.to_thread(store.lock_gateway_serial, gw.id, reported,
                                                  bool(gw.is_mock))
        if outcome in ("locked", "ok"):
            if outcome == "locked":
                log.info("[%s] Serial %s locked to this gateway", gw.id, detail)
            gw.serial, gw.serial_locked = detail, True
            return True
        if outcome == "unregistered":      # no roster row to lock it in
            gw.serial = reported
            return True
        where = gw.active_host or gw.configured_host
        if outcome == "mismatch":
            why = (f"Gateway '{gw.label or gw.id}' ({gw.id}) is locked to aGate {detail}, "
                   f"but {where} reported {reported}. Stopped. If the aGate was replaced, "
                   "remove this gateway and add it again.")
        else:
            why = (f"aGate {reported} at {where} already belongs to gateway {detail}. "
                   f"Gateway '{gw.label or gw.id}' ({gw.id}) is stopped.")
        gw.identity_error = why
        log.error("[%s] %s", gw.id, why)
        _workers.registry.beat(_wname, state=_workers.WorkerState.STOPPED, detail=why)
        try:
            await asyncio.to_thread(notifier.notify, "FranklinWH gateway stopped", why)
        except Exception as e:  # noqa: BLE001
            log.debug("[%s] Identity notice not sent: %s", gw.id, e)
        return False

    async def _resolve_identity() -> None:
        """Read the firmware manifest for this gateway's serial — which is the MQTT
        node id, and therefore the Home Assistant device identity. Leaves the
        ``"agate"`` fallback in place if the read fails; never raises."""
        nonlocal node, serial, fw
        try:
            fwb = await asyncio.to_thread(client.firmware, settings,
                                          gw.active_host or gw.configured_host)
            serial = str(fwb.get("IBG_SN", ""))
            if not await _identity_ok(serial):
                return
            node = (serial or "agate").lower()
            fw = fwb.get("IBG_VER")
            gw.firmware = fw or gw.firmware
            _hw = fwb.get("SyHdVersion")
            if _hw is not None:
                gw.sy_hd_version = _hw
        except Exception as e:  # noqa: BLE001 — never crash the loop on a read
            log.warning("[%s] Firmware read failed (using defaults): %s", gw.id, e)
        gw.node = node

    await _resolve_identity()
    if gw.identity_error:
        return
    # One line per aGate when its poller starts (#1189): model, firmware, the serial's
    # last 4 and how it was found. Never for a mock.
    if not getattr(gw, "is_mock", False):
        try:
            from . import agate_identity, devicedb as _ddb
            _hw = getattr(gw, "sy_hd_version", None)
            _m = (_ddb.gateway(_hw) or {}).get("model") if _hw is not None else None
            log.info("[%s] %s", gw.id, agate_identity.log_line(
                model=_m, firmware=fw, serial=serial,
                rec=agate_identity.found(get_store(settings), gw.id)))
        except Exception as e:  # noqa: BLE001 — a log line never stops the poller
            log.debug("[%s] Identity line skipped: %s", gw.id, e)

    # Publishing OFF means nothing of ours is left in Home Assistant. Until #98 a gateway
    # with publishing off (every mock, by default) was published anyway; once the flag is
    # honoured those devices would sit "unavailable" for ever. Remove whatever is still
    # retained for this node — verified, and a no-op when there is nothing.
    if settings.mqtt_enabled and not getattr(gw, "publish_ha", True) and serial:
        try:
            from .publish import purge as _purge
            res = await asyncio.to_thread(_purge.purge, settings, node)
            if res.get("found"):
                log.warning("[%s] Publishing is off: removed %s retained topic(s) left in Home "
                            "Assistant (%s left)", gw.id, res.get("removed"), len(res.get("left") or []))
        except Exception as e:  # noqa: BLE001 — a broker problem must not stop polling
            log.debug("[%s] Publish-off clean-up skipped: %s", gw.id, e)

    def _start_mqtt():
        """Create + start an MqttPublisher (blocking connect). Raises on failure."""
        # Each gateway is a distinct serial node → distinct HA device (collision-free).
        from . import devicedb as _ddb
        from .publish import identity as _identity
        _hw = getattr(gw, "sy_hd_version", None)
        _model = ((_ddb.gateway(_hw) or {}).get("model") if _hw is not None else None)
        # The fwh_dc ids (#252): decided once per process; this gateway moves now if its
        # old discovery configs are still on the broker.
        _store = get_store(settings)
        _move, _old = False, {}
        if _identity.decide(settings, _store) == _identity.CURRENT:
            try:
                _move, _old = _identity.pending(node, settings, _store)
            except Exception as e:  # noqa: BLE001 — then it moves on a later start
                log.info("[%s] Identity: old topics not readable (%s)", gw.id, e)
        device = entities.device_info(node, serial, fw, model=_model,
                                      is_mock=bool(getattr(gw, "is_mock", False)),
                                      moving=_move)
        def _on_control(key: str, payload: str) -> None:
            """Inbound HA control, on the MQTT network thread: lock switches change at
            once, commands get "Sent" and run in this gateway's worker (ha_commands), in
            order and once per tap. Every outcome is logged and answered."""
            from . import ha_commands
            try:
                ha_commands.on_message(key, payload, settings=settings, gw=gw,
                                       store=get_store(settings), worker=_cmd_worker,
                                       writes_enabled=client.writes_enabled(settings))
            except Exception as e:  # noqa: BLE001
                log.warning("[%s] Control %s failed: %s", gw.id, key, e)

        pub = MqttPublisher(settings, node, device, command_handler=_on_control,
                            groups=entities.enabled_from_store(get_store(settings)),
                            skip=ha_skip(settings, gw), apowers=ha_apowers(settings, gw),
                            facts=ha_facts(settings, gw))
        pub.start()
        # Last Command and the Control Locks: their state now, retained, through this new
        # publisher; later changes go through the listeners subscribed below.
        try:                       # never stops the publisher starting
            from . import command_feedback, control_lock
            _lc = command_feedback.last(gw.id)
            if _lc is not None:
                pub.publish_own("last_command", _lc)
            if getattr(pub, "controls_on", False):
                pub.publish_own("control_lock", control_lock.payload(gw.id, _store))
        except Exception as e:  # noqa: BLE001
            log.warning("[%s] Last Command / Control Lock state not published: %s", gw.id, e)
        if _move:
            _session = _identity.ha_session(_store)
            if _session is not None:
                try:
                    keys = {c["unique_id"].split(f"{_identity.CURRENT}_{node}_", 1)[1]
                            for _t, c in pub.configs}
                    res = _identity.move_node(settings, _store, node, keys, _old, _session)
                    _identity.record(_store, node, res)
                except Exception as e:  # noqa: BLE001 — publishing goes on; retried next start
                    log.warning("[%s] Identity: moving to fwh_dc failed: %s", gw.id, e)
            else:
                log.warning("[%s] Identity: %s", gw.id, _identity.NO_HA)
        return pub

    pub = None
    # HA commands run here, off the MQTT thread, in order, once per tap (ha_commands).
    from . import ha_commands as _hac
    _loop = asyncio.get_running_loop()
    _wake = asyncio.Event()           # an early poll after an HA write

    def _request_poll() -> None:
        """From the worker thread: poll again in EARLY_POLL_S, not at the next interval."""
        def _arm():
            _loop.call_later(EARLY_POLL_S, _wake.set)
        try:
            _loop.call_soon_threadsafe(_arm)
        except RuntimeError:          # the loop has closed: the bridge is stopping
            pass

    def _run_command(key: str, payload: str) -> None:
        _hac.run(key, payload, settings=settings, gw=gw, client=client,
                 store=get_store(settings),
                 publish_state=lambda st: pub.publish_state(st) if pub is not None else None,
                 request_poll=_request_poll)

    def _publish_feedback(p: dict) -> None:
        if pub is not None:
            pub.publish_own("last_command", p)

    def _publish_locks(p: dict) -> None:
        if pub is not None and getattr(pub, "controls_on", False):
            pub.publish_own("control_lock", p)

    from . import command_feedback as _cf, control_lock as _clk
    try:                  # loads the saved locks and the latest command, re-arms if overdue
        _clk.subscribe(gw.id, _publish_locks, get_store(settings))
        _cf.subscribe(gw.id, _publish_feedback, get_store(settings))
    except Exception as e:  # noqa: BLE001 — never stops the poller
        log.warning("[%s] Last Command / Control Lock not set up: %s", gw.id, e)
    _cmd_worker = _hac.CommandWorker(gw.id, _run_command,
                                     on_duplicate=lambda k, v: _cf.refused_duplicate(gw.id))

    pub = None
    last_mqtt_try = 0.0
    _MQTT_RETRY_S = MQTT_RETRY_S   # don't hammer a down broker — at most once a minute

    async def _recheck_supervisor_broker() -> bool:
        """Re-ask the Supervisor for the broker (#1192). True when it filled in a broker
        the bridge didn't have; no-op off the add-on, or with credentials the user set."""
        try:
            from .ha_supervisor import apply_supervisor_mqtt as _apply_sup
            return bool(await asyncio.to_thread(_apply_sup, settings))
        except Exception as e:  # noqa: BLE001 — never break the poll loop
            log.debug("[%s] Supervisor MQTT re-check failed: %s", gw.id, e)
            return False
    if settings.mqtt_enabled and getattr(gw, 'publish_ha', True) and not serial:
        # Do NOT publish discovery under the "agate" fallback. The node id IS the
        # Home Assistant device identity, so publishing it would:
        #   (a) leave a retained config for a device that never exists again once the
        #       real serial arrives — an orphan HA has no way to expire; and
        #   (b) in a multi-gateway install make EVERY unidentified gateway publish as
        #       the same node, merging them into one device.
        # The self-heal block below retries the identity read and starts MQTT then.
        log.warning("[%s] Serial unknown — deferring MQTT discovery until the firmware "
                    "manifest reads (retrying every %ds)", gw.id, _MQTT_RETRY_S)
        last_mqtt_try = time.time()
    elif settings.mqtt_enabled and getattr(gw, 'publish_ha', True):
        # Ask the Supervisor first (#1192): the broker is read at start-up, so a gateway
        # added after Mosquitto was installed otherwise connected with the start-up
        # placeholder (core-mosquitto, no login), was refused, and never asked again.
        await _recheck_supervisor_broker()
        try:
            pub = await asyncio.to_thread(_start_mqtt)
            gw.published_entities = len(pub.configs)
            log.info("[%s] MQTT publisher started for node=%s", gw.id, node)
        except Exception as e:  # noqa: BLE001 — metrics must keep collecting
            log.error("[%s] MQTT connect failed (%s:%s): %s — will retry every %ds",
                      gw.id, settings.mqtt_host, settings.mqtt_port, e, _MQTT_RETRY_S)
            pub = None
        last_mqtt_try = time.time()

    # The handle this loop RECORDS history through. The store itself is always open (it
    # holds the roster and settings, #81); metrics_active only decides whether samples and
    # link probes are written here.
    store = get_store(settings) if metrics_active(settings) else None
    if store is not None:
        log.info("[%s] Metrics store active (%s)", gw.id, settings.metrics_db)

    net_state: dict = {}
    net_last = 0.0
    net_seen = 0.0                   # the reading time of the net_state in use
    alarm_last = events_last = 0.0   # System view → Alarms (slow device reads)
    extras_last = 0.0                # scheduler's circuit/V2L/generator read (#698)
    load_fc_last = 0.0               # Load Forecast to HA (#713)
    tou_last = 0.0                   # TOU entities to HA (#421)
    tou_was: bool | None = None      # Time-of-Use active at the last TOU publish (#1165)
    prices_last = sd_last = 0.0      # price now and Smart Dispatch to HA (owner 2026-12-05)
    app_msg_last = 0.0               # Storm Hedge / app message entities to HA (#1047)
    cloud_solar_last = 0.0           # MPPT / remote solar entities to HA (round 3)
    next_sweep = 0.0
    sweep_gap = SWEEP_GAP_MIN_S
    prev: dict | None = None
    inserts = 0
    fail_streak = 0   # consecutive failed polls (DEF-POLLER-STALL fix 1)
    had_good = False  # a good poll since the start: the grace needs a value to keep (#1163)
    starting_since: float | None = None   # first all-zero start-up frame of a run (#309)
    off_grid_since: float | None = None   # start of this off-grid period, as first seen (#463)
    alerts_sig: tuple | None = None   # last alert summary published to MQTT (#271)
    alerts_pub_ts = 0.0
    try:
        while not stop.is_set():
            # Proof of life for this cycle (BR-36). DEGRADED while the aGate is
            # unreachable: the poller is working correctly and reporting a device
            # problem, which is not the same as the poller having died (BR-38).
            _workers.registry.beat(
                _wname,
                state=(_workers.WorkerState.DEGRADED if fail_streak
                       else _workers.WorkerState.RUNNING),
                detail=(f"{fail_streak} consecutive failed polls" if fail_streak else ""))
            # Self-heal: if MQTT never came up (broker was down at boot), retry — throttled —
            # instead of staying dead until a bridge restart.
            # publish_ha is checked HERE too: this retry used to start MQTT for a gateway
            # whose publishing is off, so a mock created with publish_ha=False was in
            # Home Assistant within one poll (#98).
            if (settings.mqtt_enabled and getattr(gw, 'publish_ha', True) and pub is None
                    and (time.time() - last_mqtt_try) >= _MQTT_RETRY_S):
                last_mqtt_try = time.time()
                # Re-ask the Supervisor first. Auto-config runs once at startup, so an
                # add-on installed before Mosquitto kept retrying the SAME unset broker
                # for ever and never noticed when Mosquitto appeared. No-op off-add-on,
                # and it leaves user-supplied credentials alone.
                await _recheck_supervisor_broker()
                if not serial:
                    await _resolve_identity()
                    if gw.identity_error:
                        break
                    if not serial:
                        log.debug("[%s] Serial still unknown — discovery stays deferred", gw.id)
                if serial:                       # never publish under the fallback node
                    try:
                        pub = await asyncio.to_thread(_start_mqtt)
                        gw.published_entities = len(pub.configs)
                        log.info("[%s] MQTT publisher started for node=%s", gw.id, node)
                    except Exception as e:  # noqa: BLE001 — quiet on repeated failures
                        log.debug("[%s] MQTT still unreachable: %s", gw.id, e)
                        pub = None
            # Started, but not connected (#1192): the broker the bridge had (the start-up
            # placeholder) refused it. When the Supervisor now names a broker, start again
            # with it, without waiting for a restart. Throttled like the retry above.
            elif (pub is not None and not pub.is_connected()
                    and (time.time() - last_mqtt_try) >= _MQTT_RETRY_S):
                last_mqtt_try = time.time()
                if await _recheck_supervisor_broker():
                    log.info("[%s] MQTT broker found via the Supervisor: reconnecting to "
                             "%s:%s", gw.id, settings.mqtt_host, settings.mqtt_port)
                    try:
                        await asyncio.to_thread(pub.stop)
                    except Exception:  # noqa: BLE001 — replaced below either way
                        pass
                    try:
                        pub = await asyncio.to_thread(_start_mqtt)
                        gw.published_entities = len(pub.configs)
                        log.info("[%s] MQTT publisher started for node=%s", gw.id, node)
                    except Exception as e:  # noqa: BLE001 — the self-heal above retries
                        log.debug("[%s] MQTT still unreachable: %s", gw.id, e)
                        pub = None
            # Honor UI-requested (re-)publish / clear of HA discovery. Never crash the loop.
            if pub and gw.mqtt_restart_requested:
                # QoS changed (#880): reconnect so the last-will and the command
                # subscription use it too, and re-publish everything at it.
                gw.mqtt_restart_requested = False
                try:
                    await asyncio.to_thread(pub.stop)
                    pub = await asyncio.to_thread(_start_mqtt)
                    gw.published_entities = len(pub.configs)
                    log.info("[%s] MQTT reconnected at QoS %d", gw.id, entities.qos())
                except Exception as e:  # noqa: BLE001 — the self-heal above retries
                    log.warning("[%s] MQTT reconnect at QoS %d failed: %s", gw.id,
                                entities.qos(), e)
                    pub = None
            if pub:
                try:
                    if gw.republish_requested:
                        _grp = entities.enabled_from_store(get_store(settings))
                        await asyncio.to_thread(pub.rebuild_discovery, _grp)
                        gw.published_entities = len(pub.configs)
                        log.info("[%s] Re-published HA discovery (UI request)", gw.id)
                        gw.republish_requested = False
                        # The lock switches' state, if the Controls group just came on.
                        from . import control_lock as _cl
                        _publish_locks(_cl.payload(gw.id, get_store(settings)))
                    # A source switched on or off since the last cycle (#711): cloud
                    # sign-in or sign-out, the Modbus client on or off. Adds or clears
                    # just those entities; nothing is sent when nothing changed.
                    if not gw.unpublish_requested:
                        await asyncio.to_thread(pub.set_skip, ha_skip(settings, gw),
                                                ha_apowers(settings, gw), ha_facts(settings, gw))
                        gw.published_entities = len(pub.configs)
                    if gw.unpublish_requested:
                        await asyncio.to_thread(pub.clear_discovery)
                        log.info("[%s] Cleared HA discovery entities (UI request)", gw.id)
                        gw.unpublish_requested = False
                except Exception as e:  # noqa: BLE001
                    log.warning("[%s] Discovery (re/un)publish failed: %s", gw.id, e)
                gw.mqtt_connected = pub.is_connected()
            # The Control Lock's re-arm, should its timer have been missed (it publishes).
            try:
                from . import control_lock as _cl
                _cl.rearm_due(get_store(settings), gw.id)
            except Exception as e:  # noqa: BLE001
                log.debug("[%s] Control lock re-arm check failed: %s", gw.id, e)
            # MQTT_DOWN (#271): only where this gateway is meant to publish and has an
            # identity to publish under; a deferred or switched-off publisher is not down.
            _want_mqtt = bool(settings.mqtt_enabled and getattr(gw, 'publish_ha', True)
                              and serial)
            alerts.set_condition(
                gw.id, "MQTT_DOWN", _want_mqtt and not (pub and pub.is_connected()),
                detail=f"Not connected to the MQTT broker {settings.mqtt_host}:"
                       f"{settings.mqtt_port}; Home Assistant entities are not updating")
            # Bridge problem (#271): on a change of the alert summary, and at least every
            # HEARTBEAT_EVERY_S (checked once per poll cycle). The heartbeat itself is the
            # alert monitor's, bridge-level, not this gateway's.
            if pub:
                try:
                    _ast = get_store(settings)
                    _asum = _ast.alert_summary() if _ast is not None else {}
                    _asig = (_asum.get("level"), _asum.get("open"), _asum.get("latest_id"),
                             _asum.get("changed_ts"))
                    if _asig != alerts_sig or \
                            time.time() - alerts_pub_ts >= entities.HEARTBEAT_EVERY_S:
                        _open = _ast.alerts(open_only=True) if _ast is not None else []
                        await asyncio.to_thread(pub.publish_alerts, entities.alerts_payload(
                            _asum, _open, gw.id))
                        alerts_sig, alerts_pub_ts = _asig, time.time()
                except Exception as e:  # noqa: BLE001 — never break the poll loop
                    log.debug("[%s] Bridge problem not published: %s", gw.id, e)
            try:
                # One-session read; power already has entity keys + canonical mode label.
                # Bound the cycle (DEF-POLLER-STALL fix 2): a full summary is ping+Modbus
                # probes+login+~6 reads, ~70s against an unreachable aGate. Cap it so the loop
                # keeps cadence; a timeout is just a failed poll (ok:False), not a crash.
                _poll_timeout = max(10, min(settings.poll_interval, 30))
                _extras = time.time() - extras_last >= DEVICE_EXTRAS_EVERY_S
                try:
                    summ = await asyncio.wait_for(
                        asyncio.to_thread(client.summary, settings,
                                          gw.active_host or gw.configured_host,
                                          mock=bool(getattr(gw, 'is_mock', False)),
                                          extras=_extras),
                        timeout=_poll_timeout)
                except asyncio.TimeoutError:
                    summ = {"ok": False, "error": f"poll timed out after {_poll_timeout}s"}
                if _extras:
                    extras_last = time.time()
                    gw.device_extras = _with_today(settings, gw, summ.get("device_extras"))
                    _ids = [u.get("id") for u in (gw.device_extras or {}).get("apowers") or []]
                    if _ids:
                        gw.apower_ids = _ids           # #1030: kept through a failed read
                        # their serials too, a serial once read kept through a failed
                        # 1105: the aPower's HA device is identified by it
                        gw.apower_serials = {**(gw.apower_serials or {}), **{
                            u.get("id"): u.get("serial")
                            for u in gw.device_extras["apowers"] if u.get("serial")}}
                if summ.get("ok") and not await _identity_ok(
                        str((summ.get("firmware") or {}).get("IBG_SN") or "")):
                    break
                # Each aPower's own firmware (1833), at start and hourly; the next
                # cycle's set_skip re-sends its device when it changed.
                if summ.get("ok"):
                    await asyncio.to_thread(refresh_apower_firmware, settings, gw, time.time())
                # An all-zero start-up frame after a reboot or reconnect (#309): client.py
                # has blanked its values. It is neither recorded nor published, so history
                # and Home Assistant never get a 0 W that was not a reading.
                starting = bool(summ.get("ok") and (summ.get("power") or {}).get("agate_starting"))
                if starting and starting_since is None:
                    starting_since = time.time()
                    log.warning("[%s] aGate reconnecting: it reports all zeros (start-up frame) "
                                "— not recorded or published until real readings return", gw.id)
                elif not starting and starting_since is not None and summ.get("ok"):
                    log.info("[%s] aGate readings returned after %.0f s of start-up frames",
                             gw.id, time.time() - starting_since)
                    starting_since = None
                st = entities.state_payload(summ)   # the keys HA's templates read (#96)
                # Battery wear (#713, hems): dispatch events and efficiency samples from
                # this poll's readings. No device read; never breaks the poll.
                if store is not None and summ.get("ok") and not starting:
                    from . import wear
                    wear.observe(store, gw.id, time.time(), summ.get("power") or {})
                # aGate network (#134): a separate light read every NET_EVERY_S, never every
                # poll (the aGate is sensitive to load, #123), and never for a mock.
                if not getattr(gw, "is_mock", False) and summ.get("ok") and \
                        time.time() - net_last >= NET_EVERY_S:
                    net_last = time.time()
                    try:
                        nb = await asyncio.wait_for(asyncio.to_thread(
                            client.network_light, settings,
                            gw.active_host or gw.configured_host), timeout=_poll_timeout)
                        net_state = troubleshoot.net_state_from_reads(nb)
                        if "wifi_ssid" in nb:     # 1111 answered (#1183)
                            from . import wifi_lan
                            wifi_lan.note_read(gw.id, nb["wifi_ssid"])
                        # On 4G while the LAN works (#614): only the aGate's own
                        # report shows it, since :9000 keeps answering.
                        gw.net_state = dict(net_state)
                        gw.net_read_ts = time.time()   # the 4G verdict's reading time (#728)
                        troubleshoot.note_local_network(gw.id, True, net_state)
                    except Exception as e:  # noqa: BLE001 — a network read never breaks the poll
                        log.debug("[%s] Network read failed: %s", gw.id, e)
                # A fresher read made elsewhere (the Network tab's probe, the read after a
                # reconnect) replaces this loop's copy, so HA stops showing the old link.
                if getattr(gw, "net_state", None) and (gw.net_read_ts or 0) > net_seen:
                    net_state, net_seen = dict(gw.net_state), float(gw.net_read_ts or 0)
                st.update(net_state)
                # System view → Alarms: aPower alarm levels every APOWER_ALARM_EVERY_S, the
                # aGate's event count every EVENTS_EVERY_S, in one session; never a mock.
                if not getattr(gw, "is_mock", False) and summ.get("ok") and \
                        time.time() - alarm_last >= APOWER_ALARM_EVERY_S:
                    alarm_last = time.time()
                    want_events = time.time() - events_last >= EVENTS_EVERY_S
                    try:
                        da = await asyncio.wait_for(asyncio.to_thread(
                            client.device_alarms, settings,
                            gw.active_host or gw.configured_host, events=want_events),
                            timeout=_poll_timeout)
                        gw.apower_alarms = da.get("apower") or None
                        gw.apower_soh = da.get("soh") or None
                        if want_events:
                            events_last = time.time()
                            gw.agate_events = da.get("events")
                        gw.device_alarms_ts = time.time()
                    except Exception as e:  # noqa: BLE001 — an alarm read never breaks the poll
                        log.debug("[%s] Device alarm read failed: %s", gw.id, e)
                # grid.offgrid_min (#463): when this off-grid period began, as this bridge
                # first saw it. A restart while off-grid starts counting from that poll.
                from .scheduler import off_grid_since as _ogs
                off_grid_since = _ogs(off_grid_since, st.get("off_grid"), time.time())
                st["off_grid_since"] = off_grid_since
                # Home Assistant (#704): circuits, V2L and the generator from the 60 s read,
                # minutes off-grid, and the alarms System view lists. Never breaks the poll.
                try:
                    from . import system_view as _sv
                    from .scheduler import device_snapshot as _dsnap
                    st.update(entities.device_payload(
                        _dsnap(summ, getattr(gw, "device_extras", None))))
                    _alarm_n = len(_sv.gateway_alarms(gw, store, time.time()))
                except Exception as e:  # noqa: BLE001
                    log.debug("[%s] HA extras not worked out: %s", gw.id, e)
                    _alarm_n = None
                st.update(entities.late_state(st, now=time.time(), alarms=_alarm_n))
                try:            # capacity and Site Timezone (round 3); never breaks the poll
                    st.update(_site_payload(settings, gw, st))
                except Exception as e:  # noqa: BLE001
                    log.debug("[%s] Capacity / timezone not worked out: %s", gw.id, e)
                # Battery Command entities (#705): the force this bridge holds on this aGate
                # and the staged values. In memory, no Modbus.
                from . import battery_control as _bc
                st.update(_bc.ha_state(gw.active_host or gw.configured_host))
                # #1030: each aPower from the 60 s device read (the count from it too when
                # the login has no FHP_NUM), the force this bridge holds, and the Modbus
                # client's ratings (cached an hour; only while the client is on).
                _units = (getattr(gw, "device_extras", None) or {}).get("apowers") or []
                st.update(entities.apower_payload(_units))
                if _units:
                    st.setdefault("apower_count", len(_units))
                st.update(_bc.force_feedback(gw.active_host or gw.configured_host))
                if not getattr(gw, "is_mock", False) and _bc.is_enabled():
                    try:
                        st.update(await asyncio.wait_for(asyncio.to_thread(
                            _bc.ha_ratings, gw.active_host or gw.configured_host),
                            timeout=_poll_timeout))
                    except Exception as e:  # noqa: BLE001 — never breaks the poll
                        log.debug("[%s] Modbus ratings not read: %s", gw.id, e)
                gw.last_state = st
                # Only a poll that READ the gateway makes the snapshot fresh (#284). A
                # failed poll stored an empty snapshot as new, so the scheduler kept
                # evaluating a dead gateway and blocked its tick on that gateway's clock
                # read (three 20 s connects) — stalling every other gateway's schedules.
                if summ.get("ok"):
                    gw.state_ts = time.time()
                # Cache the full summary for /api/summary + /api/gateways/{id}/summary so the
                # dashboard reads the poller's copy instead of a fresh device session on every
                # browser poll (fixes flicker + slow load). Keep last-GOOD values but reflect
                # the CURRENT connectivity: on a failed poll, retain values and mark stale.
                # Record the probe BEFORE acting on it (RUNTIME_DESIGN §6.9). A
                # timeout is kept distinct from a refusal: "connection refused" is the
                # device answering, a timeout is nobody answering, and flattening both
                # to False is what let the UI report Offline beside live values.
                err = str(summ.get("error") or "")
                if summ.get("ok"):
                    outcome = "ok"
                elif "timed out" in err.lower() or "timeout" in err.lower():
                    outcome = "unknown"
                else:
                    outcome = "failed"
                # Alert facts (#271), recorded whether or not metrics are on; the alert
                # monitor applies the thresholds. No address means not set up yet (#265),
                # which is not an outage.
                if gw.active_host:
                    if outcome != "ok":
                        troubleshoot.note_local_network(gw.id, False, None)
                    alerts.set_condition(
                        gw.id, "GATEWAY_UNREACHABLE", outcome != "ok",
                        detail=f"{gw.label or gw.id} is not answering on the LAN: "
                               f"{err or 'unreachable'}")
                    # Only while the gateway ANSWERS: unreachable is GATEWAY_UNREACHABLE,
                    # and raising both for one fault doubled the modal (G1, 2026-10-21).
                    alerts.set_condition(
                        gw.id, "LIVE_DATA_MISSING", outcome == "ok" and not summ.get("power"),
                        detail=f"No live data from {gw.label or gw.id}: "
                               f"{err or 'the power read failed'}")
                    # Off-grid: grid outage (owner 2026-12-05): from the off_grid_kind this
                    # poll read, the one the off_grid push uses; nothing when it can't say.
                    alerts.off_grid_outage(gw.id, summ)
                if store is not None:
                    try:
                        # All THREE legs the cycle already measured. Recording one and
                        # calling the card "Connection history" could not say which
                        # connection it meant — and ping and :502 were being measured
                        # and thrown away every poll.
                        def _record_legs():
                            interval = float(settings.poll_interval or 30)
                            main = store.record_link_probe(
                                gw.id, outcome, leg="local_9000",
                                latency_ms=summ.get("latency_ms"), error=err,
                                expected_interval_s=interval,
                                # Reported by the call that did the connecting, not
                                # assumed here — so connects_per_probe tells the truth
                                # today (1.0, a fresh socket + login every poll) and
                                # falls on its own when a held session lands.
                                connects=int(summ.get("connects") or 0))
                            # ping is informational: None means "not measured", which is
                            # not the same as a failure and must not be recorded as one.
                            png = summ.get("ping")
                            if png is not None:
                                store.record_link_probe(
                                    gw.id, "ok" if png else "failed", leg="icmp",
                                    error="" if png else "no ICMP reply",
                                    expected_interval_s=interval)
                            _record_modbus_leg(store, gw.id, summ)   # #221
                            return main
                        link = await asyncio.to_thread(_record_legs)
                        gw.link_state = link["state"]
                        # Log on the TRANSITION only. Logging the state every cycle is
                        # the alert-spam failure this design exists to prevent.
                        if link["transition"] == "down":
                            log.warning("[%s] Link down after %d consecutive failed probes: %s",
                                        gw.id, link["consecutive_failures"], err or "unreachable")
                            from . import net_changes            # #1183
                            net_changes.note(gw.id, "the aGate stopped answering")
                            try:                       # #1095: what this bridge did before it
                                from . import conn_monitor as _cm
                                _cm.box_open(gw.id, [(h or "").split(":")[0] for h in
                                                     (gw.active_host, gw.configured_host)],
                                             reason=err or "unreachable",
                                             network={**(getattr(gw, "net_state", None) or {}),
                                                      "read_ts": getattr(gw, "net_read_ts", None)})
                            except Exception as e:  # noqa: BLE001 — never stops the poll
                                log.debug("[%s] Black box not opened: %s", gw.id, e)
                        elif link["transition"] == "up":
                            log.info("[%s] Link recovered after %s",
                                     gw.id, _fmt_outage(link.get("outage_s")))
                            from . import net_changes            # #1183
                            net_changes.note(gw.id, "the aGate answered again after "
                                                    f"{_fmt_outage(link.get('outage_s'))}")
                            # The aGate may have restarted: read its DER switches afresh.
                            client.forget_der_comms(gw.active_host or gw.configured_host)
                            client.forget_slow_reads(gw.active_host or gw.configured_host)
                            client.mode_list_due(gw.active_host or gw.configured_host)   # #1107
                            try:
                                from . import conn_monitor as _cm
                                _cm.box_close(gw.id, link.get("outage_s"))
                            except Exception as e:  # noqa: BLE001 — never stops the poll
                                log.debug("[%s] Black box not closed: %s", gw.id, e)
                    except Exception as e:  # noqa: BLE001 — bookkeeping must not stop polling
                        log.debug("[%s] Link history not recorded: %s", gw.id, e)
                if summ.get("ok"):
                    had_good = True
                    if fail_streak:
                        log.info("[%s] Poll recovered after %d failed cycle(s)", gw.id, fail_streak)
                        fail_streak = 0
                else:
                    fail_streak += 1
                    # First failure + every 10th thereafter — so an outage is self-evident in
                    # the (durable) log without flooding it. Recording pauses; last-good stays cached.
                    if fail_streak == 1 or fail_streak % 10 == 0:
                        log.warning("[%s] Poll failed (%d in a row): %s — recording paused, "
                                    "last-good cached", gw.id, fail_streak,
                                    summ.get("error") or "unreachable")
                gw.fail_streak = fail_streak     # the top bar's pill reads it
                _cache_summary(gw, summ)
                if pub:
                    # A failed poll publishes no state (#176): it would be built from the
                    # failed summary, empty values retained in HA. Offline only; the last
                    # good state stays retained until a poll succeeds.
                    if not starting and summ.get("ok"):
                        pub.publish_state(st)
                    pub.publish_availability(ha_online(bool(summ.get("ok")), fail_streak,
                                                       had_good))
                    # Load Forecast (#713): hems on the stored history, off the poll's
                    # thread, every half hour. Never breaks the poll.
                    if store is not None and time.time() - load_fc_last >= LOAD_FORECAST_EVERY_S:
                        load_fc_last = time.time()
                        try:
                            from . import load_forecast
                            lf = await asyncio.to_thread(load_forecast.ha_payload, store,
                                                         settings, gw.id)
                            if lf is not None:
                                pub.publish_load_forecast(lf)
                        except Exception as e:  # noqa: BLE001
                            log.debug("[%s] Load forecast not published: %s", gw.id, e)
                    # TOU entities (#421, #656): from the latest copy of the schedule,
                    # no cloud read; only while the cloud is set up for this gateway.
                    # At once when the aGate enters or leaves Time-of-Use (#1165).
                    tou_on = entities.tou_mode_active(gw.last_summary)
                    if (store is not None
                            and (time.time() - tou_last >= TOU_EVERY_S
                                 or (tou_on is not None and tou_on != tou_was))
                            and "tou_schedule" not in ha_skip(settings, gw)):
                        tou_last = time.time()
                        if tou_on is not None:
                            tou_was = tou_on
                        try:
                            from . import cloud_tou, site_time
                            tp = cloud_tou.ha_payload(
                                cloud_tou.latest(store, gw.id),
                                site_time.now_known(gw.active_host or gw.configured_host),
                                tou_on)
                            if tp is not None:
                                pub.publish_tou(tp)
                        except Exception as e:  # noqa: BLE001
                            log.debug("[%s] TOU entities not published: %s", gw.id, e)
                    # Import/Export Price Now and Tariff Type: the Prices tab's price now,
                    # every minute. No device read; never breaks the poll.
                    if store is not None and time.time() - prices_last >= PRICES_EVERY_S:
                        prices_last = time.time()
                        try:
                            from . import dynamic_price
                            pub.publish_own("prices", await asyncio.to_thread(
                                dynamic_price.ha_payload, settings, store, gw.id, time.time()))
                        except Exception as e:  # noqa: BLE001
                            log.debug("[%s] Price entities not published: %s", gw.id, e)
                    # Smart Dispatch: Auto, the next action and today's cost, while it is
                    # set up for this gateway. Every 5 minutes; never breaks the poll.
                    if (store is not None and time.time() - sd_last >= SMART_DISPATCH_EVERY_S
                            and "smart_dispatch_auto" not in ha_skip(settings, gw)):
                        sd_last = time.time()
                        try:
                            from . import smart_dispatch
                            sdp = await asyncio.to_thread(smart_dispatch.ha_payload, store,
                                                          settings, gw.id, time.time())
                            if sdp is not None:
                                pub.publish_own("smart_dispatch", sdp)
                        except Exception as e:  # noqa: BLE001
                            log.debug("[%s] Smart Dispatch entities not published: %s", gw.id, e)
                    # aPower S MPPT and remote solar (round 3): from the cloud status pass's
                    # last get_stats, no cloud read; only while the cloud is set up and the
                    # install has them. Stale (15 min) is unavailable.
                    if (time.time() - cloud_solar_last >= TOU_EVERY_S
                            and not entities.CLOUD_SOLAR_KEYS <= ha_skip(settings, gw)):
                        cloud_solar_last = time.time()
                        try:
                            from . import cloud_status
                            pub.publish_own("cloud_solar", entities.cloud_solar_payload(
                                gw.cloud_solar, gw.cloud_solar_ts, time.time(),
                                cloud_status.STALE_AFTER_S))
                        except Exception as e:  # noqa: BLE001
                            log.debug("[%s] Cloud solar entities not published: %s", gw.id, e)
                    # Storm Hedge Active and Last FranklinWH Message (#1047): from what
                    # the cloud watcher stored, no cloud read; only while the cloud is set up.
                    if (store is not None and time.time() - app_msg_last >= TOU_EVERY_S
                            and "storm_hedge_active" not in ha_skip(settings, gw)):
                        app_msg_last = time.time()
                        try:
                            from . import cloud_messages
                            pub.publish_franklinwh_app(
                                await asyncio.to_thread(cloud_messages.ha_payload, store, gw))
                        except Exception as e:  # noqa: BLE001
                            log.debug("[%s] FranklinWH app entities not published: %s", gw.id, e)
                for title, msg in transitions(prev, summ, gw.label or gw.id, gateway_id=gw.id):
                    await asyncio.to_thread(notifier.notify, title, msg)
                # Configurable companion-push triggers + delivery log (FEAT-NOTIFY).
                try:
                    _st = get_store(settings)
                    if _st is not None:
                        _cfg = notify_engine.config(_st)
                        _cap = constants.values(_st).get("battery_capacity_kwh")
                        # A requested reboot (#1077): its own end, back or not back.
                        from . import reboot_window
                        # Open before this poll: the poll that closes it still holds the
                        # generic offline / online pair back (its own push says "back").
                        _rb_open = reboot_window.active(gw.id) is not None
                        _rb = reboot_window.observe(
                            gw.id, ok=bool(summ.get("ok")),
                            starting=bool((summ.get("power") or {}).get("agate_starting")))
                        if _rb:
                            await asyncio.to_thread(
                                notify_engine.fire, _st,
                                "agate_back" if _rb[0] == "back" else "agate_not_back",
                                gateway=gw.label or gw.id, cfg=_cfg, gateway_id=gw.id,
                                took=reboot_window.took_text(_rb[1]))
                        for ev, vals in notify_engine.evaluate(summ, prev, _cfg,
                                                               capacity_kwh=_cap,
                                                               gateway_id=gw.id,
                                                               rebooting=_rb_open):
                            await asyncio.to_thread(notify_engine.fire, _st, ev,
                                                    gateway=gw.label or gw.id, cfg=_cfg,
                                                    gateway_id=gw.id, **vals)
                        # Still off-grid: a reminder every N minutes (#763).
                        await asyncio.to_thread(notify_engine.offgrid_reminder, _st, gw.id,
                                                gw.label or gw.id, summ, _cfg, _cap, time.time())
                        # Grid charging in Self-Consumption that nothing explains (#1047):
                        # a fact each poll; the alert monitor holds it 10 minutes.
                        if summ.get("ok"):
                            from . import cloud_messages, grid_charge_watch
                            _host = gw.active_host or gw.configured_host
                            _why = await asyncio.to_thread(grid_charge_watch.explanations,
                                                           _st, gw, _host)
                            grid_charge_watch.check(gw.id, summ, storm=cloud_messages.storm_now(gw),
                                                    **_why)
                        # Today's solar won't fill the battery (#676): once a day.
                        if summ.get("ok"):
                            await asyncio.to_thread(
                                solar_fill.check_gateway, _st, settings, gw.id, gw.label or gw.id,
                                (summ.get("power") or {}).get("soc"), time.time())
                except Exception as e:  # noqa: BLE001 — never let notifications break the poll
                    log.debug("Notify engine pass failed: %s", e)
                prev = summ

                # Cloud-credential re-check. Reserve SoC is cloud-owned, so a revoked
                # password silently disables reserve control — and without this the
                # stale "valid" verdict would sit on screen until someone attempted a
                # write. Rate-limited to REVALIDATE_AFTER_S, skipped entirely when the
                # breaker is locked, and never allowed to disturb the poll loop.
                try:
                    if providers.revalidate_due(settings):
                        before = providers.cloud_auth_status().get("state")
                        # Bounded: the cloud library allows 30s per request and this
                        # makes up to three, so an unbounded call could stall the
                        # device poll loop for ~90s. A timeout is not an auth verdict.
                        after = (await asyncio.wait_for(
                            asyncio.to_thread(providers.validate_cloud, settings),
                            timeout=providers.VALIDATE_TIMEOUT_S)).get("state")
                        if after != before:
                            log.warning("Cloud auth state %s -> %s", before, after)
                            if after in ("invalid", "locked"):
                                await asyncio.to_thread(
                                    notifier.notify,
                                    "FranklinWH cloud credentials rejected",
                                    "Reserve-SoC control is unavailable until the cloud "
                                    "credentials are corrected in Settings.")
                except asyncio.TimeoutError:
                    log.warning("Cloud revalidation timed out after %ss — skipped",
                                providers.VALIDATE_TIMEOUT_S)
                except Exception as e:  # noqa: BLE001 — never kill the loop over this
                    log.debug("Cloud revalidation skipped: %s", e)

                # The scheduler no longer runs here. It was a passenger on this loop,
                # which meant it inherited the poll interval as its resolution and died
                # with its host — one gateway's failure stopped ALL scheduling. It is now
                # its own worker (scheduler_worker.py) reading the snapshot stamped above.

                if summ.get("ok"):
                    fwb2 = summ.get("firmware") or {}
                    # Record a history sample tagged with this gateway. A DB error must not
                    # kill the loop — log and continue.
                    if store is not None and not starting:
                        try:
                            await asyncio.to_thread(
                                store.insert, st, int(time.time()), gw.serial or gw.id,
                                summ.get("tou_tiers"), summ)
                            inserts += 1
                            if inserts % 20 == 0:
                                # hourly per database: delete past retention, then keep
                                # samples older than 10 days as 5-minute rows (#540); it logs.
                                # Battery recordings go by their own age and size limits.
                                await asyncio.to_thread(
                                    lambda: maybe_maintain(
                                        store, settings.metrics_retention_days,
                                        bms_keep_days=settings.bms_keep_days,
                                        bms_max_mb=settings.bms_max_mb))
                        except Exception as e:  # noqa: BLE001
                            log.warning("[%s] Metrics write failed: %s", gw.id, e)

                    fw_now = fwb2.get("IBG_VER")
                    if fw_now:
                        gw.firmware = fw_now
                    # OTA-change detection, against the version kept per gateway, so an
                    # update during a bridge restart is seen too.
                    fw_before = (await asyncio.to_thread(firmware_watch.observe, store,
                                                         gw.id, fw_now)
                                 if fw_now and not getattr(gw, "is_mock", False) else None)
                    if fw_before:
                        log.warning("[%s] Firmware changed: %s → %s", gw.id, fw_before, fw_now)
                        fw_msg = firmware_watch.message(gw.label or gw.id, fw_before, fw_now)
                        await asyncio.to_thread(
                            notifier.notify, "FranklinWH firmware updated", fw_msg)
                        await asyncio.to_thread(alerts.raise_event, store, gw.id,
                                                "FIRMWARE_CHANGED", fw_msg)
                elif not getattr(gw, "is_mock", False):            # re-discover on failure
                    # A /24 sweep is heavy on a struggling aGate and the Wi-Fi (#123). Sweep
                    # only when the gateway has really gone from its address: several failed
                    # polls in a row AND its known address answers neither ping nor :9000.
                    # Then back off (5 → 10 → … 60 min) while it stays gone.
                    now = time.time()
                    # The Re-discover button (#374) skips the wait, not the address check.
                    if ((fail_streak >= REDISCOVER_AFTER_FAILS and now >= next_sweep)
                            or gw.rediscover_requested):
                        gw.rediscover_requested = False
                        here = await asyncio.to_thread(client.still_at_address,
                                                     gw.active_host or gw.configured_host)
                        if here:
                            log.info("[%s] %s still answers — not sweeping the network",
                                     gw.id, gw.active_host)
                        else:
                            next_sweep = now + sweep_gap
                            sweep_gap = min(sweep_gap * 2, SWEEP_GAP_MAX_S)
                            # Hosts the other gateways use are never adopted (#356).
                            taken = {h for g in _all_gateways() if g.id != gw.id
                                     for h in (g.active_host, g.configured_host) if h}
                            newhost = await asyncio.to_thread(
                                client.rediscover, settings,
                                gw.active_host or gw.configured_host, gw.serial,
                                taken=taken)
                            if newhost and newhost != gw.active_host:   # it really moved
                                gw.active_host = newhost
                                await asyncio.to_thread(
                                    notifier.notify, "FranklinWH aGate moved",
                                    f"{gw.label or gw.id} re-discovered on the LAN at {newhost}.")
            except Exception as e:  # noqa: BLE001
                log.warning("[%s] Poll failed: %s", gw.id, e)
                if pub:
                    pub.publish_availability(False)
            await _wait_next(stop, _wake, settings.poll_interval)
    except asyncio.CancelledError:
        raise
    except BaseException as exc:    # noqa: BLE001
        # Previously this loop had no `except`, so an unhandled exception ended the task
        # and nothing retrieved task.exception(). Polling, metrics, MQTT publishing and
        # (until phase 1) scheduling for this gateway all stopped together, permanently,
        # while /api/live still reported healthy because it does no gateway I/O. The
        # supervisor now sees it, but it must also be stated plainly in the log.
        log.exception("[%s] Poller crashed — polling, metrics and publishing have stopped "
                      "for this gateway until it is restarted", gw.id)
        _workers.registry.beat(_wname, state=_workers.WorkerState.CRASHED,
                               detail=f"{type(exc).__name__}: {exc}")
        raise
    finally:
        _cmd_worker.stop()
        try:
            from . import command_feedback, control_lock
            command_feedback.unsubscribe(gw.id)
            control_lock.unsubscribe(gw.id)
        except Exception:  # noqa: BLE001
            pass
        if pub:
            await asyncio.to_thread(pub.stop)
            log.info("[%s] MQTT publisher stopped", gw.id)
