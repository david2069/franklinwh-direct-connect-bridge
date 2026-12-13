"""The top bar's connection pill and its Status dialog (owner 2026-12-05).

The pill's state is worked out here from what the poller already holds; nothing in this
module reads a device, a broker or the cloud. The dialog's rows are the last results each
part of the bridge kept, so opening it never starts a probe against the aGate.
"""
from __future__ import annotations

from .db import MetricsStore

STARTING, ONLINE, RECONNECTING, OFFLINE, PAUSED, REBOOTING = (
    "starting", "online", "reconnecting", "offline", "paused", "rebooting")

#: One spelling each (test_consistent_labels): the pill and the dialog show these.
LABELS = {STARTING: "Starting up", ONLINE: "Online", RECONNECTING: "Reconnecting",
          OFFLINE: "Offline", PAUSED: "Paused", REBOOTING: "Rebooting"}
#: The chip colour: ok green, warn amber, error red.
LEVELS = {STARTING: "warn", ONLINE: "ok", RECONNECTING: "warn", OFFLINE: "error",
          PAUSED: "warn", REBOOTING: "warn"}

#: Failed polls in a row that make the link down: the link history's own rule.
DOWN_AFTER = MetricsStore.LINK_STRIKES


def link_state(gw, *, enabled: bool = True) -> str | None:
    """The pill's state for one gateway, or None when there is no gateway.

    - ``paused``: the gateway is disabled in the roster, so nothing polls it;
    - ``offline``: the link is down (``DOWN_AFTER`` failed polls in a row, or the link
      history says down), or the gateway was stopped for its identity (#381);
    - ``starting``: no poll yet, no good poll yet, or the aGate is sending all-zero
      start-up frames (#309);
    - ``online``: the last poll read the aGate;
    - ``reconnecting``: polls are failing after a good one, below the link-down rule.
    """
    if not enabled:
        return PAUSED
    if gw is None:
        return None
    if getattr(gw, "identity_error", None):
        return OFFLINE
    from . import reboot_window
    if reboot_window.active(getattr(gw, "id", None)):
        return REBOOTING              # a requested reboot is running (#1077)
    summ = gw.last_summary or {}
    if summ.get("ok"):
        return STARTING if (summ.get("power") or {}).get("agate_starting") else ONLINE
    if gw.link_state == "down" or int(getattr(gw, "fail_streak", 0) or 0) >= DOWN_AFTER:
        return OFFLINE
    if not summ or not gw.state_ts:
        return STARTING
    return RECONNECTING


#: 1118 currentNetType as the bridge stores it (``net_cloud_via``, a machine value that
#: Home Assistant publishes) → the word people read: the glossary's Wi-Fi.
VIA_WORDS = {"WiFi": "Wi-Fi", "Ethernet 0": "Ethernet", "Ethernet 1": "Ethernet", "4G": "4G"}


def link_via(gw) -> dict:
    """The pill's link details (#1183): the link the aGate uses (1118 currentNetType, from
    the last network read) and, on Wi-Fi, the network's name (1111) or the network a join
    is being checked for. From what the bridge already holds: no device is read."""
    if gw is None:
        return {"via": None, "wifi_ssid": None, "wifi_joining": None}
    from . import wifi_lan
    net = gw.net_state or {}
    raw = net.get("net_cloud_via") or (gw.last_state or {}).get("net_cloud_via")
    via = VIA_WORDS.get(raw, raw)
    n = wifi_lan.name(gw.id)
    return {"via": via, "wifi_ssid": n["ssid"], "wifi_joining": n["joining"]}


def _row(key, label, state, level, page, *, last_ok_ts=None, detail="", **extra) -> dict:
    return {"key": key, "label": label, "state": state, "level": level, "page": page,
            "last_ok_ts": last_ok_ts, "detail": detail, **extra}


def _connected(text: str | None) -> str:
    return {"Connected": "ok", "Paused": "warn", "Error": "error",
            "Not connected": "error"}.get(text or "", "muted")


def rows(settings, gw, store, *, enabled: bool = True) -> list[dict]:
    """The Status dialog's rows, in order. Last results only; never raises."""
    out: list[dict] = []
    if gw is not None or not enabled:
        ls = link_state(gw, enabled=enabled)
        summ = (gw.last_summary if gw is not None else None) or {}
        out.append(_row("agate", "aGate", LABELS.get(ls, "Unknown"), LEVELS.get(ls, "muted"),
                        "network/overview",
                        last_ok_ts=(gw.state_ts or None) if gw is not None else None,
                        latency_ms=summ.get("latency_ms") if summ.get("ok") else None,
                        detail=("" if summ.get("ok") or not summ.get("error")
                                else str(summ.get("error")))))
        net = (gw.net_state if gw is not None else None) or {}
        via = net.get("net_cloud_via") or ((gw.last_state or {}).get("net_cloud_via")
                                           if gw is not None else None)
        out.append(_row("transport", "Active transport", VIA_WORDS.get(via, via) or "Unknown",
                        "warn" if via == "4G" else ("ok" if via else "muted"),
                        "network/interfaces",
                        last_ok_ts=getattr(gw, "net_read_ts", None) if gw is not None else None,
                        detail="The aGate's own report"))
        leg = None
        if gw is not None and store is not None:
            try:
                leg = store.link_state(gw.id)
            except Exception:  # noqa: BLE001 — a row never fails the dialog
                leg = None
        if leg:
            dc = {"up": "Connected", "down": "Not connected"}.get(leg.get("state"), "Unknown")
            dc_ok = leg.get("last_ok_ts")
        elif gw is not None and summ:
            dc = "Connected" if summ.get("ok") else "Not connected"
            dc_ok = gw.state_ts or None
        else:
            dc, dc_ok = "Unknown", None
        out.append(_row("direct_connect", "Direct Connect", dc, _connected(dc),
                        "network/overview", last_ok_ts=dc_ok,
                        detail=("" if gw is None or gw.is_mock else f"port {gw.port}")))
    try:
        from . import battery_control
        mb, mb_ts = battery_control.ha_client_status()
    except Exception:  # noqa: BLE001
        mb, mb_ts = None, None
    out.append(_row("modbus", "Modbus client (this bridge)", mb or "Not connected yet",
                    _connected(mb), "control/control-battery", last_ok_ts=mb_ts,
                    detail="To the Modbus TCP Server (aGate :502)"))
    try:
        from . import cloud_status
        cl, cl_ts = cloud_status.api_state(settings)
    except Exception:  # noqa: BLE001
        cl, cl_ts = "Unknown", None
    out.append(_row("cloud", "Cloud API", cl, _connected(cl), "settings/settings-cloud-api",
                    last_ok_ts=cl_ts, detail="The bridge's FranklinWH cloud sign-in"))
    if not settings.mqtt_enabled:
        mq, mq_level = "Off", "muted"
    elif gw is not None and not getattr(gw, "publish_ha", True):
        mq, mq_level = "Off for this gateway", "muted"
    elif gw is None:
        mq, mq_level = "Unknown", "muted"
    else:
        mq = "Connected" if gw.mqtt_connected else "Not connected"
        mq_level = _connected(mq)
    out.append(_row("mqtt", "MQTT", mq, mq_level, "mqtt",
                    detail=(f"{settings.mqtt_host}:{settings.mqtt_port}"
                            if settings.mqtt_enabled and settings.mqtt_host else "")))
    out.append(_ha_row(store))
    return out


def _ha_row(store) -> dict:
    """Home Assistant: the actionable-notification listeners' last state (no request)."""
    try:
        enabled = [r for r in (store.ha_instances() if store is not None else [])
                   if r.get("enabled", 1)]
    except Exception:  # noqa: BLE001
        enabled = []
    if not enabled:
        return _row("ha", "Home Assistant", "Not set up", "muted", "ha")
    try:
        from . import actionable
        n = actionable.notifier()
        st = n.listener_status() if n is not None else None
    except Exception:  # noqa: BLE001
        st = None
    if st is None:
        text = "Unknown"
    else:
        up = sum(1 for r in enabled if (st.get(r["id"]) or {}).get("connected"))
        text = "Connected" if up else "Not connected"
    n_txt = f"{len(enabled)} instance" + ("" if len(enabled) == 1 else "s")
    return _row("ha", "Home Assistant", text, _connected(text), "ha", detail=n_txt)
