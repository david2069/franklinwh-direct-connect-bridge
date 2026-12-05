"""The FranklinWH app's messages and Storm Hedge, from the FranklinWH cloud (#1047).

On 2026-12-04 (#420) Storm Hedge charged the battery from the grid for over two hours
while the aGate's 1726 mode stayed Self-Consumption: nothing local named the event. The
FranklinWH app did, in its push-notification log. While the cloud is signed in, the
cloud status loop calls :func:`run_pass` after each good pass, on the same login
(``cloud_status._client_for``), with the same back-off and account hold.

Library calls (franklinwh-cloud 0.6.5, shapes from its ``docs/franklinwh_openapi.json``):

* ``get_notifications(pageNum, pageSize)`` returns the ``result`` list of
  ``{id, title, type, subType, content, creationTime, displayTime, gatewayId, ...}``.
  Messages are kept by ``id``; the gateway's serial and name in each are not kept.
  ``creationTime`` is UTC with no zone in the text ('2026-12-05 04:57:12' for a message
  the aGate sent at 15:57 local at a UTC+11 site; ``listDeviceMessagesByType`` gives the
  same instant as epoch ms). It is kept as an absolute time (``ts``) and shown on the
  site's (aGate's) clock everywhere: Logs, Home Assistant, the scheduler's values.
* ``get_progressing_storm_list()`` returns the whole envelope ``{code, message, result,
  success}``; ``result`` is nullable. A ``result`` with entries is an active storm; null
  or empty is none.

Each message also has the app's category (:mod:`cloud_tables`, read on the same login):
kept on its row, shown in Logs and as Last FranklinWH Message's ``category``.

The first pass for a gateway seeds the store without announcing anything, so the app's
history is not sent again; after that each new id is a notification. An endpoint that
answers 400 is not asked again until the bridge restarts.
"""
from __future__ import annotations

import datetime as dt
import logging
import time

from . import cloud_status

log = logging.getLogger(__name__)

#: Messages asked for per pass: the newest page.
PAGE_SIZE = 20
#: A storm reading older than this is unknown (three missed 5-minute passes).
STORM_STALE_S = 900
#: app_config key marking a gateway's first pass as done.
SEEDED_KEY = "cloud_messages_seeded:{gw}"

#: Endpoints that answered 400 in this process: never asked again until a restart.
_DISABLED: set[str] = set()
#: New messages announced per gateway since the bridge started (not the seeded ones).
_NEW_SINCE_START: dict[str, int] = {}


def reset() -> None:
    """Test hook."""
    _DISABLED.clear()
    _NEW_SINCE_START.clear()


def _is_400(e: BaseException) -> bool:
    text = str(e)
    return "400" in text.split() or " 400" in text or text.startswith("400")


def _disable(what: str, why: str) -> None:
    if what not in _DISABLED:
        _DISABLED.add(what)
        log.warning("FranklinWH cloud: %s answered 400 (%s); not asked again until the "
                    "bridge restarts", what, why)


def storm_state(env) -> bool | None:
    """The progressing storm list's envelope as True (a storm in progress), False (none)
    or None (no answer we can read)."""
    if not isinstance(env, dict):
        return None
    if env.get("code") not in (200, None) or env.get("success") is False:
        return None
    res = env.get("result")
    if res is None:
        return False
    if isinstance(res, (list, dict)):
        return bool(res)
    return None


def utc_epoch(v) -> float | None:
    """A cloud message time as epoch seconds: epoch ms or s as a number (or digits), or
    'YYYY-mm-dd HH:MM:SS' text read as UTC; a zone in the text is honoured. None when it
    can't be read."""
    if v is None or isinstance(v, bool) or v == "":
        return None
    if isinstance(v, str) and v.strip().isdigit():
        v = int(v.strip())
    if isinstance(v, (int, float)):
        n = float(v)
        return n / 1000.0 if n > 1e11 else n
    try:
        when = dt.datetime.fromisoformat(str(v).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)
    return when.timestamp()


def site_tz(gateway_id: str | None) -> dt.tzinfo:
    """The site's clock for a gateway, from the offset last read from its aGate (no
    gateway round trip); the container's until one is known."""
    from . import site_time
    from . import state as _state
    gw = _state.get_gateway(gateway_id) if gateway_id else None
    host = (gw.active_host or gw.configured_host) if gw is not None else None
    return site_time.now_known(host).tzinfo


def site_time_of(ts: float | None, gateway_id: str | None) -> dt.datetime | None:
    """A message's time on the site's clock, or None without one."""
    if ts is None:
        return None
    return dt.datetime.fromtimestamp(float(ts), site_tz(gateway_id))


def for_view(rows: list[dict]) -> list[dict]:
    """Stored rows for Logs: ``time`` on the site's clock ('2026-12-05 15:57:12'); the
    cloud's text is kept when it can't be read."""
    out = []
    for r in rows:
        r = dict(r)
        when = site_time_of(r.get("ts"), r.get("gateway_id"))
        if when is not None:
            r["time"] = when.strftime("%Y-%m-%d %H:%M:%S")
        out.append(r)
    return out


def normalise(m) -> dict | None:
    """One message as the bridge keeps it, or None without an id."""
    if not isinstance(m, dict) or m.get("id") in (None, ""):
        return None

    def _int(v):
        try:
            return int(v)
        except (TypeError, ValueError):
            return None

    raw = m.get("creationTime")
    if raw in (None, ""):
        # displayTime only when creationTime is missing: it is not on one clock (the
        # aGate's for device messages, another for account-wide ones), so it is a guess,
        # read as UTC like creationTime.
        raw = m.get("displayTime")
    return {"msg_id": str(m["id"]), "title": str(m.get("title") or "").strip(),
            "content": str(m.get("content") or "").strip(), "type": _int(m.get("type")),
            "sub_type": _int(m.get("subType")),
            "time": str(raw if raw is not None else "") or None, "ts": utc_epoch(raw)}


def ingest(store, gateway_id: str, messages, now: float | None = None) -> list[dict]:
    """Store a page of messages; return the new ones to announce, oldest first. The
    gateway's first pass only seeds."""
    ts = float(now if now is not None else time.time())
    rows = [r for r in (normalise(m) for m in (messages or [])) if r is not None]
    # No gateway on the message: a promotion, a FranklinWH announcement (cloud_tables).
    wide = {str(m["id"]): not m.get("gatewayId") for m in (messages or [])
            if isinstance(m, dict) and m.get("id") not in (None, "")}
    for r in rows:
        r["account_wide"] = wide.get(r["msg_id"])
    key = SEEDED_KEY.format(gw=gateway_id)
    seeded = store.get_config(key) is not None
    new = store.add_cloud_messages(gateway_id, list(reversed(rows)), ts)
    if not seeded:
        store.set_config(key, str(ts))
        return []
    return new


def read(settings, store=None, gateway_id: str | None = None,
         now: float | None = None) -> dict:
    """One cloud read: ``{"messages": list | None, "storm": envelope | None, "tables":
    requests by call}``. A failed endpoint is None and does not stop the others. With a
    store, the message categories and the aPower table are read on the same login
    (:func:`cloud_tables.sync`). A login failure raises."""
    import asyncio

    async def _run():
        out = {"messages": None, "storm": None}
        async with await cloud_status._client_for(settings.fwh_cloud_email,
                                                  settings.fwh_cloud_password,
                                                  settings.fwh_cloud_gateway or None,
                                                  "messages") as cloud:
            if "notifications" not in _DISABLED:
                try:
                    got = await cloud.get_notifications(pageNum=1, pageSize=PAGE_SIZE)
                    out["messages"] = got if isinstance(got, list) else None
                except Exception as e:  # noqa: BLE001 — the other read still runs
                    if _is_400(e):
                        _disable("notifications", str(e))
                    log.debug("FranklinWH cloud: app messages not read: %s", e)
            if "storms" not in _DISABLED:
                try:
                    env = await cloud.get_progressing_storm_list()
                    if isinstance(env, dict) and env.get("code") == 400:
                        _disable("storms", str(env.get("message") or "code 400"))
                    else:
                        out["storm"] = env
                except Exception as e:  # noqa: BLE001
                    if _is_400(e):
                        _disable("storms", str(e))
                    log.debug("FranklinWH cloud: storm list not read: %s", e)
            if store is not None and gateway_id:
                from . import cloud_tables
                try:
                    out["tables"] = await cloud_tables.sync(cloud, store, gateway_id,
                                                            out["messages"], now)
                except Exception as e:  # noqa: BLE001 — never stops the pass
                    log.debug("FranklinWH cloud: categories / aPower table not read: %s", e)
        return out

    return asyncio.run(_run())


def notify(store, gw, row: dict) -> None:
    """One new app message as the ``cloud_message`` notification."""
    from . import notify_engine
    title = row.get("title") or "Message"
    notify_engine.fire(store, "cloud_message", gateway=gw.label or gw.id, gateway_id=gw.id,
                       title=title, message=row.get("content") or title)


def run_pass(store, settings, gw, now: float | None = None) -> dict | None:
    """Read, store, announce, and set the gateway's Storm Hedge state. None without
    credentials. Raises on a login failure, for the cloud loop to handle."""
    if not (settings.fwh_cloud_email and settings.fwh_cloud_password):
        return None
    ts = float(now if now is not None else time.time())
    got = read(settings, store, gw.id, ts)
    if got["messages"] is not None and store is not None:
        new = ingest(store, gw.id, got["messages"], now=ts)
        try:
            from . import cloud_tables
            cloud_tables.categorise(store, gw.id)
        except Exception as e:  # noqa: BLE001
            log.debug("FranklinWH app messages not categorised: %s", e)
        for row in new:
            _NEW_SINCE_START[gw.id] = _NEW_SINCE_START.get(gw.id, 0) + 1
            try:
                notify(store, gw, row)
            except Exception as e:  # noqa: BLE001 — a notification never stops the pass
                log.warning("FranklinWH app message not sent: %s", e)
    storm = storm_state(got["storm"])
    prev = gw.cloud_storm_active
    gw.cloud_storm_active = storm
    gw.cloud_storm_ts = ts if storm is not None else gw.cloud_storm_ts
    if storm is not None and prev is not None and storm != prev:
        log.info("FranklinWH cloud: Storm Hedge %s [%s]", "active" if storm else "ended",
                 gw.label or gw.id)
    return {"messages": got["messages"], "storm": storm}


def new_since_start(gateway_id: str) -> int:
    """New messages announced for the gateway since the bridge started."""
    return _NEW_SINCE_START.get(gateway_id, 0)


def storm_now(gw, now: float | None = None) -> bool | None:
    """The gateway's Storm Hedge state, or None when unread or stale."""
    if gw is None or gw.cloud_storm_active is None or not gw.cloud_storm_ts:
        return None
    ts = float(now if now is not None else time.time())
    if ts - float(gw.cloud_storm_ts) > STORM_STALE_S:
        return None
    return bool(gw.cloud_storm_active)


def _ha_time(last: dict | None, gw) -> str | None:
    """Last FranklinWH Message's ``time``: ISO with the site's offset; the cloud's text
    when it can't be read."""
    if not last:
        return None
    when = site_time_of(last.get("ts"), gw.id if gw is not None else None)
    return when.isoformat() if when is not None else last.get("time")


def ha_payload(store, gw, now: float | None = None) -> dict:
    """Storm Hedge Active, Last FranklinWH Message and FranklinWH App Messages (the
    stored count, with the new ones since the bridge started), for their own MQTT topic."""
    storm = storm_now(gw, now)
    last = (store.cloud_messages(gw.id, limit=1) or [None])[0] if store is not None else None
    return {"storm_active": None if storm is None else ("ON" if storm else "OFF"),
            "last_message": (last or {}).get("title") or None,
            "time": _ha_time(last, gw), "type": (last or {}).get("type"),
            "category": (last or {}).get("category"),
            "content": (last or {}).get("content"),
            "message_count": store.cloud_message_count(gw.id) if store is not None else None,
            "new_since_start": _NEW_SINCE_START.get(gw.id, 0)}
