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
"""
from __future__ import annotations

import logging
import urllib.parse

from franklinwh_ha_notify import Button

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


def url_kw(event: str, **kw) -> dict:
    """``{"url": ...}`` for a send, or ``{}`` (nothing added) off the add-on."""
    t = target(event, **kw)
    return {"url": t[0]} if t else {}


def with_link(buttons: list[Button], event: str, **kw) -> list[Button]:
    """``buttons`` and, last, the **Open <tab>** link button; unchanged off the add-on."""
    t = target(event, **kw)
    return [*buttons, Button.link(t[1], t[0])] if t else list(buttons)
