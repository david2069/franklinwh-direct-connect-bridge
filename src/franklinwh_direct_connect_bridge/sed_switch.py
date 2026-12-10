"""Switching to Smart Energy Dispatch (#1145).

Owner, 2026-12-09: "You should use cloud API to switch to SED modes / if enabled otherwise UI
or api switch has no local DC api equivalent". A local 1727 write to it held once and fell
back to Time-of-Use once (#1015, franklinwh-direct-connect-api#77), so the bridge never sends
one. With the FranklinWH Cloud API signed in for this gateway, the switch goes through
franklinwh-cloud's ``set_mode(7)``; without it, it is refused and says why. Every other mode
keeps using Direct Connect.

One place for every caller: the top bar and Control page (``POST /api/mode``), Home
Assistant's Operating mode select and a schedule's mode step.
"""
from __future__ import annotations

import logging
import time

from . import client, providers

log = logging.getLogger(__name__)

#: The mode's canonical name, as the aGate's mode list and the app name it.
NAME = "Smart Energy Dispatch"
#: Every spelling a caller may send for it: the name, the short alias, the AU app's name.
ALIASES = frozenset({"sed", "smart energy dispatch", "smart-energy-dispatch",
                     "smart_energy_dispatch", "energy optimiser", "energy optimizer"})

NO_CLOUD = ("Smart Energy Dispatch can only be switched through the FranklinWH Cloud API, "
            "because Direct Connect has no way to switch to it. Sign in to the Cloud API "
            "under Settings → Integrations.")

#: Read-backs after the cloud accepts, as franklinwh-cli ``mode --set`` confirms (up to 3
#: reads about 5 s apart, franklinwh-cloud 0.7.0); one more read for margin.
READBACK_TRIES = 4
READBACK_GAP_S = 5.0
_sleep = time.sleep


def is_sed(mode) -> bool:
    """Whether ``mode`` (a name or alias from any caller) means Smart Energy Dispatch."""
    return str(mode or "").strip().lower() in ALIASES


def refusal(settings, gw) -> str | None:
    """Why this gateway can't be switched to it, or None: no Cloud API sign-in (there is no
    local way), or the cloud can't act for this gateway (a mock, an unread serial, an
    account for another aGate)."""
    if not (settings.fwh_cloud_email and settings.fwh_cloud_password):
        return NO_CLOUD
    return providers.cloud_target_refusal(
        settings, serial=getattr(gw, "serial", None),
        serial_locked=bool(getattr(gw, "serial_locked", False)),
        is_mock=bool(getattr(gw, "is_mock", False)))


def short_refusal(why: str) -> str:
    """The reason in a few words, for Home Assistant's Last Command Result (#1154): its
    state holds 64 characters, and the full text stays in its ``detail``."""
    if why == NO_CLOUD:
        return "needs the FranklinWH Cloud API"
    low = str(why or "").lower()
    if "mock" in low:
        return "a mock gateway has no cloud account"
    if "serial" in low:
        return "the aGate's serial isn't read yet"
    if "different gateway" in low:
        return "the Cloud API is for another aGate"
    return "the Cloud API can't switch this aGate"


def _now(settings, host):
    """``(current_id, active mode name)`` from one local read; ``(None, None)`` on failure."""
    try:
        return client.mode_now(settings, host)
    except Exception as e:  # noqa: BLE001 — a failed read is "not confirmed", never a crash
        log.info("Mode not read back (%s)", e)
        return None, None


def switch(settings, gw, host: str | None) -> dict:
    """Switch ``gw`` to Smart Energy Dispatch through the cloud, then read the mode back
    locally. The same shape as :func:`client.set_mode` (``ok``, ``current_id_before``,
    ``current_id_after``) plus ``via``, ``queued``, ``confirmed`` and ``detail``.

    ``ok`` means the cloud accepted it. ``confirmed`` means the aGate then reported it
    active. Accepted is not switched (franklinwh-cloud 0.7.0)."""
    why = refusal(settings, gw)
    if why:
        return {"ok": False, "via": "cloud", "refused": True, "confirmed": False,
                "queued": False, "detail": why}
    before, _ = _now(settings, host)
    out = providers.switch_to_sed(settings, serial=(gw.serial or "").upper())
    res = {"ok": out["ok"], "via": "cloud", "refused": False, "queued": out["queued"],
           "result": out.get("code"), "current_id_before": before,
           "current_id_after": before, "confirmed": False, "detail": out["detail"]}
    if not out["ok"] or out["queued"]:
        return res
    for i in range(READBACK_TRIES):
        _sleep(READBACK_GAP_S)
        cur, name = _now(settings, host)
        if cur is not None:
            res["current_id_after"] = cur
        if name == NAME:
            res["confirmed"] = True
            res["detail"] = "Done: the aGate reports Smart Energy Dispatch."
            break
    else:
        res["detail"] = ("The FranklinWH cloud accepted it, but the aGate hasn't reported "
                         "Smart Energy Dispatch yet.")
    client.mode_list_due(host)                  # the next poll reads it (#1107)
    return res
