"""First-run setup, and re-configuration later.

The point of difference, from `BACKLOG.md` → FEAT-SETUP-WIZARD: the Direct Connect API
exposes what is actually installed, so this **derives first and asks second**. It confirms
what was found rather than interrogating the user — a different interaction from a wizard
built on an API that cannot see the installation.

Three rules the backlog settles, implemented here rather than re-decided:

* **Derived-but-wrong must be correctable.** Every derived value is offered as a default the
  user can overwrite, and an explicit override wins. A wizard that cannot be contradicted is
  worse than no wizard when the derivation is wrong.
* **Re-runnable, and that is the harder case.** Each step reports whether it is already
  satisfied, so a second pass shows current state instead of blank fields, and nothing is
  silently overwritten.
* **Capability gating is not permission gating.** This module answers "is this installed",
  never "may this user see it". Role-based hiding is FEAT-USERS-RBAC and must stay separate.
"""
from __future__ import annotations

import datetime as dt
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

#: How many aGates and aPowers the owner says they have. Asked, not derived: before
#: anything is discovered there is nothing to derive FROM, and the answer tells the wizard
#: what it should expect to find. Both default to 1 — the overwhelmingly common case, and a
#: default that is wrong is cheap to correct here and expensive to discover later.
EXPECTED_AGATES_KEY = "setup_expected_agates"
EXPECTED_APOWERS_KEY = "setup_expected_apowers"
DEFAULT_EXPECTED = 1
#: One site, sanity bounds. Not a product limit — a guard against a typo becoming a scan.
MAX_EXPECTED = 16

#: The SITE's timezone, as an IANA name. Asked, like the counts: nothing on the local
#: channel reports one — the aGate reports an OFFSET and leaves ``timezoneStr`` empty, and
#: an offset cannot tell UTC+10 standard from UTC+10 daylight elsewhere. One value for the
#: whole site: gateways at one address are in one timezone, and a schedule written in site
#: time has to mean the same hour on every one of them.
SITE_TZ_KEY = "site_timezone"

#: Stored in the config table. Absent ⇒ never run ⇒ offer the wizard.
STATE_KEY = "setup_wizard_state"

#: ``pending`` never completed · ``done`` finished · ``skipped`` user declined.
STATES = ("pending", "done", "skipped")

#: Optional subsystems. Every one of these must be skippable: a wizard that implies
#: everything is mandatory is why people abandon them.
OPTIONAL_STEPS = ("home_assistant", "notifications", "billing")


def state(store) -> str:
    """Where the wizard stands. ``pending`` when it has never been completed."""
    if store is None:
        return "pending"
    val = store.get_config(STATE_KEY, "") or ""
    return val if val in STATES else "pending"


def set_state(store, value: str) -> str:
    if value not in STATES:
        raise ValueError(f"unknown wizard state {value!r}; expected one of {STATES}")
    if store is not None:
        store.set_config(STATE_KEY, value)
    return value


def expected(store) -> dict[str, int]:
    """How many aGates and aPowers the owner says are installed. Defaults to 1 each."""
    def _one(key: str) -> int:
        raw = (store.get_config(key, "") if store is not None else "") or ""
        try:
            n = int(raw)
        except (TypeError, ValueError):
            return DEFAULT_EXPECTED
        return n if 1 <= n <= MAX_EXPECTED else DEFAULT_EXPECTED

    return {"agates": _one(EXPECTED_AGATES_KEY), "apowers": _one(EXPECTED_APOWERS_KEY)}


def set_expected(store, *, agates: int | None = None, apowers: int | None = None) -> dict[str, int]:
    """Record the counts. Out-of-range is refused rather than clamped: silently storing
    something other than what was typed is how a wrong number survives unnoticed."""
    for name, val in (("agates", agates), ("apowers", apowers)):
        if val is None:
            continue
        if not isinstance(val, int) or isinstance(val, bool) or not (1 <= val <= MAX_EXPECTED):
            raise ValueError(f"{name} must be a whole number from 1 to {MAX_EXPECTED}")
    if store is not None:
        if agates is not None:
            store.set_config(EXPECTED_AGATES_KEY, str(agates))
        if apowers is not None:
            store.set_config(EXPECTED_APOWERS_KEY, str(apowers))
    return expected(store)


def site_timezone(store) -> str:
    """The site's IANA timezone, or "" when it has not been set."""
    if store is None:
        return ""
    name = (store.get_config(SITE_TZ_KEY, "") or "").strip()
    return name if _valid_tz(name) else ""


def set_site_timezone(store, name: str) -> str:
    """Record the site timezone. An unknown name is refused, not coerced: a schedule that
    silently ran against the wrong zone is the failure this step exists to prevent."""
    name = (name or "").strip()
    if not _valid_tz(name):
        raise ValueError(f"unknown timezone {name!r}; use an IANA name such as "
                         "'Australia/Sydney'")
    if store is not None:
        store.set_config(SITE_TZ_KEY, name)
    return name


def _valid_tz(name: str) -> bool:
    if not name:
        return False
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        return False
    return True


def tz_offset_minutes(name: str, when: dt.datetime | None = None) -> int | None:
    """The zone's CURRENT offset from UTC in minutes, DST included, or None if unknown.

    Derived live rather than stored: an offset recorded in January is wrong in July.
    """
    if not _valid_tz(name):
        return None
    now = when or dt.datetime.now(dt.timezone.utc)
    off = now.astimezone(ZoneInfo(name)).utcoffset()
    return None if off is None else int(off.total_seconds() // 60)


def zone_candidates(offset_minutes: int | None, when: dt.datetime | None = None) -> list[str]:
    """IANA zones whose offset NOW equals ``offset_minutes`` (DST included), sorted.

    The aGate reports an offset and a location but no zone name (``timezoneStr`` is empty),
    so the zone is proposed from the offset and the owner confirms it (#263) — one offset
    is shared by several zones with different DST rules, so picking one silently would be
    a guess.
    """
    if offset_minutes is None:
        return []
    from zoneinfo import available_timezones
    out = [z for z in available_timezones()
           if "/" in z and not z.startswith(("Etc/", "SystemV/", "US/", "posix/", "right/"))
           and tz_offset_minutes(z, when) == offset_minutes]
    return sorted(out)


def _timezone_step(store, gateways: list, gateway_offsets: dict[str, int] | None,
                   real_gateway_ids: list[str] | None = None,
                   gateway_location: dict[str, Any] | None = None) -> dict[str, Any]:
    """The site timezone, and whether every gateway agrees with it.

    ``gateway_offsets`` maps gateway id -> the offset that gateway's own clock reports.
    A gateway that disagrees is NAMED rather than quietly corrected: this bridge has no
    verified write for the aGate's clock, so the honest action is to show the mismatch
    and let the owner fix it on the device.
    """
    name = site_timezone(store)
    site_off = tz_offset_minutes(name) if name else None
    offsets = gateway_offsets or {}
    mismatched = [g for g in gateways
                  if offsets.get(getattr(g, "id", "")) is not None
                  and site_off is not None
                  and offsets[getattr(g, "id", "")] != site_off]
    # What a REAL gateway reports (#263). A mock's clock is the bridge's own, so it says
    # nothing about where the site is; with only mocks (demo) the owner is asked.
    real = [offsets[i] for i in (real_gateway_ids or []) if offsets.get(i) is not None]
    read_off = real[0] if real else None
    if not name and read_off is not None:
        detail = (f"Not set — your aGate reports {_fmt_offset(read_off)}. "
                  "Confirm its timezone below.")
    elif not name:
        detail = "Not set — schedules need the site's own clock, not the container's."
    elif mismatched:
        detail = (f"{name} ({_fmt_offset(site_off)}) · "
                  f"{len(mismatched)} gateway(s) report a different offset")
    else:
        detail = f"{name} ({_fmt_offset(site_off)}) · all gateways agree"
    return {
        "id": "timezone",
        "title": "Where is this site?",
        "required": True,
        "satisfied": bool(name) and not mismatched,
        "detail": detail,
        "values": {"timezone": name, "offset_minutes": site_off},
        # Read from the aGate (#263): its offset, the zones that match it now, and the
        # location it reports. Absent when no real gateway answered.
        "read": ({"offset_minutes": read_off, "label": _fmt_offset(read_off),
                  "candidates": zone_candidates(read_off),
                  "location": gateway_location or None}
                 if read_off is not None else None),
        "mismatched": [getattr(g, "id", "") for g in mismatched],
        "action": "timezone",
    }


def _fmt_offset(minutes: int | None) -> str:
    if minutes is None:
        return "offset unknown"
    sign = "+" if minutes >= 0 else "-"
    m = abs(minutes)
    return f"UTC{sign}{m // 60:02d}:{m % 60:02d}"


def _expected_step(exp: dict[str, int], gateways: list, apowers_found: int | None) -> dict[str, Any]:
    """What the owner says they have, against what has been found so far.

    This is the one step that is ASKED rather than derived, because at first run there is
    nothing to derive from. Its value is the comparison: it turns "1 gateway configured"
    into "1 of the 2 you said you have", which is the difference between a wizard that
    looks finished and one that is.
    """
    real = [g for g in gateways if not getattr(g, "is_mock", False)]
    mocks = [g for g in gateways if getattr(g, "is_mock", False)]
    found_gw = len(real)
    short_gw = max(0, exp["agates"] - found_gw)
    short_ap = (max(0, exp["apowers"] - apowers_found)
                if apowers_found is not None else None)
    bits = [f"{found_gw} of {exp['agates']} aGate(s) configured"]
    if mocks:
        # Named, not counted. A mock is not an aGate, and a wizard that let one satisfy
        # "find your hardware" would report a site that does not exist as complete.
        bits.append(f"{len(mocks)} mock gateway(s)")
    if apowers_found is not None:
        bits.append(f"{apowers_found} of {exp['apowers']} aPower(s) reporting")
    return {
        "id": "expected",
        "title": "How much hardware do you have?",
        "required": True,
        # Satisfied once what was found matches what was declared. Finding MORE is fine —
        # it means the declaration was low, not that setup is incomplete.
        "satisfied": short_gw == 0 and (short_ap in (0, None)),
        "detail": " · ".join(bits),
        "values": {"agates": exp["agates"], "apowers": exp["apowers"]},
        "found": {"agates": found_gw, "apowers": apowers_found, "mocks": len(mocks)},
        "defaults": {"agates": DEFAULT_EXPECTED, "apowers": DEFAULT_EXPECTED},
        "max": MAX_EXPECTED,
        "action": "expected",
    }


def _gateway_step(gateways: list) -> dict[str, Any]:
    real = [g for g in gateways if not getattr(g, "is_mock", False)]
    return {
        "id": "gateway",
        "title": "Find your aGate",
        "required": True,
        "satisfied": bool(real),
        "detail": (f"{len(real)} gateway(s) configured" if real else
                   "No real gateway yet — Discover scans the LAN, or enter the IP."),
        "action": "scan",
    }


def _profile_step(values: dict[str, Any]) -> dict[str, Any]:
    """What the gateway says is installed. Derived, and every field overridable.

    ``_derived`` lists what came from the device; anything outside it is a default or an
    override, and the UI must not present a default as a measurement.
    """
    derived = values.get("_derived") or {}
    overridden = values.get("_overridden") or {}
    facts = {k: v for k, v in values.items() if not k.startswith("_")}
    return {
        "id": "profile",
        "title": "Confirm what's installed",
        "required": True,
        "satisfied": bool(derived),
        "detail": ("Check what each gateway reports, and answer what it can't tell."
                   if derived else "Could not read the install profile from the gateway."),
        "values": facts,
        "derived": sorted(derived),
        "overridden": sorted(k for k, v in overridden.items() if v),
        "action": "profile",
    }


def _optional_step(step_id: str, title: str, satisfied: bool, detail: str) -> dict[str, Any]:
    return {
        "id": step_id, "title": title, "required": False, "satisfied": satisfied,
        "detail": detail, "skippable": True,
        "note": "You can set this up later.",
    }


def capability_tabs(values: dict[str, Any], *, generator_installed: bool) -> dict[str, bool]:
    """Which capability-gated tabs apply to THIS site.

    Generalises the one rule that already existed — the Generator tab hidden when no
    generator — rather than inventing a second mechanism. ``True`` means *this site has it*;
    it says nothing about whether a given user may see it.
    """
    facts = {k: v for k, v in (values or {}).items() if not k.startswith("_")}
    # "none" is a string, so it is compared, not tested for truth (#496).
    solar = bool(facts.get("solar_kwp")) or facts.get("solar_type") not in (None, "", "none")
    return {
        "generator": bool(generator_installed or facts.get("generator_input")),
        "solar": solar,
        "circuits": bool(facts.get("load_shedding")),
    }


def steps(*, store, gateways: list, profile_values: dict[str, Any],
          ha_configured: bool, notifications_configured: bool,
          tariff_configured: bool,
          apowers_found: int | None = None,
          gateway_offsets: dict[str, int] | None = None,
          real_gateway_ids: list[str] | None = None,
          gateway_location: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Every step with its current state, so a re-run shows reality, not blank fields."""
    return [
        _expected_step(expected(store), gateways, apowers_found),
        _timezone_step(store, gateways, gateway_offsets, real_gateway_ids, gateway_location),
        _gateway_step(gateways),
        _profile_step(profile_values or {}),
        _optional_step("home_assistant", "Home Assistant", ha_configured,
                       "Publish the battery as Home Assistant entities over MQTT."),
        _optional_step("notifications", "Notifications", notifications_configured,
                       "Be told when something happens — outages, dispatch, errors."),
        _optional_step("billing", "Tariffs & costs", tariff_configured,
                       "Energy prices, so the Costs tab and tariff conditions work."),
    ]


#: The setup list the wizard opens on once the first run is done (owner, 2026-11-11). Each
#: task is answered in the wizard (``inline``: the wizard step that does it) or opens what
#: already does it (``open``: a Settings sub-tab and card, a tab, or the System view).
_TASKS = (
    ("cloud", "essential", "Connect to FranklinWH Cloud",
     "Reserve SoC, VPP and the cloud history need your FranklinWH app account.",
     {"inline": "cloud"}),
    ("mqtt", "essential", "Publish to Home Assistant (MQTT)",
     "The battery's sensors and controls as Home Assistant entities.",
     {"inline": "publish"}),
    ("home_assistant", "essential", "Connect to Home Assistant",
     "For notifications and service calls on your phones.",
     {"open": {"tab": "ha"}}),                       # where instances are added (#845)
    ("billing", "essential", "Electricity utility, pricing & billing",
     "Your tariff, so costs and tariff conditions work.",
     {"open": {"tab": "energy_costs", "billing": "summary"}}),
    ("default_mode", "essential", "Default operating mode",
     "The mode you treat as normal; schedules go back to it.",
     {"inline": "mode"}),
    ("automation", "essential", "Automatic scheduling",
     "Schedules that change the mode, reserve or dispatch on their own.",
     {"open": {"tab": "scheduler"}}),
    ("notifications", "advanced", "HA notifications & devices",
     "Which phones are told, and about what.",
     {"open": {"sub": "integrations", "card": "settings-notifications"}}),
    ("security", "advanced", "Security",
     "Sign-in, HTTPS and trusted networks.",
     {"open": {"sub": "admin", "card": "settings-security"}}),
    ("accounts", "advanced", "User & API accounts",
     "Accounts for signing in, and tokens for other programs.",
     {"open": {"sub": "admin", "card": "settings-accounts"}}),
    ("system_view", "advanced", "System View",
     "What the overlay shows: open it, then Options.",
     {"open": {"overlay": "systemview"}}),
    ("hems", "advanced", "Energy planning (HEMS)",
     "Battery warranty, your home's usage and heavy loads, for forecasts and planning.",
     {"inline": "hems"}),
    ("emulator", "advanced", "Connect to FranklinWH Gateway Emulator",
     "Add an emulator as a gateway, by its address and Direct Connect port.",
     {"inline": "emulator"}),
    ("modbus", "advanced", "Modbus TCP",
     "Where this bridge reaches the Modbus TCP Server: an aGate or an emulator.",
     {"inline": "modbus"}),
    ("ha_entities", "advanced", "Existing Home Assistant entities",
     "FranklinWH entities Home Assistant already has: leftovers and other integrations.",
     {"inline": "haentities"}),
)


def tasks(**facts: bool) -> list[dict[str, Any]]:
    """The setup list, each with ``satisfied`` from ``facts`` (None: nothing to be done)."""
    out = []
    for tid, group, title, detail, way in _TASKS:
        out.append({"id": tid, "group": group, "title": title, "detail": detail,
                    "satisfied": (bool(facts[tid]) if tid in facts else None),
                    "inline": way.get("inline"), "open": way.get("open")})
    return out


def summary(store, **kw) -> dict[str, Any]:
    """The wizard's whole state in one read."""
    st = state(store)
    sts = steps(store=store, **kw)
    required_done = all(s["satisfied"] for s in sts if s["required"])
    # A working bridge is NEVER prompted. "Nothing configured" means no real gateway, and
    # that is the only condition that may open the modal unasked.
    #
    # This used to be "something required is still missing", which is a different and
    # dangerous thing: adding a required step then re-opened the wizard on installs that
    # had been running for weeks. It happened — the site-timezone step was added on
    # 2026-10-15 and the owner's live bridge, with a real aGate polling happily, offered
    # setup and had three mock gateways added to it. Completeness belongs on the Setup
    # page, where the user went looking; it must never drive an unasked modal.
    configured = any(not getattr(g, "is_mock", False) for g in (kw.get("gateways") or []))
    return {
        "state": st,
        "complete": st == "done",
        "required_satisfied": required_done,
        "should_prompt": st == "pending" and not configured,
        "steps": sts,
    }
