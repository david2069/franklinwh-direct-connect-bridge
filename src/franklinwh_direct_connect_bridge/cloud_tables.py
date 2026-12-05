"""Two reference tables from the FranklinWH cloud (owner, 2026-12-05): the app's message
categories, and the aPower model table.

Read only while the cloud is signed in, on the app-message watcher's login
(:func:`cloud_messages.read`, so ``cloud_status._client_for`` and its back-off and account
hold), once per sign-in and then daily. Kept in the database, so a restart starts from them.

Library calls (franklinwh-cloud 0.6.5, shapes from its ``docs/franklinwh_openapi.json``):

* ``get_notification_settings()`` returns ``result``: ``{classificationList: [{id, name,
  eventsId: "1,2", explain}], ...}``: the app's categories, each with its event codes.
* ``get_messages_by_type(event_types, page_num, page_size)`` returns ``result``: device
  messages ``{id, event, title, type, gatewayId, ...}``, newest first. Ids are the same as
  ``get_notifications``', so ``event`` gives each app message its event code.
* ``get_power_cap_config_list()`` returns the envelope; ``result`` lists ``{modelName,
  peHwVersion, ratedCap (Wh), chargePower (W), dischargePower (W), derateFlag}``.

A message's category is the category whose event codes hold its event; a message with no
gateway (a promotion) is a FranklinWH announcement; anything else is Other. An endpoint that
answers 400 is not asked again until the bridge restarts.
"""
from __future__ import annotations

import json
import logging
import time

from . import cloud_status

log = logging.getLogger(__name__)

#: The event codes the sweep asks for, in one request per page.
SWEEP_CODES = tuple(range(1, 61))
#: Messages per page, and the most pages one sweep or lookup reads.
PAGE_SIZE = 20
MAX_PAGES = 10
#: The tables are read again after this long (and after every new sign-in).
REFRESH_S = 86400
ANNOUNCEMENT = "FranklinWH announcement"
OTHER = "Other"
#: app_config keys.
CLASSES_KEY = "cloud_event_classes"
POWER_CAP_KEY = "cloud_power_cap"

#: What was last read, per table: (logins at the time, when).
_SYNCED: dict[str, tuple[int, float]] = {}
#: Endpoints that answered 400 in this process.
_DISABLED: set[str] = set()


def reset() -> None:
    """Test hook."""
    _SYNCED.clear()
    _DISABLED.clear()


def _due(what: str, now: float) -> bool:
    """Read again: never read, a new sign-in since, or a day old."""
    last = _SYNCED.get(what)
    return last is None or last[0] != cloud_status.LOGINS or now - last[1] >= REFRESH_S


def _done(what: str, now: float) -> None:
    _SYNCED[what] = (cloud_status.LOGINS, now)


def _failed(what: str, e: BaseException) -> None:
    from .cloud_messages import _is_400
    if _is_400(e) and what not in _DISABLED:
        _DISABLED.add(what)
        log.warning("FranklinWH cloud: %s answered 400 (%s); not asked again until the "
                    "bridge restarts", what, e)
    else:
        log.debug("FranklinWH cloud: %s not read: %s", what, e)


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


# ── message categories ────────────────────────────────────────────────────────────
def parse_classes(res) -> list[dict]:
    """``get_notification_settings``' categories as ``[{name, events: [int]}]``."""
    items = res.get("classificationList") if isinstance(res, dict) else None
    out = []
    for c in items if isinstance(items, list) else []:
        if not isinstance(c, dict) or not str(c.get("name") or "").strip():
            continue
        events = [e for e in (_int(x) for x in str(c.get("eventsId") or "").split(","))
                  if e is not None]
        out.append({"name": str(c["name"]).strip(), "events": events})
    return out


def classes(store) -> list[dict]:
    """The stored category list ([] before the first read)."""
    try:
        raw = store.get_config(CLASSES_KEY) if store is not None else None
        return list(json.loads(raw)) if raw else []
    except (TypeError, ValueError):
        return []


def category(event, account_wide, cats: list[dict]) -> str:
    """A message's category: by its event code, else announcement / Other."""
    if event is not None:
        for c in cats:
            if event in c["events"]:
                return c["name"]
    return ANNOUNCEMENT if account_wide else OTHER


def categorise(store, gateway_id: str) -> None:
    """Set every stored message's category from the stored maps."""
    if store is None:
        return
    events, cats = store.cloud_message_events(gateway_id), classes(store)
    store.set_cloud_message_categories(gateway_id, lambda msg_id, account_wide: category(
        events.get(msg_id), account_wide, cats))


async def _pages(cloud, store, gateway_id: str, wanted: set[str] | None, now: float) -> int:
    """Read device messages, newest first, into the id → event map. A sweep
    (``wanted`` None) stops at a page whose ids are all known; a lookup stops once it has
    found the wanted ids or reaches known ones. Returns the requests made."""
    codes = ",".join(str(c) for c in SWEEP_CODES)
    known = store.cloud_message_events(gateway_id)
    found: dict[str, int | None] = {}
    asked = 0
    for page in range(1, MAX_PAGES + 1):
        got = await cloud.get_messages_by_type(codes, page_num=page, page_size=PAGE_SIZE)
        asked += 1
        rows = [m for m in (got if isinstance(got, list) else [])
                if isinstance(m, dict) and m.get("id") not in (None, "")]
        ids = [str(m["id"]) for m in rows]
        fresh = [i for i in ids if known.get(i) is None and i not in found]
        for m in rows:
            found[str(m["id"])] = _int(m.get("event"))
        if len(rows) < PAGE_SIZE or not fresh:
            break
        if wanted is not None and wanted <= set(found):
            break
    if wanted:
        # Looked up but not in the list: kept as unknown, so it is not asked again.
        found.update({i: None for i in wanted if i not in found})
    store.set_cloud_message_events(gateway_id, found, now)
    return asked


async def sync(cloud, store, gateway_id: str, page, now: float | None = None) -> dict:
    """The categories and the aPower table on this login; the requests made, by call."""
    ts = float(now if now is not None else time.time())
    n = {"get_notification_settings": 0, "get_messages_by_type": 0,
         "get_power_cap_config_list": 0}
    if store is None:
        return n
    if "classes" not in _DISABLED and _due("classes", ts):
        try:
            n["get_notification_settings"] += 1
            got = parse_classes(await cloud.get_notification_settings())
            if got:
                store.set_config(CLASSES_KEY, json.dumps(got))
            _done("classes", ts)
        except Exception as e:  # noqa: BLE001 — the other reads still run
            _failed("classes", e)
    if "power_cap" not in _DISABLED and _due("power_cap", ts):
        try:
            n["get_power_cap_config_list"] += 1
            store_power_cap(store, await cloud.get_power_cap_config_list(), ts)
            _done("power_cap", ts)
        except Exception as e:  # noqa: BLE001
            _failed("power_cap", e)
    if "by_type" in _DISABLED:
        return n
    sweep_key = f"by_type:{gateway_id}"
    swept = False
    try:
        if _due(sweep_key, ts):
            n["get_messages_by_type"] += await _pages(cloud, store, gateway_id, None, ts)
            _done(sweep_key, ts)
            swept = True
        known = store.cloud_message_events(gateway_id)
        wanted = {str(m["id"]) for m in (page or [])
                  if isinstance(m, dict) and m.get("id") not in (None, "")
                  and m.get("gatewayId") and str(m["id"]) not in known}
        if wanted and swept:
            # The sweep just read the newest: what it didn't find isn't there.
            store.set_cloud_message_events(gateway_id, {i: None for i in wanted}, ts)
        elif wanted:
            n["get_messages_by_type"] += await _pages(cloud, store, gateway_id, wanted, ts)
    except Exception as e:  # noqa: BLE001
        _failed("by_type", e)
    return n


# ── the aPower model table ──────────────────────────────────────────────────────
def parse_power_cap(env) -> dict[int, dict]:
    """``get_power_cap_config_list``' models by ``peHwVersion``: name, rated kWh, charge
    and discharge kW (the cloud's Wh and W), and whether it derates."""
    res = env.get("result") if isinstance(env, dict) else env
    out: dict[int, dict] = {}
    for r in res if isinstance(res, list) else []:
        code = _int((r or {}).get("peHwVersion")) if isinstance(r, dict) else None
        if code is None or not r.get("modelName"):
            continue

        def kilo(k):
            v = r.get(k)
            return round(float(v) / 1000.0, 3) if isinstance(v, (int, float)) else None
        out[code] = {"code": code, "model": str(r["modelName"]).strip(),
                     "rated_kwh": kilo("ratedCap"), "charge_kw": kilo("chargePower"),
                     "discharge_kw": kilo("dischargePower"), "derate": bool(r.get("derateFlag"))}
    return out


def store_power_cap(store, env, now: float) -> None:
    """Keep a read table; an empty or unreadable answer keeps the last one."""
    table = parse_power_cap(env)
    if table and store is not None:
        store.set_config(POWER_CAP_KEY, json.dumps({"ts": now, "rows": list(table.values())}))


def power_cap(store) -> dict[int, dict]:
    """The stored aPower model table by code ({} before the first read)."""
    try:
        raw = store.get_config(POWER_CAP_KEY) if store is not None else None
        rows = json.loads(raw)["rows"] if raw else []
    except (TypeError, ValueError, KeyError):
        return {}
    return {int(r["code"]): r for r in rows if isinstance(r, dict) and "code" in r}


def apowers(store, codes) -> list[dict] | None:
    """Each aPower's row in the cloud table, by its local ``PE_HW_VER`` code; None unless
    every code is in the table."""
    if not isinstance(codes, list) or not codes:
        return None
    table = power_cap(store)
    rows = [table.get(_int(c)) for c in codes]
    return rows if all(rows) else None
