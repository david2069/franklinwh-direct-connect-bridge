"""Stored alerts (#271), built to the shared spec v1 on franklinwh-modbus-bridge#324.

Two kinds of record:

* an **event** (a command refused, a schedule that failed) is raised inline at its source
  and stays open until it is acknowledged;
* a **condition** (gateway unreachable, live data missing) is active while the fault
  lasts and gets a ``resolved_ts`` when it clears. Acknowledging it stops the modal, not
  the indicator.

Sources do not decide when a condition opens. They publish a FACT — "this is bad now",
"this is good now" — with :func:`set_condition`, and the :class:`AlertMonitor` applies
the catalogue's open/resolve thresholds every 15 s. That keeps the thresholds in one
place, so a 30 s poll and a 5 s supervisor pass cannot disagree about what 5 minutes is.

Delivery goes through an outbox (``alert_deliveries``). The alert row is written first;
the Home Assistant notification is sent afterwards by the monitor, retried with back-off.
A failed delivery never blocks or loses the alert — the bridge stays the record.

Every raise, merge, resolve and acknowledgement is also one line in the app log (WARNING
for a raise, INFO for a resolve or an acknowledgement), whether or not it was delivered.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time

from . import workers as _workers

log = logging.getLogger("franklinwh_direct_connect_bridge.alerts")

EVENT = "event"
CONDITION = "condition"
WARNING = "warning"
CRITICAL = "critical"

#: The shared code catalogue (spec §2). `open_s` / `resolve_s` are how long a condition
#: must be continuously bad / good before it opens / resolves. Fixed defaults for now.
#: WORKER_STALLED's threshold is the supervisor's own staleness verdict, so the monitor
#: opens and resolves it as soon as that verdict changes.
CATALOGUE: dict[str, dict] = {
    "GATEWAY_UNREACHABLE": {"kind": CONDITION, "severity": CRITICAL,
                            "open_s": 300, "resolve_s": 120,
                            "title": "aGate unreachable"},
    # The LAN works but the aGate's internet goes over 4G (#614): 4G is its active link and
    # Wi-Fi is on standby (1118 / the cloud say no more than that, #728). Held 5 min, so a
    # transport dip during roaming (seconds) never raises it.
    "AGATE_ON_4G": {"kind": CONDITION, "severity": WARNING,
                    "open_s": 300, "resolve_s": 120,
                    "title": "aGate is using 4G — Wi-Fi is on standby"},
    # Still on 4G past the gateway's threshold (#944, default 30 min; 4G-only sites never).
    # The threshold is applied when the fact is published, so it opens at once.
    "AGATE_STILL_ON_4G": {"kind": CONDITION, "severity": WARNING,
                          "open_s": 0, "resolve_s": 120,
                          "title": "aGate still on 4G"},
    # A site set as "4G only" (#944): its one path to the internet is down.
    "AGATE_4G_DOWN": {"kind": CONDITION, "severity": CRITICAL,
                      "open_s": 300, "resolve_s": 120,
                      "title": "4G is down on a 4G-only aGate"},
    "LIVE_DATA_MISSING": {"kind": CONDITION, "severity": CRITICAL,
                          "open_s": 120, "resolve_s": 60,
                          "title": "Live data missing"},
    "DATA_MISSING_PARTIAL": {"kind": CONDITION, "severity": WARNING,
                             "open_s": 120, "resolve_s": 60,
                             "title": "Some live data missing"},
    "MQTT_DOWN": {"kind": CONDITION, "severity": WARNING,
                  "open_s": 300, "resolve_s": 120,
                  "title": "MQTT broker disconnected"},
    "HA_UNREACHABLE": {"kind": CONDITION, "severity": WARNING,
                       "open_s": 300, "resolve_s": 120,
                       "title": "Home Assistant unreachable"},
    "WORKER_STALLED": {"kind": CONDITION, "severity": CRITICAL,
                       "open_s": 0, "resolve_s": 0,
                       "title": "Background worker stalled"},
    "COMMAND_REFUSED": {"kind": EVENT, "severity": CRITICAL,
                        "title": "Command refused"},
    "COMMAND_UNCONFIRMED": {"kind": EVENT, "severity": CRITICAL,
                            "title": "Command not confirmed"},
    "WRITE_IGNORED": {"kind": EVENT, "severity": CRITICAL,
                      "title": "Write ignored by the aGate"},
    "SCHEDULE_FAILED": {"kind": EVENT, "severity": CRITICAL,
                        "title": "Scheduled action failed"},
    # A window that closed with no success (#581): a warning, worded apart from a failure.
    "SCHEDULE_MISSED": {"kind": EVENT, "severity": WARNING,
                        "title": "Scheduled run missed"},
    "RESTART_DURING_COMMAND": {"kind": EVENT, "severity": CRITICAL,
                               "title": "Bridge restarted during a command"},
    "EXTERNAL_SETPOINT": {"kind": EVENT, "severity": WARNING,
                          "title": "Setpoint changed outside the bridge"},
    "INTERNAL_ERROR": {"kind": EVENT, "severity": WARNING,
                       "title": "Internal error"},
    # #1047: the battery charges from the grid in Self-Consumption for 10 minutes and
    # nothing the bridge knows of explains it (grid_charge_watch); the Storm Hedge fallback.
    "GRID_CHARGE_SELF_CONSUMPTION": {"kind": CONDITION, "severity": WARNING,
                                     "open_s": 600, "resolve_s": 120,
                                     "title": "Battery charging from the grid in Self-Consumption"},
    # The aGate is islanded and nobody asked for it (owner 2026-12-05): client._off_grid_kind
    # "outage", the same reading the off_grid notification words. A user-requested off-grid
    # is a notification only. Opens at once, as the notification does.
    "OFF_GRID_OUTAGE": {"kind": CONDITION, "severity": CRITICAL,
                        "open_s": 0, "resolve_s": 120,
                        "title": "Off-grid: grid outage"},
    # The aGate's firmware changed, also across a bridge restart (owner 2026-12-03). Critical
    # so it shows the dialog and reaches HA: behaviour can change with firmware.
    "FIRMWARE_CHANGED": {"kind": EVENT, "severity": CRITICAL,
                         "title": "aGate firmware updated"},
}

#: Events of the same code within this window merge into the open, unacknowledged alert.
MERGE_WINDOW_S = 600
#: INTERNAL_ERROR is raised at most once per code per hour; repeats are counted on it.
INTERNAL_ERROR_EVERY_S = 3600
#: Who may acknowledge, recorded as `source:<name>`. This bridge has no users.
ACK_SOURCES = ("ui", "api", "ha")
#: The Home Assistant persistent notification's id, so a later dismiss can find it.
HA_NOTIFICATION_ID = "fwh_dc_alert_{id}"
#: Outbox channels.
CH_HA_CREATE = "ha_persistent"
CH_HA_DISMISS = "ha_dismiss"
#: Monitor cadence and the delivery back-off (15 s → 10 min).
MONITOR_EVERY_S = 15.0
RETRY_BASE_S = 15.0
RETRY_CAP_S = 600.0
WORKER_NAME = "alert-monitor"

# ── facts: what the sources last said, in memory ────────────────────────────────
# (gateway_id, code) -> {"bad": bool, "since": ts the current state began, "detail": str}
_facts: dict[tuple[str, str], dict] = {}
_facts_lock = threading.Lock()
#: Outbox back-off is held here rather than in the table: after a restart every owed
#: delivery is simply tried again, which is what a restart should do.
_next_try: dict[tuple[int, str], float] = {}


def set_condition(gateway_id: str, code: str, bad: bool, now: float | None = None,
                  detail: str = "") -> None:
    """Publish one fact about a condition. Cheap, never raises, never touches the DB:
    the monitor turns facts into alerts. ``since`` moves only when the fact flips, so
    a run of bad reports is measured from its first one."""
    if CATALOGUE.get(code, {}).get("kind") != CONDITION:
        return
    ts = float(now if now is not None else time.time())
    key = (gateway_id or "", code)
    with _facts_lock:
        cur = _facts.get(key)
        if cur is None or cur["bad"] != bool(bad):
            _facts[key] = {"bad": bool(bad), "since": ts, "detail": detail}
        elif detail:
            cur["detail"] = detail


def facts() -> dict[tuple[str, str], dict]:
    with _facts_lock:
        return {k: dict(v) for k, v in _facts.items()}


def recovery(row: dict, now: float | None = None) -> dict | None:
    """An open condition whose fault has cleared but has not yet held good for its
    ``resolve_s``: ``{"since", "resolves_in_s"}``, else None (#614). The banner says
    "confirming" from this rather than "unreachable" while the link is already back."""
    if row.get("kind") != CONDITION or row.get("resolved_ts"):
        return None
    f = facts().get((row.get("gateway_id") or "", row.get("code")))
    if f is None or f["bad"]:
        return None
    ts = float(now if now is not None else time.time())
    left = float(f["since"]) + CATALOGUE[row["code"]]["resolve_s"] - ts
    return {"since": float(f["since"]), "resolves_in_s": max(0, int(round(left)))}


def forget_gateway(store, gateway_id: str, now: float | None = None) -> list[int]:
    """A gateway was removed: drop its facts and resolve its open conditions, which no
    source will ever report on again (G1, 2026-10-21: they stayed open for good).
    Events stay as they are — they are history, closed by acknowledgement."""
    ts = float(now if now is not None else time.time())
    with _facts_lock:
        for k in [k for k in _facts if k[0] == gateway_id]:
            del _facts[k]
    closed: list[int] = []
    if store is None or not gateway_id:
        return closed
    for code, spec in CATALOGUE.items():
        if spec.get("kind") != CONDITION:
            continue
        try:
            cur = store.open_condition(gateway_id, code)
            if cur is not None:
                store.resolve_alert(cur["id"], resolved_ts=ts)
                log.info("Alert #%s %s %sresolved: gateway removed", cur["id"], _named(code),
                         _gw_tag(gateway_id))
                closed.append(cur["id"])
        except Exception as e:  # noqa: BLE001
            log.warning("Alert %s %snot resolved on removal: %s", _named(code), _gw_tag(gateway_id), e)
    return closed


def reset() -> None:
    """Test hook — forget every fact and back-off."""
    with _facts_lock:
        _facts.clear()
    _next_try.clear()


def _named(code: str) -> str:
    """An alert for people to read: its title, then its code (owner 2026-12-07: no bare
    AGATE_ON_4G in the log). The code stays, for search and filters."""
    title = (CATALOGUE.get(code) or {}).get("title") if isinstance(code, str) else None
    return f"{title} ({code})" if title else str(code)


def _gw_tag(gateway_id: str) -> str:
    return f"[{gateway_id}] " if gateway_id else ""


# ── events ──────────────────────────────────────────────────────────────────────
#: Words that mean nothing answered. "no frame" is franklinwh-direct-connect-api's own
#: TimeoutError text ("no frame 1728 within 20s", transport.py).
_TIMED_OUT = ("timeout", "timed out", "time out", "no frame")


def command_alert_title(result) -> str | None:
    """COMMAND_REFUSED's title for a control that failed (#1105): "Command timed out
    (outcome unknown)" when nothing answered, since the aGate may still have applied it;
    None (the catalogue's "Command refused") otherwise. The code stays COMMAND_REFUSED."""
    text = str(result or "").lower()
    return "Command timed out (outcome unknown)" if any(t in text for t in _TIMED_OUT) else None


def raise_event(store, gateway_id: str | None, code: str, message: str, *,
                title: str | None = None, severity: str | None = None,
                now: float | None = None) -> int | None:
    """Record one event and return its alert id (None if it could not be recorded).

    Dedup (spec §3): an event of the same code and gateway within MERGE_WINDOW_S of the
    open, unacknowledged one merges into it — count + 1, last_ts moves — rather than
    queueing a second modal. Never raises: an alert must never break the thing it
    reports on."""
    if store is None:
        return None
    try:
        spec = CATALOGUE[code]
        if spec["kind"] != EVENT:
            raise ValueError(f"{code} is not an event")
        ts = float(now if now is not None else time.time())
        gw = gateway_id or ""
        sev = severity or spec["severity"]
        ttl = title or spec["title"]
        if code == "INTERNAL_ERROR":
            prev = store.latest_alert(gw, code)
            if prev and ts - float(prev["opened_ts"]) < INTERNAL_ERROR_EVERY_S:
                store.merge_alert(prev["id"], message=None, now=ts)
                log.warning("Alert %s %s(rate-limited, counted on #%s): %s",
                            code, _gw_tag(gw), prev["id"], message)
                return int(prev["id"])
        prev = store.latest_alert(gw, code, unacked=True)
        if prev and ts - float(prev["last_ts"]) <= MERGE_WINDOW_S:
            store.merge_alert(prev["id"], message=message, now=ts)
            log.warning("Alert #%s %s %s(repeat %d): %s", prev["id"], _named(code), _gw_tag(gw),
                        int(prev["count"]) + 1, message)
            return int(prev["id"])
        aid = store.insert_alert(gateway_id=gw, kind=EVENT, severity=sev, code=code,
                                 title=ttl, message=message, opened_ts=ts)
        log.warning("Alert #%s %s %s%s: %s", aid, _named(code), _gw_tag(gw), sev, message)
        _queue_delivery(store, aid, sev)
        return aid
    except Exception as e:  # noqa: BLE001
        log.warning("Alert %s not recorded: %s — %s", _named(code), e, message)
        return None


def _queue_delivery(store, alert_id: int, severity: str) -> None:
    """Critical alerts ALWAYS get a Home Assistant persistent notification (addendum
    §6): independent of any companion device. Written to the outbox, sent later."""
    if severity == CRITICAL:
        try:
            store.queue_delivery(alert_id, CH_HA_CREATE)
        except Exception as e:  # noqa: BLE001
            log.warning("Alert #%s delivery not queued: %s", alert_id, e)


# ── conditions ──────────────────────────────────────────────────────────────────
def evaluate(store, now: float | None = None) -> list[dict]:
    """Apply the thresholds to every fact. Returns what changed, as
    ``[{"id", "code", "gateway_id", "change": "opened"|"resolved"}]``."""
    if store is None:
        return []
    ts = float(now if now is not None else time.time())
    changes: list[dict] = []
    for (gw, code), f in facts().items():
        spec = CATALOGUE[code]
        held = ts - float(f["since"])
        try:
            cur = store.open_condition(gw, code)
            if f["bad"]:
                if cur is not None:
                    store.touch_alert(cur["id"], now=ts)
                elif held >= spec["open_s"]:
                    msg = f["detail"] or spec["title"]
                    # Dated from when the fault BEGAN, not from when it crossed the
                    # threshold, so "since 09:54" is the truth.
                    aid = store.insert_alert(
                        gateway_id=gw, kind=CONDITION, severity=spec["severity"],
                        code=code, title=spec["title"], message=msg,
                        opened_ts=float(f["since"]), last_ts=ts)
                    log.warning("Alert #%s %s %s%s: %s", aid, _named(code), _gw_tag(gw),
                                spec["severity"], msg)
                    _queue_delivery(store, aid, spec["severity"])
                    changes.append({"id": aid, "code": code, "gateway_id": gw,
                                    "change": "opened"})
            elif cur is not None and held >= spec["resolve_s"]:
                # Resolved at the moment it became good, for the same reason.
                store.resolve_alert(cur["id"], resolved_ts=float(f["since"]))
                from .durations import fmt_duration
                log.info("Alert #%s %s %sresolved after %s", cur["id"], _named(code), _gw_tag(gw),
                         fmt_duration(float(f["since"]) - float(cur["opened_ts"])))
                changes.append({"id": cur["id"], "code": code, "gateway_id": gw,
                                "change": "resolved"})
        except Exception as e:  # noqa: BLE001 — one bad fact must not stop the rest
            log.warning("Alert %s %snot evaluated: %s", _named(code), _gw_tag(gw), e)
    return changes


# ── OFF_GRID_OUTAGE (from the poll's off_grid_kind) ─────────────────────────────
def off_grid_outage(gateway_id: str, summ: dict, now: float | None = None) -> bool | None:
    """Publish this poll's OFF_GRID_OUTAGE fact from ``off_grid_kind``, the reading the
    notify engine's off_grid push uses: bad while it is ``"outage"``, good once the grid
    is back or the kind is ``"simulated"``. Nothing is published when the poll could not
    say (no reading, an aGate starting up, or off-grid with the kind unknown), so a missed
    reading neither opens nor ends an episode."""
    p = (summ or {}).get("power") or {}
    if not (summ or {}).get("ok") or "off_grid" not in p or p.get("agate_starting"):
        return None
    if not p.get("off_grid"):
        bad = False
    elif p.get("off_grid_kind") == "outage":
        bad = True
    elif p.get("off_grid_kind") == "simulated":
        bad = False
    else:
        return None
    set_condition(gateway_id, "OFF_GRID_OUTAGE", bad, now=now,
                  detail="The aGate is off-grid with no off-grid request: a grid outage. The "
                         "home runs from the battery until the grid returns." if bad else "")
    return bad


# ── WORKER_STALLED (from the supervisor's own verdict) ─────────────────────────
def _worker_gateway(w) -> str:
    scope = getattr(w, "scope", "") or ""
    return scope.split(":", 1)[1] if scope.startswith("gateway:") else ""


def on_worker_transition(w, reason: str, now: float | None = None) -> None:
    """The supervisor's on_transition hook. UNRESPONSIVE and CRASHED are the stalls;
    the supervisor has already applied its liveness threshold, so this is not
    re-derived — the fact is set and the monitor opens it on its next pass."""
    if w.state in (_workers.WorkerState.UNRESPONSIVE, _workers.WorkerState.CRASHED):
        set_condition(_worker_gateway(w), "WORKER_STALLED", True, now=now,
                      detail=f"{w.name} is {w.state.value}: {reason}")


def check_workers(registry, now: float | None = None) -> None:
    """Clear a WORKER_STALLED fact once every worker in its scope is healthy again
    (beating, or replaced by a restart). Opening stays with the supervisor's hook."""
    stalled = {k for k, f in facts().items() if k[1] == "WORKER_STALLED" and f["bad"]}
    if not stalled:
        return
    bad_scopes = {_worker_gateway(w) for w in registry.all()
                  if w.is_broken or w.beat_is_stale}
    for gw, code in stalled:
        if gw not in bad_scopes:
            set_condition(gw, code, False, now=now)


# ── acknowledgement ─────────────────────────────────────────────────────────────
def ack(store, alert_id: int, source: str, now: float | None = None) -> dict | None:
    """Acknowledge one alert for everyone, recording ``source:<source>`` and when.
    Returns the row (None if it does not exist). A Home Assistant notification that
    was created is dismissed through the outbox; a dismiss in HA is NOT an ack."""
    if source not in ACK_SOURCES:
        raise ValueError(f"source must be one of {', '.join(ACK_SOURCES)}")
    ts = float(now if now is not None else time.time())
    before = store.alert(alert_id)
    if before is None:
        return None
    row = store.ack_alert(alert_id, acked_by=f"source:{source}", now=ts)
    if before.get("acked_ts") is None:
        log.info("Alert #%s %s %sacknowledged by source:%s", alert_id, _named(row["code"]),
                 _gw_tag(row["gateway_id"]), source)
        if any(d["channel"] == CH_HA_CREATE for d in store.alert_deliveries(alert_id)):
            store.queue_delivery(alert_id, CH_HA_DISMISS)
    return row


def dismiss(store, alert_id: int, source: str, now: float | None = None) -> dict | None:
    """Dismiss one alert's bar for everyone (#727): it stays listed, and a condition stays
    open until it resolves, but the bar under the top bar is hidden. A new occurrence is
    a new alert, so it shows again. Dismissing also acknowledges."""
    if source not in ACK_SOURCES:
        raise ValueError(f"source must be one of {', '.join(ACK_SOURCES)}")
    ts = float(now if now is not None else time.time())
    if ack(store, alert_id, source, now=ts) is None:
        return None
    before = store.alert(alert_id)
    row = store.dismiss_alert(alert_id, dismissed_by=f"source:{source}", now=ts)
    if before.get("dismissed_ts") is None:
        log.info("Alert #%s %s %sdismissed by source:%s", alert_id, _named(row["code"]),
                 _gw_tag(row["gateway_id"]), source)
    return row


def bulk(store, ids, action: str, source: str, now: float | None = None) -> dict:
    """Acknowledge or dismiss several alerts at once (#1230), each by the single-alert
    rules: a critical alert not yet acknowledged is acknowledged only in its own dialog
    ("I understand"), and only an active condition whose bar is still shown can be
    dismissed. The rest are skipped with the reason, never refused as a whole."""
    if action not in ("ack", "dismiss"):
        raise ValueError("action must be ack or dismiss")
    if source not in ACK_SOURCES:
        raise ValueError(f"source must be one of {', '.join(ACK_SOURCES)}")
    ts = float(now if now is not None else time.time())
    done: list[int] = []
    skipped: list[dict] = []
    for aid in dict.fromkeys(ids):                     # each id once, in the order given
        row = store.alert(aid)
        if row is None:
            skipped.append({"id": aid, "reason": "not found"})
        elif action == "ack":
            if row.get("acked_ts") is not None:
                skipped.append({"id": aid, "reason": "already acknowledged"})
            elif row.get("severity") == CRITICAL:
                skipped.append({"id": aid, "reason": "critical: acknowledge it in its own dialog"})
            else:
                ack(store, aid, source, now=ts)
                done.append(aid)
        elif (row.get("kind") != CONDITION or row.get("resolved_ts") is not None
              or row.get("dismissed_ts") is not None):
            skipped.append({"id": aid, "reason": "not an active condition with its bar shown"})
        else:
            dismiss(store, aid, source, now=ts)
            done.append(aid)
    return {"action": action, "done": done, "skipped": skipped}


# ── delivery (the outbox) ───────────────────────────────────────────────────────
def retry_delay_s(attempts: int) -> float:
    if attempts <= 0:
        return 0.0
    return min(RETRY_CAP_S, RETRY_BASE_S * (2 ** (attempts - 1)))


def _ha_message(row: dict) -> str:
    msg = row.get("message") or ""
    from .actionable import gateway_name
    # The gateway by its label, as the user knows it (#361).
    tail = f"\n\n{row['code']}" + (f" · gateway {gateway_name(row['gateway_id'])}"
                                     if row["gateway_id"] else "")
    return msg + tail + "\nAcknowledge it in the bridge; dismissing it here does not."


def _ask_phones(store, row: dict) -> None:
    try:
        from . import notify_buttons
        notify_buttons.ask_alert(store, row)
    except Exception as e:  # noqa: BLE001 — the phones never stop the outbox
        log.warning("Alert #%s %s: not sent to devices: %s", row["id"], _named(row["code"]), e)


def deliver(store, notifier, now: float | None = None) -> int:
    """Send what the outbox owes, honouring each row's back-off. Returns deliveries
    made. Facts about Home Assistant's reachability come from these attempts."""
    ts = float(now if now is not None else time.time())
    sent = 0
    for d in store.pending_deliveries():
        key = (int(d["alert_id"]), d["channel"])
        if _next_try.get(key, 0.0) > ts:
            continue
        row = store.alert(d["alert_id"])
        if row is None:
            continue
        nid = HA_NOTIFICATION_ID.format(id=row["id"])
        if d["channel"] == CH_HA_CREATE:
            if row.get("acked_ts") is not None:
                store.record_delivery(row["id"], d["channel"], ok=False, attempted=False,
                                      error="skipped: acknowledged before delivery", now=ts)
                continue
            service, data = "create", {"notification_id": nid, "title": row["title"],
                                       "message": _ha_message(row)}
        elif d["channel"] == CH_HA_DISMISS:
            created = [x for x in store.alert_deliveries(row["id"])
                       if x["channel"] == CH_HA_CREATE]
            if not created or not created[0].get("delivered_ts"):
                store.record_delivery(row["id"], d["channel"], ok=False, attempted=False,
                                      error="skipped: nothing was delivered to dismiss", now=ts)
                continue
            service, data = "dismiss", {"notification_id": nid}
        else:
            continue
        err = notifier.call_service("persistent_notification", service, data)
        if service == "create" and int(d["attempts"]) == 0:
            # The same alert on the phones, with buttons (#374) — on its first try, whether
            # or not the persistent notification was made (#464): a failed or missing HA
            # notification must not keep the alert off the devices. Retries do not re-send.
            _ask_phones(store, row)
        if err.startswith("skipped:"):
            store.record_delivery(row["id"], d["channel"], ok=False, attempted=False,
                                  error=err, now=ts)
            log.info("Alert #%s %s: Home Assistant %s %s", row["id"], _named(row["code"]),
                     service, err)
            continue
        store.record_delivery(row["id"], d["channel"], ok=not err, error=err, now=ts)
        set_condition("", "HA_UNREACHABLE", bool(err), now=ts,
                      detail=f"Home Assistant did not answer: {err}" if err else "")
        if err:
            _next_try[key] = ts + retry_delay_s(int(d["attempts"]) + 1)
            log.warning("Alert #%s %s: Home Assistant %s failed (attempt %d): %s",
                        row["id"], _named(row["code"]), service, int(d["attempts"]) + 1, err)
        else:
            _next_try.pop(key, None)
            sent += 1
            log.info("Alert #%s %s: Home Assistant notification %s", row["id"], _named(row["code"]),
                     "created" if service == "create" else "dismissed")
    return sent


# ── the monitor worker ──────────────────────────────────────────────────────────
#: Prune closed alerts at most this often.
PRUNE_EVERY_S = 3600.0


class AlertMonitor:
    """One pass every MONITOR_EVERY_S: thresholds, worker recovery, delivery, prune.
    Registered as a Worker and beats each cycle; a stale monitor is reported as data
    (/api/status), never as a failed container (RUNTIME_DESIGN decision 4)."""

    def __init__(self, settings, *, store_fn, notifier, registry=None,
                 heartbeat_factory=None) -> None:
        self.settings = settings
        self._store_fn = store_fn
        self.notifier = notifier
        self.registry = registry or _workers.registry
        self._last_prune = 0.0
        self._hb_factory = heartbeat_factory
        self._hb = None
        self._hb_try = float("-inf")
        self._hb_last = float("-inf")
        self._problem_sig = None
        self._version_sig = None
        self._status_sig = None
        self._diag_last = float("-inf")

    def heartbeat_once(self, now: float | None = None) -> bool:
        """The bridge-level "Bridge heartbeat" (spec §11), every HEARTBEAT_EVERY_S, sent
        only while MQTT is enabled and this connection is up. Returns True if it beat.
        It rides the monitor's own cycle, so a heartbeat that stops moving means the
        bridge process or its monitor has stopped — not that a gateway has."""
        from .publish import entities
        ts = float(now if now is not None else time.time())
        if not getattr(self.settings, "mqtt_enabled", False):
            self.stop_heartbeat()
            return False
        if self._hb is None and ts - self._hb_try >= entities.HEARTBEAT_EVERY_S:
            self._hb_try = ts
            try:
                if self._hb_factory is None:
                    from .publish.mqtt_publisher import BridgeHeartbeat
                    self._hb_factory = lambda: BridgeHeartbeat(self.settings)
                hb = self._hb_factory()
                hb.start()
                self._hb = hb
            except Exception as e:  # noqa: BLE001 — MQTT_DOWN reports the broker
                log.debug("Bridge heartbeat: MQTT connect failed: %s", e)
        if self._hb is None or not self._hb.is_connected():
            return False
        if ts - self._hb_last < entities.HEARTBEAT_EVERY_S:
            return False
        self._hb.beat(ts)
        self._hb_last = ts
        return True

    def problem_once(self, store, now: float | None = None) -> bool:
        """Publish the bridge-level "Bridge problem" (#286) on a change of the alert
        summary, and with every heartbeat. Rides the heartbeat's connection, so it is
        sent only while that is up. Returns True if it published."""
        from .publish import entities
        if self._hb is None or not self._hb.is_connected():
            return False
        summ = store.alert_summary()
        sig = (summ.get("level"), summ.get("open"), summ.get("latest_id"), summ.get("changed_ts"))
        ts = float(now if now is not None else time.time())
        if sig == self._problem_sig and ts - self._hb_last > 1:
            return False
        self._hb.publish_problem(entities.alerts_payload(
            summ, store.alerts(open_only=True), gateway_id=None))
        self._problem_sig = sig
        return True

    def version_once(self, store, now: float | None = None) -> bool:
        """Publish the bridge-level "Bridge Version" (#706) when it changes (an integration
        switched on or off, a gateway added) and with every heartbeat. Rides the heartbeat's
        connection, so it is sent only while that is up. Returns True if it published."""
        from . import install_identity
        if self._hb is None or not self._hb.is_connected():
            return False
        payload = install_identity.bridge_version(self.settings, store)
        sig = json.dumps(payload, sort_keys=True, default=str)
        ts = float(now if now is not None else time.time())
        if sig == self._version_sig and ts - self._hb_last > 1:
            return False
        self._hb.publish_version(payload)
        self._version_sig = sig
        return True

    def status_once(self, now: float | None = None) -> bool:
        """Publish the bridge's Cloud API and Modbus Client entities when they change and
        with every heartbeat. Rides the heartbeat's connection. Returns True if it published."""
        from . import battery_control, cloud_status
        from .publish import entities
        if self._hb is None or not self._hb.is_connected():
            return False
        ts = float(now if now is not None else time.time())
        cloud, cloud_ts = cloud_status.api_state(self.settings, now=ts)
        modbus, modbus_ts = battery_control.ha_client_status()
        payload = entities.bridge_status_payload(cloud=cloud, cloud_ok_ts=cloud_ts,
                                                 modbus=modbus, modbus_ok_ts=modbus_ts)
        sig = json.dumps(payload, sort_keys=True)
        if sig == self._status_sig and ts - self._hb_last > 1:
            return False
        self._hb.publish_status(payload)
        self._status_sig = sig
        return True

    def diagnostics_once(self, now: float | None = None) -> bool:
        """Publish the bridge's Warnings / Errors (24h), Most Frequent Problem and Last
        Restart (round 3) every HEARTBEAT_EVERY_S. Rides the heartbeat's connection.
        Returns True if it published."""
        from . import logbuffer, state as _state
        from .publish import entities
        if self._hb is None or not self._hb.is_connected():
            return False
        ts = float(now if now is not None else time.time())
        if ts - self._diag_last < entities.HEARTBEAT_EVERY_S:
            return False
        self._hb.publish_diagnostics(entities.bridge_diagnostics_payload(
            logbuffer.problem_stats(ts), _state.STARTED_AT))
        self._diag_last = ts
        return True

    def stop_heartbeat(self) -> None:
        if self._hb is not None:
            self._hb.stop()
            self._hb = None

    def run_once(self, now: float | None = None) -> None:
        ts = float(now if now is not None else time.time())
        try:
            self.heartbeat_once(now=ts)
        except Exception as e:  # noqa: BLE001 — a heartbeat never stops the monitor
            log.debug("Bridge heartbeat failed: %s", e)
        store = self._store_fn()
        try:
            self.version_once(store, now=ts)
        except Exception as e:  # noqa: BLE001 — publishing never stops the monitor
            log.debug("Bridge version not published: %s", e)
        try:
            self.status_once(now=ts)
        except Exception as e:  # noqa: BLE001 — publishing never stops the monitor
            log.debug("Bridge status not published: %s", e)
        try:
            self.diagnostics_once(now=ts)
        except Exception as e:  # noqa: BLE001 — publishing never stops the monitor
            log.debug("Bridge diagnostics not published: %s", e)
        if store is None:
            return
        check_workers(self.registry, now=ts)
        changes = evaluate(store, now=ts)
        try:            # aGate on 4G / off 4G as an optional push (#763)
            from . import notify_engine
            notify_engine.on_alert_changes(store, changes)
        except Exception as e:  # noqa: BLE001 — a push never stops the monitor
            log.debug("Alert change push failed: %s", e)
        try:            # automatic Wi-Fi tries while still on 4G (#999); a try runs apart
            from . import wifi_auto
            wifi_auto.tick(store)
        except Exception as e:  # noqa: BLE001 — never stops the monitor
            log.debug("Automatic Wi-Fi tick failed: %s", e)
        try:
            self.problem_once(store, now=ts)
        except Exception as e:  # noqa: BLE001 — publishing never stops the monitor
            log.debug("Bridge problem not published: %s", e)
        try:
            deliver(store, self.notifier, now=ts)
        except Exception as e:  # noqa: BLE001 — delivery never stops the monitor
            log.warning("Alert delivery pass failed: %s", e)
        if ts - self._last_prune >= PRUNE_EVERY_S:
            self._last_prune = ts
            n = store.prune_alerts(now=ts)
            if n:
                log.info("Pruned %d closed alert(s) older than %d days", n,
                         store.ALERT_RETENTION_DAYS)

    async def run(self, stop: asyncio.Event) -> None:
        w = self.registry.register(_workers.Worker(
            name=WORKER_NAME, concern="open, resolve and deliver alerts",
            cadence_s=MONITOR_EVERY_S, restart_class=_workers.RestartClass.FREE,
            kind="task"))
        w._task = asyncio.current_task()
        while not stop.is_set():
            w.beat(state=_workers.WorkerState.RUNNING)
            try:
                await asyncio.to_thread(self.run_once)
            except Exception:  # noqa: BLE001 — the monitor must outlive a bad pass
                log.exception("Alert monitor pass failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=MONITOR_EVERY_S)
            except asyncio.TimeoutError:
                pass
        await asyncio.to_thread(self.stop_heartbeat)
        w.mark_stopped()


def monitor_status(registry=None) -> dict:
    """The monitor's liveness, as data for /api/status."""
    w = (registry or _workers.registry).get(WORKER_NAME)
    if w is None:
        return {"state": "absent", "last_beat_s": None, "stale": True}
    return {"state": w.state.value, "last_beat_s": round(w.beat_age_s, 1),
            "stale": bool(w.beat_is_stale or w.is_broken)}
