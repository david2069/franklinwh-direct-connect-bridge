"""Where a tap on a bridge notification goes (franklinwh-ha-notify#15).

Every Companion notification the bridge sends carries a tap target (``url``): a tap opens
the bridge on the tab that notification is about. One that already has answer buttons
also gets a link button, **Open <tab>**, named as the UI names it.

The tabs are the ones the UI already uses. :data:`ALERT_LINKS` is the alert bar's own
mapping (``HELP`` in ``static/js/alerts.js``: tab, Logs view and link text per alert
code) and :data:`TAB_TITLES` is ``tabTitles`` in ``static/js/app.js``; a test keeps each
equal to its JavaScript. :data:`EVENT_LINKS` says which of them each notification event
opens.

The page: on the Home Assistant add-on, ``/app/<slug>`` (the slug read once from the
Supervisor, :func:`load`), with the tab as its ``#fragment``; the bridge's page reads it
on load (``openFromHash`` in ``app.js``). Off the add-on there is no setting for the
bridge's own address, so nothing is added: no ``url`` and no link button.

That page exists only on the Home Assistant that hosts the add-on ("This Home Assistant",
the instance reached through the Supervisor), so the tap target and the link button go
only to Companion targets there (:func:`here`); a phone on another instance gets the rest
of the notification without them.

A Scheduler Notify or Ask chooses its own with "On tap, open" (:func:`scheduled`): the
default above, another bridge tab (this instance only), a Home Assistant page (a relative
path, opened on every instance) or nothing, and whether to add an Open button.
"""
from __future__ import annotations

import logging
import re
import urllib.parse

from franklinwh_ha_notify import SUPERVISOR_CORE, Button

log = logging.getLogger(__name__)

#: ``static/js/alerts.js`` ``HELP``: alert code -> (tab, Logs view or None, link text).
ALERT_LINKS: dict[str, tuple[str, str | None, str]] = {
    "GATEWAY_UNREACHABLE": ("troubleshoot", None, "Troubleshoot"),
    "AGATE_ON_4G": ("troubleshoot", None, "Troubleshoot"),
    "AGATE_STILL_ON_4G": ("network", None, "Open Network"),
    "AGATE_4G_DOWN": ("network", None, "Open Network"),
    "LIVE_DATA_MISSING": ("logs", None, "Open Logs"),
    "DATA_MISSING_PARTIAL": ("logs", None, "Open Logs"),
    "MQTT_DOWN": ("mqtt", None, "Open MQTT"),
    "HA_UNREACHABLE": ("settings", None, "Open Settings"),
    "WORKER_STALLED": ("health", None, "Open Health"),
    "COMMAND_REFUSED": ("logs", "audit", "Open Audit trail"),
    "COMMAND_UNCONFIRMED": ("control", None, "Open Control"),
    "WRITE_IGNORED": ("control", None, "Open Control"),
    "SCHEDULE_FAILED": ("scheduler", None, "Open Scheduler"),
    "SCHEDULE_MISSED": ("scheduler", None, "Open Scheduler"),
    "FIRMWARE_CHANGED": ("health", None, "Open Health"),
    "RESTART_DURING_COMMAND": ("control", None, "Open Control"),
    "EXTERNAL_SETPOINT": ("control", None, "Open Control"),
    "INTERNAL_ERROR": ("logs", None, "Open Logs"),
}
#: ``help(a)``'s fallback for a code not in ``HELP``.
ALERT_DEFAULT: tuple[str, str | None, str] = ("logs", None, "Open Logs")

#: ``static/js/app.js`` ``tabTitles``: tab key -> its title.
TAB_TITLES: dict[str, str] = {
    "dashboard": "Dashboard", "control": "Control", "mqtt": "MQTT",
    "settings": "Settings", "health": "Health", "battery": "Battery",
    "circuits": "Smart Circuits", "generator": "Generator", "solar": "Solar",
    "ha": "Home Assistant", "scheduler": "Scheduler",
    "device": "Device", "logs": "Logs", "analytics": "Analytics",
    "energy_costs": "Billing & Utilities",
    "smart_dispatch": "Smart Dispatch", "prices": "Prices",
    "network": "Network", "grid": "Grid & Inverter",
}

#: Notification event -> what it opens: a tab key, or ``alert:<CODE>`` for the alert bar's
#: entry for that code. ``alert`` itself opens its own alert's (:func:`for_alert`).
EVENT_LINKS: dict[str, str] = {
    # notify_engine triggers
    "aGate_offline": "alert:GATEWAY_UNREACHABLE",
    "aGate_online": "alert:GATEWAY_UNREACHABLE",
    "off_grid": "dashboard", "on_grid": "dashboard", "off_grid_reminder": "dashboard",
    "soc_low": "battery", "soc_full": "battery",
    "dispatch_at_boot": "control", "dispatch_start": "control", "dispatch_end": "control",
    "dispatch_reconcile": "scheduler",
    "schedule_notify": "scheduler", "schedule_missed": "alert:SCHEDULE_MISSED",
    "schedule_aborted": "scheduler", "schedule_no_reply": "scheduler",
    "schedule_ask": "scheduler",
    "smart_dispatch_started": "smart_dispatch", "smart_dispatch_ended": "smart_dispatch",
    "bridge_started": "health", "bridge_restarted": "health", "bridge_stopped": "health",
    "health_report": "health",
    "solar_wont_fill": "solar",
    "test": "settings", "broadcast": "dashboard",
    "mode_change": "control",
    "agate_on_4g": "alert:AGATE_ON_4G", "agate_on_wifi": "alert:AGATE_ON_4G",
    "wifi_auto_started": "alert:AGATE_STILL_ON_4G", "wifi_auto_paused": "alert:AGATE_STILL_ON_4G",
    # notify_buttons asks
    "force_running": "control",
    "test_buttons": "settings", "test_alert": "settings",
}

#: The add-on's slug from the Supervisor; read once by :func:`load`.
_slug: str | None = None


def load() -> str | None:
    """Read the add-on's slug from the Supervisor, once. Blocking: call it from a worker
    thread (``actionable.start`` does). None off the add-on or when the Supervisor didn't
    answer; it is asked again next time."""
    global _slug
    if _slug is None:
        from . import ha_supervisor
        _slug = ha_supervisor.addon_slug()
    return _slug


def base() -> str | None:
    """The bridge's page for a Companion tap, or None: ``/app/<slug>`` on the add-on."""
    return f"/app/{_slug}" if _slug else None


def _resolve(event: str, code: str | None = None) -> tuple[str, str | None, str]:
    if code is not None:
        return ALERT_LINKS.get(code, ALERT_DEFAULT)
    to = EVENT_LINKS.get(event)
    if to is None:
        return ALERT_DEFAULT
    if to.startswith("alert:"):
        return ALERT_LINKS[to.removeprefix("alert:")]
    return to, None, f"Open {TAB_TITLES[to]}"


def target(event: str, *, code: str | None = None,
           gateway_id: str | None = None) -> tuple[str, str] | None:
    """``(url, link text)`` for ``event`` (an alert: its ``code``), or None off the add-on.
    Troubleshoot names its gateway; the Audit trail is a Logs view."""
    b = base()
    if b is None:
        return None
    tab, view, label = _resolve(event, code)
    frag = tab
    if tab == "troubleshoot" and gateway_id:
        frag += "/" + urllib.parse.quote(gateway_id, safe="")
    elif view:
        frag += "/" + view
    return f"{b}#{frag}", label


def here() -> list[str]:
    """The ids of the HA instances the bridge's page is on: "This Home Assistant", the
    running Notifier's instance reached through the Supervisor. Empty without one."""
    from . import actionable
    n = actionable.notifier()
    if n is None:
        return []
    return [i.id for i in list(n.instances.values())
            if i.base_url.rstrip("/") == SUPERVISOR_CORE]


def _url_kw(url: str) -> dict:
    ids = here()
    return {"url": {i: url for i in ids}} if ids else {}


def _link(label: str, url: str) -> list[Button]:
    ids = here()
    return [Button.link(label, url, instances=ids)] if ids else []


def url_kw(event: str, **kw) -> dict:
    """``{"url": {instance: page}}`` for a send, only for "This Home Assistant"; or ``{}``
    (nothing added) off the add-on."""
    t = target(event, **kw)
    return _url_kw(t[0]) if t else {}


def with_link(buttons: list[Button], event: str, **kw) -> list[Button]:
    """``buttons`` and, last, the **Open <tab>** link button for "This Home Assistant"
    only; unchanged off the add-on."""
    t = target(event, **kw)
    return [*buttons, *_link(t[1], t[0])] if t else list(buttons)


# ── Scheduler Notify / Ask: "On tap, open" ─────────────────────────────────────────
#: The choices of ``on_tap.open``; absent means ``default``.
ON_TAP_OPEN = ("default", "tab", "ha", "none")
#: An Open button's title for a Home Assistant page.
HA_PAGE_LABEL = "Open in Home Assistant"
#: The longest Home Assistant page path accepted.
HA_PATH_MAX = 200
_HA_PATH = re.compile(r"^/[A-Za-z0-9._~!$&'()*+,;=:@%/?#-]*$")


def on_tap_errors(on_tap) -> list[str]:
    """What is wrong with a Notify or Ask row's ``on_tap``; empty when it is fine (or
    absent). Each message starts ``on tap, open: ``."""
    if on_tap is None:
        return []
    if not isinstance(on_tap, dict):
        return ["on tap, open: must be an object"]
    out = []
    to = on_tap.get("open", "default")
    if to not in ON_TAP_OPEN:
        out.append(f"on tap, open: '{to}' is not default, tab, ha or none")
    elif to == "tab" and on_tap.get("tab") not in TAB_TITLES:
        out.append(f"on tap, open: '{on_tap.get('tab') or ''}' is not a bridge tab")
    elif to == "ha":
        out += [f"on tap, open: {e}" for e in _ha_path_errors(on_tap.get("path"))]
    if "button" in on_tap and not isinstance(on_tap["button"], bool):
        out.append("on tap, open: Add an Open button must be true or false")
    return out


def _ha_path_errors(path) -> list[str]:
    p = path if isinstance(path, str) else ""
    if not p.startswith("/"):
        return ["a Home Assistant page must start with / (a page of Home Assistant, "
                "e.g. /energy or /lovelace/0)"]
    if p.startswith("//") or p.startswith("/\\"):
        return ["a Home Assistant page is a path only: no host"]
    if len(p) > HA_PATH_MAX:
        return [f"a Home Assistant page must be {HA_PATH_MAX} characters or fewer"]
    if "javascript:" in p.lower():
        return ["a Home Assistant page cannot contain javascript:"]
    if not _HA_PATH.match(p):
        return ["a Home Assistant page cannot contain spaces or other special characters"]
    return []


def scheduled(event: str, on_tap: dict | None, *, button: bool) -> tuple[dict, list[Button]]:
    """``(url kwargs, link buttons)`` for a Scheduler Notify or Ask row's "On tap, open".
    ``button``: whether the row adds an Open button when it doesn't say (an Ask does, a
    Notify doesn't: as before the choice existed). A bridge tab goes to "This Home
    Assistant" only; a Home Assistant page to every instance."""
    o = on_tap if isinstance(on_tap, dict) else {}
    to = o.get("open", "default")
    add = o.get("button", button) is True
    if to == "none":
        return {}, []
    if to == "ha" and not _ha_path_errors(o.get("path")):
        return {"url": o["path"]}, ([Button.link(HA_PAGE_LABEL, o["path"])] if add else [])
    if to == "tab" and o.get("tab") in TAB_TITLES and base() is not None:
        url, label = f"{base()}#{o['tab']}", f"Open {TAB_TITLES[o['tab']]}"
    else:
        t = target(event)
        if t is None:
            return {}, []
        url, label = t
    return _url_kw(url), (_link(label, url) if add else [])
