"""FastAPI app: health + read endpoints (Phase 0/1). MQTT + full UI come later."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import quote, urlparse

import datetime as _dt
import json as _json

from fastapi import Depends, FastAPI, HTTPException, Query, Response
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse, RedirectResponse, StreamingResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html, get_swagger_ui_oauth2_redirect_html
from pydantic import BaseModel, Field, ConfigDict
from starlette.requests import Request

from franklinwh_direct_connect_api.transport import TransportError

from . import __version__, client, db, sed_switch
from . import environment
from . import install_identity
from .publish import identity as _identity
from . import auth
from . import security
from . import tls
from . import ha_instances
from . import scheduler
from . import fieldschema
from . import logbuffer

# ── Legal disclaimer (unofficial app) ─────────────────────────────────────────
#: One-line audit stamp logged once at startup and on first UI connection.
DISCLAIMER_ISSUES_URL = "https://github.com/david2069/franklinwh-direct-connect-bridge/issues"
#: This bridge's published docs (#257). Absolute https URLs: a relative ``guide/`` opened
#: in a new window leaves the ingress session and answers 404 (#231).
BRIDGE_DOCS_URL = "https://david2069.github.io/franklinwh-direct-connect-bridge/"
BRIDGE_GUIDE_URL = BRIDGE_DOCS_URL + "guide/"
DISCLAIMER_LINE = (
    "franklinwh-direct-connect-bridge | UNOFFICIAL software - NOT affiliated with or endorsed by "
    "FranklinWH | provided AS-IS, no warranty, use at your own risk | may break without notice "
    "from upstream API/firmware changes | do NOT contact FranklinWH support about this app - "
    f"raise issues at {DISCLAIMER_ISSUES_URL} | MIT License."
)
_disclaimer_logged = False


def _log_disclaimer_once() -> None:
    global _disclaimer_logged
    if not _disclaimer_logged:
        logging.getLogger("franklinwh_direct_connect_bridge").info(DISCLAIMER_LINE)
        _disclaimer_logged = True
from . import bms_record
from . import health_report
from . import providers
from . import energy_flow as _eflow
from . import state
from . import scheduler_worker
from . import workers as _workers
from . import alerts
from . import troubleshoot
from .config import get_settings, gateway_list, metrics_active, save_override
from . import ha_supervisor
from .ha_supervisor import apply_host_timezone, apply_supervisor_mqtt, discover_mqtt
from . import notify
from .notify import Notifier
from .poller import run_gateway
from . import supervisor
from . import site_time
from . import ha_dashboard, ha_instances
from . import setup_wizard
from .publish import entities
from . import mockgw
from .publish import entities
from .state import GatewayState, get_gateway, gateways as get_gateways

#: Bridge process start — for the Network tab's uptime (one clock with the scheduler's).
from .state import STARTED_AT as _STARTED_AT  # noqa: E402

# Named ranges → span in seconds (Power History chart windows). Aligned with the FranklinWH
# Modbus Bridge range menu (Live/30m/1h/2h/4h/6h/8h/12h/18h/24h/3d/5d/7d/30d).
RANGE_SECONDS = {
    "live": 900, "30m": 1800, "1h": 3600, "2h": 7200, "4h": 14400, "6h": 21600,
    "8h": 28800, "12h": 43200, "18h": 64800, "24h": 86400, "3d": 259200,
    "5d": 432000, "7d": 604800, "30d": 2592000,
}
# Default aggregation bucket per span so a chart gets ~60–300 points (0 = raw, no bucketing).
_DEFAULT_BUCKETS = {
    "live": 0, "30m": 30, "1h": 60, "2h": 60, "4h": 120, "6h": 300, "8h": 240,
    "12h": 300, "18h": 600, "24h": 600, "3d": 1800, "5d": 3600, "7d": 3600, "30d": 14400,
}


def _resolve_bucket(range_: str, start: int, end: int,
                    bucket: int | None, points: int | None) -> int | None:
    """Pick an aggregation bucket (seconds). Explicit ``bucket`` wins; else derive one
    from ``points`` or a sensible per-span default. Returns None only when raw is fine."""
    if bucket is not None:
        return bucket if bucket > 0 else None
    if points is not None and points > 0:
        return max(1, (end - start) // points)
    return _DEFAULT_BUCKETS.get(range_, _DEFAULT_BUCKETS["6h"])

_TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
log = logging.getLogger("franklinwh_direct_connect_bridge")


def _asset_version() -> str:
    """Cache-bust token that tracks the ACTUAL front-end files, not just __version__ — so a
    rebuild always invalidates the browser cache even when the version string is unchanged.
    Hash of (version + newest static/template mtime). Cheap; recomputed per index() request."""
    root = Path(__file__).parent
    newest = 0.0
    for sub in ("static", "templates"):
        for p in (root / sub).rglob("*"):
            if p.is_file():
                try:
                    newest = max(newest, p.stat().st_mtime)
                except OSError:
                    pass
    import hashlib
    return hashlib.sha1(f"{__version__}:{newest}".encode()).hexdigest()[:10]


def _ext_supported(firmware) -> bool:
    try:
        from . import dispatch_ext
        return dispatch_ext.supported(firmware)
    except Exception:  # noqa: BLE001 — a roster row never raises
        return False


def _roster_entry(gw: GatewayState) -> dict:
    """One /api/gateways row, derived from the gateway's poller-maintained cache. Never
    raises — an empty/cold cache yields ok:false with null soc/mode."""
    summ = gw.last_summary or {}
    power = summ.get("power") or {}
    fwb = summ.get("firmware") or {}
    ok = bool(summ.get("ok"))
    rs = power.get("run_status")
    rs = int(rs) if isinstance(rs, (int, float)) else None
    _dk_kind, _dk_prog = _dispatch_kind(gw)
    from . import devicedb as _ddb
    _hw = getattr(gw, "sy_hd_version", None)
    _dm = _ddb.gateway(_hw) if _hw is not None else None
    return {
        "id": gw.id,
        "sy_hd_version": _hw,
        "model_detail": (_dm or {}).get("model"),        # e.g. "aGate X-01-AU"
        "model_country": (_dm or {}).get("country"),
        "label": gw.label or gw.configured_host or gw.id,
        "host": gw.active_host or gw.configured_host,
        "configured_host": gw.configured_host,
        "serial": gw.serial,
        "identity_error": getattr(gw, "identity_error", None),
        "firmware": fwb.get("IBG_VER") or gw.firmware,
        # Control → Modbus extensions is shown for this aGate (#1167): its firmware is at or
        # above the lowest the library records 17000 dispatch on. No I/O.
        "ext_dispatch": _ext_supported(fwb.get("IBG_VER") or gw.firmware),
        "ok": ok,
        "stale": bool(summ.get("stale")),
        "soc": power.get("soc"),
        "mode": power.get("mode"),
        # Run-status enum (local 1301) — the source of truth for the top-nav pill and the
        # per-gateway off-grid / VPP badges (FEAT-TOPNAV-RUNSTATUS). 5/6/7 = islanded, 9 = VPP.
        "run_status": rs,
        "run_status_desc": _run_status_desc(rs),
        # From the cached summary, which decided this from every signal (#45). Falls back
        # to the run_status test only when the cache predates that — never recomputed here,
        # because a second copy of this rule is how the two drifted in the first place.
        "off_grid": (power.get("off_grid") if power.get("off_grid") is not None
                     else rs in (5, 6, 7)),
        "off_grid_signals": power.get("off_grid_signals"),
        "off_grid_kind": power.get("off_grid_kind"),      # 'simulated' | 'outage' | None
        # Dispatch badge: "force" (this bridge's own) | "remote_force" (another
        # controller's, seen in the registers, #1216) | "vpp" (cloud-confirmed) |
        # "remote" (1707 programme id 9, another remote controller) | None (#333).
        "vpp": _dk_kind is not None,
        "vpp_kind": _dk_kind,
        "vpp_programme": _dk_prog,
        "remote_force": ({k: (gw.remote_force or {}).get(k)
                          for k in ("kind", "mode", "w", "target_soc_pct")}
                         if _dk_kind == "remote_force" else None),
        "mqtt_connected": gw.mqtt_connected,
        "link_state": getattr(gw, "link_state", "unknown"),   # debounced: up / down / unknown
        "cached": bool(gw.last_summary),
        "updated": ok and not bool(summ.get("stale")),
        # For the All gateways view (#383): the flows and when the poller last had a reading.
        "power": {k: power.get(k) for k in ("battery_w", "grid_w", "solar_w", "load_w")},
        "last_poll_ts": getattr(gw, "state_ts", 0) or None,
        # So the gateway menu can tell an old SoC from a current one (#373).
        "poll_interval": get_settings().poll_interval,
    }


def _run_status_desc(rs: int | None) -> str | None:
    """Human label for a run_status enum via the local catalog (cloud-parity vocabulary)."""
    if rs is None:
        return None
    try:
        from franklinwh_direct_connect_api import catalog as _cat
        return _cat.run_status_desc(rs)
    except Exception:  # pragma: no cover — never break a roster row on a lookup
        return None


def _dispatch_kind(gw) -> tuple:
    """Classify the active battery dispatch for the badge (#333): ('force', None) when THIS
    bridge is holding a force on the gateway; ('vpp', programme) when the CLOUD confirms a
    VPP (and the read is fresh); ('remote', None) when only 1707 programme id 9 says some
    remote controller has it (shown as VPP); else (None, None). FORCE is never claimed for
    another client's WSet — the bridge does not poll SunSpec Model 704."""
    import time as _t
    from . import battery_control as _bc
    from . import cloud_status as _cs
    # Forces are recorded under the gateway's own host; the host override only changes
    # where the Modbus client connects (#354).
    hosts = [getattr(gw, "active_host", None), getattr(gw, "configured_host", None)]
    if _bc.holds_force(*hosts):
        return "force", None
    # Another controller's force, seen in the aGate's registers (#1216): a fact about the
    # registers, so it wins over a cloud "VPP" label, which nothing has compared it with.
    rf = getattr(gw, "remote_force", None)
    if getattr(gw, "vpp_active", None) and rf and rf.get("kind") in _bc.FORCE_KINDS:
        return "remote_force", None
    cloud_fresh = (getattr(gw, "cloud_vpp", None) is not None
                   and (_t.time() - (getattr(gw, "cloud_ts", 0) or 0)) < _cs.STALE_AFTER_S)
    if cloud_fresh and gw.cloud_vpp:
        return "vpp", getattr(gw, "cloud_programme", None)
    if getattr(gw, "vpp_active", None):
        return "remote", None
    return None, None


class HealthReportSettingsReq(BaseModel):
    daily: bool | None = None
    weekly: bool | None = None


class ModeReq(BaseModel):
    mode: str                           # id / full name / alias: tou | self | backup
    confirm: bool = False               # consequential: changes the physical operating mode


class BillingImportReq(BaseModel):
    """A Modbus bridge ``/api/tariff/history`` payload to backfill into our history."""
    periods: list[dict] = Field(default_factory=list)
    gateway: str | None = None          # local gateway to attribute the periods to


class BillingImportModbusReq(BaseModel):
    """Fetch closed periods from a Modbus bridge (login → /api/tariff/history) and import them."""
    source_url: str = ""                # e.g. http://host.docker.internal:8100 (else MODBUS_BRIDGE_URL)
    username: str = "admin"
    password: str = "admin"
    gateway: str | None = None
    dry_run: bool = False               # preview: fetch + count, don't write


class OffgridReq(BaseModel):
    on: bool
    soc: int = 5
    confirm: bool = False               # consequential: disconnects/reconnects the grid

class GridLimitsReq(BaseModel):
    # Grid power-plane limits (1701). kW numbers; -1 = unlimited. None = leave unchanged.
    grid_soft_limit: float | None = None   # import cap  -> gridSoftLimit
    grid_hard_limit: float | None = None   # export cap  -> gridHardLimit
    kw_rate_power: float | None = None     # charge-from-grid -> kwRatePower
    export_enable: bool | None = None      # -> gridExportEnable (can STOP export)
    pcs_discharge: bool | None = None      # -> isPcsDischgEn (can STOP discharge)
    confirm: bool = False                  # consequential + UNVERIFIED write
    dry_run: bool = False                  # preview the exact frame; don't send
    cloud_crosscheck: bool = True          # also read the cloud global caps as a witness


class DisclaimerAckReq(BaseModel):
    client_id: str | None = None


class FourGReq(BaseModel):
    """A gateway's 4G settings (#944)."""
    only: bool | None = None                              # the site has no other uplink
    after_min: int | None = Field(None, ge=5, le=1440)    # still-on-4G alert threshold


class ModbusToggleReq(BaseModel):
    enabled: bool | None = None
    host_override: str | None = None   # blank = auto-derive from the gateway
    port_override: int | None = None
    unit_id: int | None = Field(None, ge=0, le=247)   # this gateway's; 0 = the default (#937)


class ModbusPauseReq(BaseModel):
    """Pause the Modbus client (this bridge) (#1024): ``minutes`` from now, or ``until``
    (epoch seconds, or HH:MM on the gateway's clock, the next one to come)."""
    minutes: int | None = None
    until: float | str | None = None
    reason: str = Field("", max_length=200)
    release_force: bool = False         # Release a running force first, then pause


class RestoreReq(BaseModel):
    confirm: bool = False               # consequential: overwrites the live database


class InsightObjectivesBody(BaseModel):
    """Analytics → Explain's objectives for a gateway (#588)."""
    objectives: list[str] = []


class NotifyTriggersBody(BaseModel):
    master: bool | None = None
    triggers: dict | None = None        # {event: {enabled: bool, threshold?: int, target?: {}}}
    asks: dict | None = None            # {alert|force_running: {target: {}}} (#281)


class NotifyTriggersTestReq(BaseModel):
    device_ids: list[str] | None = None  # None: every enabled device


class CallReq(BaseModel):
    opt: int = 0                        # 0 = read; non-zero = write (gated by allow_writes)
    data: dict = {}                     # extra dataArea fields merged alongside opt


class DerCommsReq(BaseModel):
    sunspec_modbus: bool | None = None  # toggle SunSpec Modbus (sunsMdEn); None = leave
    #: Required to DISABLE sunsMdEn, because that silences the gateway for every client
    #: rather than for this bridge. See the endpoint docstring.
    confirm: bool = False
    ieee2030_5: bool | None = None      # toggle IEEE 2030.5 / SEP2 enable; None = leave


class RebootReq(BaseModel):
    confirm: bool = False               # must be true — reboot is DESTRUCTIVE


class IntegrationMappingsReq(BaseModel):
    """The Integration Mapping page's saved rows. Free-form per protocol, validated
    only on the protocol id — the shape of a mapping differs by transport."""
    mappings: list[dict] = Field(default_factory=list)


class SetupExpectedReq(BaseModel):
    """Declared hardware counts. Omit a field to leave it unchanged."""
    agates: int | None = None
    apowers: int | None = None


class SetupTimezoneReq(BaseModel):
    """The site's IANA timezone, e.g. ``Australia/Sydney``. One per site."""
    timezone: str


class SetupCloudReq(BaseModel):
    """FranklinWH app credentials. ``save`` only happens if the login actually works."""
    email: str
    password: str
    gateway: str | None = None
    save: bool = True


class RichoNoteReq(BaseModel):
    keep_both: bool = True


class SetupStateReq(BaseModel):
    """``done`` when the user finishes, ``skipped`` when they decline."""
    state: str


class ProbeReq(BaseModel):
    """One field to look up live. `field` alone is enough — the frame is found.

    Module level deliberately: an in-function pydantic model fails to resolve its
    annotations (the file already carries that note for the other request models).
    """
    field: str = ""                  # raw key, e.g. "ibgRunStatus" or "gridLineVol"
    read: str = ""                   # optional: force a specific /api/cmd/<name>
    gateway: str | None = None


class DispatchReq(BaseModel):
    # HYBRID-CAPABILITIES Phase 2 — battery dispatch via the resolved Modbus provider.
    action: str                         # charge | discharge | standby | release
    # WHICH battery (BR-34). Absent, every dispatch went to the resolved default
    # provider, so on a multi-gateway site a force-charge aimed at one aGate could
    # land on another — and the response could not say which one it hit.
    gateway_id: str | None = None
    power_w: int | None = None
    power_pct: int | None = None
    duration_s: int | None = None       # watchdog seconds (0 = no limit)
    target_soc: int | None = None       # charge/discharge to this SoC %, then release


# -- cloud-aligned write request models (mirror franklinwh-cloud contracts) ------
# NOTE: kept at module level — a local (in-function) pydantic model under
# `from __future__ import annotations` re-raises field annotations as strings and
# 422s at request time. See the read-facade models above.
class SetModeReq(BaseModel):
    # Cloud workMode 1=Time-of-Use / 2=Self-Consumption / 3=Emergency Backup, or a
    # name/alias (tou/self/backup/...). Reserve SOC + backup-forever/next-mode/duration
    # are cloud-only and are NOT applied locally (surfaced in not_applied_locally).
    requestedOperatingMode: int | str
    requestedSOC: int | None = None
    reqbackupForeverFlag: int | None = None
    reqnextWorkMode: int | str | None = None
    reqdurationMinutes: int | None = None
    confirm: bool = False               # consequential: changes the physical operating mode


class GridStatusReq(BaseModel):
    status: str                         # cloud GridStatus name/value: NORMAL/DOWN/OFF (0/1/2)
    soc: int = 5                        # floor SoC % to hold while islanded
    confirm: bool = False               # off-grid is consequential: same rule as /api/offgrid


class SmartCircuitStateReq(BaseModel):
    circuit: int                        # 1, 2 or 3
    turn_on: bool


class CircuitPowerReq(BaseModel):
    on: bool


class ScheduleWindow(BaseModel):
    enabled: bool = True
    start: str                          # "HH:MM"
    end: str                            # "HH:MM"


class CircuitScheduleReq(BaseModel):
    windows: list[ScheduleWindow] = []


class GenWindowReq(BaseModel):
    enabled: bool
    start: str | None = None            # "HH:MM"
    end: str | None = None


class GenExerciseReq(BaseModel):
    enabled: bool | None = None
    every_days: int | None = None
    day: int | None = None
    start: str | None = None
    minutes: int | None = None


class HaInstanceCreate(BaseModel):
    name: str
    base_url: str
    token: str | None = None
    is_default: bool = False
    enabled: bool = True


class HaInstanceUpdate(BaseModel):
    name: str | None = None
    base_url: str | None = None
    token: str | None = None
    is_default: bool | None = None
    enabled: bool | None = None


class GatewayCreate(BaseModel):
    label: str
    host: str = ""
    port: int = 9000
    # How it was found (#1189): "scan", "address" or "ha_discovery", and for the last,
    # what Home Assistant saw ({"hostname", "type"}). Recorded for the Bridge log and
    # Support info; anything else is ignored.
    found_by: str | None = None
    discovery: dict | None = None
    enabled: bool = True
    is_default: bool = False
    is_mock: bool = False
    mock_seed: int | None = None
    mock_units: int = 1
    # None = decide from is_mock. A MOCK must not publish to Home Assistant unless the
    # caller says so explicitly: a mock that publishes creates a fake FranklinWH device in
    # the user's HA, with energy sensors that accrue long-term statistics, and removing it
    # afterwards is the orphaned-entity problem documented in docs/HA_HISTORY.md. The
    # Settings UI already sent False for mocks; the setup wizard did not, which put three
    # fake devices on a live install (2026-10-15). Defaulting it server-side fixes every
    # caller rather than the one that was caught.
    publish_ha: bool | None = None
    description: str = ""


class GatewayUpdate(BaseModel):
    label: str | None = None
    host: str | None = None
    port: int | None = None
    enabled: bool | None = None
    is_default: bool | None = None
    mock_units: int | None = None
    publish_ha: bool | None = None
    description: str | None = None
    meter_id: str | None = None      # which meter this gateway connects to


class SiteCreate(BaseModel):
    name: str
    timezone: str = ""
    latitude: float | None = None
    longitude: float | None = None
    postcode: str = ""
    currency: str = ""
    region: str = ""
    is_default: bool = False


class SiteUpdate(BaseModel):
    name: str | None = None
    timezone: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    postcode: str | None = None
    currency: str | None = None
    region: str | None = None
    is_default: bool | None = None


class SiteLocation(BaseModel):
    """A site's location and PV array (#675); null clears a field."""
    model_config = ConfigDict(extra="forbid")
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)
    pv_kwp: float | None = Field(None, ge=0)
    pv_tilt: float | None = None
    pv_azimuth: float | None = None


class MeterCreate(BaseModel):
    site_id: str
    name: str = "Meter 1"
    meter_number: str = ""
    ac_type: str = "single"          # single | split | three
    rated_amps: float | None = None
    pto_status: str = "unknown"      # unknown | pending | approved | exempt
    pto_reference: str = ""          # PTO / grid-connection approval reference
    timezone: str = ""
    utility_id: str | None = None
    tariff_id: str | None = None
    is_default: bool = False


class MeterUpdate(BaseModel):
    site_id: str | None = None
    name: str | None = None
    meter_number: str | None = None
    ac_type: str | None = None
    rated_amps: float | None = None
    pto_status: str | None = None
    pto_reference: str | None = None
    timezone: str | None = None
    utility_id: str | None = None
    tariff_id: str | None = None
    is_default: bool | None = None


class UtilityCreate(BaseModel):
    name: str = ""
    network_dnsp: str = ""
    country: str = ""
    plan_type: str = "unknown"
    export_allowed: bool = True
    solar_export_allowed: bool = True
    battery_export_allowed: bool = True
    export_limit_kw: float | None = None
    charging_allowed: bool = True
    discharging_allowed: bool = True
    export_note: str = ""
    effective_start: str | None = None      # provider tenure (retailer switch, AU/NZ)
    effective_end: str | None = None


class UtilityUpdate(BaseModel):
    name: str | None = None
    network_dnsp: str | None = None
    country: str | None = None
    plan_type: str | None = None
    export_allowed: bool | None = None
    solar_export_allowed: bool | None = None
    battery_export_allowed: bool | None = None
    export_limit_kw: float | None = None
    charging_allowed: bool | None = None
    discharging_allowed: bool | None = None
    export_note: str | None = None
    effective_start: str | None = None
    effective_end: str | None = None


class TariffProfileImport(BaseModel):
    type: str | None = None
    version: int | None = None
    profile: dict
    effective_start: str | None = None      # optional retailer-from date for the new utility
    meter_id: str | None = None             # the meter it prices (default: the default meter)


class TariffCreate(BaseModel):
    utility_id: str
    name: str = ""
    pricing: dict | None = None
    demand_window: dict | None = None
    bonus_window: dict | None = None
    charge_window: dict | None = None
    fixed_charges: list | None = None
    billing_cycle_day: int = 1
    plan_version: str = ""
    effective_start: str | None = None
    effective_end: str | None = None
    meter_id: str | None = None             # the meter it prices; dated, one in force per day


class TariffUpdate(BaseModel):
    unlock: bool = False                    # a retired (ended) plan is locked until unlocked
    utility_id: str | None = None
    meter_id: str | None = None             # move it to a meter (date-checked)
    name: str | None = None
    pricing: dict | None = None
    demand_window: dict | None = None
    bonus_window: dict | None = None
    charge_window: dict | None = None
    fixed_charges: list | None = None
    billing_cycle_day: int | None = None
    plan_version: str | None = None
    effective_start: str | None = None
    effective_end: str | None = None


class TrustedNetworksBody(BaseModel):
    networks: list[str]


class LoginBody(BaseModel):
    username: str
    password: str | None = None
    # Two-step sign-in (#1037): the authenticator code or a recovery code. With no
    # password, a "code only" account's code (trusted networks only).
    code: str | None = None


class TwoStepCodeBody(BaseModel):
    code: str


class TwoStepModeBody(BaseModel):
    mode: str
    code: str


class TwoStepRequireBody(BaseModel):
    require_admins: bool


class PasswordBody(BaseModel):
    current: str
    new: str


class UserBody(BaseModel):
    username: str
    password: str | None = None
    role: str = "user"
    expires_at: float | None = None


class RoleBody(BaseModel):
    name: str
    tabs: list[str] = []
    actions: list[str] = []


class UserPatchBody(BaseModel):
    role: str | None = None
    enabled: bool | None = None
    password: str | None = None
    expires_at: float | None = None


class SecurityEnabledBody(BaseModel):
    enabled: bool


class TokenBody(BaseModel):
    user_id: int
    name: str
    days: int = 365


class MqttGroupsBody(BaseModel):
    groups: list[str] = []


class MqttQosBody(BaseModel):
    qos: Literal[0, 1, 2]


class SystemSetupBody(BaseModel):
    """Per-gateway System Setup overrides. Each optional; null reverts to the derived value."""
    solar_type: str | None = None
    solar_kwp: float | None = None
    generator_input: bool | None = None
    grid_forming: bool | None = None
    whole_home_backup: bool | None = None
    load_shedding: bool | None = None
    non_backup_loads: bool | None = None
    battery_label: str | None = None
    apower_model: str | None = None
    v2l: bool | None = None


class InstallConfirmBody(BaseModel):
    """#496: the install-profile items the user confirmed as shown."""
    keys: list[str]


class InstallAnswerBody(BaseModel):
    """#496: one answer to an install-profile question."""
    key: str
    value: str | bool | None = None


class ConstantsBody(BaseModel):
    """Automation constants. Each optional; only sent fields are updated."""
    min_discharge_soc: float | None = Field(default=None, ge=0, le=100)
    max_charge_soc: float | None = Field(default=None, ge=0, le=100)
    demand_charge_min_soc: float | None = Field(default=None, ge=0, le=100)
    battery_capacity_kwh: float | None = Field(default=None, ge=0, le=1000)
    battery_max_power_kw: float | None = Field(default=None, ge=0, le=100)
    default_operating_mode: str | None = Field(default=None, pattern=r"^(self|tou|backup)$")


class TariffValidateReq(BaseModel):
    pricing: dict | None = None


class GatewayScanReq(BaseModel):
    subnet: str | None = None
    #: Ports to search (#416): blank = 9000; a port, a list or a range ("9000,9020-9030").
    ports: str | None = None


class HaTestReq(BaseModel):
    base_url: str
    token: str | None = None
    # Editing an existing instance sends a blank token (tokens are never returned
    # to the client), so pass the id and the probe falls back to the STORED token
    # instead of testing unauthenticated and reporting a bogus 401.
    ha_id: str | None = None


DeviceKind = Literal["phone", "tablet", "tv", "speaker", "other"]


class NotifyDeviceCreate(BaseModel):
    alias: str
    instance_id: str
    service: str
    enabled: bool = True
    kind: DeviceKind | None = None      # None: derived from the service (#281)
    user_id: str | None = None          # its account, for Send to a role (#763)


class NotifyDeviceUpdate(BaseModel):
    alias: str | None = None
    instance_id: str | None = None
    service: str | None = None
    enabled: bool | None = None
    kind: DeviceKind | None = None
    user_id: str | None = None          # its account (#763); "" unlinks it


class NotifyTestReq(BaseModel):
    # Either an existing device id, or an ad-hoc instance+service so a device can
    # be tested BEFORE it is saved — which is the point of testing it.
    device_id: str | None = None
    instance_id: str | None = None
    service: str | None = None
    title: str = "FranklinWH Direct Connect Bridge"
    message: str = "Test notification — if you can read this, this device works."



class BatteryCmdReq(BaseModel):
    # One control from the Battery Control widget, mirroring the Modbus bridge's
    # per-slug command model: slug (battery_command / battery_command_power /
    # _power_pct / _duration / _target_soc) + its value.
    slug: str
    value: str = ""
    # Which path a `battery_command` runs on (#1167): "sunspec" (Model 704, Control →
    # Modbus SunSpec) or "17000" (registers 17022-17027, Control → Modbus extensions).
    backend: str = "sunspec"


class ConditionEvalReq(BaseModel):
    # An unsaved condition tree from the editor. `conditions` mixes leaf rows and
    # nested {match, conditions} groups; raw dicts, validated by the evaluator.
    match: str = "all"
    conditions: list[dict] = []


class NotifyBroadcastReq(BaseModel):
    # Send one message to many saved devices at once. device_ids=None → every
    # ENABLED device; an explicit list targets exactly those (enabled or not).
    title: str = "FranklinWH Direct Connect Bridge"
    message: str
    device_ids: list[str] | None = None

class TouImportReq(BaseModel):
    """Import the FranklinWH TOU schedule as bridge schedules: the Force power to use."""
    model_config = ConfigDict(extra="forbid")
    power_pct: float = Field(100, ge=1, le=100)


class TouTariffReq(BaseModel):
    """Import the FranklinWH TOU schedule as a tariff plan (#656): the gateway whose copy,
    the meter it prices, and the pre-fill as the user edited it."""
    gateway: str
    meter_id: str | None = None
    answers: dict = Field(default_factory=dict)


class TouDayReq(BaseModel):
    """One day type of one season of the FranklinWH TOU schedule, as edited (#421): the
    season holding ``month``, ``day_type`` 1 weekdays / 2 weekends / 3 every day, and its
    blocks ``[{start, end, dispatch_id, wave}]`` from 00:00 to 24:00. ``confirm`` because a
    save replaces the whole schedule in the cloud."""
    month: int = Field(ge=1, le=12)
    day_type: int = Field(3, ge=1, le=3)
    blocks: list[dict]
    confirm: bool = False


class TouRestoreReq(BaseModel):
    confirm: bool = False


class ScheduleReq(BaseModel):
    # Unknown fields are refused, not ignored (#269): a mis-shaped request otherwise saved
    # a schedule built from defaults, firing at a time nobody chose.
    model_config = ConfigDict(extra="forbid")
    name: str
    enabled: bool = True
    fire_at: str = "00:00"              # HH:MM
    duration_min: int = 0
    match: str = "all"                  # all | any
    entry_hold_s: int = 0               # dwell: conditions must hold this long (s)
    # The gateway the schedule runs on. Required (#379): there is no default gateway.
    gateway_id: str = ""
    # One-or-all targeting (BR-45). "one" honours gateway_id; "all" (the form's All
    # gateways, #578) runs the rule on EVERY enabled gateway, as its own run per gateway
    # with its own resource claim — so a site-wide rule is one rule, not N copies to
    # keep in step. Anything unrecognised is read as "one": the narrower claim.
    gateway_scope: str = "one"
    # BR-50: put the overridden setting back when the window closes. Opt-in — "leave it
    # where the rule left it" is a legitimate intent, and flipping it under existing
    # rules would change behaviour silently. Today this covers the operating mode.
    restore_on_exit: bool = False
    conditions: list[dict] = Field(default_factory=list)
    # Optional "end early when…" gate: a (flat) condition list that closes the window
    # early when it becomes true — releasing a force dispatch + firing exit HA actions.
    exit_conditions: list[dict] = Field(default_factory=list)
    exit_match: str = "all"
    # Calendar recurrence — every field is a restriction; empty/None = no restriction
    # (fires every day, the legacy behaviour). days: 0=Mon…6=Sun. one-off = start==end.
    days: list[int] = Field(default_factory=list)
    months: list[int] = Field(default_factory=list)
    day_of_month: int | None = None
    start_date: str | None = None
    end_date: str | None = None
    # Orchestration: when several schedules fire the same tick for the same gateway,
    # the highest priority wins; the rest are deferred for the day. Default 0.
    priority: int = 0
    # What to do if the battery is already under ANOTHER schedule's dispatch:
    # override (take control) | defer (skip for the day) | wait (retry next tick).
    conflict: str = "override"
    # Trigger model. Absent/'daily' = the legacy single fire_at+duration window.
    # window: multiple `windows` [{start,end}] | once: a single date (start_date==end_date)
    # weekly: days+time | monthly: day_of_month+months | interval: every interval_min from
    # `anchor` | cron: `cron` expr | always: gated purely by entry conditions.
    trigger_type: str = "daily"
    windows: list[dict] = Field(default_factory=list)
    interval_min: int = 0
    anchor: str = ""
    cron: str = ""
    action: dict = Field(default_factory=dict)
    ha_actions: list[dict] = Field(default_factory=list)
    # "Ask before continuing" (#374 P4): {question, timeout_min, if_no_reply: continue|skip,
    # send_to?}. send_to (#281) is {type: all} (the default) or {type: device, ids}.
    # Empty = the schedule runs without asking.
    ask: dict = Field(default_factory=dict)


class ScheduleImportReq(BaseModel):
    type: str | None = None
    version: int | None = None
    entries: list[dict] = Field(default_factory=list)


class HaExposeReq(BaseModel):
    instance_id: str
    entity_id: str
    exposed: bool


class RawCmdReq(BaseModel):
    cmd: int
    # Bare dict on purpose: this is a verbatim passthrough, so the dataArea must not
    # be coerced, validated or reordered on its way to the wire.
    # None = "not supplied, use the command's read payload"; {} = "send an EMPTY
    # dataArea" and must be honoured verbatim. Conflating them sent opt:1 when the
    # user explicitly chose no-opt.
    data: dict | None = None
    confirm: bool = False               # required for any non-read (opt != 0)


class GenSocReq(BaseModel):
    start_below: int
    stop_above: int


class GeneratorModeReq(BaseModel):
    mode: str                           # "auto" | "manual"


class ReserveReq(BaseModel):
    # Accept a friendly mode name (self/tou/backup) OR the cloud workMode int; and soc OR
    # the cloud-aligned requestedSOC. UI sends {mode, soc}; cloud-facade callers may send the
    # workMode/requestedSOC pair.
    mode: str | None = None
    soc: int | None = None
    requestedSOC: int | None = None
    workMode: int = 0
    electricityType: int = 1


# -- live settings-write (P7) -------------------------------------------------
# Only these runtime-applicable fields are editable via PUT /api/settings; restart-only
# fields (broker / host / poll_interval / metrics) stay read-only. log_level maps an
# HA-style level name to a python logging level applied live to the bridge logger.
class ReconnectWifiReq(BaseModel):
    #: The Wi-Fi network stored on the aGate, as the panel showed it (#614). No password:
    #: the library reuses the one the aGate stores, and only for this network.
    ssid: str = Field(min_length=1, max_length=64)
    confirm: bool = False


class WifiAutoReq(BaseModel):
    #: Automatic Wi-Fi tries for the gateway (#999 Phase 2).
    enabled: bool


class AlertAck(BaseModel):
    #: Who acknowledged (#271). This bridge has no users, so it records the source.
    source: str = "api"


class AlertBulk(BaseModel):
    """Several alerts at once (#1230): acknowledge or dismiss."""
    ids: list[int] = Field(..., min_length=1, max_length=500)
    action: Literal["ack", "dismiss"]
    source: str = "api"


class BmsRecordReq(BaseModel):
    """Start a BMS recording session. Defined at module scope — a model nested in
    create_app() cannot have its forward reference resolved by FastAPI."""
    samples: int = 20
    interval_s: float = 15.0
    id: int = 1
    label: str | None = None


class SettingsUpdate(BaseModel):
    allow_writes: bool | None = None
    log_level: str | None = None
    ha_notify: bool | None = None
    ha_url: str | None = None           # standalone HA base URL (add-on uses Supervisor token)
    ha_token: str | None = None         # standalone long-lived access token (write-only)
    # Cloud reserve-control credentials (HYBRID P3). Reserve SoC is cloud-owned — the
    # local API accepts the write, echoes the value back, and discards it — so these
    # are the only way to set it. Password is WRITE-ONLY: GET reports password_set.
    fwh_cloud_email: str | None = None
    fwh_cloud_password: str | None = None
    fwh_cloud_gateway: str | None = None
    # Location + PV array for the Open-Meteo solar/weather forecast.
    pv_latitude: float | None = None
    pv_longitude: float | None = None
    pv_kwp: float | None = None
    pv_tilt: float | None = None
    pv_azimuth: float | None = None
    nem_region: str | None = None
    tariff_price_entity: str | None = None
    tariff_feedin_entity: str | None = None
    billing_dynamic: bool | None = None       # AEMO NEM wholesale spot region
    price_spike_c: float | None = None        # price events (#582)
    price_spike_entity: str | None = None
    demand_window_entity: str | None = None
    tariff_price_forecast_entity: str | None = None     # dynamic_price attributes
    tariff_feedin_forecast_entity: str | None = None
    tariff_price_descriptor_entity: str | None = None
    tariff_feedin_descriptor_entity: str | None = None
    tariff_renewables_entity: str | None = None
    price_buy_name: str | None = None                   # the retailer's names (#870)
    price_sell_name: str | None = None
    # Interrupted scheduled-dispatch policy: none | notify | release | resume.
    dispatch_interrupt_policy: str | None = None


_LOG_LEVELS = {
    "trace": logging.DEBUG, "debug": logging.DEBUG, "info": logging.INFO,
    "notice": logging.INFO, "warning": logging.WARNING, "error": logging.ERROR,
    "fatal": logging.CRITICAL,
}


# Cloud workMode → local set_mode alias (resolved via scheduling_type in the library).
_CLOUD_WORKMODE_ALIAS = {1: "tou", 2: "self", 3: "backup"}

# Cloud requestedOperatingMode aliases (mirrors franklinwh-cloud modes.py) → workMode.
_CLOUD_MODE_ALIASES = {
    "1": 1, "time_of_use": 1, "timeofuse": 1, "tou": 1,
    "tou_battery_import": 1, "tou_battery_export": 1, "tou_custom": 1, "tou_json": 1,
    "2": 2, "self_consumption": 2, "selfconsumption": 2, "self": 2, "sc": 2,
    "3": 3, "emergency_backup": 3, "emergencybackup": 3, "emergency": 3, "backup": 3,
}

# Cloud GridStatus names/values (franklinwh_cloud.models.GridStatus), mirrored so the
# facade has no runtime dependency on franklinwh-cloud. NORMAL=0 / DOWN=1 / OFF=OFF_GRID=2.
_GRID_STATUS = {"normal": 0, "down": 1, "off": 2, "off_grid": 2, "offgrid": 2}


def _resolve_cloud_mode(requested) -> tuple[str, int | None]:
    """Map a cloud requestedOperatingMode to (local_mode, workMode). A cloud workMode
    (1/2/3) or cloud alias resolves to the tou/self/backup alias the local set_mode
    understands; anything else passes through unchanged (site id / tariff name)."""
    key = str(requested).strip().lower().replace(" ", "_").replace("-", "_")
    wm = _CLOUD_MODE_ALIASES.get(key)
    if wm is not None:
        return _CLOUD_WORKMODE_ALIAS[wm], wm
    return str(requested), None


def _grid_status_value(status) -> int:
    """Resolve a cloud GridStatus (name NORMAL/DOWN/OFF or value 0/1/2) to its int."""
    key = str(status).strip().lower().replace(" ", "_").replace("-", "_")
    if key in _GRID_STATUS:
        return _GRID_STATUS[key]
    if key.lstrip("-").isdigit() and int(key) in (0, 1, 2):
        return int(key)
    raise ValueError(f"unknown grid status {status!r}; expected NORMAL/DOWN/OFF (or 0/1/2)")


def _derived_pv_kwp(gateway_ids: list[str] | None = None) -> float | None:
    """The array size the site's gateways report (1903 ``solar_pv``), summed, or None if
    none can say (#583).

    None is not 0: "the gateway did not answer" and "there is no solar" are different
    facts, and only one of them should ever replace a user's number.
    """
    from . import pv_size
    try:                         # the site's gateways, summed (#583)
        return pv_size.derived_kwp(read=True, gateway_ids=gateway_ids)
    except Exception:  # noqa: BLE001 — a settings page must not fail on an unread gateway
        return None


def _default_site_gateways() -> list[str] | None:
    """The default site's gateways (#675): Location & Solar is the default site's."""
    from . import site_location
    try:
        st = db.get_store(get_settings())
        return site_location.gateway_ids(st, site_location.default_site(st))
    except Exception:  # noqa: BLE001
        return None


def _seed_self_ha_instance(settings) -> bool:
    """As an add-on, register the Home Assistant we are installed in. Idempotent.

    The instance list exists to browse entities and find notification targets, and in the
    add-on the answer is already known: it is this Home Assistant, reachable through the
    Supervisor with the token it hands us. Asking the user to create a long-lived token
    and paste a URL for the machine the add-on is running inside is make-work.

    Only ever ADDS, and only when the list is empty — a user who has configured their own
    instances is not overwritten. This is read-only access; it publishes nothing.
    """
    from . import ha_supervisor
    me = ha_supervisor.self_instance()
    if not me:
        return False
    try:
        store = db.get_store(settings)
        if store is None:
            return False
        rows = store.ha_instances()
        if rows:
            # The Supervisor issues a NEW token to every new container (each update), so
            # a stored copy of the old one is rejected and every HA-backed feature fails
            # with "token rejected" after an update (#99). Refresh it; only the row that
            # points at the Supervisor proxy, never a user's own instance.
            for r in rows:
                if r.get("base_url") == me["base_url"] and r.get("token") != me["token"]:
                    store.update_ha_instance(r["id"], token=me["token"])
                    log.info("Refreshed this add-on's Home Assistant token (new container)")
                    from . import actionable
                    actionable.sync_instances(store)
            return False
        import uuid
        store.create_ha_instance(ha_id=uuid.uuid4().hex[:12], name=me["name"],
                                 base_url=me["base_url"], token=me["token"],
                                 is_default=True, enabled=True)
    except Exception as e:  # noqa: BLE001 — never block startup over a convenience
        log.warning("Could not register this add-on's own Home Assistant: %s", e)
        return False
    log.info("Registered this add-on's own Home Assistant via the Supervisor")
    return True


def _site_tz_hours(store) -> float | None:
    """The site's UTC offset in hours for the mock emulators, or None when unset.

    Hours, not minutes, because that is the emulator's parameter; fractional for the
    half-hour zones. None leaves each mock on its own seeded timezone — correct only when
    nobody has said where the site is.
    """
    from . import setup_wizard as _sw
    name = _sw.site_timezone(store)
    off = _sw.tz_offset_minutes(name) if name else None
    return None if off is None else off / 60.0


def _log_adopted(moved: dict, gw_id: str) -> None:
    """Log what adopt_default_data gave the default gateway (#379); silent when nothing."""
    if moved.get("schedules") or moved.get("keys") or moved.get("billing_periods"):
        log.info("Bound to gateway '%s' (it ran on the default before): %d schedule(s), "
                 "%d billing period(s), saved data %s", gw_id, moved["schedules"],
                 moved["billing_periods"], ", ".join(moved["keys"]) or "none")


def _modbus_client_enabled(store) -> bool:
    """The Modbus client switch, deciding it once for an install that never set it (#88).

    Before 0.5.9 an unset switch meant ON. An install that already has gateways was
    running that way, so it stays on; a new one (no gateways yet) starts off. The
    decision is stored, so adding the first gateway later does not change it."""
    val = store.get_config("modbus_enabled", None)
    if val is None:
        try:
            existing = bool(store.gateways())
        except Exception:  # noqa: BLE001
            existing = False
        val = "1" if existing else "0"
        store.set_config("modbus_enabled", val)
        log.info("Modbus client (this bridge): %s by default (%s install)",
                 "on" if val == "1" else "off", "existing" if existing else "new")
    return val != "0"


def _site_today(store) -> _dt.date:
    """Today at the site (its timezone from setup), not the container's (#360). The
    container's date when no site timezone is set."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    from . import setup_wizard
    try:
        name = setup_wizard.site_timezone(store) if store is not None else None
        if name:
            return _dt.datetime.now(ZoneInfo(name)).date()
    except (ZoneInfoNotFoundError, ValueError):
        pass
    return _dt.date.today()


#: Reserve read-back after a cloud write (#846): every 2 s, for up to 10 s (the aGate
#: shows a cloud reserve within ~8 s).
RESERVE_READBACK = (2.0, 10.0)


def _outcome(res: object, *, confirmed: bool | None = None, pending: str = "") -> dict:
    """#847: a write's real outcome, ``{ok, confirmed, detail}``, on top of every field it
    already returned. ``ok``: accepted, with the reply code checked. ``confirmed``: read
    back as changed; the call's own read-back wins, ``None`` when it can't be read back
    here. ``detail``: one plain sentence, ``pending`` for the not-read-back case."""
    out = dict(res) if isinstance(res, dict) else {"reply": res}
    code = out.get("result")
    if "ok" not in out:
        out["ok"] = code in (None, 0)
    out["ok"] = bool(out["ok"])
    if out.get("confirmed") is None:
        out["confirmed"] = confirmed if out["ok"] else False
    if not out.get("detail"):
        if out.get("discarded"):
            out["detail"] = ("The aGate accepted it but kept the old value: this firmware "
                             "discards these writes.")
        elif not out["ok"]:
            out["detail"] = "Refused by the aGate" + (f" (result {code})." if code is not None else ".")
        elif out["confirmed"] is True:
            out["detail"] = "Done: the aGate reads back the new value."
        elif out["confirmed"] is False:
            out["detail"] = "Sent, but the aGate still reads back the old value."
        else:
            out["detail"] = pending or "Sent; not read back."
    return out


def create_app() -> FastAPI:
    # Capture the bridge logger's INFO+ records into an in-memory ring buffer so the
    # Logs tab / GET /api/logs can serve them (idempotent — safe across create_app calls).
    logbuffer.install("franklinwh_direct_connect_bridge", level=logging.INFO)
    # Persist logs to the SQLite store (durable, queryable, paginated) rather than a
    # rewritten JSONL file. Import any legacy file once, then hydrate from the DB.
    try:
        _logs_store = db.get_store(get_settings())
        if _logs_store is not None:
            logbuffer.set_store(_logs_store)
            logbuffer.import_jsonl_once()
            logbuffer.hydrate_from_store()
    except Exception:  # noqa: BLE001 — logging setup must never block startup
        pass
    _log_disclaimer_once()   # stamp the unofficial-app disclaimer into the (durable) log
    try:  # first-run install date (for the support bundle) — set once, never overwritten
        _cfg_store = db.get_store(get_settings())
        # Upgrade or new install (#457), decided before install_date is first set.
        security.decide_install(_cfg_store, quick_start=get_settings().security_quick_start
                                and environment.account_feature("security_off_on_first_start"))
        if _cfg_store is not None:
            auth.ensure_tables(_cfg_store)
            auth.ensure_first_admin(_cfg_store, get_settings(),
                                    security_on=security.enabled(_cfg_store))
        if _cfg_store is not None and not _cfg_store.get_config("install_date"):
            import datetime as _idt
            _cfg_store.set_config("install_date",
                                  _idt.datetime.now(_idt.timezone.utc).strftime("%Y-%m-%d"))
        if _cfg_store is not None:
            _cfg_store.record_version(__version__, _asset_version())   # update history
            install_identity.ensure(_cfg_store, __version__)
    except Exception:  # noqa: BLE001
        pass

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        s = get_settings()
        # Zero-config MQTT: fill unset broker creds from the HA Supervisor before the
        # poller (and MqttPublisher) start. Runs in a thread with a short timeout so a
        # hung network call can never block startup; never raises.
        # Before MQTT, because this changes what every log line below is stamped with.
        await asyncio.to_thread(apply_host_timezone)
        await asyncio.to_thread(apply_supervisor_mqtt, s)
        await asyncio.to_thread(_seed_self_ha_instance, s)
        # The Marketplace companion integration finds the bridge from this (#1186).
        from . import companion as _companion
        _companion.start(s, db.get_store(s))
        # Push notifications stay off until there is a Home Assistant to send to.
        await asyncio.to_thread(notify.push_default, s)
        # Apply the persisted Modbus client (this bridge) switch: ratings + force dispatch.
        # OFF for a new install (#88): the user opts in from Control. Some sites have
        # no Modbus TCP Server (aGate :502) switched on, on some gateways it misbehaves,
        # and it serves one client at a time. An existing install keeps what it had.
        try:
            _mstore = db.get_store(s)
            if _mstore is not None:
                from . import battery_control as _bc
                _bc.set_enabled(_modbus_client_enabled(_mstore))
                # A pause survives a restart until its time (#1024).
                _bc.load_pauses(_mstore)
                try:
                    from . import troubleshoot as _ts
                    _ts.set_4g_settings(_json.loads(_mstore.get_config("agate_4g", "{}") or "{}"))
                except Exception:  # noqa: BLE001
                    pass
                try:
                    _bc.set_host_override(_mstore.get_config("modbus_host_override", "") or "",
                                          int(_mstore.get_config("modbus_port_override", "0") or 0))
                except Exception:  # noqa: BLE001
                    pass
                try:
                    _bc.set_unit_ids(_json.loads(_mstore.get_config("modbus_unit_ids", "{}") or "{}"))
                except Exception:  # noqa: BLE001
                    pass
        except Exception:  # noqa: BLE001 — never block startup on a config read
            pass
        # Build the gateway registry. DB-backed roster when the metrics store is
        # present (seeded once from FWH_HOSTS so existing installs are unchanged), else
        # the env path. A single-gateway setup registers exactly one entry, so the roster
        # + every existing endpoint behave exactly as before.
        env_entries = gateway_list(s) or ([(s.fwh_host, s.fwh_host)] if s.fwh_host else [])
        store = db.get_store(s)
        db_rows: list = []
        if store is not None:
            try:
                store.seed_gateways(env_entries)
                store.ensure_default_site_meter()   # default Home site + Meter 1; attach gateways
                from . import tariff_plans
                for _tid in tariff_plans.adopt_orphans(store):    # one meter: loose tariffs go on it (#650)
                    log.info("Tariff %s put on the only meter (it was on none)", _tid)
                flagged = [r["id"] for r in store.gateways() if r.get("is_default")]
                default_id = store.ensure_one_default()   # exactly one stored default (#182)
                if default_id and flagged != [default_id]:
                    log.info("Default gateway: marked '%s' (it was the default by roster order)",
                             default_id)
                _log_adopted(store.adopt_default_data(default_id), default_id)   # #379
                moved = scheduler.migrate_notify_paths(store)      # one notify path (#576)
                if moved:
                    log.info("Schedules: %d moved to Actionable notify rows (#576)", moved)
                from . import aemo_nem
                aemo_nem.migrate_region(store, s)      # the region is the site's (#582)
                if entities.load_qos(store):           # #880
                    log.info("MQTT: QoS %d (saved setting)", entities.qos())
                db_rows = store.gateways()
            except Exception:  # noqa: BLE001 — roster must never block startup
                db_rows = []
        if db_rows:
            for r in db_rows:
                if not r.get("enabled"):
                    continue
                if r.get("is_mock"):
                    seed = mockgw.seed_for(r["id"], r.get("mock_seed"))
                    host = mockgw.start_mock(r["id"], seed=seed,
                                             units=int(r.get("mock_units") or 1),
                                             tz_offset_hours=_site_tz_hours(store))
                    state.register_gateway(r["id"], host, r.get("label"), is_mock=True,
                                           publish_ha=bool(r.get("publish_ha")),
                                           serial=r.get("serial"))
                else:
                    state.register_gateway(r["id"], r.get("host", ""), r.get("label"),
                                           port=int(r.get("port") or 9000),
                                           publish_ha=bool(r.get("publish_ha")),
                                           serial=r.get("serial"))
            state.set_default(next((r["id"] for r in db_rows if r.get("is_default")), None))
        elif env_entries:
            # Every gateway's id is generated and stored by the roster (#381). Without the
            # roster there is no id to give these, so none is made up from the host.
            log.error("Gateway roster could not be read — no gateway is polled until it can "
                      "be (configured: %s)", ", ".join(h for h, _ in env_entries))
        # Actionable notifications (#374): one tap listener per HA instance. Before the
        # pollers and the VPP monitor, so their first pass can already ask (Release).
        from . import actionable, notify_buttons  # noqa: F401 - registers the buttons
        await actionable.start(db.get_store(s), s)
        # Bridge started / restarted (after a clean stop): sent in the background, so a slow
        # Home Assistant never holds up start-up.
        from . import notify_engine

        def _notify_bridge_up():
            st = db.get_store(s)
            if st is not None:
                ev, vals = notify_engine.bridge_up(st, __version__)
                notify_engine.fire(st, ev, **vals)

        _bridge_up_task = asyncio.create_task(asyncio.to_thread(_notify_bridge_up))  # noqa: F841
        if s.mqtt_enabled or metrics_active(s):
            gws = state.gateways()
            log.info("Starting %d poller(s) (mqtt=%s, metrics=%s)",
                     len(gws), s.mqtt_enabled, metrics_active(s))
            for gw in gws:
                await supervisor.start_poller(s, gw)
        # VPP dispatch monitor: DETECT (never auto-release) a battery force dispatch —
        # log start/stop, and on boot raise a CRITICAL orphan alert if one was left
        # active (respects the two-masters rule; the user releases via the top nav).
        # Off-thread so a slow/unreachable aGate Modbus never delays startup.
        def _vpp_loop():
            import time as _t
            from . import actionable, notify_engine, vpp_monitor, battery_control
            def _store():
                try:
                    return db.get_store(get_settings())
                except Exception:  # noqa: BLE001
                    return None
            if os.environ.get("FWH_VPP_MONITOR", "1") not in ("1", "true", "yes", "on"):
                _workers.registry.beat("vpp-monitor", state=_workers.WorkerState.PAUSED,
                                       detail="disabled (FWH_VPP_MONITOR)")
                return
            try:
                interval = max(15, int(os.environ.get("FWH_VPP_MONITOR_S", "60")))
            except ValueError:
                interval = 60
            boot = True
            while True:
                _workers.registry.beat("vpp-monitor", state=_workers.WorkerState.RUNNING)
                try:
                    st = _store()
                    # Every gateway, not only the default: each one's VPP state is its
                    # own, and the All gateways view shows it per gateway (#379, #383).
                    gws = [g for g in state.gateways() if g.active_host or g.configured_host]
                    # VPP detection is LOCAL now (cmdType 1707 programme id), so this
                    # loop no longer requires Modbus to run. Modbus is still needed to
                    # RECONCILE an interrupted dispatch, because that releases — a
                    # write — so that step stays gated on availability.
                    if gws and st:
                        reconciled = []
                        if boot and battery_control.available()[0]:
                            # Reconcile scheduled dispatches a restart left in-flight,
                            # per the user's policy, BEFORE the generic orphan check —
                            # so our own dispatch is not also flagged as an orphan.
                            try:
                                policy = getattr(get_settings(),
                                                 "dispatch_interrupt_policy", "release")
                                # Every host with an open dispatch row, not only this
                                # loop's: a force on a second gateway is reconciled on
                                # its own aGate, with that gateway's SoC (#192).
                                reconciled = battery_control.reconcile_all(
                                    st, policy,
                                    notify=lambda action, detail, gateway_id: notify_engine.fire(
                                        st, "dispatch_reconcile",
                                        gateway=actionable.gateway_name(gateway_id),
                                        action=action, detail=detail))
                                for r in reconciled:
                                    log.warning("Dispatch reconcile [%s]: %s",
                                                r.get("action"), r.get("detail"))
                            except Exception as e:  # noqa: BLE001
                                log.error("Dispatch reconcile failed: %s", e)
                        # Skip the generic boot-orphan alert if we already handled a
                        # scheduled dispatch this boot (avoids double-notifying).
                        for _gw in gws:
                            # Feed the poller's cached power block: it already carries
                            # `vpp` and `programme_id` from 1707, so no device call here.
                            try:
                                _snap = (_gw.last_summary or {}).get("power", {}) or {}
                                _res = vpp_monitor.check(
                                    _gw.active_host or _gw.configured_host, st,
                                    boot=(boot and not reconciled), snapshot=_snap,
                                    label=_gw.label or _gw.id)
                                # The VPP truth (local 1707 programme id == 9), on this
                                # gateway, for its badges.
                                _gw.vpp_active = _res.get("vpp")
                                _gw.remote_force = _res.get("remote_force")
                            except Exception as e:  # noqa: BLE001 — one gateway never stops the rest
                                log.debug("VPP monitor pass failed for %s: %s", _gw.id, e)
                except Exception as e:  # noqa: BLE001
                    log.debug("VPP monitor pass failed: %s", e)
                boot = False
                _t.sleep(interval)
        # Registered BEFORE their threads start, so a thread's own first beat (or its
        # "paused: nothing to do") is not overwritten. Each loop beats every cycle; one
        # that has nothing to do says PAUSED instead of going quiet, which the
        # supervisor used to report as a failure every few minutes (#93).
        for _name, _concern, _cadence, _cls, _st in (
            ("vpp-monitor", "track VPP / force state", 60.0, _workers.RestartClass.FREE,
             _workers.WorkerState.RUNNING),
            ("cloud-status", "cloud witness and auth breaker", 300.0,
             _workers.RestartClass.FREE, _workers.WorkerState.RUNNING),
            ("dispatch-watchdog", "end forces at their deadline", 30.0,
             _workers.RestartClass.GUARDED, _workers.WorkerState.PAUSED),
        ):
            _w = _workers.registry.register(_workers.Worker(
                name=_name, concern=_concern, cadence_s=_cadence,
                restart_class=_cls, kind="thread"))
            _w.beat(state=_st, detail="no force active" if _st is _workers.WorkerState.PAUSED else "")
        import threading as _th
        _th.Thread(target=_vpp_loop, daemon=True).start()

        # Cloud run-status / VPP: the ONLY source that can tell a genuine VPP from a local
        # force (see FEAT-VPP-CLOUD-RUNSTATUS). Slow cadence + the providers auth breaker so a
        # bad login never locks the account; a transport error just leaves the last value and
        # the UI falls back to the Modbus FORCE signal.
        _CLOUD_CREDS_WAIT_S = 30   # how often a credential-less loop re-checks settings

        def _cloud_status_loop():
            import time as _t
            from . import cloud_status
            # No credentials, no cloud calls — but WAIT for them rather than exit: they can
            # be saved from Settings at any time (#248), and the loop used to need an add-on
            # restart to notice. This check reads local settings only.
            while True:
                s0 = get_settings()
                if s0.fwh_cloud_email and s0.fwh_cloud_password:
                    break
                _workers.registry.beat("cloud-status", state=_workers.WorkerState.PAUSED,
                                       detail="no cloud credentials")
                _t.sleep(_CLOUD_CREDS_WAIT_S)
            if os.environ.get("FWH_CLOUD_STATUS", "1") not in ("1", "true", "yes", "on"):
                _workers.registry.beat("cloud-status", state=_workers.WorkerState.PAUSED,
                                       detail="disabled (FWH_CLOUD_STATUS)")
                return
            try:
                interval = max(120, int(os.environ.get("FWH_CLOUD_STATUS_S", "300")))
            except ValueError:
                interval = 300
            _t.sleep(8)
            want = (get_settings().fwh_cloud_gateway or "").upper()
            _last_status = None   # only log cloud status on a real CHANGE (see Logs policy)
            _fail_streak = 0      # for failure VISIBILITY without 5-min spam (onset + recovery)
            _tou_mode, _tou_synced = "", False   # the TOU schedule's copy (cloud_tou)
            _tou_last_try = None                  # its last read, for the daily one (#656)
            while True:
                _workers.registry.beat("cloud-status", state=_workers.WorkerState.RUNNING)
                ok = False
                try:
                    data = cloud_status.poll(get_settings())
                    if data is not None:
                        ok = True
                        # Store on the gateway whose locked serial is the cloud's, and
                        # on no other: never the default gateway (#379).
                        target = state.gateway_by_serial(want)
                        if target is not None:
                            target.cloud_vpp = bool(data["is_vpp"])
                            target.cloud_mode = data.get("effective_mode") or ""
                            target.cloud_programme = data.get("programme")
                            target.cloud_ts = data["ts"]
                            if data.get("solar_hw") is not None:     # MPPT, remote solar
                                target.cloud_solar = data["solar_hw"]
                                target.cloud_solar_ts = data["ts"]
                            if data.get("alarms") is not None:
                                target.cloud_alarms = data["alarms"]
                                target.cloud_alarms_ts = data["ts"]
                            # Log ONLY a real state change — not every 5-min poll (matches the
                            # Logs policy: startup, state changes and errors). A transient unknown
                            # (empty mode -> "?") is skipped so it can't flap the log.
                            mode = data.get("effective_mode") or ""
                            # A copy of the FranklinWH TOU schedule at start-up, when
                            # TOU mode is set (owner 2026-11-16) and once a day (#656). One
                            # try each: a failure is logged, not retried every pass.
                            from . import cloud_tou
                            why = cloud_tou.sync_reason(mode, _tou_mode, _tou_synced,
                                                        last_try=_tou_last_try, now=_t.time())
                            _tou_mode, _tou_synced = mode or _tou_mode, True
                            if why:
                                _tou_last_try = _t.time()
                                try:
                                    tou = cloud_tou.sync(db.get_store(get_settings()),
                                                         get_settings(), target.id,
                                                         target.serial, why)
                                    if tou["changed"]:
                                        log.info("TOU schedule copied from the cloud (%s): %s",
                                                 why, tou["schedule"]["name"] or "unnamed")
                                except Exception as e:  # noqa: BLE001
                                    log.warning("TOU schedule read failed (%s): %s", why, e)
                            # The FranklinWH app's messages and Storm Hedge (#1047), on the
                            # same login, after a good pass only: a failing cloud is not
                            # asked again here, and the loop's back-off covers both.
                            try:
                                from . import cloud_messages
                                cloud_messages.run_pass(db.get_store(get_settings()),
                                                        get_settings(), target)
                            except Exception as e:  # noqa: BLE001
                                log.debug("FranklinWH app messages pass failed: %s", e)
                            if mode:
                                key = (mode, bool(data["is_vpp"]))
                                if key != _last_status:
                                    _last_status = key
                                    log.info("Cloud status: %s%s", mode,
                                             " (VPP)" if data["is_vpp"] else "")
                except Exception as e:  # noqa: BLE001 — never let this loop die
                    log.debug("Cloud status loop pass failed: %s", e)
                # Failure VISIBILITY for troubleshooting: the first failure (and the recovery)
                # is WARNING/INFO so a down cloud link shows at the normal level; subsequent
                # repeats stay DEBUG so a persistent outage can't spam the log every cycle.
                if ok:
                    if _fail_streak:
                        log.info("Cloud link recovered after %d failed poll(s)", _fail_streak)
                        _fail_streak = 0
                else:
                    _fail_streak += 1
                    reason = cloud_status.LAST_ERROR or "cloud unreachable / auth error"
                    if _fail_streak == 1:
                        log.warning("Cloud link failing — %s (backing off from %ds)",
                                    reason, cloud_status.retry_delay(interval, 1))
                    else:
                        log.debug("Cloud link still failing (%d consecutive): %s", _fail_streak, reason)
                # Back off to the breaker's own cadence once it has locked, so we never hammer.
                if providers._cloud_auth.get("state") == "locked":
                    log.warning("Cloud auth breaker locked after repeated failures — cloud polling "
                                "stopped; re-enter FranklinWH credentials to clear it")
                    _workers.registry.beat("cloud-status", state=_workers.WorkerState.PAUSED,
                                           detail="cloud auth locked — re-enter credentials")
                    return
                # Never faster than the interval, and slower with each failure (#233): a
                # rate-limited account (HTTP 429) must not be polled harder. A back-off is
                # announced to the watchdog, so it is not mistaken for a stall (#616).
                delay = interval if ok else cloud_status.retry_delay(interval, _fail_streak)
                _workers.registry.beat(
                    "cloud-status", state=_workers.WorkerState.RUNNING, next_beat_in_s=delay,
                    detail="cloud link ok" if ok else f"backing off {delay}s: {reason}")
                _t.sleep(delay)
        _th.Thread(target=_cloud_status_loop, daemon=True).start()

        # ── L0 supervision (RUNTIME_DESIGN phase 0) ──────────────────────────
        # Phase 0 REGISTERS existing work rather than rewriting it, so the daemon
        # threads above appear here too — observable now, convertible to async
        # workers in phase 1 (decision 1). Until converted they report
        # restartable=False rather than offering a button that cannot work.

        _sup_stop = asyncio.Event()

        def _on_worker_transition(w, reason: str) -> None:
            # A worker dying is exactly the class of failure that used to pass
            # unnoticed, so it is audited like a consequential action.
            _audit("worker_failed", detail=w.name, result=reason, ok=False)
            # WORKER_STALLED (#271) takes the supervisor's verdict as given.
            alerts.on_worker_transition(w, reason)

        _sup_worker = _workers.registry.register(_workers.Worker(
            name="supervisor", concern="watch every worker's liveness",
            cadence_s=5.0, restart_class=_workers.RestartClass.FREE, kind="task"))

        async def _supervisor_loop() -> None:
            while not _sup_stop.is_set():
                _sup_worker.beat(state=_workers.WorkerState.RUNNING)
                try:
                    _workers._supervise_once(_workers.registry,
                                             on_transition=_on_worker_transition)
                except Exception:  # noqa: BLE001 — must outlive its subjects
                    log.exception("Supervisor pass failed")
                try:
                    await asyncio.wait_for(_sup_stop.wait(), timeout=5.0)
                except asyncio.TimeoutError:
                    pass

        # ── the scheduler, now a component rather than a passenger (phase 1) ──
        _sched_stop = asyncio.Event()
        _sched_task = asyncio.create_task(
            scheduler_worker.run(get_settings(), _sched_stop, client=client))

        # ── alerts (#271): thresholds, delivery outbox, retention ─────────────
        _alert_stop = asyncio.Event()
        _alert_task = asyncio.create_task(alerts.AlertMonitor(
            get_settings(), store_fn=lambda: db.get_store(get_settings()),
            notifier=Notifier(get_settings())).run(_alert_stop))

        # ── scheduled health check: daily snapshot and the 07:00 report ──────
        _health_stop = asyncio.Event()
        _health_task = asyncio.create_task(health_report.HealthReporter(
            store_fn=lambda: db.get_store(get_settings()),
            notifier=Notifier(get_settings()),
            backups_fn=lambda: _list_backups()).run(_health_stop))

        _sup_task = asyncio.create_task(_supervisor_loop())
        _sup_worker._task = _sup_task
        log.info("Worker supervision active (%d workers registered)",
                 len(_workers.registry.all()))
        try:
            yield
        finally:
            _alert_stop.set()
            _health_stop.set()
            _sup_stop.set()
            _sup_task.cancel()
            # Release any dispatch WE are holding before the bridge stops — a running
            # bridge is the only thing that can release it (hardware timer is cosmetic).
            # First, because Home Assistant kills an add-on 10 s after asking it to stop;
            # after the scheduler's last tick, so it can't arm a force behind it (#367).
            try:
                await scheduler_worker.stop_then_release(_sched_stop, _sched_task,
                                                         store=db.get_store(s))
            except Exception as e:  # noqa: BLE001
                log.error("Battery shutdown release failed: %s", e)
            # Bridge stopped: recorded (so the next start says restarted), then sent while
            # notifications are still running, waiting at most 3 s.
            try:
                _st = db.get_store(s)
                if _st is not None:
                    notify_engine.bridge_down(_st, __version__)
                    await asyncio.wait_for(asyncio.to_thread(
                        notify_engine.fire, _st, "bridge_stopped", version=__version__), 3)
            except Exception as e:  # noqa: BLE001 — never block shutdown on a notification
                log.warning("Bridge stopped notification failed: %s", e)
            await actionable.stop()
            await supervisor.stop_all()
            mockgw.stop_all()

    app = FastAPI(
        title="franklinwh-direct-connect-bridge", version=__version__,
        description=(
            "REST + MQTT bridge for the FranklinWH aGate local API.\n\n"
            "**UNOFFICIAL software — NOT affiliated with or endorsed by FranklinWH.** "
            "It talks to FranklinWH's undocumented Direct Connect (local) API and its cloud API - the "
            "same private API the official FranklinWH mobile app and FleetView installer portal use "
            "(intended for those apps, not third parties) - plus the standard SunSpec Modbus TCP API "
            "(with undocumented FranklinWH extensions). Any of these may change, break, or become "
            "unavailable without notice. Provided **AS-IS**, without warranty of any "
            "kind — use entirely at your own risk. **Do NOT contact FranklinWH support** about this app; "
            "raise issues, defects, or feature requests on GitHub: "
            "https://github.com/david2069/franklinwh-direct-connect-bridge/issues . MIT License."
        ),
        # /docs and /redoc are served below, after _base_path(), so they find the schema
        # under Home Assistant ingress too (#177).
        docs_url=None, redoc_url=None,
        lifespan=lifespan)

    # Trusted networks (#457 phase 1): every request, pages and static files included.
    # HA ingress and /api/live are always allowed (security.allowed). With Security on
    # (phase 3): HA ingress gets in as admin; 8101 redirects to the HTTPS port; there, a
    # session cookie is needed and its account's role must allow the request.
    @app.middleware("http")
    async def _security(request: Request, call_next):
        host = request.client.host if request.client else None
        store = db.get_store(get_settings())
        path = request.url.path
        if not security.allowed(host, path, request.headers, security.trusted_networks(store)):
            security.log_refused(host, path)
            return JSONResponse({"detail": "Your network is not trusted by this bridge "
                                           "(Settings → Admin → Security)."}, status_code=403)
        request.state.principal = None
        if path in security.ALWAYS_PATHS:
            return await call_next(request)
        on = security.enabled(store)
        # HA sidebar users get the role of their HA group, Security on or off (phase 3b).
        if security.is_ingress(host, request.headers):
            p = request.state.principal = security.ingress_principal(request.headers, on)
            if not security.can(p["role"], request.method, path):
                return JSONResponse({"detail": f"Your role ({p['role']}) can't do this."},
                                    status_code=403)
            return await call_next(request)
        if not on:
            return await call_next(request)
        if request.url.scheme != "https":
            if not tls.running():
                err = tls.status["error"]
                return JSONResponse({"detail": "Security is on, so the bridge answers on its "
                                     "HTTPS port only, and the HTTPS port is not running"
                                     + (f": {err}" if err else ".")}, status_code=503)
            return RedirectResponse(str(request.url.replace(scheme="https", port=tls.status["port"])),
                                    status_code=307)
        authz = request.headers.get("Authorization", "")
        if authz[:7].lower() == "bearer ":
            # An API token (phase 4): its account's role, no cookie. A bad one is refused
            # outright rather than falling back to a session.
            user = auth.token_user(store, authz[7:].strip())
            if user is None:
                return JSONResponse({"detail": "Invalid or expired API token."}, status_code=401)
            via = "token"
        else:
            user = auth.session_user(store, request.cookies.get(auth.COOKIE))
            via = "session"
        if user is None:
            if path in security.OPEN_PATHS or path.startswith("/static/"):
                return await call_next(request)
            if path.startswith("/api/"):
                return JSONResponse({"detail": "Sign in first."}, status_code=401)
            nxt = path + (f"?{request.url.query}" if request.url.query else "")
            return RedirectResponse("/signin?next=" + quote(nxt, safe="/"), status_code=303)
        request.state.principal = {"username": user["username"], "role": user["role"],
                                   "via": via}
        # An admin who must set up two-step sign-in (#1037) reaches only their own
        # account (/api/auth/...) and the sign-in page, where the setup is, until done.
        if user.get("setup_only") and not (
                path in security.OPEN_PATHS or path.startswith("/static/")
                or security._under(path, ("/api/auth/",))):
            if path.startswith("/api/"):
                return JSONResponse({"detail": "Set up two-step sign-in first: admins must "
                                     "use it (Settings → Admin → Security)."}, status_code=403)
            return RedirectResponse("/signin?setup=1", status_code=303)
        if not security.role_can(store, user["role"], request.method, path):
            return JSONResponse({"detail": f"Your role ({user['role']}) can't do this."},
                                status_code=403)
        return await call_next(request)

    # JSON says charset=utf-8 (#918): Safari decoded a bare application/json as Latin-1 and
    # showed "â†’" for "→". Registered after _security, so it wraps that one's refusals too.
    @app.middleware("http")
    async def _conn_endpoint(request: Request, call_next):
        """Name the web UI / API request a connection to the aGate is opened for (#1095),
        so the monitor can say which pages make the load. The path without its query."""
        from . import conn_monitor
        if request.url.path.startswith("/api/"):
            conn_monitor.set_endpoint(f"{request.method} {conn_monitor.endpoint_name(request.url.path)}")
        return await call_next(request)

    @app.middleware("http")
    async def _json_utf8(request: Request, call_next):
        response = await call_next(request)
        if response.headers.get("content-type") == "application/json":
            response.headers["content-type"] = "application/json; charset=utf-8"
        return response

    # The System view overlay's page files (#428), from the shared package.
    import franklinwh_system_view as _sv
    app.mount("/system-view", StaticFiles(directory=str(_sv.static_dir())), name="system-view")
    # Analytics → Cloud's panel (#215), from the shared package; absent without the cloud extra.
    try:
        import franklinwh_ha_cloud_analytics as _ca
        app.mount("/cloud-analytics", StaticFiles(directory=str(_ca.static_dir())),
                  name="cloud-analytics")
    except ImportError:
        pass
    app.mount("/static",
              StaticFiles(directory=str(Path(__file__).parent / "static")),
              name="static")

    # The franklinwh-local library docs (mkdocs site), if bundled into the image by
    # tools/build_image.sh. Served at /guide (FastAPI owns /docs for Swagger). Skipped
    # cleanly in dev / when the site was not built.
    # FWH_DOCS_DIR is AUTHORITATIVE when set: pointing at a docs directory and silently
    # being served a different one is worse than being told there is none.
    _docs_env = os.environ.get("FWH_DOCS_DIR")
    _docs_candidates = [Path(_docs_env)] if _docs_env else [
        Path(__file__).resolve().parents[2] / "docs_site",   # /app/docs_site in the image
        Path(__file__).resolve().parents[3] / "docs_site",
    ]
    _guide_bundled = False
    for _d in _docs_candidates:
        if _d.is_dir() and (_d / "index.html").exists():
            app.mount("/guide", StaticFiles(directory=str(_d), html=True), name="guide")
            _guide_bundled = True
            break

    @app.get("/api/guide")
    def api_guide():
        """Where the docs are: this bridge's published site (#257), or the bundled one."""
        return {"bundled": _guide_bundled,
                "url": "guide/" if _guide_bundled else BRIDGE_DOCS_URL,
                "published_url": BRIDGE_DOCS_URL,
                "user_guide_url": BRIDGE_GUIDE_URL,
                "reason": ("" if _guide_bundled else
                           "This build does not bundle the documentation site.")}

    # -- gateway resolvers (#379) ----------------------------------------------
    # Every route that acts on an aGate names it, by gateway id or by the aGate's serial.
    # There is no default gateway: missing ⇒ 400, malformed ⇒ 422, unknown ⇒ 404, each
    # before any device I/O.
    _GW_REF = re.compile(r"[A-Za-z0-9._:-]{1,64}")

    def _gw_or_404(gateway: str | None) -> GatewayState:
        if not gateway:
            raise HTTPException(status_code=400, detail=(
                "gateway is required: pass ?gateway=<gateway id or aGate serial>"))
        if not _GW_REF.fullmatch(gateway):
            raise HTTPException(status_code=422,
                                detail=f"not a gateway id or aGate serial: {gateway!r}")
        gw = state.get_gateway(gateway)
        if gw is None:              # by serial: only a LOCKED one, which is unique (#381)
            gw = state.gateway_by_serial(gateway)
        if gw is None:
            raise HTTPException(status_code=404, detail=f"unknown gateway {gateway!r}")
        if getattr(gw, "identity_error", None):   # stopped: not its locked aGate (#381)
            raise HTTPException(status_code=409, detail=gw.identity_error)
        return gw

    def _known_serial(serial: str | None) -> str:
        """``serial``, upper-cased, when it is locked to one of this bridge's gateways (#381).
        A serial given to a cloud setting or call is validated the same way as ``?gateway=``:
        malformed ⇒ 422, not one of ours ⇒ 404 (#379)."""
        ref = (serial or "").strip().upper()
        if not _GW_REF.fullmatch(ref):
            raise HTTPException(status_code=422, detail=f"not an aGate serial: {serial!r}")
        if state.gateway_by_serial(ref) is None:
            raise HTTPException(status_code=404, detail=(
                f"aGate {ref} is not one of this bridge's gateways. Add the gateway first, "
                "and let it connect once."))
        return ref

    def _gateway_q(gateway: str | None = Query(
            None, description="Gateway id or aGate serial (required)")) -> str:
        """Route dependency: the named gateway's id. The route never sees a serial or a
        missing value, so everything it passes on is keyed by a real gateway id."""
        return _gw_or_404(gateway).id

    def _gateway_opt(gateway: str | None = Query(
            None, description="Gateway id or aGate serial (optional filter)")) -> str | None:
        """As ``_gateway_q`` for routes where no gateway means every gateway, not the
        default one."""
        return _gw_or_404(gateway).id if gateway else None

    def _metrics_gw_key(gateway: str | None):
        """Metrics rows are tagged by gateway SERIAL (poller: gw.serial or gw.id)."""
        g = _gw_or_404(gateway)
        return g.serial or g.id

    def _gw_host(gateway: str | None) -> str:
        gw = _gw_or_404(gateway)
        return gw.active_host or gw.configured_host

    def _gateway_summary(gw: GatewayState) -> dict:
        """The poller's cached last-good summary when warm, else an on-demand read of
        this gateway's host. Shared by /api/summary and /api/gateways/{id}/summary."""
        summ = {**gw.last_summary, "cached": True} if gw.last_summary \
            else client.summary(get_settings(), host=gw.active_host or gw.configured_host)
        # Per gateway (#163): true only when re-discovery moved this gateway off the
        # address it was set up with. A mock is never re-discovered, so n/a.
        summ["rediscovered"] = None if gw.is_mock else bool(
            gw.active_host and gw.configured_host and gw.active_host != gw.configured_host)
        # #1145: why this gateway can't be switched to Smart Energy Dispatch (no I/O), or
        # None when the FranklinWH cloud can do it. The UI's mode menus read it.
        summ["sed_switch_refusal"] = sed_switch.refusal(get_settings(), gw)
        return _apply_capabilities(_apply_vpp(summ, gw))

    def _apply_capabilities(summ: dict) -> dict:
        """Advertise which subsystems are usable, so the UI can mark each control as needing
        Modbus (force dispatch, ratings, FORCE badge) or Cloud (reserve SoC, VPP mode) and
        GUARD it when that subsystem isn't configured/enabled/reachable."""
        s = get_settings()
        from . import battery_control, providers
        try:
            cloud_state = providers.cloud_auth_status().get("state")
        except Exception:  # noqa: BLE001
            cloud_state = "unknown"
        summ["capabilities"] = {
            "modbus_enabled": battery_control.is_enabled(),
            "modbus_reachable": bool(summ.get("modbus_502")),
            "cloud_configured": bool(s.fwh_cloud_email and s.fwh_cloud_password),
            # usable = configured AND the breaker hasn't rejected the creds / locked out
            "cloud_available": bool(s.fwh_cloud_email and s.fwh_cloud_password)
                               and cloud_state not in ("locked", "invalid", "unconfigured"),
            "cloud_state": cloud_state,
        }
        return summ

    def _apply_vpp(summ: dict, gw: GatewayState) -> dict:
        """Overlay the dispatch state onto a summary's power block. The aGate's 1301 run_status
        never reports a dispatch, so this is the source of truth for the badge: cloud-confirmed
        VPP ("vpp" + programme + effective_mode label) or 1707 = 9 ("remote"), and this
        bridge's own force ("force") wins over both (#333). Off-grid still comes from
        run_status (correct)."""
        import time as _t
        from . import cloud_status
        kind, programme = _dispatch_kind(gw)
        cloud_fresh = (gw.cloud_vpp is not None
                       and (_t.time() - (gw.cloud_ts or 0)) < cloud_status.STALE_AFTER_S)
        if kind is None and gw.vpp_active is None and not cloud_fresh:
            return summ
        power = dict(summ.get("power") or {})
        power["vpp"] = kind is not None
        power["vpp_kind"] = kind     # "force" | "remote_force" | "vpp" | "remote" | None
        power["vpp_label"] = ("Force dispatch" if kind in ("force", "remote_force")
                              else (gw.cloud_mode or "VPP Mode") if kind == "vpp" else None)
        # Which path and what, for another controller's force (#1216).
        rf = getattr(gw, "remote_force", None) if kind == "remote_force" else None
        power["remote_force"] = ({k: rf.get(k) for k in ("kind", "mode", "w", "target_soc_pct")}
                                 if rf else None)
        power["vpp_programme"] = programme
        # The cloud's app-matching operating-mode label, when a fresh read exists.
        power["effective_mode"] = (gw.cloud_mode or None) if cloud_fresh else None
        return {**summ, "power": power}

    @app.get("/api/live")
    def api_live():
        """Liveness probe for the container HEALTHCHECK / HA watchdog. Confirms the web
        app is serving — deliberately does NO device I/O, so an unreachable aGate does
        not mark the container unhealthy (the bridge stays up by design when the gateway
        is down). Use /api/health for actual gateway reachability."""
        return {"status": "ok", "service": "franklinwh-direct-connect-bridge", "version": __version__}

    @app.get("/api/security")
    def api_security(request: Request):
        """Trusted networks (#457 phase 1): the list, whether this is an upgrade or a new
        install, and the caller's address as the bridge sees it."""
        store = db.get_store(get_settings())
        host = request.client.host if request.client else None
        return {"install": security.install_kind(store),
                "trusted_networks": security.trusted_networks(store),
                "private_ranges": security.PRIVATE,
                "your_address": host,
                "via_ingress": security.is_ingress(host, request.headers),
                "can_save": store is not None,
                "https": _https_status(),
                "enabled": security.enabled(store),
                "quick_start": security.quick_start(store),
                "has_admin": store is not None and auth.has_admin(store),
                "two_step_admins": auth.two_step_required(store),
                "on_addon": environment.IS_HA_ADDON,
                "accounts_mode": environment.accounts_mode(),
                "account_features": list(environment.ACCOUNT_FEATURES[
                    environment.accounts_mode()]),
                "principal": getattr(request.state, "principal", None)}

    def _https_status() -> dict:
        st = {"port": tls.status["port"], "running": tls.running(), "error": tls.status["error"],
              "source": tls.status["source"]}
        if tls.status["certfile"]:
            st.update(tls.describe(tls.status["certfile"]))
        return st

    @app.get("/api/security/certificate")
    def api_security_certificate():
        """The HTTPS port's certificate (PEM), to install and trust on a phone (#457)."""
        cf = tls.status["certfile"]
        if not cf or not Path(cf).is_file():
            raise HTTPException(404, "The HTTPS port has no certificate (it is off or did not start).")
        return Response(Path(cf).read_bytes(), media_type="application/x-x509-ca-cert",
                        headers={"Content-Disposition":
                                 'attachment; filename="franklinwh-bridge.crt"'})

    # ── accounts and sign-in (#457 phase 3) ─────────────────────────────────────────
    def _auth_store():
        store = db.get_store(get_settings())
        if store is None:
            raise HTTPException(503, "No settings store, so accounts can't be used.")
        return store

    @app.get("/signin", response_class=HTMLResponse)
    def signin_page(request: Request):
        resp = _TEMPLATES.TemplateResponse(request, "signin.html", {"version": __version__,
                                                                     "cache_bust": _asset_version(),
                                                                     "pwa": _pwa(request)})
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/auth/login")
    def api_auth_login(request: Request, body: LoginBody):
        """Sign in on the HTTPS port: sets the session cookie."""
        if request.url.scheme != "https":
            raise HTTPException(400, "Sign in on the HTTPS port.")
        store = _auth_store()
        host = request.client.host if request.client else None
        try:
            user = auth.authenticate(
                store, body.username, body.password, ip=host, code=body.code,
                code_only_ok=security.code_only_allowed(host, security.trusted_networks(store)))
        except auth.CodeNeeded:
            # The password is right; the sign-in page asks for the code (#1037).
            return JSONResponse({"code_required": True})
        except auth.AuthError as e:
            raise HTTPException(401, str(e)) from None
        setup = user.pop("two_step_setup", False)
        resp = JSONResponse({"user": user, "two_step_setup": setup})
        resp.set_cookie(auth.COOKIE, auth.new_session(store, user["id"], setup_only=setup),
                        max_age=auth.SESSION_S, secure=True, httponly=True, samesite="lax",
                        path="/")
        return resp

    @app.post("/api/auth/logout")
    def api_auth_logout(request: Request):
        store = _auth_store()
        p = getattr(request.state, "principal", None)
        auth.end_session(store, request.cookies.get(auth.COOKIE))
        if p and p.get("via") == "session":
            auth.record(store, p["username"], "signed out")
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(auth.COOKIE, path="/")
        return resp

    @app.get("/api/auth/me")
    def api_auth_me(request: Request):
        store = db.get_store(get_settings())
        p = getattr(request.state, "principal", None)
        out = {"security_enabled": security.enabled(store), "principal": p}
        # A custom role (standalone): the tabs the UI shows and the actions it offers.
        if p and p["role"] not in auth.ROLES and store is not None:
            r = auth.custom_role(store, p["role"]) or {"tabs": [], "actions": []}
            out.update(tabs=r["tabs"], actions=r["actions"])
        return out

    @app.post("/api/auth/password")
    def api_auth_password(request: Request, body: PasswordBody):
        """Change your own password (a signed-in account)."""
        store = _auth_store()
        p = getattr(request.state, "principal", None)
        if not p or p.get("via") != "session":
            raise HTTPException(400, "Sign in with an account on the HTTPS port first.")
        host = request.client.host if request.client else None
        try:
            user = auth.authenticate(store, p["username"], body.current, ip=host, two_step=False)
            auth.update_user(store, user["id"], password=body.new)
        except auth.AuthError as e:
            raise HTTPException(422, str(e)) from None
        resp = JSONResponse({"ok": True})
        resp.set_cookie(auth.COOKIE, auth.new_session(store, user["id"]), max_age=auth.SESSION_S,
                        secure=True, httponly=True, samesite="lax", path="/")
        return resp

    # ── two-step sign-in (#1037): your own, on a session ─────────────────────────
    def _my_account(request: Request) -> tuple:
        store = _auth_store()
        p = getattr(request.state, "principal", None)
        if not p or p.get("via") != "session":
            raise HTTPException(400, "Sign in with an account on the HTTPS port first.")
        u = next((x for x in auth.users(store) if x["username"] == p["username"]), None)
        if u is None:
            raise HTTPException(404, "no such account")
        return store, u

    @app.get("/api/auth/two-step")
    def api_two_step(request: Request):
        """Your two-step sign-in: its mode, recovery codes left, whether it is required,
        and whether a code only would be accepted from where you are. Never the secret."""
        store, u = _my_account(request)
        host = request.client.host if request.client else None
        return {**auth.two_step_status(store, u["id"]), "username": u["username"],
                "code_only_here": security.code_only_allowed(host, security.trusted_networks(store))}

    @app.post("/api/auth/two-step/setup")
    def api_two_step_setup(request: Request):
        """Start setup: the secret, its otpauth URI and QR code, shown this once."""
        store, u = _my_account(request)
        try:
            out = auth.two_step_begin(store, u["id"])
        except auth.AuthError as e:
            raise HTTPException(422, str(e)) from None
        return JSONResponse(out, headers={"Cache-Control": "no-store"})

    @app.post("/api/auth/two-step/confirm")
    def api_two_step_confirm(request: Request, body: TwoStepCodeBody):
        """Finish setup with a code; the ten recovery codes are in this answer only."""
        store, u = _my_account(request)
        try:
            codes = auth.two_step_confirm(store, u["id"], body.code)
        except auth.AuthError as e:
            raise HTTPException(422, str(e)) from None
        return JSONResponse({"recovery_codes": codes, **auth.two_step_status(store, u["id"])},
                            headers={"Cache-Control": "no-store"})

    @app.post("/api/auth/two-step/mode")
    def api_two_step_mode(request: Request, body: TwoStepModeBody):
        """Password + code, code only, or off (``password``), with a current code."""
        store, u = _my_account(request)
        try:
            return auth.two_step_set_mode(store, u["id"], body.mode, body.code)
        except auth.AuthError as e:
            raise HTTPException(422, str(e)) from None

    @app.put("/api/security/two-step")
    def api_security_two_step(request: Request, body: TwoStepRequireBody):
        """Require two-step sign-in for admins: one without it is sent to set it up at
        their next sign-in."""
        store = _auth_store()
        _accounts_writable(store)
        p = getattr(request.state, "principal", None) or {}
        auth.set_two_step_required(store, body.require_admins, by=p.get("username") or "admin")
        return {"require_admins": auth.two_step_required(store)}

    @app.post("/api/security/users/{user_id}/two-step/reset")
    def api_security_two_step_reset(request: Request, user_id: int):
        """Turn an account's two-step sign-in off, e.g. after a lost phone."""
        store = _auth_store()
        _accounts_writable(store)
        p = getattr(request.state, "principal", None) or {}
        try:
            return auth.two_step_reset(store, user_id, by=p.get("username") or "admin")
        except auth.AuthError as e:
            raise HTTPException(422, str(e)) from None

    @app.get("/api/security/users")
    def api_security_users():
        return {"users": auth.users(_auth_store())}

    @app.get("/api/security/roles")
    def api_security_roles():
        """Custom roles (standalone): each with its tabs, actions and how many accounts use
        it, plus the tabs and actions a role can be given."""
        from . import tab_access
        return {"roles": auth.roles(_auth_store()),
                "tabs": [{"id": k, "label": v} for k, v in tab_access.TABS.items()],
                "actions": list(auth.ROLE_ACTIONS),
                "available": environment.account_feature("custom_roles")}

    @app.post("/api/security/roles")
    def api_security_roles_save(body: RoleBody):
        try:
            return auth.save_role(_auth_store(), body.name, body.tabs, body.actions)
        except auth.AuthError as e:
            raise HTTPException(422, str(e)) from None

    @app.delete("/api/security/roles/{name}")
    def api_security_roles_delete(name: str):
        try:
            auth.delete_role(_auth_store(), name)
        except auth.AuthError as e:
            raise HTTPException(422, str(e)) from None
        return {"ok": True}

    def _accounts_writable(store, *, role: str | None = None) -> None:
        """Accounts do nothing while Security is off (no one signs in), so changes are
        refused then (owner 2026-12-05). The one exception is the first admin while none
        exists: turning Security on needs it."""
        if security.enabled(store):
            return
        if role == "admin" and not auth.has_admin(store):
            return
        raise HTTPException(409, "Security is off, so accounts aren't used and can't be changed. "
                            + ("Add an admin account first, then turn Security on."
                               if not auth.has_admin(store) else
                               "Turn Security on first (Settings → Admin → Security)."))

    @app.post("/api/security/users")
    def api_security_users_add(body: UserBody):
        store = _auth_store()
        _accounts_writable(store, role=body.role)
        try:
            return auth.create_user(store, body.username, body.password or "", body.role,
                                    expires_at=body.expires_at)
        except auth.AuthError as e:
            raise HTTPException(422, str(e)) from None

    @app.patch("/api/security/users/{user_id}")
    def api_security_users_edit(user_id: int, body: UserPatchBody):
        kw = body.model_dump(exclude_unset=True)
        store = _auth_store()
        _accounts_writable(store)
        try:
            return auth.update_user(store, user_id, **kw)
        except auth.AuthError as e:
            raise HTTPException(422, str(e)) from None

    @app.delete("/api/security/users/{user_id}")
    def api_security_users_delete(user_id: int):
        store = _auth_store()
        _accounts_writable(store)
        try:
            auth.delete_user(store, user_id)
        except auth.AuthError as e:
            raise HTTPException(422, str(e)) from None
        return {"ok": True}

    @app.get("/api/security/signins")
    def api_security_signins(limit: int = 50):
        return {"events": auth.activity(_auth_store(), limit)}

    @app.get("/api/security/tokens")
    def api_security_tokens():
        return {"tokens": auth.tokens(_auth_store()), "days": list(auth.TOKEN_DAYS)}

    @app.post("/api/security/tokens")
    def api_security_tokens_add(body: TokenBody):
        """A new API token for an account. The token is in this answer only."""
        try:
            token, info = auth.create_token(_auth_store(), body.user_id, body.name, body.days)
        except auth.AuthError as e:
            raise HTTPException(422, str(e)) from None
        return {"token": token, **info}

    @app.delete("/api/security/tokens/{token_id}")
    def api_security_tokens_revoke(token_id: int):
        try:
            auth.revoke_token(_auth_store(), token_id)
        except auth.AuthError as e:
            raise HTTPException(422, str(e)) from None
        return {"ok": True}

    @app.put("/api/security/enabled")
    def api_security_enabled(body: SecurityEnabledBody):
        """The Security switch. On needs an admin account and a running HTTPS port, so
        that someone can sign in afterwards."""
        store = _auth_store()
        if body.enabled:
            if not auth.has_admin(store):
                raise HTTPException(422, "Add an admin account first, so you can sign in.")
            if not tls.running():
                err = tls.status["error"]
                raise HTTPException(422, "The HTTPS port isn't running" + (f": {err}" if err else ".")
                                    + " Security needs it.")
        security.set_enabled(store, body.enabled)
        return {"enabled": security.enabled(store)}

    @app.put("/api/security/trusted-networks")
    def api_security_trusted_networks(request: Request, body: TrustedNetworksBody):
        """Replace the trusted networks: ``{"networks": ["192.168.1.0/24", ...]}`` or
        ``["any"]``. Refused (422) when an entry isn't a network or an address, or when the
        list would shut out the browser saving it."""
        store = db.get_store(get_settings())
        if store is None:
            raise HTTPException(503, "No settings store, so trusted networks can't be saved.")
        host = request.client.host if request.client else None
        try:
            nets = security.save(store, body.networks, host, request.headers)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        return {"trusted_networks": nets}

    @app.get("/api/providers")
    def api_providers():
        """Hybrid capability report (``HYBRID-CAPABILITIES`` Phase 1): which local hard walls
        (battery dispatch, reserve/cloud writes) are fillable, and via which provider — an
        installed sibling bridge's REST or a fallback library. Detection only (no writes
        yet). Runs short health probes; never 500s."""
        try:
            return providers.capabilities(get_settings())
        except Exception as e:  # noqa: BLE001 — detection must never 500
            return {"error": str(e)}

    @app.get("/api/health")
    def api_health(gateway: str = Depends(_gateway_q)):
        return client.health(get_settings(), host=_gw_host(gateway))

    # -- Scheduled health check (owner 2026-11-15): the daily bridge-health report --
    def _health_row(row: dict | None) -> dict | None:
        if row is None:
            return None
        out = {k: row[k] for k in ("id", "kind", "period", "ts", "level", "headline")}
        out["report"] = _json.loads(row["body"])
        out["network"] = health_report.network_suspects(out["report"])   # #968
        return out

    _HEALTH_KIND = Query("daily", pattern="^(daily|weekly)$")

    @app.get("/api/health/report")
    def api_health_report(id: int | None = Query(None), kind: str = _HEALTH_KIND):
        """The latest daily or weekly report (or the one with ``id``), and whether each is
        switched on."""
        store = db.get_store(get_settings())
        if store is None:
            raise HTTPException(status_code=503, detail="metrics store is off")
        row = store.health_report(id) if id is not None else store.latest_health_report(kind)
        if id is not None and row is None:
            raise HTTPException(status_code=404, detail="no such report")
        return {"report": _health_row(row), "daily": health_report.daily_on(store),
                "weekly": health_report.weekly_on(store)}

    @app.get("/api/health/reports")
    def api_health_reports(limit: int = Query(60, ge=1, le=400), kind: str = _HEALTH_KIND):
        """Past reports, newest first: id, period, time, colour and headline."""
        store = db.get_store(get_settings())
        if store is None:
            raise HTTPException(status_code=503, detail="metrics store is off")
        return {"reports": store.health_reports(kind, limit)}

    @app.get("/api/health/timeline")
    def api_health_timeline(kind: str = _HEALTH_KIND, count: int | None = Query(None, ge=1, le=60)):
        """The daily reports over time (#968): a cell a day (``daily``, 30 by default) or a
        week (``weekly``, 12), oldest first."""
        store = db.get_store(get_settings())
        if store is None:
            raise HTTPException(status_code=503, detail="metrics store is off")
        n = count or (30 if kind == "daily" else 12)
        return {"timeline": health_report.timeline(store, time.time(), kind=kind, count=n)}

    @app.post("/api/health/report/run")
    def api_health_report_run(kind: str = _HEALTH_KIND):
        """Build and keep a report now: today's daily one, or last week's battery report.
        Not sent: the scheduled ones are."""
        store = db.get_store(get_settings())
        if store is None:
            raise HTTPException(status_code=503, detail="metrics store is off")
        out = health_report.run(store, time.time(),
                                gateways=health_report.enabled_gateways(store),
                                backups_fn=lambda: _list_backups(), kind=kind)
        return {k: out[k] for k in ("id", "ts", "period", "level", "headline")}

    @app.put("/api/health/report/settings")
    def api_health_report_settings(req: HealthReportSettingsReq):
        store = db.get_store(get_settings())
        if store is None:
            raise HTTPException(status_code=503, detail="metrics store is off")
        if req.daily is not None:
            health_report.set_daily(store, req.daily)
        if req.weekly is not None:
            health_report.set_weekly(store, req.weekly)
        return {"daily": health_report.daily_on(store), "weekly": health_report.weekly_on(store)}

    @app.get("/api/health/link")
    def api_health_link(gateway: str = Depends(_gateway_q), limit: int = Query(20, ge=1, le=200)):
        """The link's history, not another probe of this instant (RUNTIME_DESIGN §6.9).

        `/api/health` re-probes and tells you about now; it cannot say when the gateway
        first connected, how long the current outage has run, or how many retries it
        took last time — because until phase 2b none of that was written down.

        `verdict` is **debounced**: a gateway is `down` only after
        `LINK_STRIKES` consecutive failed probes, and recovers on the first success. A
        single timed-out poll no longer reads as an outage.
        """
        store = _ha_store()
        gw = gateway
        legs = []
        for row in store.link_states(gw):
            ol = store.link_outages(gw, leg=row["leg"], limit=limit)
            cl = [o for o in ol if o.get("duration_s") is not None]
            legs.append({
                "leg": row["leg"], "label": row["label"], "verdict": row["state"],
                "consecutive_failures": row.get("consecutive_failures", 0),
                "first_connected": row.get("first_ok_ts"),
                "last_connected": row.get("last_ok_ts"),
                "stale_for_s": (time.time() - row["last_ok_ts"]) if row.get("last_ok_ts") else None,
                "down_since": row.get("down_since_ts"), "down_for_s": row.get("down_for_s"),
                "probes": row.get("probes", 0), "failures": row.get("failures", 0),
                "unknowns": row.get("unknowns", 0), "missed_polls": row.get("missed_polls", 0),
                "last_outcome": row.get("last_outcome"), "last_error": row.get("last_error"),
                "last_latency_ms": row.get("last_latency_ms"),
                "outages": ol, "outages_closed": len(cl),
                "longest_outage_s": max([o["duration_s"] for o in cl], default=None),
            })
        # A leg in the catalogue with no rows has never been measured on this host —
        # ICMP, typically, which many gateways do not answer. Listed as "not measured"
        # rather than omitted: a leg that silently disappears is the same "work it out
        # yourself" failure as an unnamed one.
        seen = {l["leg"] for l in legs}
        for key, label in store.LINK_LEGS.items():
            if key not in seen:
                legs.append({"leg": key, "label": label, "verdict": "not measured",
                             "never_measured": True, "probes": 0, "failures": 0,
                             "unknowns": 0, "missed_polls": 0, "consecutive_failures": 0,
                             "outages": [], "outages_closed": 0})
        st = store.link_state(gw) or {}
        outages = store.link_outages(gw, leg="local_9000", limit=limit)
        now = time.time()
        closed = [o for o in outages if o.get("duration_s") is not None]
        from . import net_changes
        return {
            "gateway_id": gw,
            # #1183: the last network change; the Network tab re-probes after it.
            "network_changed": net_changes.last(gw),
            # Per leg, because "is it connected" has three different answers and the
            # single flattened one could not say which link it was describing.
            "legs": legs,
            # Legs the poll cycle does NOT probe, named so their absence is a stated
            # gap rather than something the reader has to notice.
            "not_probed": {
                "agate_cloud_8883": "aGate to FranklinWH cloud (AWS IoT) — reported by the aGate, not probed",
                "cloud_api": "FleetView cloud API — only contacted on demand",
                "mqtt_broker": "MQTT broker — connection state is on the MQTT tab",
                "agate_uplink": "aGate WiFi / Ethernet / 4G — see the Network topology",
            },
            # Kept for compatibility: the Direct Connect leg, which is what `ok` means.
            "verdict": st.get("state", "unknown"),
            "strikes_to_declare_down": store.LINK_STRIKES,
            "consecutive_failures": st.get("consecutive_failures", 0),
            "first_connected": st.get("first_ok_ts"),
            "last_connected": st.get("last_ok_ts"),
            "last_probe": st.get("last_probe_ts"),
            "stale_for_s": (now - st["last_ok_ts"]) if st.get("last_ok_ts") else None,
            "down_since": st.get("down_since_ts"),
            "down_for_s": st.get("down_for_s"),
            "probes": st.get("probes", 0),
            "failures": st.get("failures", 0),
            # Timeouts counted apart from refusals: one means the device said no, the
            # other means nobody answered, and only the second is genuinely ambiguous.
            "unknowns": st.get("unknowns", 0),
            "missed_polls": st.get("missed_polls", 0),
            "last_outcome": st.get("last_outcome"),
            "last_error": st.get("last_error"),
            "last_latency_ms": st.get("last_latency_ms"),
            "outages": outages,
            "outages_closed": len(closed),
            "longest_outage_s": max([o["duration_s"] for o in closed], default=None),
            "retention_days": store.LINK_RETENTION_DAYS,
        }

    def _probe_candidates(field: str) -> list[str]:
        """Which read methods plausibly carry this field.

        The question that cost the most time this week was never "is this register
        right" — it was "WHICH frame has this field". Three separate wrong answers came
        from reasoning about a field's name or its neighbours instead of reading it:
        VPP looked absent because 1301 was the wrong frame, isThreePhaseInstall looked
        like grid topology because of its name, and gridVol1 looked like a leg.
        """
        f = (field or "").strip().lower()
        if not f:
            return []
        hits, rest = [], []
        for name in client.READ_METHODS:
            n = name.lower()
            (hits if f in n or n in f else rest).append(name)
        # Frames whose NAME hints at the field first, then everything else — the caller
        # stops at the first frame that actually contains it.
        return hits + rest

    #: Protocols the Integration Mapping page offers. `implemented` is the honest bit:
    #: an option that is not built says so on its face and cannot be saved into a
    #: configuration that would then fail at runtime. A visible intent is fine; a
    #: silent no-op is the thing that burned us before — controls painted in the UI
    #: and not grounded in code.
    INTEGRATION_PROTOCOLS = [
        {"id": "direct_9000", "name": "Direct Connect",
         "detail": "The aGate's own local API — cmdType frames, auto-discovered",
         "implemented": True},
        {"id": "sunspec_502", "name": "SunSpec / Modbus TCP",
         "detail": "SunSpec models over the Modbus TCP Server port. NB this aGate's map starts at offset 0, "
                   "not 40000 — a 4xxxx address must be converted first",
         "implemented": True},
        {"id": "modbus_bridge_rest", "name": "Modbus Bridge REST",
         "detail": "Delegate to an installed Modbus Bridge (its watchdog owns dispatch)",
         "implemented": True},
        {"id": "cloud_api", "name": "FranklinWH Cloud API",
         "detail": "getDeviceCompositeInfo — the only source that names a VPP programme",
         "implemented": True},
        {"id": "mqtt", "name": "MQTT",
         "detail": "Topic subscription + JSON path",
         "implemented": False, "note": "To be implemented"},
        {"id": "ha_websocket", "name": "Home Assistant WebSocket",
         "detail": "HA state events",
         "implemented": False, "note": "To be implemented"},
        {"id": "rest", "name": "Generic REST",
         "detail": "HTTP GET + JSON dot-path",
         "implemented": False, "note": "To be implemented"},
    ]

    @app.get("/api/integrations")
    def api_integrations():
        """The Integration Mapping page: protocols, saved mappings, and probe targets.

        A mapping is a name this bridge uses paired with where the value comes from.
        The page exists because "which frame carries this field" was repeatedly guessed
        rather than looked up, and three of those guesses were wrong.
        """
        st = _gw_store()
        try:
            saved = st.get_config("integration_mappings", None) if st else None
            rows = _json.loads(saved) if isinstance(saved, str) else (saved or [])
        except Exception:  # noqa: BLE001
            rows = []
        return {
            "protocols": INTEGRATION_PROTOCOLS,
            "mappings": rows,
            # Everything probeable on the local channel, so the picker is grounded in
            # what the device actually exposes rather than a hand-kept list.
            "reads": sorted(client.READ_METHODS),
        }

    @app.put("/api/integrations")
    def api_integrations_put(req: IntegrationMappingsReq):
        """Save the mappings. Refuses a protocol that is not implemented, so a visible
        placeholder can never become a stored configuration that fails at runtime."""
        allowed = {p["id"] for p in INTEGRATION_PROTOCOLS if p["implemented"]}
        for m in req.mappings:
            proto = (m or {}).get("protocol") or ""
            if proto and proto not in allowed:
                raise HTTPException(
                    422, f"protocol {proto!r} is not implemented yet — it can be shown "
                         "as a placeholder but not saved")
        st = _gw_store()
        if st is not None:
            st.set_config("integration_mappings", _json.dumps(req.mappings))
        _audit("integration_mappings", detail=f"{len(req.mappings)} mapping(s)")
        return {"ok": True, "count": len(req.mappings)}

    @app.post("/api/probe")
    def api_probe(req: ProbeReq):
        """Read one field from the device now, and show the request that fetched it.

        The point is to make "what does this actually read?" a two-second question
        instead of an inference. It returns the live value, the frame it came from, the
        exact request sent, and the schema/enum description — so a reader can check a
        claim rather than trust one.

        Read-only: only `READ_METHODS` are reachable, so this cannot write.
        """
        host = _gw_host(req.gateway)
        s = get_settings()
        field = (req.field or "").strip()
        names = [req.read] if req.read else _probe_candidates(field)
        if not names:
            raise HTTPException(422, "give a field name, or a read to probe")
        tried: list[str] = []
        for name in names[:40]:          # bounded: each miss is a device round-trip
            if name not in client.READ_METHODS:
                continue
            tried.append(name)
            try:
                payload, request = client.read_with_request(s, name, host=host)
            except (OSError, TransportError, TimeoutError, ValueError):
                continue
            body = payload.get("result") if isinstance(payload, dict) and isinstance(
                payload.get("result"), dict) else payload
            if req.read and not field:
                return _probe_result(name, None, None, payload, request)
            for src in (body, payload):
                if isinstance(src, dict) and field in src:
                    return _probe_result(name, field, src[field], payload, request)
        raise HTTPException(404, {
            "detail": f"{field!r} not found in any read frame",
            "tried": tried,
            "hint": "the field may live on another channel (Modbus/cloud), be named "
                    "differently on the wire, or only appear in some states",
        })

    def _probe_result(name, field, value, payload, request) -> dict:
        from . import fieldschema
        cat = None
        try:
            from franklinwh_direct_connect_api import catalog as _cat
            for cid, item in _cat.CATALOG.items():
                if getattr(item, "name", "") == name:
                    cat = {"cmd_type": cid, "description": getattr(item, "description", "")}
                    break
        except Exception:  # noqa: BLE001
            pass
        meta = fieldschema.describe_field(field) if field else None
        enum = (meta or {}).get("enum") if isinstance(meta, dict) else None
        return {
            "read": name, "field": field, "value": value,
            # The decoded meaning where we have one, so a bare 9 or 85232 is not left
            # for the reader to interpret.
            "decoded": (enum or {}).get(value) if enum and not isinstance(value, dict) else None,
            "label": (meta or {}).get("label") if meta else None,
            "unit": (meta or {}).get("unit") if meta else None,
            "group": (meta or {}).get("group") if meta else None,
            "cmd": cat,
            # The frame actually sent — not a reconstruction. The whole point is that a
            # reader can verify rather than trust.
            "request": request,
            "payload": payload,
            "probed_at": time.time(),
        }

    @app.get("/api/health/link/hourly")
    def api_health_link_hourly(gateway: str = Depends(_gateway_q),
                               leg: str | None = Query(None),
                               hours: int = Query(24, ge=1, le=720)):
        """Hourly rollup per gateway and leg — the before/after measurement.

        `/api/health/link` says what is true now and when it was last down.
        **Neither answers "is this getting better or worse"**, which is what any claim
        that a change helped actually requires. This does.

        Latency percentiles are derived from a capped reservoir (64 samples/hour), so
        they describe the sampled probes rather than every probe — `lat_sampled` says
        how many. Percentiles are deliberately not pre-computed and stored: they cannot
        be merged across buckets, so a stored p95 would make the daily and weekly views
        quietly wrong.
        """
        store = _ha_store()
        rows = store.link_hourly(gateway, leg=leg, hours=hours)
        tot = {"probes": 0, "ok": 0, "failed": 0, "unknown": 0,
               "connects": 0, "reconnects": 0}
        for r in rows:
            for k in tot:
                tot[k] += int(r.get(k) or 0)
        return {
            "gateway_id": gw, "hours": hours, "buckets": len(rows),
            "totals": tot,
            # Connects per probe is the number that matters for churn: 1.0 means a
            # fresh connection for every single probe, which is where this bridge
            # started. A held session drives it toward 0.
            "connects_per_probe": (round(tot["connects"] / tot["probes"], 3)
                                   if tot["probes"] else None),
            "retention_days": store.LINK_HOURLY_DAYS,
            "hourly": rows,
        }

    @app.get("/api/summary")
    def api_summary(gateway: str = Depends(_gateway_q)):
        # Serve the poller's cached last-good summary when warm — avoids a full device
        # session (login + 4 cmdType reads) on every 5 s browser poll, which over flaky
        # wifi caused the operating-mode section to flicker + slow first load. The cache
        # carries last-good values + the CURRENT ok/stale status; a cold cache (no poller)
        # falls back to a fresh read. ``gateway`` selects the gateway; None → default
        # (single-gateway behaviour unchanged).
        return _gateway_summary(_gw_or_404(gateway))

    # -- multi-gateway roster ---------------------------------------------------
    def _gw_store():
        # Never let a broken/absent store 500 the roster — fall back to the
        # registered-gateway view (env path) when the store can't be opened.
        try:
            return db.get_store(get_settings())
        except Exception:  # noqa: BLE001
            return None

    def _is_emulator(port, serial) -> bool:
        """A real aGate always listens on TCP 9000 (owner, 2026-10-31, #416): a gateway on
        any other port is emulated, as is a serial starting MOCK (the emulator's marker)."""
        return (int(port or 9000) != 9000
                or str(serial or "").upper().startswith("MOCK"))

    def _gw_merged(row: dict) -> dict:
        """A roster row = DB config + live poller state (when the gateway is registered)."""
        gw = state.get_gateway(row["id"])
        base = _roster_entry(gw) if gw is not None else {
            "id": row["id"], "label": row.get("label"), "host": row.get("host"),
            "configured_host": row.get("host"), "serial": row.get("serial") or None,
            "identity_error": None, "firmware": None,
            "ok": False, "stale": False, "soc": None, "mode": None,
            "mqtt_connected": False, "cached": False, "updated": False,
        }
        base.update({
            "label": row.get("label") or base.get("label"),
            "port": row.get("port"),
            "enabled": bool(row.get("enabled")),
            "is_mock": bool(row.get("is_mock")),
            "mock_units": row.get("mock_units"),
            "publish_ha": bool(row.get("publish_ha")) and not row.get("is_mock"),
            "is_default": bool(row.get("is_default")),
            "meter_id": row.get("meter_id"),
            "description": row.get("description") or "",
            "model": "aGate (mock)" if row.get("is_mock") else (base.get("model_detail") or "aGate"),
            "emulator": (not row.get("is_mock")
                         and _is_emulator(row.get("port"), base.get("serial") or row.get("serial"))),
            "running": supervisor.is_running(row["id"]),
        })
        # One poll status the All gateways view counts by (#383): stopped = disabled, no
        # poller, or stopped for its identity (#381); ok = polling with a reading.
        base["poll_status"] = ("stopped" if (not base["enabled"] or not base["running"]
                                             or base.get("identity_error"))
                               else "ok" if base.get("ok") else "unavailable")
        return base

    @app.get("/api/gateways")
    def api_gateways():
        """Roster: one row per gateway. DB-backed (includes disabled rows) when the
        metrics store is present, else the registered-gateway view. Never 500s."""
        st = _gw_store()
        if st is not None:
            rows = st.gateways()
            if rows:
                return [_gw_merged(r) for r in rows]
        # No gateway registered is an empty roster: never an invented row (2026-10-15).
        return [_roster_entry(gw) for gw in state.gateways()]

    def _default_row(st) -> dict | None:
        return next((r for r in st.gateways() if r.get("is_default")), None)

    def _default_taken(current: dict | None) -> str:
        name = current["label"] if current else "another gateway"
        return (f"'{name}' is the default gateway. To change it, use Make default on the "
                "gateway that should replace it.")

    def _release_gateway_force(st, row: dict) -> str | None:
        """Before a gateway is disabled, release a force this bridge holds on it (#353):
        once its poller stops, no tick reaches the window end that would release it.
        Returns the release result, None when nothing was held. Raises 502 (and the
        gateway stays enabled) when the release fails."""
        from . import battery_control as bc
        gw = state.get_gateway(row["id"])
        host = (gw.active_host or gw.configured_host) if gw is not None else row.get("host")
        if not host:
            return None
        mine = [d for d in st.active_dispatches()
                if d.get("gateway_id") == row["id"] or d.get("host") == host]
        if not mine and not bc.holds_force(host):
            return None
        out = bc.execute("Release", host=host)
        result = out.get("result", "") if isinstance(out, dict) else str(out)
        if not (isinstance(out, dict) and out.get("ok")):
            raise HTTPException(502, (f"Could not release the force on '{row['label']}': "
                                      f"{result}. The gateway was not disabled."))
        for d in mine:
            st.end_dispatch(d["id"], status="stopped")
        log.info("Gateway '%s' disabled: force released (%s)", row["label"], result)
        return result

    async def _clear_gateway_ha(row: dict, node: str | None) -> None:
        """Remove a disabled or deleted gateway's entities from Home Assistant (#405).

        Its discovery configs are retained, so stopping the publisher alone left them in
        HA for good. Called only by disable and delete: a restart must not clear them.
        Runs once the poller has stopped (as Unpublish does), so its last cycle can't
        publish them back. A broker that can't be reached is logged, never an error."""
        s = get_settings()
        node = (node or row.get("serial") or "").strip().lower()
        if not s.mqtt_enabled or not row.get("publish_ha") or not node or node == "agate":
            return
        old = supervisor._stopping.get(row["id"])
        if old is not None and not old.done():
            await asyncio.wait({old}, timeout=supervisor.DEFER_WAIT_S)
        from .publish import purge as _purge
        try:
            res = await asyncio.to_thread(_purge.purge, s, node)
        except Exception as e:  # noqa: BLE001 — the disable/delete itself has happened
            log.warning("Gateway '%s': could not remove its HA entities: %s", row["label"], e)
            return
        log.info("Gateway '%s': removed %s retained HA topic(s)%s", row["label"],
                 res.get("removed"), (f", {len(res['left'])} left" if res.get("left") else ""))

    async def _reconcile_gateway(row: dict) -> None:
        """Bring the live poller + mock emulator in line with a roster row's enabled/
        mock/units state. Tear down first, then (re)start if it should be polling."""
        gid = row["id"]
        s = get_settings()
        want_poll = s.mqtt_enabled or metrics_active(s)
        await supervisor.stop_poller(gid)
        state.unregister_gateway(gid)
        if not row.get("enabled") or not want_poll:
            if row.get("is_mock"):
                mockgw.stop_mock(gid)
            return
        if row.get("is_mock"):
            mockgw.stop_mock(gid)   # fresh emulator (unit count may have changed)
            seed = mockgw.seed_for(gid, row.get("mock_seed"))
            host = mockgw.start_mock(gid, seed=seed, units=int(row.get("mock_units") or 1),
                                     tz_offset_hours=_site_tz_hours(db.get_store(s)))
            gw = state.register_gateway(gid, host, row.get("label"), is_mock=True,
                                        publish_ha=bool(row.get("publish_ha")),
                                        serial=row.get("serial"))
        else:
            gw = state.register_gateway(gid, row.get("host", ""), row.get("label"),
                                        port=int(row.get("port") or 9000),
                                        publish_ha=bool(row.get("publish_ha")),
                                        serial=row.get("serial"))
        await supervisor.start_poller(s, gw)

    @app.post("/api/gateways", status_code=201)
    async def api_gateway_create(req: GatewayCreate):
        _guard_writes()
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled; gateway roster needs it")
        # A real gateway with no host is not a gateway: it can never connect, it shows as
        # a blank row that cannot be told from a broken one, and it answers every unscoped
        # read with "could not connect to :9000". Seen on the live add-on, 2026-10-15.
        # Mocks are exempt — theirs is assigned when the emulator starts.
        if not req.is_mock and not (req.host or "").strip():
            raise HTTPException(422, "a gateway needs a host (the aGate's IP address)")
        current = _default_row(st)
        if req.is_default and current is not None:
            raise HTTPException(409, _default_taken(current))
        import uuid
        gid = uuid.uuid4().hex[:12]
        seed = mockgw.seed_for(gid, req.mock_seed) if req.is_mock else None
        # A mock is never published (#711); a real gateway is unless the caller says not.
        publish_ha = False if req.is_mock else (True if req.publish_ha is None
                                                else bool(req.publish_ha))
        if not req.is_mock:
            try:
                from . import agate_identity
                agate_identity.note_found(st, gid, req.found_by, req.discovery)
            except Exception as e:  # noqa: BLE001 — a record never blocks adding a gateway
                log.debug("Gateway %s: how it was found not recorded: %s", gid, e)
        row = st.create_gateway(
            gw_id=gid, label=req.label, host=("127.0.0.1" if req.is_mock else req.host),
            port=req.port, is_default=(current is None), enabled=(req.enabled or current is None),
            is_mock=req.is_mock, mock_seed=seed, mock_units=req.mock_units,
            publish_ha=publish_ha, description=req.description)
        # A real gateway wins over a mock (#924): adding one while a mock is the default
        # makes it the default, so the bridge doesn't stay on the mock.
        if not req.is_mock and current is not None and current.get("is_mock"):
            row = st.update_gateway(gid, is_default=True)
            log.info("Default gateway: '%s' (was the mock '%s')", row["label"], current["label"])
        state.set_default(st.ensure_one_default())
        if current is None:     # the first gateway: it takes what ran on "no gateway" (#379)
            _log_adopted(st.adopt_default_data(gid), gid)
        await _reconcile_gateway(row)
        _audit("gateway_add", gateway=gid,
               detail=f"{req.label or ''} ({'mock' if req.is_mock else 'host set'})",
               result="added", ok=True)
        return _gw_merged(row)

    @app.patch("/api/gateways/{gw_id}")
    async def api_gateway_update(gw_id: str, req: GatewayUpdate):
        _guard_writes()
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled; gateway roster needs it")
        before = st.gateway(gw_id)
        if before is None:
            raise HTTPException(404, f"no gateway '{gw_id}'")
        fields = req.model_dump(exclude_unset=True)
        is_default = bool(before.get("is_default"))
        if "is_default" in fields and bool(fields["is_default"]) != is_default:
            raise HTTPException(409, (
                f"'{before['label']}' is the default gateway. Make another gateway the "
                "default first." if is_default else _default_taken(_default_row(st))))
        fields.pop("is_default", None)
        if before.get("is_mock") and fields.get("publish_ha"):
            raise HTTPException(422, "A mock gateway is never published to Home Assistant.")
        released = None
        if fields.get("enabled") is False and before.get("enabled"):
            if is_default:
                raise HTTPException(409, (
                    f"'{before['label']}' is the default gateway and can't be disabled. "
                    "Make another gateway the default first."))
            released = _release_gateway_force(st, before)
        live = state.get_gateway(gw_id)
        row = st.update_gateway(gw_id, **fields)
        await _reconcile_gateway(row)
        if fields.get("enabled") is False and before.get("enabled"):
            await _clear_gateway_ha(row, live.node if live is not None else None)
        out = _gw_merged(row)
        if released is not None:
            out["released"] = released
        return out

    @app.post("/api/gateways/{gw_id}/default")
    async def api_gateway_make_default(gw_id: str):
        """Make this gateway the default (#182): the one unscoped calls, unbound schedules
        and Site view's single-gateway reads use. The only way the default moves."""
        _guard_writes()
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled; gateway roster needs it")
        row = st.gateway(gw_id)
        if row is None:
            raise HTTPException(404, f"no gateway '{gw_id}'")
        if not row.get("enabled"):
            raise HTTPException(409, f"'{row['label']}' is disabled. Enable it first.")
        was = _default_row(st)
        row = st.update_gateway(gw_id, is_default=True)
        state.set_default(st.ensure_one_default())
        log.info("Default gateway: '%s' (was '%s')", row["label"], was["label"] if was else "none")
        return _gw_merged(row)

    @app.delete("/api/gateways/{gw_id}")
    async def api_gateway_delete(gw_id: str):
        _guard_writes()
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled; gateway roster needs it")
        row = st.gateway(gw_id)
        if row is None:
            raise HTTPException(404, f"no gateway '{gw_id}'")
        if row.get("enabled"):
            raise HTTPException(409, f"'{row['label']}' is enabled. Disable it first, then remove it.")
        live = state.get_gateway(gw_id)
        await supervisor.stop_poller(gw_id)
        mockgw.stop_mock(gw_id)
        state.unregister_gateway(gw_id)
        await _clear_gateway_ha(row, live.node if live is not None else None)
        st.delete_gateway(gw_id)
        alerts.forget_gateway(db.get_store(get_settings()), gw_id)
        # Deleting the default hands the designation to the next gateway now, not at the
        # next start (#383).
        if row.get("is_default"):
            state.set_default(st.ensure_one_default())
        return {"ok": True, "id": gw_id}

    # ── sites + meters (Phase 1: multi-site / multi-meter roster) ─────────────
    _AC_TYPES = ("single", "split", "three")

    def _changed(cur: dict | None, body: dict) -> str:
        """The fields an edit changes, for the Audit Trail (#650)."""
        keys = [k for k, v in body.items() if (cur or {}).get(k) != v and k != "unlock"]
        return ", ".join(keys) or "no change"

    def _named(row: dict | None, fallback: str) -> str:
        return f"\"{(row or {}).get('name') or fallback}\""

    @app.get("/api/sites")
    def api_sites():
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled; the sites roster needs it")
        return {"sites": st.sites()}

    @app.post("/api/sites", status_code=201)
    def api_site_create(req: SiteCreate):
        _guard_writes()
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        import uuid
        row = st.create_site(sid="site_" + uuid.uuid4().hex[:8], **req.model_dump())
        _audit("site_add", detail=f"site {_named(row, row['id'])}", result="added", ok=True)
        return row

    @app.patch("/api/sites/{sid}")
    def api_site_update(sid: str, req: SiteUpdate):
        _guard_writes()
        st = _gw_store()
        cur = st.site(sid) if st is not None else None
        if cur is None:
            raise HTTPException(404, f"no site '{sid}'")
        body = req.model_dump(exclude_unset=True)
        out = st.update_site(sid, **body)
        _audit("site_edit", detail=f"site {_named(cur, sid)}: {_changed(cur, body)}", result="saved", ok=True)
        return out

    def _site_or_404(sid: str) -> dict:
        st = _gw_store()
        cur = st.site(sid) if st is not None else None
        if cur is None:
            raise HTTPException(404, f"no site '{sid}'")
        return cur

    def _reported_location(gid: str) -> dict | None:
        """The location the gateway itself reports (1201 time_location; latitude is
        spelled 'laitude'), or None when it can't be read."""
        try:
            tl = client.read(get_settings(), "time_location", host=_gw_host(gid))
        except Exception:  # noqa: BLE001 — an unreachable gateway just has no answer
            return None
        lat, lon = tl.get("laitude", tl.get("latitude")), tl.get("longitude")
        try:
            return {"latitude": float(lat), "longitude": float(lon)} if lat and lon else None
        except (TypeError, ValueError):
            return None

    @app.get("/api/sites/{sid}/location")
    def api_site_location(sid: str):
        """The site's location and PV array (#675) — the default site's are Location &
        Solar's — and each of its gateways' own reported location, with how far it is
        from the site's (``same_place`` within 1 km). Reads each gateway (read-only)."""
        from . import site_location
        site, st = _site_or_404(sid), _gw_store()
        # The gateways' size as last read (no wait on a gateway); the default site's card
        # keeps the size Settings reads.
        loc = site_location.effective(get_settings(), st, site)
        ids = site_location.gateway_ids(st, site)
        names = {g["id"]: g.get("label") or g["id"] for g in st.gateways()}
        rows = site_location.check(loc, {gid: _reported_location(gid) for gid in ids
                                         if state.get_gateway(gid) is not None})
        for r in rows:
            r["name"] = names.get(r["gateway_id"], r["gateway_id"])
        return {**loc, "site_id": sid, "name": site.get("name") or "",
                "is_default": site_location.is_default(st, site), "gateways": rows,
                "same_place_km": site_location.SAME_PLACE_KM}

    @app.put("/api/sites/{sid}/location")
    def api_site_location_save(sid: str, req: SiteLocation):
        """Save some of the site's location and PV array (null clears one); the default
        site's are Location & Solar's settings, as before."""
        from . import site_location
        site, st = _site_or_404(sid), _gw_store()
        body = req.model_dump(exclude_unset=True)
        out = site_location.save(get_settings(), st, site, body)
        _audit("site_location", detail=f"site {_named(site, sid)}: "
               + ", ".join(f"{k} {v}" for k, v in body.items()), result="saved", ok=True)
        return out

    @app.delete("/api/sites/{sid}")
    def api_site_delete(sid: str):
        _guard_writes()
        st = _gw_store()
        cur = st.site(sid) if st is not None else None
        if cur is None:
            raise HTTPException(404, f"no site '{sid}'")
        if st.meters(site_id=sid):
            raise HTTPException(409, "site has meters — move or delete them first")
        st.delete_site(sid)
        _audit("site_delete", detail=f"site {_named(cur, sid)}", result="deleted", ok=True)
        return {"ok": True, "id": sid}

    @app.get("/api/meters")
    def api_meters(site: str | None = Query(None)):
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled; the meters roster needs it")
        return {"meters": st.meters(site_id=site)}

    @app.post("/api/meters", status_code=201)
    def api_meter_create(req: MeterCreate):
        _guard_writes()
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        if st.site(req.site_id) is None:
            raise HTTPException(422, f"no site '{req.site_id}'")
        if req.ac_type not in _AC_TYPES:
            raise HTTPException(422, f"ac_type must be one of {', '.join(_AC_TYPES)}")
        import uuid
        row = st.create_meter(mid="meter_" + uuid.uuid4().hex[:8], **req.model_dump())
        _audit("meter_add", detail=f"meter {_named(row, row['id'])} on site {_named(st.site(req.site_id), req.site_id)}",
               result="added", ok=True)
        return row

    @app.patch("/api/meters/{mid}")
    def api_meter_update(mid: str, req: MeterUpdate):
        _guard_writes()
        st = _gw_store()
        cur = st.meter(mid) if st is not None else None
        if cur is None:
            raise HTTPException(404, f"no meter '{mid}'")
        body = req.model_dump(exclude_unset=True)
        if body.get("ac_type") and body["ac_type"] not in _AC_TYPES:
            raise HTTPException(422, f"ac_type must be one of {', '.join(_AC_TYPES)}")
        tid = body.get("tariff_id")
        if tid and st.tariff(tid) is not None and not st.tariff(tid).get("meter_id"):
            st.update_tariff(tid, meter_id=mid)      # the tariff now prices this meter
        out = st.update_meter(mid, **body)
        _audit("meter_edit", detail=f"meter {_named(cur, mid)}: {_changed(cur, body)}", result="saved", ok=True)
        return out

    @app.delete("/api/meters/{mid}")
    def api_meter_delete(mid: str):
        _guard_writes()
        st = _gw_store()
        cur = st.meter(mid) if st is not None else None
        if cur is None:
            raise HTTPException(404, f"no meter '{mid}'")
        attached = [g for g in st.gateways() if g.get("meter_id") == mid]
        if attached:
            raise HTTPException(409, f"{len(attached)} gateway(s) connect to this meter — "
                                     "reassign them first")
        st.delete_meter(mid)
        _audit("meter_delete", detail=f"meter {_named(cur, mid)}", result="deleted", ok=True)
        return {"ok": True, "id": mid}

    # ── utilities + tariffs ────────────────────────────────────────────────────
    @app.get("/api/utilities")
    def api_utilities():
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        return {"utilities": st.utilities()}

    @app.post("/api/utilities", status_code=201)
    def api_utility_create(req: UtilityCreate):
        _guard_writes()
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        import uuid
        body = req.model_dump()
        row = st.create_utility(uid="util_" + uuid.uuid4().hex[:8], name=body.pop("name", ""), **body)
        _audit("retailer_add", detail=f"retailer {_named(row, row['id'])}"
               + (f" · {row['network_dnsp']}" if row.get("network_dnsp") else ""), result="added", ok=True)
        return row

    @app.patch("/api/utilities/{uid}")
    def api_utility_update(uid: str, req: UtilityUpdate):
        _guard_writes()
        st = _gw_store()
        cur = st.utility(uid) if st is not None else None
        if cur is None:
            raise HTTPException(404, f"no utility '{uid}'")
        body = req.model_dump(exclude_unset=True)
        out = st.update_utility(uid, **body)
        _audit("retailer_edit", detail=f"retailer {_named(cur, uid)}: {_changed(cur, body)}", result="saved", ok=True)
        return out

    @app.delete("/api/utilities/{uid}")
    def api_utility_delete(uid: str):
        _guard_writes()
        st = _gw_store()
        cur = st.utility(uid) if st is not None else None
        if cur is None:
            raise HTTPException(404, f"no utility '{uid}'")
        if st.tariffs(utility_id=uid):
            raise HTTPException(409, "utility has tariffs — delete them first")
        st.delete_utility(uid)
        _audit("retailer_delete", detail=f"retailer {_named(cur, uid)}", result="deleted", ok=True)
        return {"ok": True, "id": uid}

    def _tariff_where(t: dict | None) -> str:
        """'"AGL Home" (AGL Energy) on "Meter 1"' for the Audit Trail (#650)."""
        st = _gw_store()
        t = t or {}
        u = st.utility(t.get("utility_id")) if st is not None and t.get("utility_id") else None
        m = st.meter(t.get("meter_id")) if st is not None and t.get("meter_id") else None
        return (f"tariff {_named(t, t.get('id') or '')}" + (f" ({u.get('name')})" if u and u.get("name") else "")
                + (f" on meter {_named(m, t.get('meter_id'))}" if m else " on no meter"))

    @app.get("/api/tariffs")
    def api_tariffs(utility: str | None = Query(None)):
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        return {"tariffs": st.tariffs(utility_id=utility)}

    @app.post("/api/tariffs", status_code=201)
    def api_tariff_create(req: TariffCreate):
        _guard_writes()
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        if st.utility(req.utility_id) is None:
            raise HTTPException(422, f"no utility '{req.utility_id}'")
        import uuid
        from . import tariff_plans
        body = req.model_dump()
        mid = body.get("meter_id")
        pl = None
        if mid:
            if st.meter(mid) is None:
                raise HTTPException(422, f"no meter '{mid}'")
            try:
                pl = tariff_plans.plan(st, mid, body.get("effective_start"), body.get("effective_end"))
            except tariff_plans.Overlap as e:
                raise HTTPException(400, str(e))
            body["effective_start"] = pl["start"]
        tid = "tariff_" + uuid.uuid4().hex[:8]
        st.create_tariff(tid=tid, utility_id=body.pop("utility_id"), name=body.pop("name", ""),
                         billing_cycle_day=body.pop("billing_cycle_day", 1),
                         plan_version=body.pop("plan_version", ""), **body)
        if pl is not None:
            tariff_plans.apply(st, mid, pl)
        else:
            tariff_plans.adopt_orphans(st)      # one meter: it goes on it (#650)
        row = st.tariff(tid)
        _audit("tariff_add", detail=_tariff_where(row) + (f", from {row['effective_start']}"
                                                          if row.get("effective_start") else ""),
               result="added", ok=True)
        return row

    @app.patch("/api/tariffs/{tid}")
    def api_tariff_update(tid: str, req: TariffUpdate):
        _guard_writes()
        st = _gw_store()
        cur = st.tariff(tid) if st is not None else None
        if cur is None:
            raise HTTPException(404, f"no tariff '{tid}'")
        from . import tariff_plans
        body = req.model_dump(exclude_unset=True)
        # Locked: anything that changes its rates, charges, dates or retailer. Putting it on
        # a meter changes none of that, so it needs no unlock.
        if tariff_plans.retired(cur) and not body.pop("unlock", False) and set(body) - {"meter_id"}:
            raise HTTPException(409, f"\"{cur.get('name') or tid}\" ended on {cur['effective_end']}: "
                                     "a retired plan is locked so past bills can be reconciled. "
                                     "Unlock it to change it.")
        body.pop("unlock", None)
        old_mid = cur.get("meter_id")
        mid = body.get("meter_id", old_mid) or None       # moving it to a meter (phase 3)
        if mid and st.meter(mid) is None:
            raise HTTPException(422, f"no meter '{mid}'")
        dates = "effective_start" in body or "effective_end" in body
        start = body.get("effective_start", cur.get("effective_start")) or None
        end = body.get("effective_end", cur.get("effective_end")) or None
        if mid and (dates or mid != old_mid):
            try:
                tariff_plans.plan(st, mid, start, end, exclude=tid, adding=False)
            except tariff_plans.Overlap as e:
                raise HTTPException(400, str(e))
        if dates:
            st.set_tariff_dates(tid, start, end)
        out = st.update_tariff(tid, **{k: v for k, v in body.items()
                                       if k not in ("effective_start", "effective_end")})
        for m in {old_mid, mid} - {None}:
            tariff_plans.repoint(st, m)
        row = st.tariff(tid) or out
        _audit("tariff_edit", detail=f"{_tariff_where(row)}: {_changed(cur, body)}", result="saved", ok=True)
        return row

    @app.delete("/api/tariffs/{tid}")
    def api_tariff_delete(tid: str, confirm_name: str | None = Query(None)):
        _guard_writes()
        st = _gw_store()
        t = st.tariff(tid) if st is not None else None
        if t is None:
            raise HTTPException(404, f"no tariff '{tid}'")
        from . import tariff_plans
        if tariff_plans.recently_retired(t) and confirm_name != (t.get("name") or tid):
            raise HTTPException(409, f"\"{t.get('name') or tid}\" ended on {t['effective_end']}, under "
                                     f"{tariff_plans.RECONCILE_MONTHS} months ago: past bills may still "
                                     "need it. Confirm with its exact name to delete it.")
        where = _tariff_where(t)
        st.delete_tariff(tid)
        tariff_plans.repoint(st, t.get("meter_id"))
        _audit("tariff_delete", detail=where, result="deleted", ok=True)
        return {"ok": True, "id": tid}

    @app.post("/api/tariffs/validate")
    def api_tariff_validate(req: TariffValidateReq):
        """Check a rate model's coverage/tier completeness — the editor's live linter."""
        from . import aemo_nem, rate_model
        pricing = req.pricing or {}
        if pricing.get("kind") == "dynamic":
            # A dynamic/wholesale tariff carries no static rates — the live provider supplies
            # them. Validate the provider instead of demanding seasons/default_rate.
            if scheduler.shared_dynamic_provider(get_settings()):    # #870: the one source
                return {"ok": True, "problems": []}
            dyn = pricing.get("dynamic") or {}
            probs = []
            if not dyn.get("source"):
                probs.append("Choose a price source under Billing & Utilities → Dynamic tariff "
                             "(AusNEM or Home Assistant entities) (#870).")
            elif dyn.get("source") == "nem" and not (dyn.get("region") or "").strip() and not any(
                    aemo_nem.region_for(s.get("region")) for s in (_ha_store().sites() or [])):
                probs.append("Set your site's Region (e.g. AU-NSW) under Sites & Meters: "
                             "the AusNEM price is the site's region (#582).")
            elif dyn.get("source") == "ha" and not (dyn.get("buy_entity") or "").strip():
                probs.append("Choose a buy price entity for the Home Assistant provider.")
            elif dyn.get("source") not in ("nem", "ha"):
                probs.append("Choose a wholesale provider (AusNEM or Home Assistant).")
            return {"ok": not probs, "problems": probs}
        problems = rate_model.validate(pricing.get("seasons"), pricing.get("default_rate"))
        return {"ok": not problems, "problems": problems}

    # ── tariff-profile interchange with the Modbus bridge (FEAT-IMPORT-AGL-SETUP) ──
    @app.get("/api/tariffs/{tid}/export")
    def api_tariff_export(tid: str, format: str = Query("profile")):
        """Export one tariff (+ its utility + the meter's timezone) as a Modbus-compatible
        ``franklinwh-bridge/tariff-profile`` bundle — the exact shape the Modbus bridge reads.
        ``?format=outus`` exports it as an OUTUS plan (#613)."""
        from . import billing_page, tariff_io
        st = _ha_store()
        tar = st.tariff(tid) if st else None
        if not tar:
            raise HTTPException(status_code=404, detail="no such tariff")
        if format == "outus":
            return billing_page.outus_plan(st, tid)
        util = st.utility(tar.get("utility_id")) if tar.get("utility_id") else None
        tz = ""
        try:
            tz = next((m.get("timezone") for m in st.meters() if m.get("tariff_id") == tid), "") or ""
        except Exception:  # pragma: no cover
            tz = ""
        return tariff_io.from_local(util, tar, tz)

    @app.post("/api/tariffs/import")
    def api_tariff_import(req: TariffProfileImport, dry_run: bool = Query(False)):
        """Import a ``franklinwh-bridge/tariff-profile`` as a plan of a meter (default: the
        default meter). Reuses the utility with the same retailer + network; closes the
        meter's current plan the day before this one starts (no start: today); an overlap is
        400. dry_run previews, including what it replaces."""
        from . import tariff_io
        if req.type and req.type != tariff_io.PROFILE_TYPE:
            raise HTTPException(
                status_code=400,
                detail=(f"unexpected bundle type '{req.type}' — this importer reads "
                        f"'{tariff_io.PROFILE_TYPE}' (a Modbus-bridge tariff export)."))
        util_f, tar_f, tz = tariff_io.to_local(req.profile or {})
        from . import tariff_plans
        st = _ha_store()
        meters = st.meters()
        mid = req.meter_id or next((m["id"] for m in meters if m.get("is_default")),
                                   (meters[0]["id"] if meters else None))
        if req.meter_id and st.meter(req.meter_id) is None:
            raise HTTPException(422, f"no meter '{req.meter_id}'")
        # The same retailer + network is the same utility: importing again adds a plan to
        # it rather than a second "AGL Energy".
        def _k(x):
            return (x or "").strip().casefold()
        same = next((u for u in st.utilities() if _k(u.get("name")) == _k(util_f["name"])
                     and _k(u.get("network_dnsp")) == _k(util_f["network_dnsp"])), None)
        pl = None
        if mid:
            try:
                pl = tariff_plans.plan(st, mid, tar_f.get("effective_start"), tar_f.get("effective_end"))
            except tariff_plans.Overlap as e:
                raise HTTPException(400, str(e))
            tar_f["effective_start"] = pl["start"]
        if dry_run:
            pr = tar_f.get("pricing") or {}
            close = (pl or {}).get("close") or {}
            return {"preview": {
                "retailer": util_f["name"], "network": util_f["network_dnsp"],
                "plan_type": util_f["plan_type"], "tariff_name": tar_f["name"],
                "billing_cycle_day": tar_f["billing_cycle_day"], "timezone": tz,
                "seasons": len(pr.get("seasons") or []),
                "fixed_charges": len(tar_f.get("fixed_charges") or []),
                "has_demand": tariff_io.demand_on(req.profile or {}),
                "has_export_bonus": bool(tar_f.get("bonus_window")),
                "has_export_charge": bool(tar_f.get("charge_window")),
                "effective_start": tar_f.get("effective_start"),
                "effective_end": tar_f.get("effective_end"),
                "meter_id": mid, "reuses_utility": same is not None,
                "replaces": close.get("name"), "replaces_end": close.get("end")}}
        _guard_writes()
        import uuid
        if same:
            uid = same["id"]
        else:
            uid = "util_" + uuid.uuid4().hex[:8]
            if req.effective_start:
                util_f["effective_start"] = req.effective_start
            st.create_utility(uid=uid, name=util_f.pop("name"), **util_f)
        tid = "tar_" + uuid.uuid4().hex[:8]
        st.create_tariff(tid=tid, utility_id=uid, name=tar_f.pop("name"),
                         billing_cycle_day=tar_f.pop("billing_cycle_day"), meter_id=mid, **tar_f)
        # the meter prices from it (when in force today) and takes its timezone
        attached = None
        if mid:
            tariff_plans.apply(st, mid, pl)
            if tz:
                st.update_meter(mid, timezone=tz)
            attached = mid
        close = (pl or {}).get("close") or {}
        _audit("tariff_import", detail=_tariff_where(st.tariff(tid))
               + (f", ends \"{close.get('name')}\" on {close.get('end')}" if close.get("name") else ""),
               result="imported", ok=True)
        return {"ok": True, "utility_id": uid, "tariff_id": tid, "attached_meter": attached}

    # ── Energy Costs / billing view (FEAT-BILLING-SERVICE) ────────────────────
    @app.get("/api/billing/bill")
    def api_billing_bill(meter: str | None = Query(None)):
        """The open period's bill for the meter (else the default), worked out by hems from
        the plan in force and the meter's 5-minute ledger: an OUTUS bill whose lines carry
        their formula (#613). ``{"bill": null}`` with no plan in force."""
        from . import billing_page
        st = _ha_store()
        if st is None:
            return {"bill": None}
        return {"bill": billing_page.bill(st, meter, _dt.datetime.now(_dt.timezone.utc))}

    @app.get("/api/billing/bills")
    def api_billing_bills(meter: str | None = Query(None), limit: int = Query(12, ge=1, le=60),
                          superseded: bool = Query(False)):
        """Closed periods' bills worked out by hems (OUTUS bills, final), newest first (#613).
        A period not yet billed is worked out on first view and kept."""
        from . import billing_page
        st = _ha_store()
        if st is None:
            return {"bills": []}
        return {"bills": billing_page.closed_bills(st, meter, _dt.datetime.now(_dt.timezone.utc),
                                                    limit=limit, include_superseded=superseded)}

    @app.get("/api/billing/bills/{bid}")
    def api_billing_bill_export(bid: str):
        """One kept bill as an ``outus/bill`` document, to save."""
        st = _ha_store()
        b = st.outus_bill(bid) if st else None
        if b is None:
            raise HTTPException(404, "no such bill")
        doc = {k: v for k, v in b.items() if k not in ("x-meter-id", "x-start", "x-end")}
        name = "outus-bill-" + bid.replace(":", "-") + ".json"
        return JSONResponse(doc, headers={"Content-Disposition": f"attachment; filename={name}"})

    @app.post("/api/billing/bills/{bid}/recalculate")
    def api_billing_bill_recalculate(bid: str):
        """Work a kept bill out again with today's plan and readings; the new bill supersedes
        it and the old one stays, marked superseded."""
        from . import billing_page
        _guard_writes()
        st = _ha_store()
        old = st.outus_bill(bid) if st else None
        new = billing_page.recalculate(st, bid, _dt.datetime.now(_dt.timezone.utc)) if st else None
        if new is None:
            raise HTTPException(409, "this bill can't be recalculated (superseded, or no plan in force)")
        m = st.meter((old or {}).get("x-meter-id")) if (old or {}).get("x-meter-id") else None

        def _day(ts):
            return _dt.datetime.fromtimestamp(ts, _dt.timezone.utc).date().isoformat() if ts else "?"
        _audit("bill_recalculate", detail=f"bill {bid} on meter {_named(m, (old or {}).get('x-meter-id') or '?')}, "
               f"{_day((old or {}).get('x-start'))} to {_day((old or {}).get('x-end'))}",
               result=f"new bill {new.get('id')}", ok=True)
        return new

    @app.get("/api/billing/usage")
    def api_billing_usage(start: str, end: str, meter: str | None = Query(None)):
        """The meter's 5-minute usage for [start, end) (ISO instants, e.g. a bill's period) as
        an ``outus/usage`` document, to save."""
        from . import billing_page
        st = _ha_store()
        try:
            s_ = _dt.datetime.fromisoformat(start.replace("Z", "+00:00"))
            e_ = _dt.datetime.fromisoformat(end.replace("Z", "+00:00"))
        except ValueError:
            raise HTTPException(422, "start and end are ISO instants")
        if s_.tzinfo is None or e_.tzinfo is None or e_ <= s_:
            raise HTTPException(422, "start and end need a timezone, and end after start")
        doc = billing_page.usage(st, meter, s_, e_) if st else None
        if doc is None:
            raise HTTPException(404, "no such meter")
        return JSONResponse(doc, headers={"Content-Disposition": "attachment; filename=outus-usage.json"})

    @app.get("/api/billing/page")
    def api_billing_page(meter: str | None = Query(None)):
        """The Billing & Utilities page (#613): the meters, the chosen one (else the default)
        with its gateways, and its setup steps from hems (site → meter → plan → tariffs)."""
        from . import billing_page
        st = _ha_store()
        if st is None:
            return {"meters": [], "meter": None, "steps": [], "complete": False, "plan": None}
        return billing_page.page(st, meter, _site_today(st))

    @app.get("/api/billing/overview")
    def api_billing_overview(gateway: str = Depends(_gateway_q)):
        """Live period-to-date billing for the gateway's meter's tariff: the running
        energy/demand/bonus/export-charge/fixed points + the retailer/tariff it prices
        against + billing-cycle progress. `configured:false` when no tariff is assigned."""
        from . import billing
        st = _ha_store()
        if st is None:
            return {"configured": False}
        # The gateway's site clock, as the tick that accrues it (#360).
        now = _site_now(gateway)
        read = billing.billing_read(st, gateway, now=now)
        fixed = billing.fixed_snapshot(st, gateway, now=now)
        if not read and not fixed:
            return {"configured": False}
        cfg = billing._billing_cfg(st, gateway)
        days = period_days = None
        if cfg:
            ps = billing._period_start(now, int(cfg.get("cycle_day", 1) or 1))
            pe = billing._period_end(ps, int(cfg.get("cycle_day", 1) or 1))
            days = round(max(0.0, (now - ps).total_seconds() / 86400.0), 2)
            period_days = round((pe - ps).total_seconds() / 86400.0, 2)
        out = {"configured": True, "meta": billing._period_meta(st, gateway),
               "cycle_day": (cfg or {}).get("cycle_day"), "days_elapsed": days,
               "period_days": period_days}
        out.update(read)
        out.update(fixed)
        # net cost so far = imports − credits + demand + export-charge + fixed − bonus
        out["net.period_cost"] = round(
            billing._num(out.get("energy.import_cost")) - billing._num(out.get("energy.export_credit"))
            + billing._num(out.get("demand.period_charge")) + billing._num(out.get("tariff.export_charge_cost"))
            + billing._num(out.get("fixed.accrued_period")) - billing._num(out.get("bonus.period_credit")), 2)
        # linear projection to end of period
        if days and period_days and days > 0:
            out["net.projected_cost"] = round(out["net.period_cost"] * period_days / days, 2)
        return out

    @app.get("/api/billing/history")
    def api_billing_history(gateway: str = Depends(_gateway_q),
                            limit: int = Query(60, ge=1, le=200), fmt: str = Query("json")):
        """Closed billing periods (newest first), or a CSV export with ?fmt=csv."""
        from . import billing
        st = _ha_store()
        rows = billing.history(st, gateway, limit) if st else []
        if fmt == "csv":
            cols = ["period_start", "period_end", "retailer", "network", "tariff_name",
                    "import_kwh", "import_cost", "export_credit", "demand_peak_kw",
                    "demand_charge", "bonus_credit", "export_charge", "fixed_total", "net_total",
                    "gateway_id"]          # a meter's history can hold several gateways' rows (#360)

            def _row(r):
                return ",".join("" if r.get(c) is None else str(r.get(c)) for c in cols)
            body = [",".join(cols)] + [_row(r) for r in rows]
            return PlainTextResponse("\n".join(body) + "\n", media_type="text/csv",
                                     headers={"Content-Disposition": "attachment; filename=fwh-billing-history.csv"})
        return {"periods": rows}

    @app.post("/api/billing/close")
    def api_billing_close(gateway: str = Depends(_gateway_q)):
        """Manually close the current billing period now — snapshots its itemised breakdown
        into history immediately (rather than waiting for the cycle to roll over). The
        automatic rollover later replaces that row with the final numbers, so there is no
        duplicate. Returns {ok, closed, period} or {ok:false, reason}."""
        from . import billing
        st = _ha_store()
        if st is None:
            return {"ok": False, "reason": "metrics store is disabled"}
        return billing.force_close_current(st, gateway, now=_site_now(gateway))

    @app.post("/api/billing/import")
    def api_billing_import(req: BillingImportReq, gateway: str | None = Depends(_gateway_opt)):
        """Backfill closed billing periods from a Modbus bridge ``/api/tariff/history`` payload
        (same physical aGate). Idempotent — re-importing replaces same-period rows. Returns
        {ok, imported, skipped}."""
        from . import billing
        st = _ha_store()
        if st is None:
            return {"ok": False, "reason": "metrics store is disabled"}
        # The gateway may come in the query or the body; one of them must name it (#379).
        return billing.import_modbus_periods(st, req.periods, _gw_or_404(gateway or req.gateway).id)

    @app.post("/api/billing/import-modbus")
    def api_billing_import_modbus(req: BillingImportModbusReq, gateway: str | None = Depends(_gateway_opt)):
        """One-click: log in to a Modbus bridge, pull its closed periods, and import them.
        ``dry_run`` previews (fetch + count, no write). Idempotent. Returns {ok, imported,
        skipped} — or {ok:false, reason} on a bad URL / auth / network failure."""
        from . import billing
        gw_id = _gw_or_404(gateway or req.gateway).id   # before any fetch (#379)
        st = _ha_store()
        if st is None:
            return {"ok": False, "reason": "metrics store is disabled"}
        url = (req.source_url or get_settings().modbus_bridge_url or "").strip()
        if not url:
            return {"ok": False, "reason": "no Modbus bridge URL — enter one or set MODBUS_BRIDGE_URL"}
        try:
            periods = billing.fetch_modbus_history(url, req.username or "admin", req.password or "admin")
        except Exception as e:  # noqa: BLE001 — surface the fetch/auth error to the UI
            return {"ok": False, "reason": f"could not fetch from {url}: {e}"}
        if req.dry_run:
            return {"ok": True, "dry_run": True, "available": len(periods),
                    "sample": periods[:3]}
        out = billing.import_modbus_periods(st, periods, gw_id)
        out["fetched"] = len(periods)
        return out

    @app.post("/api/gateways/{gw_id}/restart")
    async def api_gateway_restart(gw_id: str):
        """Reconnect one gateway's poller (and its mock emulator) — applies any changed
        host/port/poll settings that only take effect on reconnect."""
        _guard_writes()
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled; gateway roster needs it")
        row = st.gateway(gw_id)
        if row is None:
            raise HTTPException(404, f"no gateway '{gw_id}'")
        await _reconcile_gateway(row)
        return _gw_merged(row)

    def _default_scan_subnet_with_source() -> tuple[str, str]:
        """``(subnet, source)``. Source is shown to the user, because a prefilled subnet
        with no provenance is indistinguishable from a wild guess — and one of these IS a
        wild guess."""
        st = _gw_store()
        hosts = [r.get("host") for r in (st.gateways() if st else [])
                 if r.get("host") and not r.get("is_mock")]
        for h in hosts:
            parts = (h or "").split(".")
            if len(parts) == 4 and all(p.isdigit() for p in parts):
                return f"{parts[0]}.{parts[1]}.{parts[2]}.0/24", "gateway"
        from .ha_supervisor import host_lan_subnets
        nets = host_lan_subnets()
        if nets:
            return ",".join(nets[:2]), "host"
        from franklinwh_direct_connect_api import discover as _disc
        guess = _disc.default_gateway()
        parts = (guess or "").split(".")
        if (len(parts) == 4 and all(p.isdigit() for p in parts)
                and not guess.startswith(("172.30.", "172.17.", "172.18."))):
            return f"{parts[0]}.{parts[1]}.{parts[2]}.0/24", "local"
        return "192.168.0.0/24", "guess"

    @app.get("/api/gateways/scan/default")
    def api_scan_default():
        """What Discover will sweep if you do not change it, and where that came from."""
        subnet, source = _default_scan_subnet_with_source()
        return {"subnet": subnet, "source": source, "label": {
            "gateway": "from a gateway you already have",
            "host": "from the Home Assistant host network",
            "local": "from this machine's network",
            "guess": "a common default — check it matches your network",
        }.get(source, "")}

    def _default_scan_subnet() -> str:
        """A /24 to sweep — a configured gateway's subnet, else the HOST's LAN, else a guess.

        In the Home Assistant add-on the container sits on the Supervisor's internal docker
        network, so the container's own interfaces are the WRONG answer: Discover offered
        172.30.33.0/24 on a live install and could not have found anything there. The
        Supervisor knows the host's real interfaces, so ask it before guessing locally.
        """
        return _default_scan_subnet_with_source()[0]

    @app.post("/api/gateways/scan")
    async def api_gateway_scan(req: GatewayScanReq):
        """Sweep a subnet for Direct Connect listeners and confirm each with a real
        Local-API login (1101/1102). Returns candidates; the UI adds the confirmed ones.

        Ports (#416): blank searches the Direct Connect port setting (9000, where every
        real aGate listens); a port,
        list or range finds emulators. One result per address and port. The Modbus TCP
        Server (aGate :502) is never probed."""
        from franklinwh_direct_connect_api import discover as _disc
        subnet = (req.subnet or _default_scan_subnet()).strip()
        try:
            targets = _disc.expand_targets(subnet)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"bad subnet '{subnet}': {e}")
        spec = (req.ports or "").strip() or str(get_settings().fwh_port)   # 9000 by default
        try:
            ports = _disc.expand_ports(spec)
        except ValueError as e:
            raise HTTPException(400, f"bad ports '{spec}': {e}")
        ports = [p for p in ports if p != _disc.PORT_MODBUS]
        if not ports:
            raise HTTPException(400, "port 502 is the Modbus TCP Server (aGate :502), which "
                                     "search doesn't probe. Give a Direct Connect port.")
        probes = len(targets) * len(ports)
        if probes > 1024:
            raise HTTPException(400, (f"too many probes: {len(targets)} host(s) × {len(ports)} "
                                      f"port(s) = {probes} (at most 1024) — narrow the subnet "
                                      "or the ports"))
        results = await asyncio.to_thread(
            _disc.scan_ports, targets, ports, probe=True, timeout=1.0)
        st = _gw_store()
        # Matched on address AND port. A running mock's port is only in its live host
        # ("127.0.0.1:<port>"), so the registered gateways count as well as the roster.
        existing = set()
        addrs = [(r.get("host"), r.get("port")) for r in (st.gateways() if st else [])]
        addrs += [(g.active_host or g.configured_host, g.port) for g in state.gateways()]
        for host, port in addrs:
            host, port = host or "", int(port or _disc.PORT_SENDMQTT)
            if host.count(":") == 1:          # a host given as "address:port"
                host, _p = host.split(":")
                port = int(_p) if _p.isdigit() else port
            existing.add((host, port))
        cands = []
        for r in results:
            serial = r.serial
            cands.append({
                "host": r.host,
                "port": r.port,
                "confirmed": bool(r.confirmed),
                "serial": serial,
                "already_added": (r.host, r.port) in existing,
                "emulator": _is_emulator(r.port, serial),
            })
        cands.sort(key=lambda c: (not c["confirmed"], c["host"], c["port"]))
        return {"subnet": subnet, "ports": ports, "count": len(cands), "candidates": cands}

    @app.get("/api/gateways/{gw_id}/summary")
    def api_gateway_summary(gw_id: str):
        """One gateway's full summary — the poller's cached last-good copy when warm,
        else an on-demand read of that gateway's host. 404 for an unknown id."""
        gw = state.get_gateway(gw_id)
        if gw is None:
            raise HTTPException(status_code=404, detail=f"unknown gateway {gw_id!r}")
        return _gateway_summary(gw)

    @app.get("/api/site/status")
    def api_site_status():
        """Whole-site aggregation across every registered gateway, from their poller
        caches (no device I/O). Never 500s — cold caches contribute zeros / ok:false.
        ``totals`` sums the power fields over the OK gateways only. ``soc`` is the site's
        SoC weighted by each gateway's battery capacity, or their plain mean when a
        capacity isn't known yet (``soc_weighted`` false) (#358)."""
        from . import system_setup
        gws = state.gateways()      # none registered ⇒ an empty site, never the default (#383)
        keys = ("grid_w", "solar_w", "battery_w", "load_w", "generator_w")
        totals = {k: 0 for k in keys}
        ok_count = 0
        socs: list[tuple[float, float | None]] = []
        st = _gw_store()
        for gw in gws:
            summ = gw.last_summary or {}
            if not summ.get("ok"):
                continue
            ok_count += 1
            power = summ.get("power") or {}
            for k in keys:
                v = power.get(k)
                if isinstance(v, (int, float)):
                    totals[k] += v
            if isinstance(power.get("soc"), (int, float)):
                socs.append((float(power["soc"]), system_setup.cached_capacity_kwh(
                    st, gw.id, gw.active_host or gw.configured_host)))
        weighted = bool(socs) and all(cap for _, cap in socs)
        if weighted:
            soc = round(sum(s * cap for s, cap in socs) / sum(cap for _, cap in socs), 1)
        else:
            soc = round(sum(s for s, _ in socs) / len(socs), 1) if socs else None
        return {"count": len(gws), "ok_count": ok_count, "totals": totals,
                "soc": soc, "soc_weighted": weighted,
                "gateways": [_roster_entry(gw) for gw in gws]}

    @app.get("/api/system")
    def api_system():
        """The System view (#428): every gateway from the poller caches, laid out for the
        shared franklinwh-system-view overlay. No device I/O."""
        import franklinwh_system_view as _sv
        from . import system_view as _svp
        return _sv.build(_svp.payload(get_settings()))

    @app.put("/api/system/customise")
    async def api_system_customise(request: Request):
        """Save the System view's Customise diagram answers (#428). Bridge settings only:
        nothing is sent to an aGate. Replaces the saved answers; empty means Automatic."""
        import franklinwh_system_view as _sv
        from . import system_view as _svp
        try:
            values = _sv.customise.clean(await request.json(), _svp.raw_payload(get_settings()))
        except ValueError as e:
            raise HTTPException(400, str(e))
        _svp.save(values)
        return {"ok": True, "saved": values}

    def _read(fn, gateway: str | None = None):
        host = _gw_host(gateway)
        try:
            return fn(get_settings(), host=host)
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))

    @app.get("/api/power")
    def api_power(gateway: str = Depends(_gateway_q)):
        return _read(client.power, gateway)

    @app.get("/api/der-comms")
    def api_der_comms(gateway: str = Depends(_gateway_q)):
        return _read(client.der_comms, gateway)

    @app.get("/api/firmware")
    def api_firmware(gateway: str = Depends(_gateway_q)):
        return _read(client.firmware, gateway)

    # -- cloud-aligned facade -------------------------------------------------
    # JSON that matches the franklinwh-cloud client's response shapes 1:1, so FWHAI
    # can call the bridge first and fall back to the Cloud API. Pure translation of
    # local cmdTypes (1301 power_flow, 1409 smart_circuits) via cloud_compat.
    from . import circuits as circuits_mod, cloud_compat

    @app.get("/api/cloud/stats")
    def api_cloud_stats(gateway: str = Depends(_gateway_q)):
        """Cloud ``Stats`` shape ({current, totals, is_stale}) from local power_flow
        (+ smart_circuits for switch states) in one aGate session. 502 on device error."""
        return _read(client.cloud_stats, gateway)

    @app.get("/api/cloud/smart-circuits")
    def api_cloud_smart_circuits(gateway: str = Depends(_gateway_q)):
        """Cloud ``get_smart_circuits`` shape: {"1": {...}, "2": {...}, "3": {...}}."""
        host = _gw_host(gateway)
        try:
            payload = client.read(get_settings(), "smart_circuits", host=host)
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))
        return cloud_compat.smart_circuits_map(payload)

    @app.get("/api/cloud/smart-circuits/info")
    def api_cloud_smart_circuits_info(gateway: str = Depends(_gateway_q)):
        """Raw local smart_circuits payload — mirrors cloud ``get_smart_circuits_info``."""
        host = _gw_host(gateway)
        try:
            return client.read(get_settings(), "smart_circuits", host=host)
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))

    # ── generator (FEAT-GENERATOR) ───────────────────────────────────────────
    _NO_GATEWAY_YET = {"available": False, "enabled": False,
                       "reason": "No gateway is set up yet."}

    @app.get("/api/generator")
    def api_generator(gateway: str = Depends(_gateway_q)):
        """Generator config + run state (1901).

        ``installed`` is evidence-based — the gateway returns the 1901 block whether
        or not a generator exists, exactly as it does for smart circuits.

        No gateway set up yet is an answer, not an upstream failure (#94): 200 with
        ``available: false``. 502 stays for a gateway that was asked and did not answer.
        """
        host = _gw_host(gateway)
        if not host:
            return _NO_GATEWAY_YET
        try:
            return {"available": True, **client.generator(get_settings(), host=host)}
        except TransportError as e:
            # An empty answer is an answer (franklinwh-direct-connect-api 0.10.2+ raises
            # EmptyReply for "result 0, no data"): no generator data, not an unreachable
            # aGate. The library's Emulator answers 1901 that way; the reference aGate
            # answers it with full data (read-only, 2026-12-06).
            if type(e).__name__ == "EmptyReply":
                return {"available": False, "enabled": False,
                        "reason": "The aGate answered without generator data."}
            raise HTTPException(status_code=502, detail=str(e))
        except (OSError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))

    @app.get("/api/generator/raw")
    def api_generator_raw(gateway: str = Depends(_gateway_q)):
        """Raw 1901 payload, including fields the view-model deliberately omits."""
        host = _gw_host(gateway)
        if not host:
            return _NO_GATEWAY_YET
        try:
            return client.read(get_settings(), "generator", host=host)
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))

    @app.post("/api/generator/mode")
    def api_generator_mode(req: GeneratorModeReq, gateway: str = Depends(_gateway_q)):
        """Refused, writes nothing (#237).

        This used to write ``manuSw``, which franklinwh-cloud's captures show acts as a
        manual start/stop command, not the mode. The real mode field (``mode``) has
        unconfirmed values. Until both are confirmed on generator hardware, no write.
        """
        raise HTTPException(
            status_code=409,
            detail="Generator mode is not available: the field that sets it is not yet "
                   "confirmed on generator hardware (#237). Use the FranklinWH app.")

    @app.put("/api/circuits/{circuit}/schedule")
    def api_circuit_schedule(circuit: int, req: CircuitScheduleReq,
                             gateway: str = Depends(_gateway_q)):
        """Attempt a circuit schedule write — 1409 full-block RMW, read-back verified.

        ⚠️ The gateway **silently discards** these on the observed firmware: live-tested
        2026-09-14 (circuit 2, three payload shapes) — ``result: 0``, nothing changed,
        while an on/off write on the same command worked moments later. The response
        carries ``discarded: true`` for that case; ``ok`` is never true unless a re-read
        agrees. Retained for firmwares that may honour it, and because it is provably
        harmless — the full block is echoed and the gateway was byte-identical after.

        Up to two windows, HH:MM. Rejects an end at or before its start and any overlap
        between enabled windows — the firmware accepts both happily.
        """
        _guard_writes()
        host = _gw_host(gateway)
        today = _site_now(gateway).strftime("%Y-%m-%d")      # the aGate's day, not ours
        try:
            return _outcome(client.set_circuit_schedule(
                get_settings(), circuit,
                [w.model_dump() for w in req.windows], today, host=host))
        except ValueError as e:          # includes circuits.ScheduleError
            raise HTTPException(status_code=422, detail=str(e))
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))

    @app.post("/api/raw")
    def api_raw(req: RawCmdReq, gateway: str = Depends(_gateway_q)):
        """Send one arbitrary cmdType and return the request + raw response verbatim.

        A protocol console for the gateway's owner. Reads (``opt:0``) need nothing.
        Writes need ALLOW_WRITES **and** an explicit ``confirm`` — a raw console is
        exactly where a mistyped ``opt`` becomes a reboot.
        """
        from franklinwh_direct_connect_api import catalog as _cat
        host = _gw_host(gateway)
        # "Not opt:0" is NOT the same as "write": 1725 READS with opt:1, and treating
        # that as a write blocked a legitimate read. Compare against the command's
        # documented read payload instead.
        read_opt = _cat.read_payload(req.cmd).get("opt")
        effective = _cat.read_payload(req.cmd) if req.data is None else req.data
        is_write = effective.get("opt") != read_opt
        if is_write:
            _guard_writes()
            if not req.confirm:
                raise HTTPException(
                    status_code=428,
                    detail=(f"cmdType {req.cmd} reads with opt={read_opt}; "
                            f"opt={req.data.get('opt')} is therefore a WRITE. "
                            f"Re-send with confirm=true. "
                            + (client.DANGEROUS_WRITES.get(req.cmd) or "")).strip())
        try:
            return client.raw_command(get_settings(), req.cmd, req.data, host=host)
        except (OSError, TransportError, TimeoutError) as e:
            # A closed connection is the gateway's way of rejecting an out-of-band
            # cmdType — report it as data, not as a bridge failure.
            raise HTTPException(status_code=502, detail=f"{type(e).__name__}: {e}")

    @app.get("/api/raw/catalog")
    def api_raw_catalog():
        """Known cmdTypes for the console's autocomplete: code, name, description."""
        from franklinwh_direct_connect_api import catalog
        return {
            "commands": [
                {"cmd": code, "name": i.name, "description": i.description,
                 "response_cmd": i.response,
                 # The payload a READ actually needs. 1725 answers ONLY opt:1;
                 # opt:0 draws no reply and the console just hangs.
                 "read_payload": catalog.read_payload(code),
                 "dangerous_write": client.DANGEROUS_WRITES.get(code)}
                for code, i in sorted(catalog.CATALOG.items())
            ],
            "writes": {k: v for k, v in catalog.WRITES.items()},
            "discarded": {k: v["cmd"] for k, v in catalog.DISCARDED_WRITES.items()},
        }

    @app.get("/api/firmware/all")
    def api_firmware_all(gateway: str = Depends(_gateway_q)):
        """Gateway firmware plus per-battery firmware and serials.

        ``/api/firmware`` returns the flat 1101 manifest and is left alone — its shape
        is already consumed elsewhere. This adds the per-device half (1833), which the
        manifest cannot express: its arrays carry one entry per aPower but nothing says
        which battery each belongs to, and it omits ibg_iot / ibg_local / pe_ver.
        """
        host = _gw_host(gateway)
        try:
            return client.firmware_all(get_settings(), host=host)
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))

    # ── Home Assistant instances (multi-HA) ──────────────────────────────────
    def _ha_store():
        st = db.get_store(get_settings())
        if st is None:
            raise HTTPException(status_code=503,
                                detail="metrics store is disabled; HA instances need it")
        return st

    @app.get("/api/ha/instances")
    def api_ha_instances():
        """Configured HA instances. Tokens are never returned — only whether set."""
        return {"instances": [ha_instances.redact(r) for r in _ha_store().ha_instances()]}

    @app.post("/api/ha/instances", status_code=201)
    def api_ha_instance_create(req: HaInstanceCreate):
        _guard_writes()
        import uuid
        st = _ha_store()
        had = notify.has_target(get_settings())
        row = st.create_ha_instance(
            ha_id=uuid.uuid4().hex[:12], name=req.name, base_url=req.base_url,
            token=req.token, is_default=req.is_default, enabled=req.enabled)
        from . import actionable
        actionable.sync_instances(st)          # its tap listener starts now, not at a restart
        notify.push_follows_target(get_settings(), had)
        return ha_instances.redact(row)

    @app.patch("/api/ha/instances/{ha_id}")
    def api_ha_instance_update(ha_id: str, req: HaInstanceUpdate):
        _guard_writes()
        st = _ha_store()
        if st.ha_instance(ha_id) is None:
            raise HTTPException(status_code=404, detail=f"no HA instance '{ha_id}'")
        had = notify.has_target(get_settings())
        row = st.update_ha_instance(ha_id, **req.model_dump(exclude_unset=True))
        from . import actionable
        actionable.sync_instances(st)          # new URL/token signs in again; off stops listening
        notify.push_follows_target(get_settings(), had)
        return ha_instances.redact(row)

    @app.delete("/api/ha/instances/{ha_id}")
    def api_ha_instance_delete(ha_id: str):
        _guard_writes()
        st = _ha_store()
        had = notify.has_target(get_settings())
        if not st.delete_ha_instance(ha_id):
            raise HTTPException(status_code=404, detail=f"no HA instance '{ha_id}'")
        from . import actionable
        actionable.sync_instances(st)          # its tap listener closes
        notify.push_follows_target(get_settings(), had)
        return {"deleted": ha_id}

    @app.post("/api/ha/test")
    def api_ha_test(req: HaTestReq):
        """Probe a connection. Returns the outcome rather than raising."""
        token = req.token
        if not token and req.ha_id:
            stored = _ha_store().ha_instance(req.ha_id)
            token = (stored or {}).get("token")
        return ha_instances.probe(req.base_url, token)

    @app.get("/api/ha/entities")
    def api_ha_entities(instance: str | None = Query(None),
                        domain: str | None = Query(None),
                        search: str | None = Query(None),
                        topic: str | None = Query(None),
                        exposed: bool | None = Query(None),
                        limit: int = Query(200, ge=1, le=1000)):
        """Browse entities across the configured instances, with the same filters
        the Modbus Bridge's HA Entities tab offers: instance, domain, comma-OR
        search, topic preset, and exposed-only.

        The domain list and the totals (entities / exposed / instances) reflect the
        whole instance set, not the filtered page, so the dropdown does not shrink as
        you filter. One unreachable instance reports its error alongside the rest.
        """
        st = _ha_store()
        out = ha_instances.entities(st, instance_id=instance, domain=domain,
                                    search=search, topic=topic, exposed=exposed,
                                    exposed_ids=st.ha_exposed_ids(), limit=limit)
        out["instances"] = len(st.ha_instances())
        return out

    @app.post("/api/ha/entities/expose")
    def api_ha_expose(req: HaExposeReq):
        """Mark one entity visible/exposed (the checkbox in the browser)."""
        _guard_writes()
        _ha_store().set_ha_exposed(req.instance_id, req.entity_id, req.exposed)
        return {"instance_id": req.instance_id, "entity_id": req.entity_id,
                "exposed": req.exposed}

    @app.get("/api/ha/notify-targets")
    def api_ha_notify_targets(instance: str | None = Query(None)):
        from franklinwh_ha_notify import friendly

        from . import notify_engine
        """``notify.*`` services, optionally for one instance — these are services, not
        entities, so they never appear in an entity list.

        Each target carries what is needed to tell NEAR-DUPLICATES apart. Home Assistant
        re-registers a companion app as ``notify.pixel_tablet_2`` beside the original and
        gives no hint which one is live; the only evidence is the matching entity's
        ``last_updated``, so it is fetched and reported rather than left for the user to
        find in a 3800-entity browser. ``duplicate_of`` names the target it shadows.
        """
        st = _ha_store()
        out, errors = [], {}
        for inst in st.ha_instances():
            if not inst.get("enabled"):
                continue
            if instance and inst["id"] != instance:
                continue
            try:
                services = ha_instances.notify_targets(inst["base_url"], inst.get("token"))
            except Exception as e:                               # noqa: BLE001
                errors[inst["id"]] = f"{type(e).__name__}: {e}"
                continue
            # The entity side, when there is one. Best-effort: a target with no matching
            # entity is still a usable target, it just has no last-seen to show.
            meta: dict[str, dict] = {}
            try:
                for s in ha_instances.states(inst["base_url"], inst.get("token")):
                    eid = s.get("entity_id", "")
                    if eid.startswith("notify."):
                        meta[eid] = {
                            "name": (s.get("attributes") or {}).get("friendly_name") or "",
                            "last_updated": s.get("last_updated") or s.get("last_changed"),
                            "state": s.get("state"),
                        }
            except Exception:                                    # noqa: BLE001 — metadata only
                meta = {}
            bases: dict[str, str] = {}
            for target in services:
                m = meta.get(target, {})
                # "pixel_tablet_2" shadows "pixel_tablet" — only when the original exists.
                base = re.sub(r"_\d+$", "", target)
                dup = base if (base != target and base in services) else None
                bases.setdefault(base, target)
                # #281: the friendly name HA gives the device behind the service, else
                # one made from the service id; and its kind, for the icon.
                friendly_name = m.get("name") or friendly(target.removeprefix("notify."))
                out.append({"instance_id": inst["id"], "instance": inst["name"],
                            "service": target, "name": m.get("name") or "",
                            "friendly_name": friendly_name,
                            "kind": notify_engine.kind_of(target, friendly_name),
                            "last_updated": m.get("last_updated"),
                            "duplicate_of": dup})
        return {"targets": out, "errors": errors}

    @app.get("/api/ha/notify-devices")
    def api_notify_devices():
        """Named notification targets, each independently enabled.

        ``master_enabled`` is the global switch (``ha_notify``): a device can be on
        while notifications as a whole are off, so both are reported.
        """
        st = _ha_store()
        by_id = {i["id"]: i for i in st.ha_instances()}
        return {
            "master_enabled": bool(get_settings().ha_notify),
            # A device can be ON while the instance carrying it is OFF, which delivers
            # nothing — so the two are reported separately rather than merged into one
            # "enabled" that cannot explain the silence.
            "devices": [{**d, "enabled": bool(d["enabled"]),
                         "instance": (by_id.get(d["instance_id"]) or {}).get(
                             "name", "(missing instance)"),
                         "instance_missing": d["instance_id"] not in by_id,
                         "instance_disabled": not (by_id.get(d["instance_id"]) or {}).get(
                             "enabled", 1)}
                        for d in st.notify_devices()],
        }

    @app.post("/api/ha/notify-devices", status_code=201)
    def api_notify_device_create(req: NotifyDeviceCreate):
        _guard_writes()
        import uuid
        st = _ha_store()
        if st.ha_instance(req.instance_id) is None:
            raise HTTPException(status_code=422,
                                detail=f"no HA instance '{req.instance_id}'")
        from . import notify_engine
        _check_device_account(st, req.user_id)
        return st.create_notify_device(
            dev_id=uuid.uuid4().hex[:12], alias=req.alias,
            instance_id=req.instance_id, service=req.service, enabled=req.enabled,
            kind=req.kind or notify_engine.kind_of(req.service, req.alias), user_id=req.user_id)

    def _check_device_account(st, user_id: str | None) -> None:
        """A device's account (#763) is one of this bridge's sign-in accounts; an API
        token account has no phone. "" or None: no account."""
        if not user_id:
            return
        from . import auth
        u = next((x for x in auth.users(st) if str(x["id"]) == str(user_id)), None)
        if u is None or u["role"] == "api":
            raise HTTPException(status_code=422, detail=f"no sign-in account '{user_id}'")

    @app.patch("/api/ha/notify-devices/{dev_id}")
    def api_notify_device_update(dev_id: str, req: NotifyDeviceUpdate):
        """Also the per-device on/off — disabling must not require deleting, or a
        week's pause costs the configuration."""
        _guard_writes()
        st = _ha_store()
        if st.notify_device(dev_id) is None:
            raise HTTPException(status_code=404, detail=f"no device '{dev_id}'")
        _check_device_account(st, req.user_id)
        return st.update_notify_device(dev_id, **req.model_dump(exclude_unset=True))

    @app.delete("/api/ha/notify-devices/{dev_id}")
    def api_notify_device_delete(dev_id: str):
        _guard_writes()
        if not _ha_store().delete_notify_device(dev_id):
            raise HTTPException(status_code=404, detail=f"no device '{dev_id}'")
        return {"deleted": dev_id}

    @app.post("/api/ha/notify-devices/test")
    def api_notify_device_test(req: NotifyTestReq):
        """Send a test notification — to a saved device, or to an unsaved
        instance+service so it can be confirmed before saving."""
        st = _ha_store()
        instance_id, service = req.instance_id, req.service
        if req.device_id:
            dev = st.notify_device(req.device_id)
            if dev is None:
                raise HTTPException(status_code=404, detail=f"no device '{req.device_id}'")
            instance_id, service = dev["instance_id"], dev["service"]
        if not instance_id or not service:
            raise HTTPException(status_code=422,
                                detail="need device_id, or instance_id + service")
        inst = st.ha_instance(instance_id)
        if inst is None:
            raise HTTPException(status_code=422, detail=f"no HA instance '{instance_id}'")
        return ha_instances.send_notification(
            inst["base_url"], inst.get("token"), service, req.title, req.message)

    @app.post("/api/ha/notify-devices/test-buttons")
    async def api_notify_device_test_buttons(req: NotifyTestReq):
        """Send a Yes / No test to one saved device (#374). The answer comes back over
        Home Assistant's WebSocket; read it with GET …/test-buttons/{request_id}."""
        from . import actionable, notify_buttons
        from franklinwh_ha_notify import Target
        n = actionable.notifier()
        if n is None:
            raise HTTPException(503, "notifications with buttons are not running")
        st = _ha_store()
        dev = st.notify_device(req.device_id or "")
        if dev is None:
            raise HTTPException(404, f"no device '{req.device_id}'")
        from . import notify_checks
        t = Target(dev["instance_id"], dev["service"].removeprefix("notify."), dev["alias"])
        if not t.buttons:
            return {"ok": False, "error": "this target cannot show buttons (only mobile_app_* can)"}
        from . import notify_links
        buttons = notify_buttons.yes_no()
        r = await n.ask(notify_buttons.TEST, [t],
                        notify_links.with_link(buttons, notify_buttons.TEST),
                        ttl_s=notify_buttons.TEST_TTL_S,
                        **notify_links.url_kw(notify_buttons.TEST, buttons=buttons))
        if r is None:
            # Kept for the Notifications check (#464), as is each outcome below.
            await asyncio.to_thread(notify_checks.record_test, st, ok=False,
                                    result="not sent", device=dev["alias"])
            return {"ok": False, "error": "not delivered (see the notification record)"}
        await asyncio.to_thread(notify_checks.record_test, st, ok=None,
                                result="sent, waiting for a tap", device=dev["alias"],
                                request_id=r.id)
        return {"ok": True, "request_id": r.id, "ttl_s": notify_buttons.TEST_TTL_S}

    @app.get("/api/ha/notify-devices/test-buttons/{request_id}")
    def api_notify_device_test_buttons_answer(request_id: str):
        """The tapped answer to a test, or none yet; ``expired`` once it can't come."""
        from . import actionable
        n = actionable.notifier()
        r = n.requests.get(request_id) if n else None
        if r is None:
            raise HTTPException(404, "no such test")
        expired = r.answer is None and time.time() >= r.expires_at
        if expired:
            from . import notify_checks
            notify_checks.test_expired(_ha_store(), request_id)
        return {"answer": r.answer.verb if r.answer else None, "expired": expired}

    # ── Notifications check and Test critical alert (#464) ─────────────────────
    @app.get("/api/notify/checks")
    def api_notify_checks():
        """Can a critical alert reach Home Assistant and the phones? One line per check:
        pass / fail / unset (not set up), with its fix. Never returns a token."""
        from . import notify_checks
        return notify_checks.checks(_ha_store(), get_settings())

    @app.post("/api/notify/test-alert")
    async def api_notify_test_alert():
        """Run a critical alert's path without an alert record: the Home Assistant
        persistent notification, then Acknowledge to the devices that Critical alerts
        Send to. The tap is read with GET /api/notify/test-alert/{request_id}. Each step's
        result is returned; nothing is raised in the alerts table, so no alert window."""
        from . import actionable, notify_buttons, notify_engine
        st = _ha_store()
        title = "FranklinWH test alert"
        message = ("Test critical alert from Settings → Notifications. Nothing is wrong. "
                   "Tap Acknowledge to finish the test.")
        notifier = Notifier(get_settings())
        tgt = notifier.target_info()
        err = await asyncio.to_thread(
            notifier.call_service, "persistent_notification", "create",
            {"notification_id": notify_buttons.TEST_ALERT_NID, "title": title,
             "message": message})
        where = {"instance": tgt["name"], "supervisor": "this add-on's Home Assistant",
                 "environment": "HA_URL"}.get(tgt["source"], "")
        steps = [{"id": "ha", "label": "Home Assistant notification created",
                  "status": ("unset" if err.startswith("skipped:") else "fail") if err else "pass",
                  "detail": err.removeprefix("skipped: ") if err else f"in {where}"}]
        n = actionable.notifier()
        ids = notify_engine.send_to_ids(st, "alert")
        targets = actionable.targets(st, ids, audio=False)
        phones = [t for t in targets if t.buttons]
        req = None
        if n is None:
            steps.append({"id": "devices", "label": "Sent to devices", "status": "fail",
                          "detail": "notifications with buttons are not running"})
        elif not phones:
            steps.append({"id": "devices", "label": "Sent to devices", "status": "unset",
                          "detail": (f"none of the {len(targets)} device(s) can show buttons "
                                     "(only mobile_app_* phones)") if targets
                          else "no enabled device"})
        else:
            started = time.time() - 1
            from . import notify_links
            buttons = [notify_buttons.Button(notify_buttons.ACK, "Acknowledge")]
            req = await n.ask(notify_buttons.TEST_ALERT, targets,
                              notify_links.with_link(buttons, notify_buttons.TEST_ALERT),
                              ttl_s=notify_buttons.TEST_ALERT_TTL_S, title=title, message=message,
                              **notify_links.url_kw(notify_buttons.TEST_ALERT, buttons=buttons))
            row = next((r for r in await asyncio.to_thread(n.ledger.recent, 20)
                        if r.get("event") == notify_buttons.TEST_ALERT and r["ts"] >= started), {})
            errs = [d.get("error") for d in (row.get("detail") or [])
                    if isinstance(d, dict) and d.get("error")]
            if not n.enabled():
                detail = "Push notifications are off"
            elif row.get("total") is not None:
                detail = (f"to {row.get('delivered') or 0} of {row['total']} device(s)"
                          + (f"; {errs[0]}" if errs else ""))
            else:
                detail = "sent" if req is not None else "not delivered (see Recent notifications)"
            steps.append({"id": "devices", "label": "Sent to devices",
                          "status": "pass" if req is not None else "fail", "detail": detail})
        steps.append({"id": "ack", "label": "Acknowledge tapped",
                      "status": "waiting" if req is not None else "skipped",
                      "detail": "tap Acknowledge on a phone" if req is not None
                      else "nothing was sent to tap"})
        return {"steps": steps, "request_id": req.id if req is not None else None,
                "ttl_s": notify_buttons.TEST_ALERT_TTL_S}

    @app.get("/api/notify/test-alert/{request_id}")
    def api_notify_test_alert_answer(request_id: str):
        """Whether Acknowledge was tapped on the test alert; ``expired`` once it can't be."""
        from . import actionable, notify_buttons
        n = actionable.notifier()
        r = n.requests.get(request_id) if n else None
        if r is None or r.event != notify_buttons.TEST_ALERT:
            raise HTTPException(404, "no such test")
        return {"answer": r.answer.verb if r.answer else None,
                "expired": r.answer is None and time.time() >= r.expires_at}

    @app.post("/api/ha/notify-devices/broadcast")
    def api_notify_broadcast(req: NotifyBroadcastReq):
        """Send one notification to many devices — all enabled devices, or an
        explicit device_ids list. Sending is not a device write, so (like the
        per-device test) it is not gated by allow_writes; the result IS the answer.
        It goes through the one Notifier: the Push notifications switch applies (#171)
        and the send is recorded."""
        from . import actionable, notify_engine  # noqa: F401 — registers the event
        st = _ha_store()
        res = actionable.send(st, "broadcast", device_ids=req.device_ids,
                              title=req.title, message=req.message)
        if res is None:
            raise HTTPException(status_code=503, detail="notifications have not started")
        if not res.total and not actionable.notifier().enabled():
            return {"sent": 0, "total": 0, "results": [],
                    "detail": "Push notifications are off"}
        by_key = {f"{d['instance_id']}::{d['service'].removeprefix('notify.')}": d
                  for d in st.notify_devices()}
        results = [{"device_id": (by_key.get(x.target) or {}).get("id"),
                    "alias": (by_key.get(x.target) or {}).get("alias"),
                    "ok": x.ok, **({"error": x.error} if x.error else {})}
                   for x in res.deliveries]
        return {"sent": res.delivered, "total": res.total, "results": results}

    # ── notification trigger engine (FEAT-NOTIFY) ─────────────────────────────
    @app.get("/api/notify/triggers")
    def api_notify_triggers():
        """The configurable auto-notification triggers + per-event delivery stats."""
        from . import notify_engine
        st = _ha_store()
        return {"config": notify_engine.config(st),
                "stats": notify_engine.stats_by_trigger(st.notify_stats() if st else [])}

    @app.put("/api/notify/triggers")
    def api_notify_triggers_put(req: NotifyTriggersBody):
        from . import notify_engine
        st = _ha_store()
        try:
            cfg = notify_engine.set_config(st, req.model_dump(exclude_none=True))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        return {"config": cfg}

    @app.get("/api/notify/log")
    def api_notify_log(limit: int = Query(100, ge=1, le=500), event: str | None = Query(None)):
        from . import notify_engine
        st = _ha_store()
        # Each event's label, as Settings → Notifications names it, so Logs shows it without
        # reading the trigger settings, which a Logs-only role can't (#1104).
        labels = {k: v.get("label") or k
                  for k, v in (notify_engine.config(st).get("triggers") or {}).items()}
        return {"events": (st.notify_log(limit=limit, event=event) if st else []),
                "labels": labels}

    @app.get("/api/notify/recent")
    def api_notify_recent(hours: int = Query(24, ge=1, le=168)):
        """The Open alerts dialog's Recent notifications (owner 2026-12-05): the sends of
        the last ``hours`` from the delivery log, newest first, one row per send. Read-only;
        not counted in the alerts badge."""
        st = _ha_store()
        since = time.time() - hours * 3600
        return {"hours": hours, "sends": (st.notify_recent(since) if st else [])}

    @app.get("/api/cloud/messages")
    def api_cloud_messages(gateway: str | None = Query(None),
                           limit: int = Query(200, ge=1, le=500)):
        """Logs → FranklinWH app messages (#1047): the app's messages the cloud watcher has
        stored, newest first, times on the aGate's clock, and the gateway's Storm Hedge
        state (None = not read)."""
        from . import cloud_messages
        st = _ha_store()
        gw = state.get_gateway(gateway) if gateway else None
        return {"messages": cloud_messages.for_view(st.cloud_messages(gateway, limit=limit)
                                                    if st else []),
                "storm_active": cloud_messages.storm_now(gw),
                "cloud": bool(get_settings().fwh_cloud_email
                              and get_settings().fwh_cloud_password)}

    @app.post("/api/notify/triggers/test")
    def api_notify_triggers_test(req: NotifyTriggersTestReq | None = None):
        """Fire a test notification through the engine (delivered + logged like a real one),
        to the chosen devices or every enabled one (#281). The answer says how many it
        went to and, when none, why: never a bare "sent to 0"."""
        from . import actionable, notify_engine
        st = _ha_store()
        if st is None:
            raise HTTPException(status_code=503, detail="metrics store is off")
        ids = req.device_ids if req else None
        total = len(actionable.targets(st, ids))
        if not total:
            return {"ok": False, "sent": 0, "total": 0,
                    "detail": "No device chosen" if ids is not None else "No devices are on"}
        sent = notify_engine.fire(st, "test", device_ids=ids)
        if not sent and not actionable.notifier().enabled():
            return {"ok": False, "sent": 0, "total": total, "detail": "Push notifications are off"}
        return {"ok": bool(sent), "sent": sent, "total": total}

    # ── scheduler ────────────────────────────────────────────────────────────
    # -- first-run setup wizard ----------------------------------------------
    def _wizard_inputs(gateway: str | None):
        from . import system_setup
        s = get_settings()
        st = db.get_store(s)
        try:
            values = system_setup.values(st, s, gateway, _gw_host(gateway))
        except Exception:  # noqa: BLE001 — an unreadable gateway must not break the wizard
            values = {}
        return {
            "gateways": list(get_gateways() or []),
            "profile_values": values,
            "ha_configured": bool(st and st.ha_instances()),
            "notifications_configured": bool(st and st.notify_devices()),
            "tariff_configured": bool(st and st.tariffs()),
            # How many aPowers are actually reporting, so the declared count can be
            # compared with reality rather than taken on trust.
            "apowers_found": _apowers_reporting(gateway),
            # Each gateway's OWN offset, so the timezone step can say which of them
            # disagree with the site instead of assuming they all match.
            "gateway_offsets": _gateway_offsets(),
            "real_gateway_ids": [g.id for g in (get_gateways() or [])
                                 if not getattr(g, "is_mock", False)],
            "gateway_location": _gateway_location(),
        }

    _loc_cache: dict[str, tuple[float, dict]] = {}

    def _gateway_location() -> dict | None:
        """The location the first REAL gateway reports (1201), for the Setup step (#263).

        Cached for 10 minutes: it changes only when an installer edits it, and Settings →
        Setup must not add a gateway round trip on every load. None when unreadable."""
        gw = next((g for g in (get_gateways() or []) if not getattr(g, "is_mock", False)), None)
        host = gw and (getattr(gw, "active_host", None) or getattr(gw, "configured_host", None))
        if not host:
            return None
        hit = _loc_cache.get(host)
        if hit and hit[0] > time.time():
            return hit[1]
        try:
            tl = client.read(get_settings(), "time_location", host=host) or {}
        except (OSError, TransportError, TimeoutError, ValueError):
            return None
        lat = tl.get("laitude", tl.get("latitude"))   # FranklinWH's spelling first
        loc = {"latitude": lat, "longitude": tl.get("longitude"),
               "postcode": tl.get("postcode") or None, "dst": tl.get("DST")}
        _loc_cache[host] = (time.time() + 600, loc)
        return loc

    def _gateway_offsets() -> dict[str, int]:
        """gateway id -> the UTC offset that gateway's clock reports (minutes).

        Gateways that cannot be read are simply absent: "did not answer" must not look
        like "disagrees".
        """
        from . import site_time
        s = get_settings()
        out: dict[str, int] = {}
        for gw in (get_gateways() or []):
            host = getattr(gw, "active_host", None) or getattr(gw, "configured_host", None)
            if not host:
                continue
            off = site_time.offset_minutes(s, host)
            if off is not None:
                out[getattr(gw, "id", "")] = off
        return out

    def _apowers_reporting(gateway: str | None) -> int | None:
        """aPower units the gateway reports, or None when it could not be asked."""
        try:
            if not gateway:
                return None
            n = getattr(_gw_or_404(gateway), "apower_count", None)
            return int(n) if n is not None else None
        except Exception:  # noqa: BLE001 — unknown is a valid answer here
            return None

    @app.get("/api/setup")
    def api_setup(request: Request, gateway: str | None = Depends(_gateway_opt)):
        """Where setup stands — every step, whether it is already satisfied, and whether to
        prompt. Safe to call repeatedly; re-running the wizard is always allowed."""
        st = db.get_store(get_settings())
        out = setup_wizard.summary(st, **_wizard_inputs(gateway))
        out["tasks"] = setup_wizard.tasks(**_hub_facts(st))
        # A custom role without the Settings tab can't set anything up: don't offer it.
        p = getattr(request.state, "principal", None)
        if p and p["role"] not in auth.ROLES and st is not None:
            r = auth.custom_role(st, p["role"])
            if not r or "settings" not in r["tabs"]:
                out["should_prompt"] = False
        return out

    def _hub_facts(st) -> dict:
        """What is already set up, for the setup list. Each read is guarded: one store
        problem must not hide the whole list."""
        from . import constants, hems_setup
        s = get_settings()

        def ok(fn):
            try:
                return bool(fn())
            except Exception:  # noqa: BLE001
                return False
        return {
            "cloud": bool(s.fwh_cloud_email),
            "mqtt": bool(s.mqtt_enabled),
            "home_assistant": ok(lambda: st.ha_instances()),
            "billing": ok(lambda: st.tariffs()),
            "default_mode": ok(lambda: constants.mode_chosen(st)),
            "automation": ok(lambda: st.schedules()),
            "notifications": ok(lambda: st.notify_devices()),
            "security": ok(lambda: security.enabled(st)),
            "accounts": ok(lambda: len(auth.users(st)) > 1 or auth.tokens(st)),
            "hems": ok(lambda: hems_setup.configured(st)),
        }

    @app.post("/api/setup/state")
    def api_setup_state(req: SetupStateReq):
        """Record that the wizard was completed or declined. Never blocks anything —
        'skipped' only stops the prompt, it does not disable a feature."""
        st = db.get_store(get_settings())
        try:
            value = setup_wizard.set_state(st, req.state)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        _audit("setup_wizard", detail=f"state={value}", result=value, ok=True)
        return {"state": value}

    @app.post("/api/setup/expected")
    def api_setup_expected(req: SetupExpectedReq):
        """Record how many aGates and aPowers the owner says they have. Both default to 1."""
        st = db.get_store(get_settings())
        try:
            vals = setup_wizard.set_expected(st, agates=req.agates, apowers=req.apowers)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        _audit("setup_expected", detail=f"agates={vals['agates']} apowers={vals['apowers']}",
               result=vals, ok=True)
        return vals

    @app.get("/api/setup/timezone")
    def api_setup_timezone_get():
        """The site timezone, and what each gateway's own clock reports."""
        st = db.get_store(get_settings())
        name = setup_wizard.site_timezone(st)
        return {"timezone": name,
                "offset_minutes": setup_wizard.tz_offset_minutes(name) if name else None,
                "gateway_offsets": _gateway_offsets()}

    @app.post("/api/setup/timezone")
    async def api_setup_timezone(req: SetupTimezoneReq):
        """Set the site timezone — one zone for the whole site.

        Mock gateways are restarted onto it, because the bridge owns their clock: a mock
        site whose gateways disagree about the hour is not a site. Real gateways are not
        touched — there is no verified write for the aGate's clock, so a mismatch is
        reported by the wizard's timezone step rather than silently 'fixed'.
        """
        _guard_writes()
        st = db.get_store(get_settings())
        try:
            name = setup_wizard.set_site_timezone(st, req.timezone)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        site_time.reset_cache()      # offsets were cached against the old zone
        restarted = await _restart_mocks_on_site_timezone()
        _audit("setup_timezone", detail=f"timezone={name}", result=name, ok=True)
        return {"timezone": name,
                "offset_minutes": setup_wizard.tz_offset_minutes(name),
                "mocks_restarted": restarted}

    async def _restart_mocks_on_site_timezone() -> int:
        """Put every mock gateway on the site's clock. Returns how many were restarted."""
        stg = _gw_store()
        if stg is None:
            return 0
        n = 0
        for row in stg.gateways():
            if row.get("is_mock") and row.get("enabled"):
                await _reconcile_gateway(row)
                n += 1
        return n

    @app.post("/api/setup/cloud")
    def api_setup_cloud(req: SetupCloudReq):
        """Check FranklinWH app credentials by signing in, and store them only if that works.

        Optional throughout: everything the bridge reads from the aGate works without an
        account. What an account adds is the writes the local channel physically cannot do
        — the reserve SoC among them — and the cloud's view of a VPP dispatch.
        """
        _guard_writes()
        from . import cloud_status
        typed = _known_serial(req.gateway) if (req.gateway or "").strip() else None   # before any sign-in
        res = cloud_status.verify_credentials(req.email, req.password, typed)
        if res.get("ok") and res.get("gateway") and not typed:
            # The account's only aGate: it must still be one of ours, never just accepted (#379).
            try:
                _known_serial(res["gateway"])
            except HTTPException as e:
                res = {**res, "ok": False, "detail": e.detail}
        if res.get("ok") and req.save:
            save_override("fwh_cloud_email", req.email)
            save_override("fwh_cloud_password", req.password)
            # The serial the check settled on: the one typed, or the account's only aGate.
            # Never a guess among several (#248) — that case is not ok, so nothing is saved.
            if res.get("gateway"):
                save_override("fwh_cloud_gateway", res["gateway"])
            # Onto the same Settings object, so it takes effect now: dropping it (#840) left
            # everything given it at startup, the Notifier's on/off among them, on the old one.
            from . import config as _config
            _config.apply_overrides(get_settings())
            from . import providers as _providers
            _providers.reset_cloud_breaker()   # new credentials: the old verdict is void
        # Never echo the credentials back, and never log them.
        _audit("setup_cloud", detail="credential check", result=("ok" if res.get("ok") else "failed"),
               ok=bool(res.get("ok")))
        return {"ok": bool(res.get("ok")), "detail": res.get("detail", ""),
                "saved": bool(res.get("ok") and req.save),
                "gateways": res.get("gateways") or [], "gateway": res.get("gateway"),
                "rejected": bool(res.get("rejected")), "held": bool(res.get("held")),
                "hold": providers.cloud_hold()}

    @app.get("/api/setup/ha-entities")
    def api_setup_ha_entities():
        """FranklinWH entities Home Assistant already has (#741): the broker's retained
        discovery configs and, when HA is linked, its registry. Read-only."""
        import copy
        from . import ha_entities
        from .publish import mqtt_scan
        s = get_settings()
        st = db.get_store(s)
        # The broker: the one publishing uses, or the add-on's before publishing is on.
        broker = None
        bs = s if s.mqtt_enabled else None
        if bs is None:
            sup = discover_mqtt()
            if sup.get("found"):
                bs = copy.copy(s)
                bs.mqtt_host = sup.get("host") or s.mqtt_host
                bs.mqtt_port = int(sup.get("port") or s.mqtt_port)
                bs.mqtt_username = sup.get("username") or ""
                bs.mqtt_password = sup.get("password") or ""
                bs.mqtt_tls = bool(sup.get("ssl"))
        if bs is not None:
            try:
                broker = mqtt_scan.scan_orphans(bs, _live_nodes())
            except Exception as e:  # noqa: BLE001 — a check, never a failure
                broker = {"ok": False, "error": str(e)}
        else:
            broker = {"ok": False, "error": "no broker set up yet"}
        # The registry and loaded components, from the linked Home Assistant.
        inst = next((i for i in (st.ha_instances() if st else []) if i.get("enabled", 1)), None)
        registry, comps = None, []
        if inst and inst.get("token"):
            try:
                registry = ha_instances.franklin_devices(inst["base_url"], inst.get("token"))
            except Exception:  # noqa: BLE001
                registry = None
            comps = ha_instances.components(inst["base_url"], inst.get("token"))
        activity = (ha_instances.richo_activity(inst["base_url"], inst.get("token"))
                    if inst and ha_entities.richo_loaded(comps) else None)
        serials = [g.serial for g in (get_gateways() or [])
                   if g.serial and not getattr(g, "is_mock", False)]
        dismissed = bool(st and st.get_config(ha_entities.RICHO_KEY, "") == "keep_both")
        return ha_entities.inventory(broker=broker, registry=registry, components=comps,
                                     serials=serials, richo_dismissed=dismissed,
                                     purge_ready=bool(s.mqtt_enabled), richo_activity=activity)

    @app.post("/api/setup/ha-entities/richo-note", summary="Keep both integrations' entities")
    def api_setup_richo_note(req: RichoNoteReq):
        """Keep both: the note about Home Assistant's FranklinWH integration (``franklin_wh``)
        is not shown again. Changes nothing in Home Assistant. (The path keeps its old name.)"""
        from . import ha_entities
        st = db.get_store(get_settings())
        if st is None:
            raise HTTPException(status_code=503, detail="metrics store is disabled")
        st.set_config(ha_entities.RICHO_KEY, "keep_both" if req.keep_both else "")
        return {"ok": True, "keep_both": req.keep_both}

    @app.get("/api/setup/ha-checks")
    def api_setup_ha_checks(gateway: str | None = Depends(_gateway_opt)):
        """The four things that decide whether this bridge shows up in Home Assistant.

        Measured, each with its own remedy, because they fail independently and the fixes
        are in four different places. ``ok`` is None where it genuinely could not be
        determined — which is not the same as a failure and must not be shown as one.
        """
        s = get_settings()
        st = db.get_store(s)
        checks = []

        # 1. Our connection to the broker. The publisher's own state, not a guess.
        # Each publishing gateway holds its own broker connection, so "connected" is a
        # question about those publishers. It used to read the DEFAULT gateway only: with
        # no gateway, or a default whose poller had stopped, it said "Not connected" while
        # others were publishing, and "Check again" could never change it (#84).
        if gateway:
            try:
                pubs = [_gw_or_404(gateway)]
            except Exception:  # noqa: BLE001
                pubs = []
        else:
            # A publisher is a gateway that is MEANT to publish or ACTUALLY does: the
            # publish_ha flag alone was seen False on a mock that was publishing (#98).
            pubs = [g for g in (get_gateways() or [])
                    if getattr(g, "publish_ha", False) or getattr(g, "mqtt_connected", False)
                    or getattr(g, "published_entities", 0)]
        broker_ok = any(bool(getattr(g, "mqtt_connected", False)) for g in pubs)
        no_publisher = not pubs
        # discover_mqtt() already answers "not an add-on" by itself; a second gate here
        # only created a path where the two disagreed.
        sup = discover_mqtt()
        # The add-on with no broker app: installing Mosquitto comes first (#785). The
        # Bridge finds it on its own once it runs.
        no_broker = bool(environment.IS_HA_ADDON and not sup.get("found"))
        if no_broker:
            remedy = ("Install the Mosquitto broker app. The Bridge connects on its own "
                      "once it is running.")
        elif not s.mqtt_enabled:
            remedy = ("Home Assistant's broker is available — turn publishing on from the "
                      "MQTT tab." if sup.get("found") else
                      "Publishing is off. Set your MQTT broker on the MQTT tab and turn "
                      "publishing on; without a broker, run one (Mosquitto) first.")
        elif no_publisher:
            remedy = ("The connection is made per gateway — add a gateway with "
                      "Publish to Home Assistant on, then check again.")
        else:
            remedy = ("" if broker_ok else
                      "Publishing is on but the broker is not connected — check the broker "
                      "settings on the MQTT tab, and that the broker is running.")
        checks.append({
            "id": "mqtt_broker", "title": "MQTT broker connected",
            "detail": "Carries this bridge's entities into Home Assistant.",
            # No publishing gateway yet: nothing has tried to connect, which is not a failure.
            "ok": (None if (s.mqtt_enabled and no_publisher)
                   else bool(s.mqtt_enabled and broker_ok)),
            "state": ("Not publishing" if not s.mqtt_enabled
                      else "No gateway publishing yet" if no_publisher
                      else "Connected" if broker_ok else "Not connected"),
            "remedy": remedy,
            "can_enable": bool(sup.get("found") and not s.mqtt_enabled),
            "install_url": ha_supervisor.MOSQUITTO_URL if no_broker else "",
            "install_my_url": ha_supervisor.MOSQUITTO_MY_URL if no_broker else "",
        })

        # 2. OUR link INTO Home Assistant — the opposite direction, and a different fix.
        inst = next((i for i in (st.ha_instances() if st else []) if i.get("enabled", 1)), None)
        probe = ha_instances.probe(inst["base_url"], inst.get("token")) if inst else None
        is_self = bool(inst and inst.get("base_url", "").startswith("http://supervisor"))
        checks.append({
            "id": "ha_linked", "title": "Home Assistant connected to the bridge",
            "detail": ("Lets the bridge read Home Assistant: its entities as schedule "
                       "conditions, notifications, actions, and the check below."),
            "ok": bool(probe and probe.get("ok")),
            "state": ("This Home Assistant" if (is_self and probe and probe.get("ok"))
                      else "Connected" if (probe and probe.get("ok"))
                      else (probe or {}).get("error", "Not configured")),
            "remedy": ("" if (probe and probe.get("ok")) else
                       "Add one under Home Assistant → Instances."),
        })

        # 3. Home Assistant's OWN MQTT integration. Ours being fine says nothing about this.
        comps = ha_instances.components(inst["base_url"], inst.get("token")) if inst else []
        mqtt_comp = ("mqtt" in comps) if comps else None
        checks.append({
            "id": "ha_mqtt", "title": "Home Assistant's MQTT integration set up",
            "detail": "Without it, discovery messages arrive and nothing listens.",
            "ok": mqtt_comp,
            "state": ("Set up" if mqtt_comp else
                      "Not set up" if mqtt_comp is False else "Could not be checked"),
            # With the broker app running, Home Assistant discovers MQTT itself (#785).
            "remedy": ("" if mqtt_comp else
                       "Home Assistant → Settings → Devices & services → Discovered → MQTT → Add."
                       if sup.get("found") else
                       "Home Assistant → Settings → Devices & services → Add integration → MQTT."),
        })

        # 4. Did the entities actually land? Including ones left behind by gateways that
        #    no longer exist — the leftovers are the part people never find on their own.
        ours = leftovers = None
        if inst and probe and probe.get("ok"):
            try:
                # Owned by DEVICE identity, not by entity_id text (#83): since 0.4.0 the
                # entity_ids carry the serial's last 8 characters, older ones carry the old
                # device name, and other integrations also use "franklinwh_".
                # One row per device with its count, so HA's 256 KiB template limit is
                # not reached however many leftovers there are (#445).
                rows = ha_instances.bridge_entity_counts(inst["base_url"], inst.get("token"))
                current = {i for g in (get_gateways() or []) if g.serial
                           for i in _identity.own_idents((g.serial or '').lower())}
                if current:
                    # an aPower device (…_apower_…) counts with its gateway's
                    ours = sum(n for idents, n in rows if current & set(idents) or any(
                        i.startswith(c + _identity.APOWER_MARK)
                        for i in idents for c in current))
                    leftovers = sum(n for _i, n in rows) - ours
            except Exception:  # noqa: BLE001 — a count is not worth failing the page for
                ours = leftovers = None
        checks.append({
            "id": "entities", "title": "Bridge entities in Home Assistant",
            "detail": "What this bridge has actually published.",
            "ok": (ours > 0) if isinstance(ours, int) else None,
            "state": ("Could not be checked" if ours is None else
                      f"{ours} entities" + (f" — plus {leftovers} left over from removed "
                                            f"gateways" if leftovers else "")),
            "remedy": ("Remove their devices in Home Assistant → Settings → Devices & "
                       "services → MQTT, or use the MQTT tab's orphan purge."
                       if leftovers else ""),
        })
        # Ordered steps (#785): below the first failing check the others are ``waiting``;
        # the wizard shows them as "Waiting for the step above", neither ✓ nor ✗. Their
        # own result is kept for the API.
        failed = False
        for c in checks:
            c["waiting"] = failed
            failed = failed or c["ok"] is False
        return {"checks": checks, "publishing": bool(s.mqtt_enabled),
                "addon": environment.IS_HA_ADDON}

    @app.post("/api/setup/ha-mqtt/confirm")
    def api_setup_ha_mqtt_confirm():
        """After Yes, on the add-on (#785, path B): confirm the MQTT integration Home
        Assistant discovered for the Mosquitto broker app (handler mqtt, source hassio),
        only while Home Assistant has no MQTT integration. Audited. When it can't, the
        remedy is the manual step."""
        s = get_settings()
        if not environment.IS_HA_ADDON:
            raise HTTPException(409, "only the Home Assistant add-on can confirm it")
        if not s.mqtt_enabled:
            raise HTTPException(409, "answer Yes to publishing first")
        manual = "Home Assistant → Settings → Devices & services → Discovered → MQTT → Add."
        st = db.get_store(s)
        inst = next((i for i in (st.ha_instances() if st else []) if i.get("enabled", 1)
                     and str(i.get("base_url", "")).startswith("http://supervisor")), None)
        if inst and "mqtt" in ha_instances.components(inst["base_url"], inst.get("token")):
            return {"ok": True, "already": True, "message": "Home Assistant's MQTT integration is set up."}
        try:
            flow_id = ha_supervisor.mqtt_flow_id()
        except Exception as e:  # noqa: BLE001
            log.info("MQTT integration: could not list Home Assistant's discovered flows: %s", e)
            return {"ok": False, "remedy": manual, "error": str(e)}
        if not flow_id:
            return {"ok": False, "remedy": manual, "error": "Home Assistant has not discovered MQTT yet"}
        try:
            out = ha_supervisor.confirm_flow(flow_id)
        except Exception as e:  # noqa: BLE001
            _audit("ha_mqtt_confirm", detail=f"flow {flow_id}", result=str(e), ok=False)
            return {"ok": False, "remedy": manual, "error": str(e)}
        ok = out.get("type") == "create_entry"
        _audit("ha_mqtt_confirm", detail=f"flow {flow_id}", result=str(out.get("type")), ok=ok)
        return ({"ok": True, "already": False,
                 "message": "Added Home Assistant's MQTT integration for the Mosquitto broker."}
                if ok else {"ok": False, "remedy": manual, "error": f"flow ended: {out.get('type')}"})

    @app.get("/api/setup/capabilities")
    def api_setup_capabilities(gateway: str = Depends(_gateway_q)):
        """Which capability-gated tabs apply to this site. Not a permissions answer."""
        from . import system_setup
        s = get_settings()
        st = db.get_store(s)
        try:
            values = system_setup.values(st, s, gateway, _gw_host(gateway))
        except Exception:  # noqa: BLE001
            values = {}
        gw = _gw_or_404(gateway) if gateway else None
        gen = bool(getattr(gw, "generator_installed", False)) if gw else False
        return {"tabs": setup_wizard.capability_tabs(values, generator_installed=gen)}

    @app.get("/api/system-setup")
    def api_system_setup(gateway: str = Depends(_gateway_q)):
        """Per-gateway System Setup: resolved values (default → derived → override) + spec."""
        from . import system_setup
        st = _gw_store()
        vals = system_setup.values(st, get_settings(), gateway, _gw_host(gateway))
        return {"values": vals, "spec": system_setup.spec(),
                "solar_installed": system_setup.solar_installed(vals)}   # the Solar tab

    @app.put("/api/system-setup")
    def api_system_setup_put(req: SystemSetupBody, gateway: str = Depends(_gateway_q)):
        """Set user overrides (null reverts a field to the derived value). No device write."""
        from . import system_setup
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        system_setup.update(st, gateway, req.model_dump(exclude_unset=True))
        return {"values": system_setup.values(st, get_settings(), gateway, _gw_host(gateway)),
                "spec": system_setup.spec()}

    @app.get("/api/wear")
    def api_wear(gateway: str = Depends(_gateway_q)):
        """Battery wear for one gateway (#713, hems): the warranty setup fields (the cloud
        pre-fills, please confirm), the wear cost per kWh, the throughput pace, SoH,
        round-trip efficiency and the last dispatch events. No device read."""
        from . import wear
        _gw_or_404(gateway)
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        return wear.report(st, get_settings(), gateway)

    @app.put("/api/wear")
    def api_wear_put(body: dict, gateway: str = Depends(_gateway_q)):
        """Set warranty fields (null clears one back to the pre-fill). No device write."""
        from . import wear
        _gw_or_404(gateway)
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        try:
            wear.save(st, gateway, body)
        except ValueError as e:
            raise HTTPException(422, str(e))
        return wear.report(st, get_settings(), gateway)

    @app.get("/api/hems/setup")
    def api_hems_setup(gateway: str = Depends(_gateway_q)):
        """HEMS setup, opt-in (#713, hems.loads): the notice, the always-on load and usage
        periods pre-filled from history (please confirm), and each load checked against
        what this bridge can control. Records answers only; controls nothing."""
        from . import hems_setup
        _gw_or_404(gateway)
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        return hems_setup.view(st, get_settings(), gateway)

    @app.post("/api/hems/setup/check")
    def api_hems_setup_check(body: dict, gateway: str = Depends(_gateway_q)):
        """The HEMS setup wizard's Check (#736): the answers given, checked by hems against
        what this bridge can control, without saving them. No device read or write."""
        from . import hems_setup
        _gw_or_404(gateway)
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        bad = [k for k in body if k not in hems_setup.FIELDS]
        if bad:
            raise HTTPException(422, f"unknown HEMS setup field(s): {', '.join(bad)}")
        return hems_setup.view(st, get_settings(), gateway, answers=body)

    @app.put("/api/hems/setup")
    def api_hems_setup_put(body: dict, gateway: str = Depends(_gateway_q)):
        """Save HEMS setup answers (null clears one). No device write."""
        from . import hems_setup
        _gw_or_404(gateway)
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        try:
            hems_setup.save(st, gateway, body)
        except ValueError as e:
            raise HTTPException(422, str(e))
        return hems_setup.view(st, get_settings(), gateway)

    @app.get("/api/smart-dispatch")
    def api_smart_dispatch(refresh: bool = Query(False), gateway: str = Depends(_gateway_q)):
        """Smart Dispatch, plan only (#612 §7, hems.dispatch): the target and limit questions,
        what is missing, the 24-hour plan and the action now. No device read or write;
        ``refresh`` works the plan out again (Re-evaluate)."""
        from . import smart_dispatch
        _gw_or_404(gateway)
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        return smart_dispatch.view(st, get_settings(), gateway, force=refresh)

    @app.get("/api/smart-dispatch/actuals")
    def api_smart_dispatch_actuals(gateway: str = Depends(_gateway_q)):
        """Each half hour from the site's midnight to now: battery kW (+ charging), SoC, grid
        import and export, solar and home load, from the bridge's own history."""
        from . import smart_dispatch
        _gw_or_404(gateway)
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        return smart_dispatch.actuals(st, gateway)

    @app.get("/api/smart-dispatch/model")
    def api_smart_dispatch_model(gateway: str = Depends(_gateway_q)):
        """Smart Dispatch → Next 48 h (#1039): the next 48 hours from now, hour by hour
        (hems.model): solar, home load, battery and SoC, grid import and export, cost and
        credit, under the gateway's mode, reserve and TOU schedule, or the Smart Dispatch
        plan when Auto is On; the assumptions used. Read-only: no device or cloud write."""
        from . import forecast_model
        _gw_or_404(gateway)
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        return forecast_model.view(st, get_settings(), gateway)

    @app.post("/api/smart-dispatch/check")
    def api_smart_dispatch_check(body: dict, gateway: str = Depends(_gateway_q)):
        """The answers given, checked and planned without saving them."""
        from . import smart_dispatch
        _gw_or_404(gateway)
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        bad = [k for k in body if k not in smart_dispatch.FIELDS]
        if bad:
            raise HTTPException(422, f"unknown Smart Dispatch field(s): {', '.join(bad)}")
        return smart_dispatch.view(st, get_settings(), gateway, answers=body)

    @app.put("/api/smart-dispatch")
    def api_smart_dispatch_put(body: dict, gateway: str = Depends(_gateway_q)):
        """Save Smart Dispatch answers (null clears one back to its pre-fill). No device write."""
        from . import smart_dispatch
        _gw_or_404(gateway)
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        try:
            smart_dispatch.save(st, gateway, body)
        except ValueError as e:
            raise HTTPException(422, str(e))
        return smart_dispatch.view(st, get_settings(), gateway)

    @app.post("/api/schedules/smart-dispatch")
    def api_smart_dispatch_create(gateway: str = Depends(_gateway_q)):
        """Smart Dispatch's drafts added to the Scheduler as one-off tagged tasks (#612 phase
        2): its own tasks not yet started are replaced; the user's are never touched."""
        from . import smart_dispatch
        _guard_writes()
        _gw_or_404(gateway)
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        try:
            return smart_dispatch.create(st, get_settings(), gateway)
        except ValueError as e:
            raise HTTPException(409, str(e))

    @app.put("/api/schedules/smart-dispatch/auto")
    def api_smart_dispatch_auto(body: dict, gateway: str = Depends(_gateway_q)):
        """Smart Dispatch's Auto (#612 phase 2): off | shadow (log what it would create) | on
        (create its Scheduler tasks hourly; only after 7 days of Shadow, else 409)."""
        from . import smart_dispatch
        _gw_or_404(gateway)
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        mode = body.get("mode")
        if mode not in smart_dispatch.AUTO_MODES:
            raise HTTPException(422, f"mode is one of {', '.join(smart_dispatch.AUTO_MODES)}")
        try:
            smart_dispatch.set_auto(st, gateway, mode)
        except ValueError as e:
            raise HTTPException(409, str(e))
        return smart_dispatch.view(st, get_settings(), gateway)

    _install_modes: dict[str, tuple] = {}   # host -> (expires_monotonic, mode labels)
    _install_history: dict[str, tuple] = {}  # gateway id -> (expires_monotonic, history)

    def _gw_history(st, gw_id: str, s) -> dict | None:
        """#496: stored power history for the install card, scanned at most hourly."""
        hit = _install_history.get(gw_id)
        if hit and hit[0] > time.monotonic():
            return hit[1]
        try:
            since = int(time.time()) - int(s.metrics_retention_days) * 86400
            hist = st.power_history(gw_id, since) if st is not None else None
        except Exception:  # noqa: BLE001 - history is extra evidence, never required
            hist = None
        _install_history[gw_id] = (time.monotonic() + 3600, hist)
        return hist

    def _install_cards() -> list[dict]:
        """#496: one plain-words install-profile card per gateway."""
        from . import constants, devicedb, install_profile, system_setup
        st, s = _gw_store(), get_settings()
        labels = {v["work_mode"]: v["label"] for v in constants._MODES.values()}
        cards = []
        for gw in get_gateways():
            host = gw.active_host or gw.configured_host
            try:
                values = system_setup.values(st, s, gw.id, host)
            except Exception:  # noqa: BLE001 — one unreadable gateway must not hide the others
                values = system_setup.values(st, None, gw.id, None)
            summ = gw.last_summary or {}
            fw = summ.get("firmware") or {}
            # The poller keeps 1101 SyHdVersion on the gateway; the summary's firmware
            # block doesn't carry it, so reading only that left the row unread.
            hw = getattr(gw, "sy_hd_version", None) or fw.get("SyHdVersion")
            m = (devicedb.gateway(hw) or {}) if hw else {}
            fhp = fw.get("FHP_SN")
            info = {"model": "aGate (mock)" if gw.is_mock else m.get("model"),
                    "country": m.get("country"),
                    "apower_count": len(fhp) if isinstance(fhp, list) else None,
                    "circuit_count": values.get("_circuit_count")}
            hit = _install_modes.get(host)
            if hit and hit[0] > time.monotonic():
                modes = hit[1]
            else:
                try:
                    reserves = client.cloud_reserves(s, host=host) or []
                    modes = [labels[r["workMode"]] for r in reserves
                             if r.get("workMode") in labels]
                    # The mode list is install config: read it once in a while, not per click.
                    _install_modes[host] = (time.monotonic() + 600, modes)
                except Exception:  # noqa: BLE001
                    modes = []
            power = summ.get("power") or {}
            off_grid = bool(power["off_grid"]) if "off_grid" in power else None
            cards.append(install_profile.card(gw.id, gw.label or gw.serial or gw.id, info,
                                              values, modes=modes, off_grid=off_grid,
                                              history=_gw_history(st, gw.id, s)))
        return cards

    @app.get("/api/install-profile")
    def api_install_profile():
        """#496: every gateway's install profile — facts with their source, then questions."""
        return {"gateways": _install_cards()}

    @app.post("/api/install-profile/confirm")
    def api_install_profile_confirm(req: InstallConfirmBody,
                                    gateway: str = Depends(_gateway_q)):
        """Confirm items as currently shown. Never an override: they are still re-read."""
        from . import system_setup
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        card = next((c for c in _install_cards() if c["gateway_id"] == gateway), None)
        if card is None:
            raise HTTPException(404, "unknown gateway")
        system_setup.confirm(st, gateway, req.keys, {f["key"]: f["value"] for f in card["facts"]})
        return {"gateways": _install_cards()}

    @app.post("/api/install-profile/answer")
    def api_install_profile_answer(req: InstallAnswerBody,
                                   gateway: str = Depends(_gateway_q)):
        """Answer one question; it is stored as that gateway's System Setup."""
        from . import install_profile, system_setup
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        try:
            updates = install_profile.answer_updates(req.key, req.value)
        except ValueError as e:
            raise HTTPException(400, str(e))
        system_setup.update(st, gateway, updates)
        return {"gateways": _install_cards()}

    @app.get("/api/constants")
    def api_constants():
        """User-defined automation constants + their [min,max] bounds (const.* sensors)."""
        from . import constants
        st = _gw_store()
        return {"values": constants.values(st), "spec": constants.spec()}

    @app.get("/api/constants/modes")
    def api_constants_modes(gateway: str = Depends(_gateway_q)):
        """Operating-mode options for the Default-Mode picker, derived from what this
        aGate actually reports (mode_list). Falls back to the full catalogue if the
        device can't be reached, so the picker is never empty."""
        from . import constants
        catalogue = constants.spec()["default_operating_mode"]["options"]
        try:
            reserves = client.cloud_reserves(get_settings(), host=_gw_host(gateway))
            avail = {constants.WORKMODE_ALIAS.get(r.get("workMode"))
                     for r in (reserves or []) if r.get("workMode") in constants.WORKMODE_ALIAS}
            opts = [o for o in catalogue if o["value"] in avail] or catalogue
            return {"options": opts, "derived": bool(avail)}
        except Exception:                                        # noqa: BLE001
            return {"options": catalogue, "derived": False}

    @app.put("/api/constants")
    def api_constants_put(req: ConstantsBody):
        """Update automation constants (only sent fields; each clamped to its bounds)."""
        _guard_writes()
        from . import constants
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        try:
            sent = req.model_dump(exclude_unset=True, exclude_none=True)
            vals = constants.update(st, sent)
        except (ValueError, TypeError):
            _audit("constants_update", detail="not numeric", result="refused", ok=False)
            raise HTTPException(422, "constants must be numeric")
        _audit("constants_update", detail=" ".join(f"{k}={v}" for k, v in sent.items()),
               result="saved", ok=True)
        return {"values": vals, "spec": constants.spec()}

    def _live_snapshot(st, gw) -> dict:
        """What a condition reads on this gateway now, as the tick builds it (#580), on
        its site clock. Reads the billing accumulators; never feeds them."""
        return scheduler.build_snapshot(get_settings(), st, getattr(gw, "last_state", {}) or {},
                                        host=_gw_host(gw.id), gateway_id=gw.id,
                                        now=_site_now(gw.id), tick=False)

    def _sched_gateway(gateway_id: str | None) -> GatewayState | None:
        """The gateway a schedule runs on: its own (#379). None if it isn't running."""
        return state.get_gateway(gateway_id) if gateway_id else None

    def _site_now(gateway_id: str | None) -> _dt.datetime:
        """Now on that gateway's site clock — the clock the tick fires on (#161). Read from
        the offset the scheduler last saw for its host, so a page load never asks the aGate."""
        from . import site_time
        gw = _sched_gateway(gateway_id)
        host = (gw.active_host or gw.configured_host) if gw is not None else None
        return site_time.now_known(host)

    def _circuit_names() -> dict[int, list[str]]:
        """Each smart circuit's names as the gateways' aGates call them (#698)."""
        out: dict[int, list[str]] = {}
        for g in get_gateways():
            for k, v in ((g.last_summary or {}).get("circuit_names") or {}).items():
                v = str(v or "").strip()
                if v and v not in out.setdefault(int(k), []):
                    out[int(k)].append(v)
        return out

    @app.get("/api/schedules")
    def api_schedules():
        """Schedules plus the action catalogue — including what is not available
        and why, so the UI never offers a control that does nothing."""
        from . import battery_control
        _force_ok, _force_why = battery_control.available()
        _features = scheduler.feature_states(get_settings(), _ha_store())
        _scheds = _ha_store().schedules()
        for _e in _scheds:
            _now = _site_now(_e.get("gateway_id"))
            _lfd = _e.get("last_fired_day")
            _e["next_fire"] = scheduler.next_fire_ts(_e, _now, _lfd)
            _e["active_now"] = scheduler.active_now(_e, _now, _lfd)
        # Date & time is on the site clock (#958); say so when no site zone is set.
        _dt_group = ("Date & time" if scheduler.site_zone(_ha_store()) is not None
                     else "Date & time (UTC: no site time zone set)")
        _sensors = [
            {**row, "inactive": scheduler.sensor_inactive(row["id"], _features)}
            for row in [{"id": i, "label": l, "group": "Gateway"}
             for i, l in scheduler.SENSORS + scheduler.SETTINGS_SENSORS]
            + [{"id": i, "label": l, "group": "Identity"}
               for i, l in scheduler.IDENTITY_SENSORS]
            + [{"id": i, "label": l, "group": "This schedule", "use": "message"}
               for i, l in scheduler.SCHEDULE_SENSORS]
            + [{"id": i, "label": l, "group": "Weather & Solar"}
               for i, l in scheduler.SOLAR_SENSORS]
            + [{"id": i, "label": l, "group": "Network"}
               for i, l in scheduler.NET_SENSORS]
            + [{"id": i, "label": l, "group": "Bridge & health"}
               for i, l in scheduler.HEALTH_SENSORS]
            + [{"id": i, "label": l, "group": "FranklinWH cloud"}
               for i, l in scheduler.CLOUD_SENSORS]
            + [{"id": i, "label": l, "group": "Tariff & Utility"}
               for i, l in scheduler.TARIFF_SENSORS]
            + [{"id": i, "label": l, "group": "Tariff & Utility"}
               for i, l in scheduler.BILLING_WINDOW_SENSORS]
            + [{"id": i, "label": l, "group": "Demand / Tariff"}
               for i, l in scheduler.DEMAND_SENSORS]
            + [{"id": i, "label": l, "group": "Energy"}
               for i, l in scheduler.ENERGY_SENSORS]
            + [{"id": i, "label": l, "group": "Demand / Tariff"}
               for i, l in scheduler.BONUS_SENSORS]
            + [{"id": i, "label": l, "group": "Tariff & Utility"}
               for i, l in scheduler.EXPORT_CHARGE_SENSORS]
            + [{"id": i, "label": l, "group": "Fixed Charges"}
               for i, l in scheduler.FIXED_SENSORS]
            + [{"id": i, "label": l, "group": "System Setup"}
               for i, l in scheduler.SYSTEM_SENSORS]
            + [{"id": i, "label": l, "group": "Automation Constants"}
               for i, l in scheduler.CONST_SENSORS]
            + [{"id": i, "label": l, "group": "Derived Battery"}
               for i, l in scheduler.DERIVED_SENSORS]
            + [{"id": i, "label": l, "group": _dt_group,
                **({"use": scheduler.DATETIME_USE[i]} if i in scheduler.DATETIME_USE else {})}
               for i, l in scheduler.DATETIME_SENSORS]
            + [{"id": i, "label": l, "group": "Ask before continuing"}
               for i, l in scheduler.ASK_SENSORS]
            + scheduler.device_sensor_rows(_circuit_names())
            + scheduler.ha_sensor_options(_ha_store())
        ]
        for _row in _sensors:                 # text: no numeric operator in the picker
            if _row["id"] in scheduler.TEXT_VALUES:
                _row["text"] = True
        # An accessory a gateway doesn't have is greyed out for it (#698, owner
        # 2026-11-17); for every gateway when none has it. Still listed, so a schedule
        # that uses one keeps it.
        _acc = {g.id: scheduler.accessories(_ha_store(), get_settings(), g)
                for g in get_gateways()}
        for _row in _sensors:
            _gw_why = {gid: why for gid, a in _acc.items()
                       if (why := scheduler.device_inactive(_row["id"], a))}
            if _gw_why:
                _row["inactive_gw"] = _gw_why
                if not _row["inactive"] and len(_gw_why) == len(_acc):
                    _row["inactive"] = next(iter(_gw_why.values()))
        return {
            "schedules": _scheds,
            "actions": scheduler.ACTIONS,
            "unavailable": scheduler.UNAVAILABLE,
            "force_available": _force_ok,
            "force_reason": _force_why,
            "trigger_types": list(scheduler.TRIGGER_TYPES),
            "cron_available": scheduler.cron_available(),
            "sensors": _sensors,
            "gateways": [{"id": g.id, "name": g.label or g.serial or g.id,
                          "host": g.active_host or g.configured_host}
                         for g in get_gateways()],
            "ops": list(scheduler.OPERATORS),
            "text_rhs_ops": list(scheduler.TEXT_RHS_OPERATORS),
            "numeric_ops": list(scheduler.NUMERIC_OPERATORS),
        }

    def _normalized_action(action):
        """On/Off parameters stored as booleans, never the text "false" (#188)."""
        try:
            return scheduler.normalize_action(action)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    def _valid_spec(spec: dict, saved_as: tuple[str, ...] = (), kept_devices: tuple = ()) -> None:
        """Refuse a schedule that cannot run as written (#198) — never quietly fix it.
        ``saved_as``: errors the saved schedule already had under a newer rule; an edit
        that leaves them as they were (the enable toggle) is not refused for them.
        ``kept_devices``: Ask devices the saved schedule already had; one removed since is
        never a reason to refuse the save (it is just not asked)."""
        errors = [e for e in scheduler.validate_spec(spec) if e not in saved_as]
        # Every schedule names its gateway (#379). There is no "default gateway" to
        # leave it on: the form starts on the active gateway.
        gid = spec.get("gateway_id") or ""
        st = _gw_store()
        send_to = scheduler.entry_ask(spec).get("send_to")
        if isinstance(send_to, dict) and send_to.get("type") == "device" \
                and isinstance(send_to.get("ids"), list):
            known = {d["id"] for d in _ha_store().notify_devices()}
            errors = [*errors, *(f"actionable notification: unknown device '{i}'"
                                 for i in send_to["ids"]
                                 if isinstance(i, str) and i not in known and i not in kept_devices)]
        if not gid:
            errors = [*errors, "choose the gateway it runs on"]
        elif state.get_gateway(gid) is None and (st is None or st.gateway(gid) is None):
            errors = [*errors, f"unknown gateway '{gid}'"]   # running, or in the roster
        if errors:
            raise HTTPException(status_code=422,
                                detail="schedule not saved: " + "; ".join(errors))

    @app.post("/api/schedules", status_code=201)
    def api_schedule_create(req: ScheduleReq):
        _guard_writes()
        import uuid
        st = _ha_store()
        spec = scheduler.normalize_spec(req.model_dump(exclude={"name", "enabled"}))  # #576
        spec["action"] = _normalized_action(spec.get("action"))
        _valid_spec(spec)
        sid = uuid.uuid4().hex[:12]
        row = st.create_schedule(sid=sid, name=req.name, spec=spec, enabled=req.enabled)
        try:
            st.log_schedule_event(sid, req.name, "created",
                                  f"created {'enabled' if req.enabled else 'disabled'}")
        except Exception:  # noqa: BLE001
            pass
        return row

    @app.put("/api/schedules/{sid}")
    def api_schedule_update(sid: str, req: ScheduleReq):
        _guard_writes()
        st = _ha_store()
        prior = st.schedule(sid)
        if prior is None:
            raise HTTPException(status_code=404, detail=f"no schedule '{sid}'")
        # MERGE what was sent into the saved definition (#157). Replacing it rebuilt the
        # spec from ScheduleReq's defaults, so a request that sent only some fields — the
        # enable toggle, or the edit form, which has no field for restore_on_exit or
        # gateway_scope — silently wiped everything else (trigger, windows, calendar, exit
        # conditions, hold, priority…). Fields actually sent still replace their values;
        # to clear one, send it empty.
        # The stored row is flattened (db._sched_row): its spec keys are top-level.
        prior_spec = {k: prior[k] for k in ScheduleReq.model_fields
                      if k in prior and k not in ("name", "enabled")}
        sent = req.model_dump(exclude_unset=True, exclude={"name", "enabled"})
        spec = scheduler.normalize_spec(                     # one notify path (#576)
            {**req.model_dump(exclude={"name", "enabled"}), **prior_spec, **sent})
        spec["action"] = _normalized_action(spec.get("action"))
        # A schedule saved before the Ask wait had to fit its window stays editable as
        # long as the edit leaves that wait and window as they were.
        prior_send = scheduler.entry_ask(prior_spec).get("send_to") or {}
        _valid_spec(spec, saved_as=tuple(scheduler._ask_window_errors(
            {**req.model_dump(exclude={"name", "enabled"}), **prior_spec})),
            kept_devices=tuple(prior_send.get("ids") or ()))
        # `enabled` merges like every other field (#168): left out, the schedule keeps its
        # state. Its model default (True) used to apply and turned a disabled one back on.
        enabled = req.enabled if "enabled" in req.model_fields_set else bool(prior.get("enabled"))
        row = st.update_schedule(sid, name=req.name, enabled=enabled, spec=spec)
        try:
            if bool(prior.get("enabled")) != enabled:
                st.log_schedule_event(sid, req.name,
                                      "enabled" if enabled else "disabled", "toggled")
            else:
                st.log_schedule_event(sid, req.name, "updated", "settings changed")
        except Exception:  # noqa: BLE001
            pass
        return row

    @app.delete("/api/schedules/{sid}")
    def api_schedule_delete(sid: str, request: Request):
        _guard_writes()
        st = _ha_store()
        prior = st.schedule(sid)
        if prior is None:
            raise HTTPException(status_code=404, detail=f"no schedule '{sid}'")
        # A running force goes with its schedule (#195): released on the aGate it was
        # sent to. Its row stays open if the release fails, so a restart still sees it.
        from . import battery_control
        out: dict = {}
        by = _by(request)
        for d in st.active_dispatches():
            if d.get("schedule_id") == sid and d.get("host"):
                out = battery_control.execute(
                    "Release", host=d["host"],
                    ended_by=f"released when the schedule was deleted {by}")
                if out.get("ok"):
                    st.end_dispatch(d["id"], status="stopped")
                # A person's write to the battery (#1181): in the Audit trail.
                _audit("schedule_delete", gateway=d.get("gateway_id") or prior.get("gateway_id"),
                       detail=f"'{prior.get('name') or sid}': running force released {by}",
                       result=out.get("result", ""), ok=bool(out.get("ok")))
        st.delete_schedule(sid)
        detail = "removed" + (f"; force released: {out.get('result', '')}" if out else "")
        try:
            st.log_schedule_event(sid, prior.get("name") or sid, "deleted", detail)
        except Exception:  # noqa: BLE001
            pass
        return {"deleted": sid, "released": bool(out.get("ok")),
                "result": out.get("result", "")}

    @app.post("/api/schedules/{sid}/stop")
    def api_schedule_stop(sid: str, request: Request):
        """Release just this schedule's running battery dispatch (leaves it enabled),
        vs the global topbar Release. No-op with a clear message if it owns nothing.
        Each Stop writes one Audit trail entry with its outcome (#1181)."""
        _guard_writes()
        st = _ha_store()
        entry = st.schedule(sid)
        if entry is None:
            raise HTTPException(status_code=404, detail=f"no schedule '{sid}'")
        from . import battery_control
        by = _by(request)
        gw_id = entry.get("gateway_id") or None
        what = f"'{entry['name']}' stopped {by}"
        # Released on the aGate the force was sent to, not the default gateway (#192).
        mine = [d for d in st.active_dispatches()
                if d.get("schedule_id") == sid and d.get("host")]
        if mine:
            failed = []
            for d in mine:
                gw_id = d.get("gateway_id") or gw_id
                out = battery_control.execute(
                    "Release", host=d["host"],
                    ended_by=f"stopped {by} from the Scheduler")
                # Like DELETE (#195): a failed release keeps the row active, so the boot
                # reconcile and the conflict check still see the force (#366).
                if out.get("ok"):
                    st.end_dispatch(d["id"], status="stopped")
                else:
                    failed.append(out)
            if failed:
                why = failed[-1].get("result") or failed[-1].get("error") or "release failed"
                st.log_schedule_event(sid, entry["name"], "error",
                                      f"stop: release failed, the force may still be running: {why}")
                _audit("schedule_stop", gateway=gw_id, detail=what,
                       result=f"release failed: {why}", ok=False)
                return {"stopped": False, "result": f"release failed: {why}"}
            st.log_schedule_event(sid, entry["name"], "stopped",
                                  f"dispatch released {by}: {out.get('result', '')}")
            _audit("schedule_stop", gateway=gw_id, detail=what,
                   result=out.get("result", "") or "released", ok=True)
            scheduler.notify_run(st, "schedule_aborted", entry["name"],     # #581
                                 entry.get("gateway_id") or "", "stopped by hand")
            return {"stopped": True, "result": out.get("result", "")}
        st.log_schedule_event(sid, entry["name"], "stopped", "no active dispatch to stop")
        _audit("schedule_stop", gateway=gw_id, detail=what,
               result="no active dispatch for this schedule", ok=True)
        return {"stopped": False, "result": "no active dispatch for this schedule"}

    def _open_run(st, sid: str):
        """This schedule's run for the window currently open, if any: one still to run,
        or one that already ran while its window is open (#200)."""
        for o in st.due_occurrences():
            if o["schedule_id"] == sid:
                return o
        now = time.time()
        for o in st.occurrences_for(sid, status="ok"):
            if o.get("window_end_ts") is not None and float(o["window_end_ts"]) > now:
                return o
        return None

    @app.post("/api/schedules/{sid}/pause")
    def api_schedule_pause(sid: str, request: Request):
        """Release control but keep this run, so Resume can re-enter it.

        Distinct from Stop, which ends the run (BR-18). One verb cannot mean both
        "I am finished with this" and "hold my place" without the operator having to
        guess which they got."""
        _guard_writes()
        st = _ha_store()
        entry = st.schedule(sid)
        if entry is None:
            raise HTTPException(404, f"no schedule '{sid}'")
        occ = _open_run(st, sid)
        if occ is None:
            return {"paused": False, "detail": "no run is open for this schedule"}
        from . import battery_control
        released = ""
        for d in st.active_dispatches():
            if d.get("schedule_id") == sid and d.get("host"):       # its own aGate (#192)
                released = battery_control.execute(
                    "Release", host=d["host"],
                    ended_by=f"paused {_by(request)} from the Scheduler").get("result", "")
                st.end_dispatch(d["id"], status="paused")
        st.pause_occurrence(occ["id"], reason="paused by user")
        st.log_schedule_event(sid, entry["name"], "paused",
                              f"paused {_by(request)} — control released, run kept{'; ' + released if released else ''}")
        _audit("schedule_pause", detail=sid, result="paused", ok=True)
        return {"paused": True, "occurrence_id": occ["id"], "released": released}

    @app.post("/api/schedules/{sid}/resume")
    def api_schedule_resume(sid: str):
        """Re-enter a paused run — only while its window is still open.

        Refusing afterwards is deliberate: a resume that silently did nothing would be
        worse than an error, because the operator would believe the rule was running."""
        _guard_writes()
        st = _ha_store()
        entry = st.schedule(sid)
        if entry is None:
            raise HTTPException(404, f"no schedule '{sid}'")
        # Paused runs are deliberately absent from due_occurrences (they are not
        # claimable), so look the row up directly.
        rows = st.occurrences_for(sid, status="paused")
        occ = rows[0] if rows else None
        if occ is None:
            raise HTTPException(409, "nothing paused for this schedule")
        ok, why = st.resume_occurrence(occ["id"])
        if not ok:
            _audit("schedule_resume", detail=sid, result=f"refused: {why}", ok=False)
            raise HTTPException(409, why)
        # A run that had fired before the pause is re-entered, not counted as done (#200).
        if entry.get("last_fired_day") == occ.get("occurrence_key"):
            st.mark_schedule_fired(sid, "", "resumed")
        st.log_schedule_event(sid, entry["name"], "resumed",
                              "resumed by user — window still open")
        _audit("schedule_resume", detail=sid, result="resumed", ok=True)
        return {"resumed": True, "occurrence_id": occ["id"]}

    @app.get("/api/schedules/stats")
    def api_schedule_stats(sid: str | None = Query(None)):
        """Per-rule execution history: runs, first, last, last failure.

        Read from the occurrence queue rather than schedule_log, where execution was
        about 2% of rows and a FIFO cap evicted it before it aged out."""
        return {"schedules": _ha_store().occurrence_stats(sid)}

    @app.get("/api/schedules/runs")
    def api_schedule_runs(sid: str | None = Query(None), limit: int = Query(50)):
        """The execution queue itself — what ran, what is pending, what was missed."""
        return {"runs": _ha_store().occurrences_recent(schedule_id=sid, limit=limit)}

    @app.get("/api/schedules/presets")
    def api_schedule_presets():
        """Built-in schedule templates for the Load Preset dialog. Every action is
        one this bridge can do; the force ones need the Modbus client (``requires``). Each
        says why it can't run right now (#471), or None."""
        _features = scheduler.feature_states(get_settings(), _ha_store())
        return {"presets": [{**p, "inactive": scheduler.template_inactive(p, _features)}
                            for p in scheduler.PRESETS]}

    @app.get("/api/schedules/export")
    def api_schedules_export(ids: str | None = Query(None), fmt: str = Query("native")):
        """Portable JSON bundle of schedules. ``ids`` = comma-separated (default all).
        ``fmt=automations`` emits the Modbus bridge's ``franklinwh-automations`` schema so
        the two bridges interchange both ways; ``native`` (default) is this bridge's own."""
        rows = _ha_store().schedules()
        if ids:
            want = {i.strip() for i in ids.split(",") if i.strip()}
            rows = [r for r in rows if r["id"] in want]
        if fmt == "automations":
            return {"type": scheduler.IMPORT_TYPE_AUTOMATIONS, "version": 1,
                    "entries": [scheduler.to_automations(r) for r in rows],
                    "warnings": [w for r in rows                       # #580
                                 for w in scheduler.automations_export_warnings(r)]}
        return {"type": scheduler.EXPORT_TYPE, "version": scheduler.EXPORT_VERSION,
                "entries": [scheduler.portable(r) for r in rows]}

    @app.post("/api/schedules/import")
    def api_schedules_import(req: ScheduleImportReq,
                             dry_run: bool = Query(True),
                             gateway: str = Depends(_gateway_q)):
        """Validate a bundle; with ``dry_run=false`` create the valid entries
        disabled for review. An entry whose gateway is missing or not on this bridge is
        bound to ``gateway`` (the UI's active gateway, #379), and a missing notify device
        is flagged rather than blocking the import."""
        target = _gw_or_404(gateway).id
        _known = {scheduler.EXPORT_TYPE, scheduler.IMPORT_TYPE_AUTOMATIONS}
        if req.type and req.type not in _known:
            raise HTTPException(
                status_code=400,
                detail=(f"unexpected bundle type '{req.type}' — this importer reads "
                        f"'{scheduler.EXPORT_TYPE}' (this bridge) and "
                        f"'{scheduler.IMPORT_TYPE_AUTOMATIONS}' (the Modbus bridge)."))
        # Normalise a foreign bundle (Modbus 'franklinwh-automations') to our schema; our
        # own bundle passes through unchanged.
        st = _ha_store()
        entries = [scheduler.normalize_spec(e)              # one notify path (#576)
                   for e in scheduler.import_entries(
                       req.type, req.entries, devices=st.notify_devices(),
                       instances=[i["id"] for i in st.ha_instances()])]
        gw_ids = {g.id for g in get_gateways()}
        dev_ids = {d["id"] for d in st.notify_devices()}
        exposed = st.ha_exposed_ids()
        inst_ids = {i["id"] for i in st.ha_instances()}
        reports = [scheduler.validate_import(e, gateway_ids=gw_ids, device_ids=dev_ids,
                                             exposed_ha=exposed, instance_ids=inst_ids)
                   for e in entries]
        if dry_run:
            return {"entries": reports, "count": len(reports),
                    "importable": sum(1 for r in reports if r["ok"]),
                    "mapped_from": req.type if req.type == scheduler.IMPORT_TYPE_AUTOMATIONS else None}
        _guard_writes()
        import uuid
        created, skipped = [], []
        for e, rep in zip(entries, reports):
            if not rep["ok"]:
                skipped.append({"name": rep["name"], "errors": rep["errors"]})
                continue
            spec = scheduler.portable(e)
            try:                                # On/Off as booleans (#188); an unreadable
                spec["action"] = scheduler.normalize_action(spec.get("action"))
            except ValueError:                  # one is refused by the engine at run time
                pass
            if spec.get("gateway_id") not in gw_ids:
                spec["gateway_id"] = target     # none, or not on this bridge (#379)
            name = spec.pop("name", "imported")
            spec.pop("enabled", None)
            row = st.create_schedule(sid=uuid.uuid4().hex[:12], name=name,
                                     spec=spec, enabled=False)  # disabled for review
            created.append(row["id"])
        return {"created": created, "skipped": skipped}

    @app.get("/api/schedules/log")
    def api_schedule_log(limit: int = Query(100, ge=1, le=500),
                         schedule_id: str | None = Query(None),
                         status: str | None = Query(None),
                         severity: str | None = Query(None),
                         source: str | None = Query(None, pattern="^(user|smart_dispatch)$")):
        """Recent schedule events, newest first — the history view.

        Filter by ``schedule_id`` (one entry's runs), ``status`` (fired/error), or
        ``severity``: ``event`` (routine narrative), ``error`` (a run that did not do
        what it said) or ``exception`` (the bridge itself misbehaved — a bug, not a
        condition). Each class is capped separately, so routine chatter cannot evict
        a failure. A schedule that fired and did nothing still appears, with the reason.
        ``source``: ``user`` or ``smart_dispatch`` (the schedule's origin when the row was
        written).
        """
        return {"events": _ha_store().schedule_log(
            limit=limit, schedule_id=schedule_id, status=status, severity=severity,
            source=source)}

    @app.get("/api/scheduler/monitor")
    def api_scheduler_monitor(entry_id: str | None = Query(None), since: int = Query(0, ge=0)):
        """Debug monitor (#345): per tick, each enabled schedule's state and why, with
        its conditions' live values. In memory only; lost on restart, when ``last``
        drops below the client's ``since``."""
        from . import sched_monitor
        want = int(getattr(get_settings(), "scheduler_tick_s", 15) or 15)
        tick_s = max(scheduler_worker.MIN_TICK_S, min(scheduler_worker.MAX_TICK_S, want))
        return {"lines": sched_monitor.lines(entry_id=entry_id, since=since),
                "last": sched_monitor.last_seq(), "max": sched_monitor.MAX_LINES,
                "tick_s": tick_s}

    @app.get("/api/schedules/timeline")
    def api_schedule_timeline(gateway: str | None = Depends(_gateway_opt),
                              every: bool = Query(False, alias="all",
                                                  description="every gateway (#579)")):
        """Today's timeline, a lane per gateway (#579): its planned windows, the real
        work-mode band, the SoC % line and fire markers from its activity log — all in
        minutes-from-midnight on its site clock. ``site``: the All gateways rules, drawn
        once. ``?gateway=`` gives that gateway's lane, ``?all=true`` every gateway's.
        (No VPP-override band: the local channel has no force provider, so only the
        actual work mode is shown.)"""
        if not every and not gateway:
            _gw_or_404(None)                     # names a gateway, or every one (#379)
        gws = list(get_gateways() or []) if every else [_gw_or_404(gateway)]
        schedules = _ha_store().schedules()
        store = db.get_store(get_settings())
        log_rows = _ha_store().schedule_log(limit=500)
        lanes, site = [], []
        for gw in gws:
            now = _site_now(gw.id)
            base = scheduler.timeline_segments(schedules, now, gateway_id=gw.id)
            site = site or base["site"]
            midnight = int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
            now_ts = int(now.timestamp())

            def to_min(ts: float) -> float:
                return max(0.0, min(1440.0, (ts - midnight) / 60.0))
            soc: list = []; modes: list = []; fires: list = []
            if store is not None:
                key = _metrics_gw_key(gw.id)
                for row in store.query(midnight, now_ts, 300, gateway=key):
                    if row.get("soc") is not None:
                        soc.append({"min": round(to_min(row["ts"]), 1), "soc": row["soc"]})
                for seg in store.mode_segments(midnight, now_ts, gateway=key):
                    if seg.get("mode"):
                        modes.append({"start_min": round(to_min(seg["start"]), 1),
                                      "end_min": round(to_min(seg["end"]), 1),
                                      "mode": seg["mode"]})
            for ev in log_rows:                  # this gateway's runs only
                if (ev["ts"] >= midnight and ev.get("gateway_id") == gw.id
                        and ev["status"] in ("fired", "exit", "gated", "error")):
                    fires.append({"min": round(to_min(ev["ts"]), 1),
                                  "name": ev["name"], "status": ev["status"]})
            marks = scheduler.timeline_marks(log_rows, midnight, gw.id)   # #1181
            segs = [{**s, "marks": marks.get(s["schedule_id"], [])} for s in base["segments"]]
            site = [{**s, "marks": scheduler.timeline_marks(log_rows, midnight, None)
                     .get(s["schedule_id"], [])} for s in site]
            lanes.append({"gateway_id": gw.id, "name": gw.label or gw.id,
                          "now_min": base["now_min"], "segments": segs,
                          "soc": soc, "modes": modes, "fires": fires})
        return {"now_min": lanes[0]["now_min"] if lanes else 0, "lanes": lanes, "site": site}

    @app.post("/api/schedules/{sid}/test")
    def api_schedule_test(sid: str, gateway: str | None = Depends(_gateway_opt)):
        """Evaluate the conditions against live values without firing anything —
        the 'Test verification' the user asked for."""
        st = _ha_store()
        entry = st.schedule(sid)
        if entry is None:
            raise HTTPException(status_code=404, detail=f"no schedule '{sid}'")
        # The schedule's own gateway (or the one asked for): its values and its clock, as
        # the tick would see them, not always the default gateway's (#161).
        # The gateway asked for, else the schedule's own; with neither there is nothing
        # to test against — never the default gateway (#379).
        gateway = gateway or _gw_or_404(entry.get("gateway_id") or None).id
        gw = _gw_or_404(gateway)
        snap = _live_snapshot(st, gw)        # one builder for Test / Evaluate / Run (#580)
        now = _site_now(gateway)
        would, reason = scheduler.due(entry, now, snap, entry.get("last_fired_day"))
        rows = []
        for row in entry.get("conditions") or []:
            rows.append({**row, "actual": snap.get(row.get("sensor")),
                         "passes": scheduler.evaluate([row], snap)})
        return {"would_fire": would, "reason": reason,
                "window": scheduler.window_state(entry, now),
                "rows": rows, "snapshot": snap}

    @app.post("/api/schedules/evaluate")
    def api_schedule_evaluate(req: ConditionEvalReq, gateway: str = Depends(_gateway_q)):
        """Evaluate an unsaved condition tree against live values — the editor's
        Test Verification. Returns per-leaf pass/fail (`result` + `live_value`) so
        the UI can outline each row green/red/amber, plus the overall result."""
        st = _ha_store()
        gw = _gw_or_404(gateway)
        snap = _live_snapshot(st, gw)        # one builder for Test / Evaluate / Run (#580)
        trace: list[dict] = []
        result = scheduler.evaluate(req.conditions, snap, req.match, trace)
        return {"result": result, "per_condition": trace}

    @app.post("/api/schedules/{sid}/run")
    def api_schedule_run(sid: str, gateway: str | None = Depends(_gateway_opt)):
        """Run a schedule's actions now, ignoring its window. Still honours the
        write gate — this performs real actions."""
        _guard_writes()
        st = _ha_store()
        entry = st.schedule(sid)
        if entry is None:
            raise HTTPException(status_code=404, detail=f"no schedule '{sid}'")
        # A schedule bound to a gateway runs there, whatever gateway the UI is showing
        # (#193). The query names the gateway only for an unbound or scope-"all" one;
        # with neither, nothing runs — never the default gateway (#379).
        bound = (entry.get("gateway_id") or None
                 if str(entry.get("gateway_scope") or "one").lower() != "all" else None)
        gw = _gw_or_404(bound or gateway)
        target_gw = gw.id
        # Tariff, const.* and derived values too, so guards and %vars% read as on the tick
        # (#580); before, Run now had only the gateway's and Home Assistant's values.
        snap = _live_snapshot(st, gw)
        host = _gw_host(target_gw)
        results = []
        if (entry.get("action") or {}).get("kind"):
            _dur = int(entry.get("duration_min") or 0)
            results.append(scheduler.run_action(
                entry["action"], settings=get_settings(), client=client,
                store=st, snapshot=snap, host=host, window_min=_dur,
                gateway_id=target_gw, schedule_id=entry["id"],
                schedule_name=entry["name"],
                window_end_ts=(time.time() + _dur * 60) if _dur else None))
        # Manual run simulates an entry fire: fire/both actions, honouring guards
        # (never exit-only actions, and never a guard that does not currently hold).
        results += scheduler._fire_ha_phase(entry, "fire", settings=get_settings(),
                                            client=client, store=st, snapshot=snap, host=host,
                                            gateway_id=target_gw)
        st.log_schedule_event(sid, entry["name"], "manual",
                              "; ".join(results) or "nothing to do")
        return {"results": results}

    # ── Battery Control (Force charge/discharge/standby via DIRECT Modbus WSet) ──
    # The local bridge speaks Modbus straight to the aGate (the proven
    # franklinwh-modbus library) — independent of the modbus-bridge service. Until
    # that path is installed + configured we report it plainly; the widget stays a
    # read-only control rather than a button that lies.
    # The staged Battery Command values, shared with Home Assistant's Battery Command
    # entities (#705); fresh for each app, as before.
    from . import battery_control as _bc_mod
    _bc_mod.reset_staged()
    _batt_cmd = _bc_mod.STAGED
    #: Availability per gateway host (#349): host -> {"ts", "val"}.
    _avail_cache: dict = {}

    def _avail_invalidate() -> None:
        """Drop the cached availability: the next GET re-checks once (#223)."""
        _avail_cache.clear()

    def _bc_is_enabled() -> bool:
        try:
            from . import battery_control
            return bool(battery_control.is_enabled())
        except Exception:  # noqa: BLE001
            return False

    def _modbus_host(gateway: str | None = None) -> str | None:
        # The aGate's Modbus interface is on the SAME host as its Direct-Connect
        # interface: the gateway's host (port 502 added by battery_control). For the
        # default gateway, battery_control applies the host override (#354), so a force
        # is recorded under the gateway's own host either way.
        try:
            return _gw_host(gateway)
        except HTTPException:
            raise
        except Exception:  # noqa: BLE001
            return None

    def _battery_force_status(host: str | None) -> dict:
        from . import battery_control
        if not host:
            return {"available": False, "reason": "no gateway host to reach over Modbus",
                    "state": "not_configured",
                    "hint": battery_control.CAPABILITY_HINTS["not_configured"]}
        return battery_control.status(host)

    #: How old the cached availability may get before a plain GET refreshes it, and the
    #: shortest gap between refreshes a client may ask for (#223).
    _AVAIL_MAX_AGE_S = 3600.0
    _AVAIL_MIN_GAP_S = 30.0

    @app.get("/api/battery/command")
    def api_battery_command_state(refresh: bool = Query(False),
                                  gateway: str = Depends(_gateway_q)):
        """The Battery Command state. Polled by every open browser tab, so it must not
        open the Modbus TCP Server (aGate :502) each time (#223): that made this bridge a
        second client every 30 s beside the Modbus Bridge.

        Availability and ratings come from a cache. It is refreshed with a real Modbus
        client connection only when empty, older than an hour, or on ``refresh=1``
        (Battery tab opened, or the user's Check), at most once per 30 s. A force
        re-checks capability itself, so a stale "available" cannot dispatch."""
        from . import battery_control
        host = _modbus_host(gateway)
        cur = battery_control.current(host) if host else {"active": "Not Active"}
        now = time.time()
        hit = _avail_cache.get(host) or {"ts": 0.0, "val": None}
        age = now - hit["ts"]
        if (hit["val"] is None or age > _AVAIL_MAX_AGE_S
                or (refresh and age > _AVAIL_MIN_GAP_S)):
            hit = _avail_cache[host] = {"ts": now, "val": _battery_force_status(host)}
        st = hit["val"] or {}
        # Every gateway this bridge holds a force on, for the top bar's Release in Site
        # view (#349). In-memory, no Modbus.
        held = [{"gateway_id": g.id, "label": g.label, "host": h, **battery_control.current(h)}
                for h in battery_control.held_hosts()
                for g in [next((x for x in state.gateways()
                                if h in (x.active_host, x.configured_host)), None)] if g]
        return {**_batt_cmd, "active": cur.get("active", "Not Active"),
                "watts": cur.get("watts"), "remaining_s": cur.get("remaining_s"),
                "active_target_soc": cur.get("target_soc"),
                "available": st.get("available", False), "reason": st.get("reason", ""),
                # Four states, because the remedy differs: not_configured / unreachable /
                # no_sunspec / ready. `available` is kept for existing callers and is
                # exactly `state == "ready"`.
                "state": st.get("state", "not_configured"), "hint": st.get("hint", ""),
                "max_charge_w": st.get("max_charge_w", 5000),
                "max_discharge_w": st.get("max_discharge_w", 5000),
                "checked_at": hit["ts"] or None, "held": held,
                "backend": cur.get("backend") if cur.get("active", "Not Active") != "Not Active"
                else None}

    @app.post("/api/battery/command")
    def api_battery_command(req: BatteryCmdReq, request: Request, dry: bool = Query(False),
                            gateway: str = Depends(_gateway_q)):
        """Store a control value, or (on the `battery_command` slug) execute it.
        Executing actually moves the battery, so it is gated on allow_writes and a
        reachable, configured Modbus path — otherwise it refuses with the reason."""
        slug, value = req.slug, req.value
        from . import battery_control
        # Parameter slugs just stage the value for the next command.
        staged = battery_control.stage(slug, value)
        if staged is not None:
            return staged
        if slug != "battery_command":
            raise HTTPException(status_code=422, detail=f"unknown slug '{slug}'")

        # Executing a Force/Release command — this MOVES the battery.
        _guard_writes()
        gw = _gw_or_404(gateway)       # the gateway on screen (#349), else the default
        from . import dispatch_ext
        from .publish import entities as _pub_entities
        backend = (req.backend or dispatch_ext.SUNSPEC).strip()
        if backend not in dispatch_ext.BACKENDS:
            raise HTTPException(status_code=422, detail=f"unknown backend '{backend}'")
        if backend == dispatch_ext.EXT and value not in ("Release", "Not Active"):
            sup = dispatch_ext.support(dispatch_ext.firmware_of(gw))
            if not sup["supported"]:
                return {"ok": False, "result": f"{dispatch_ext.NAME}: {sup['reason']}",
                        "active": _batt_cmd["active"]}
        host = _modbus_host(gateway)
        if not host:
            return {"ok": False, "result": "no gateway host to reach over Modbus",
                    "active": _batt_cmd["active"]}
        # Optional dry-run (?dry=1) computes the write without touching the battery.
        def _batt_soc():
            try:
                return (getattr(gw, "last_state", {}) or {}).get("soc")
            except Exception:  # noqa: BLE001
                return None
        try:
            store = _ha_store()
        except Exception:  # noqa: BLE001 — no store: the command still runs, unrecorded
            store = None
        by = _by(request)
        out = battery_control.run_command(
            value, host=host, gateway_id=gw.id, soc_getter=_batt_soc, store=store,
            dry_run=dry, ended_by=f"released {by} (Battery)", backend=backend,
            active_mode=_pub_entities.active_mode_name(getattr(gw, "last_summary", None)))
        if not dry:   # a person's write to the battery, in the Audit trail (#1181)
            _audit("battery_command", gateway=gw.id,
                   detail=(f"{value} ({dispatch_ext.NAME}) {by}" if backend == dispatch_ext.EXT
                           else f"{value} {by}"),
                   result=out.get("result", ""), ok=bool(out.get("ok")))
        if not out.get("ok"):
            _avail_invalidate()      # the path may have changed: re-check on the next GET
        return out

    @app.get("/api/battery/registers")
    def api_battery_registers(backend: str = Query("sunspec"),
                              gateway: str = Depends(_gateway_q)):
        """Control → Registers (#1209): the registers one dispatch path uses, read now.
        Opens the Modbus TCP Server (aGate :502) once, for reads only, and only when asked
        (the section opened, or Refresh): never polled."""
        from . import battery_control, dispatch_ext
        if backend not in dispatch_ext.BACKENDS:
            raise HTTPException(status_code=422, detail=f"unknown backend '{backend}'")
        return battery_control.register_view(_modbus_host(gateway), backend)

    @app.get("/api/ha/published")
    def api_ha_published():
        """What this bridge publishes to HA, so the two directions are not confused."""
        from .publish import entities as pub
        s = get_settings()
        return {
            "prefix": _identity.prefix(s),
            "discovery_prefix": s.ha_discovery_prefix,
            "mqtt_enabled": s.mqtt_enabled,
            "entities": [
                {"key": e["key"], "name": e["name"], "unit": e.get("unit"),
                 "device_class": e.get("device_class"), "writable": False}
                for e in pub.ENTITIES
            ],
        }

    @app.get("/api/device/model")
    def api_device_model(gateway: str = Depends(_gateway_q)):
        """Gateway model/SKU/region from ``SyHdVersion`` in the login manifest.

        Unknown ids report ``known: false`` with the raw value rather than a guess.
        """
        host = _gw_host(gateway)
        try:
            return client.device_model(get_settings(), host=host)
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))

    # Generator config writes — hardware-verified 2026-09-14 (1901 full-block RMW
    # with read-back). Verified on a site with NO generator fitted: the settings
    # persist, which is not the same as proving a generator acts on them.
    # No route installs or uninstalls the generator (genEn): that is the installer's job in
    # the FranklinWH app (owner 2026-11-27, #848).
    @app.put("/api/generator/window/{window}")
    def api_generator_window(window: int, req: GenWindowReq,
                             gateway: str = Depends(_gateway_q)):
        """Set one of the three generator operating windows."""
        _guard_writes()
        host = _gw_host(gateway)
        try:
            return _outcome(client.set_generator_window(get_settings(), window, req.enabled,
                                                        req.start, req.end, host=host))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        except client.AccessoryNotInstalled as e:  # nothing was sent (#875)
            raise HTTPException(status_code=409, detail=str(e))
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))

    @app.put("/api/generator/exercise")
    def api_generator_exercise(req: GenExerciseReq, gateway: str = Depends(_gateway_q)):
        """Set the generator maintenance/exercise run."""
        _guard_writes()
        host = _gw_host(gateway)
        changes = {k: v for k, v in req.model_dump().items() if v is not None}
        try:
            return _outcome(client.set_generator_exercise(get_settings(), host=host, **changes))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        except client.AccessoryNotInstalled as e:  # nothing was sent (#875)
            raise HTTPException(status_code=409, detail=str(e))
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))

    @app.put("/api/generator/soc")
    def api_generator_soc(req: GenSocReq, gateway: str = Depends(_gateway_q)):
        """Set generator auto start/stop SoC thresholds."""
        _guard_writes()
        host = _gw_host(gateway)
        try:
            return _outcome(client.set_generator_soc(get_settings(), req.start_below,
                                                     req.stop_above, host=host))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        except client.AccessoryNotInstalled as e:  # nothing was sent (#875)
            raise HTTPException(status_code=409, detail=str(e))
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))

    @app.get("/api/solar")
    def api_solar(gateway: str = Depends(_gateway_q)):
        """All things solar: PV inputs, remote solar/aPbox, relays, export limit.

        Groups fields the generic Live Points view cannot, because the firmware names
        them inconsistently (``installPV1port`` vs ``PV1RatedPower``, ``solarRelayStat``
        vs ``loadRelay1Stat``, and so on).
        """
        host = _gw_host(gateway)
        try:
            out = client.solar(get_settings(), host=host)
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))
        from . import site_location
        try:                                     # what the forecast uses (#583)
            _l = site_location.for_gateway(get_settings(), _gw_store(), gateway)   # #675
            out = {**out, "forecast_size": {"kwp": _l["kwp"], "source": _l["kwp_source"],
                                            "derived": _l["derived"]}}
        except Exception:  # noqa: BLE001
            pass
        return out

    @app.get("/api/solar/raw")
    def api_solar_raw(gateway: str = Depends(_gateway_q)):
        """Raw 1903 payload."""
        host = _gw_host(gateway)
        try:
            return client.read(get_settings(), "solar_pv", host=host)
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))

    @app.get("/api/circuits/raw")
    def api_circuits_raw(gateway: str = Depends(_gateway_q)):
        """Raw 1409 payload — the Smart Circuits counterpart to /api/generator/raw."""
        host = _gw_host(gateway)
        try:
            return client.read(get_settings(), "smart_circuits", host=host)
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))

    @app.get("/api/circuits/meter")
    def api_circuits_meter(gateway: str = Depends(_gateway_q)):
        """Raw 1411 metering for the Monitoring sub-view — one read, no config."""
        host = _gw_host(gateway)
        try:
            return client.read(get_settings(), "smart_circuit_meter", host=host)
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))

    # ── native smart circuits (FEAT-SMART-CIRCUITS phase 1) ──────────────────
    # Distinct from the /api/cloud/smart-circuits parity endpoints above: those
    # mirror the cloud shape exactly (always three keys, warts and all). These add
    # metering and presence detection, which the cloud surface has no room for.
    @app.get("/api/circuits")
    def api_circuits(gateway: str = Depends(_gateway_q)):
        """Smart circuits: config (1409) + metering (1411) + presence detection.

        Always returns all three circuits. ``present`` is True/False/None(unknown) with
        the evidence behind it — a circuit is never silently dropped, because "region
        has fewer circuits" and "no enclosure installed" look identical in the payload.
        """
        host = _gw_host(gateway)
        try:
            return client.circuits(get_settings(), host=host,
                                   override=get_settings().smart_circuit_count)
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))

    @app.post("/api/circuits/{circuit}/power")
    def api_circuit_power(circuit: int, req: CircuitPowerReq,
                          gateway: str = Depends(_gateway_q)):
        """Turn one circuit on/off — 1409 full-block RMW with read-back verification.

        Same proven write as /api/cloud/smart-circuit/state (live-verified 2026-08-08).
        NB: this flips the config flag; power only flows where a load is wired.
        """
        _guard_writes()
        host = _gw_host(gateway)
        try:
            return _outcome(client.set_smart_circuit(get_settings(), circuit, req.on, host=host))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))

    def _cloud_read(name, translate, gateway: str | None = None):
        """Read one local cmdType and run it through a cloud_compat translation fn.
        502 (clear detail) on device error — same contract as the rest of the facade."""
        host = _gw_host(gateway)
        try:
            payload = client.read(get_settings(), name, host=host)
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))
        return translate(payload)

    @app.get("/api/cloud/reserves")
    def api_cloud_reserves(gateway: str = Depends(_gateway_q)):
        """Cloud ``get_all_mode_soc`` shape: list of per-mode reserve dicts
        (workMode/name/soc/minSoc/maxSoc/editSocFlag/active) from local mode_list +
        mode_soc in one aGate session. 502 on device error."""
        return _read(client.cloud_reserves, gateway)

    @app.get("/api/cloud/tou")
    def api_cloud_tou(gateway: str = Depends(_gateway_q)):
        """Cloud ``get_gateway_tou_list`` envelope ({code, message, result}) from local
        mode_list (1726, → result.currendId + result.list) enriched with tou_schedule
        (1408) in one aGate session. 502 on device error."""
        return _read(client.cloud_tou, gateway)

    # ── FranklinWH TOU schedule from the Cloud API (cloud_tou.py) ───────────────────
    def _tou_gateway(gateway: str):
        """(gateway state, why not) — the TOU schedule is read for the gateway's own locked
        serial, and only when the cloud account is for that aGate (#351, #379)."""
        s = get_settings()
        if not (s.fwh_cloud_email and s.fwh_cloud_password):
            return None, ("Sign in to the FranklinWH cloud in Settings → Integrations → "
                          "FranklinWH Cloud API to read the TOU schedule.")
        gw = state.get_gateway(gateway)
        why = (providers.cloud_target_refusal(s, serial=gw.serial, serial_locked=gw.serial_locked,
                                              is_mock=gw.is_mock)
               if gw is not None else "This gateway isn't running.")
        return (None, why) if why else (gw, "")

    def _tou_view(gateway: str) -> dict:
        from . import cloud_tou
        gw, why = _tou_gateway(gateway)
        st = _gw_store()
        mode = ((gw.last_state or {}).get("mode") if gw else "") or (gw.cloud_mode if gw else "")
        out = {"available": gw is not None, "reason": why, "mode": mode or "",
               "tou_active": cloud_tou.is_tou(mode), "latest": None, "today": [],
               "conflicts": [], "bridge": {"spans": [], "clashes": []}, "history": [],
               "backups": [], "can_edit": bool(gw is not None
                                               and client.writes_enabled(get_settings()))}
        if gw is None or st is None:
            return out
        out["backups"] = st.cloud_tou_backups(gateway)
        out["dispatches"] = [{"id": k, "name": v} for k, v in cloud_tou.DISPATCH.items()]
        out["waves"] = list(cloud_tou.WAVE.values())
        cur = cloud_tou.latest(st, gateway)
        if cur is None:
            return out
        now = _site_now(gateway)
        entries = _ha_store().schedules()
        out.update(latest=cur, today=cloud_tou.blocks_with_rates(cur["schedule"], now.date()),
                   conflicts=cloud_tou.conflicts(cur["schedule"], entries, now, gateway),
                   bridge=cloud_tou.bridge_today(cur["schedule"], entries, now, gateway),
                   history=st.cloud_tou_history(gateway))
        return out

    @app.get("/api/cloud/tou/schedule")
    def api_cloud_tou_schedule(gateway: str = Depends(_gateway_q)):
        """The FranklinWH TOU schedule's latest copy (taken at start-up, when TOU mode is
        set, or on Sync now), today's blocks, the schedules that clash with it while TOU
        is on, and when each copy was taken. No cloud call."""
        return _tou_view(gateway)

    @app.post("/api/cloud/tou/schedule/sync")
    def api_cloud_tou_sync(gateway: str = Depends(_gateway_q)):
        """Read the TOU schedule from the cloud now (read-only) and keep a copy if it
        changed."""
        from . import cloud_tou
        gw, why = _tou_gateway(gateway)
        if gw is None:
            raise HTTPException(status_code=409, detail=why)
        try:
            cloud_tou.sync(_gw_store(), get_settings(), gateway, gw.serial, "manual")
        except providers.CloudLoginHeld as e:
            raise HTTPException(status_code=409, detail=str(e))
        except Exception as e:  # noqa: BLE001 — the dialog shows why
            raise HTTPException(status_code=502,
                                detail=f"Couldn't read the TOU schedule: {e}")
        return _tou_view(gateway)

    def _tou_write(action: str, gateway: str, detail: str, fn):
        """Run one TOU write (#421) and audit it, with its outcome; HTTP errors as the
        dialog shows them."""
        from . import cloud_tou  # noqa: F401
        gw, why = _tou_gateway(gateway)
        if gw is None:
            raise HTTPException(status_code=409, detail=why)
        try:
            out = fn(gw)
        except (ValueError, LookupError) as e:
            raise HTTPException(status_code=422, detail=str(e))
        except providers.CloudLoginHeld as e:
            raise HTTPException(status_code=409, detail=str(e))
        except Exception as e:  # noqa: BLE001 — the dialog shows why
            _audit(action, gateway=gateway, detail=detail, result=f"failed: {e}", ok=False)
            raise HTTPException(status_code=502, detail=f"Couldn't save the TOU schedule: {e}")
        _audit(action, gateway=gateway, detail=detail + f" (backup #{out['backup_id']})",
               result="saved, read back the same" if out["verified"]
               else "saved, but read back different: " + "; ".join(out["mismatch"]),
               ok=out["verified"])
        view = _tou_view(gateway)
        view.update(saved={k: out[k] for k in ("verified", "mismatch", "backup_id")})
        return view

    @app.post("/api/cloud/tou/schedule/day")
    def api_cloud_tou_save_day(req: TouDayReq, gateway: str = Depends(_gateway_q)):
        """Save one day type of one season of the FranklinWH TOU schedule in the cloud, or
        the first schedule when there is none (#421). Writes the cloud: a backup of the
        schedule as it was is kept first, and the result is read back and compared. It
        doesn't change the operating mode."""
        from . import cloud_tou
        _guard_writes()
        _guard_consequential(req.confirm, "save the FranklinWH TOU schedule")
        days = {1: "weekdays", 2: "weekends", 3: "every day"}[req.day_type]
        spans = ", ".join(f"{b.get('start')}–{b.get('end')} "
                          f"{cloud_tou.DISPATCH.get(b.get('dispatch_id'), '?')}"
                          for b in req.blocks)
        return _tou_write(
            "tou_schedule_save", gateway, f"month {req.month}, {days}: {spans}",
            lambda gw: cloud_tou.save_day(_gw_store(), get_settings(), gateway, gw.serial,
                                          month=req.month, day_type=req.day_type,
                                          blocks=req.blocks))

    @app.post("/api/cloud/tou/backups/{backup_id}/restore")
    def api_cloud_tou_restore(backup_id: int, req: TouRestoreReq,
                              gateway: str = Depends(_gateway_q)):
        """Put a backup of the FranklinWH TOU schedule back (the whole schedule), after
        backing up the schedule as it is now; read back and compared (#421)."""
        from . import cloud_tou
        _guard_writes()
        _guard_consequential(req.confirm, "restore the FranklinWH TOU schedule")
        return _tou_write(
            "tou_schedule_restore", gateway, f"backup #{backup_id}",
            lambda gw: cloud_tou.restore(_gw_store(), get_settings(), gateway, gw.serial,
                                         backup_id))

    @app.get("/api/cloud/tou/schedule/import")
    def api_cloud_tou_import_plan(gateway: str = Depends(_gateway_q),
                                  power_pct: float = Query(100, ge=1, le=100)):
        """What an import would create: disabled Force schedules for the charge, export
        and standby blocks; what Self-Consumption covers; what has no bridge action."""
        from . import cloud_tou
        cur = cloud_tou.latest(_gw_store(), gateway) if _gw_store() else None
        if cur is None:
            raise HTTPException(status_code=404, detail="No TOU schedule read yet: Sync now first.")
        return cloud_tou.import_plan(cur["schedule"], power_pct=power_pct)

    @app.post("/api/cloud/tou/schedule/import", status_code=201)
    def api_cloud_tou_import(req: TouImportReq, gateway: str = Depends(_gateway_q)):
        """Create the import's schedules, disabled, on this gateway. Nothing is written
        to the cloud or the aGate."""
        _guard_writes()
        plan = api_cloud_tou_import_plan(gateway, req.power_pct)
        made = [api_schedule_create(ScheduleReq(**e, gateway_id=gateway))
                for e in plan["entries"]]
        _audit("tou_import", gateway=gateway,
               detail=f"{len(made)} schedule(s) from the FranklinWH TOU schedule",
               result="created, disabled", ok=True)
        return {"created": [{"id": m["id"], "name": m["name"]} for m in made],
                "left_out": plan["left_out"]}

    # ── the TOU schedule as a tariff plan (#656 phase 2) ──────────────────────────
    @app.get("/api/cloud/tou/tariff/status")
    def api_cloud_tou_tariff_status():
        """The gateways whose TOU schedule can be imported (the cloud is signed in for
        them), each with its meter, and the plans whose schedule has changed since they
        were imported. No cloud call."""
        from . import cloud_tou
        st = _gw_store()
        rows = {g["id"]: g for g in (st.gateways() if st is not None else [])}
        out, latest = [], {}
        for g in get_gateways():
            gw, _why = _tou_gateway(g.id)
            if gw is None:
                continue
            out.append({"id": g.id, "label": g.label or g.id,
                        "meter_id": (rows.get(g.id) or {}).get("meter_id")})
        if st is not None:
            for g in get_gateways():
                cur = st.latest_cloud_tou(g.id)
                if cur is not None:
                    latest[g.id] = cur["id"]
        stale = {}
        for t in (st.tariffs() if st is not None else []):
            need = cloud_tou.reimport_needed(t, latest)
            if need:
                stale[t["id"]] = need
        return {"gateways": out, "reimport": stale}

    def _tou_tariff_copy(gateway: str) -> dict:
        """The latest copy, read once (Sync now) when there is none; 409 without the cloud."""
        from . import cloud_tou
        gw, why = _tou_gateway(gateway)
        if gw is None:
            raise HTTPException(status_code=409, detail=why)
        st = _gw_store()
        cur = cloud_tou.latest(st, gateway) if st is not None else None
        if cur is None:
            try:
                cur = cloud_tou.sync(st, get_settings(), gateway, gw.serial, "manual")
            except providers.CloudLoginHeld as e:
                raise HTTPException(status_code=409, detail=str(e))
            except Exception as e:  # noqa: BLE001 — the dialog shows why
                raise HTTPException(status_code=502,
                                    detail=f"Couldn't read the TOU schedule: {e}")
        return cur

    def _meter_site(meter_id: str | None) -> tuple[str | None, dict | None]:
        st = _ha_store()
        meters = st.meters()
        mid = meter_id or next((m["id"] for m in meters if m.get("is_default")),
                               meters[0]["id"] if meters else None)
        m = st.meter(mid) if mid else None
        if meter_id and m is None:
            raise HTTPException(422, f"no meter '{meter_id}'")
        return mid, (st.site(m["site_id"]) if m else None)

    @app.get("/api/cloud/tou/tariff")
    def api_cloud_tou_tariff(gateway: str = Depends(_gateway_q),
                             meter: str | None = Query(None)):
        """The import's pre-fill: the utility, tariff and country from the cloud, the
        seasons and rates from the latest copy, the guesses to confirm."""
        from . import cloud_tou
        cur = _tou_tariff_copy(gateway)
        mid, site = _meter_site(meter)
        today = _site_now(gateway).date()
        return {**cloud_tou.prefill(cur, site, today=today), "meter_id": mid,
                "gateway": gateway}

    def _tou_tariff_bundle(req: TouTariffReq):
        from . import cloud_tou
        cur = _tou_tariff_copy(req.gateway)
        mid, _site = _meter_site(req.meter_id)
        bundle = cloud_tou.to_profile(cur, req.answers, req.gateway)
        return cur, mid, bundle

    @app.post("/api/cloud/tou/tariff/check")
    def api_cloud_tou_tariff_check(req: TouTariffReq):
        """Check: the tariff check on the plan, what importing it does (the plan it ends),
        and today's price by hour. Changes nothing."""
        from . import cloud_tou, rate_model, tariff_io
        cur, mid, bundle = _tou_tariff_bundle(req)
        _u, tar, _tz = tariff_io.to_local(bundle["profile"])
        seasons = tar["pricing"]["seasons"]
        probs = cloud_tou.problems(cur) + rate_model.validate(seasons, None)
        now = _site_now(req.gateway).replace(minute=0, second=0, microsecond=0)
        hours = []
        for h in range(24):
            r = rate_model.resolve(seasons, now.replace(hour=h), 0)
            hours.append({"hour": h, "band": r.get("time_period_label"), "buy": r.get("buy"),
                          "sell": r.get("sell")})
        preview = None
        try:
            preview = api_tariff_import(TariffProfileImport(**bundle, meter_id=mid),
                                        dry_run=True)["preview"]
        except HTTPException as e:
            probs.append(str(e.detail))
        return {"problems": probs, "hours": hours, "preview": preview, "profile": bundle}

    @app.post("/api/cloud/tou/tariff/import", status_code=201)
    def api_cloud_tou_tariff_import(req: TouTariffReq):
        """Import as a plan of the meter, through the tariff import (one plan in force per
        meter; the current one ends the day before). Nothing is written to the cloud or
        the aGate."""
        _guard_writes()
        _cur, mid, bundle = _tou_tariff_bundle(req)
        out = api_tariff_import(TariffProfileImport(**bundle, meter_id=mid), dry_run=False)
        _audit("tou_tariff_import", gateway=req.gateway,
               detail=f"\"{bundle['profile']['name']}\" from the FranklinWH TOU schedule",
               result="imported", ok=True)
        return out

    @app.get("/api/cloud/mode")
    def api_cloud_mode(requestedMode: int | None = Query(None),
                       gateway: str = Depends(_gateway_q)):
        """Cloud ``get_mode`` flat dict from local power_flow + mode_list (+ mode_soc,
        tou_schedule) in one aGate session. Active mode by default; ``?requestedMode=``
        (cloud workMode 1/2/3) queries a specific mode. 502 on device error."""
        host = _gw_host(gateway)
        try:
            return client.cloud_mode(get_settings(), requestedMode, host=host)
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))

    @app.get("/api/cloud/runtime")
    def api_cloud_runtime(gateway: str = Depends(_gateway_q)):
        """Cloud ``get_runtime_data`` shape from local ibg_run_status (1708)."""
        return _cloud_read("ibg_run_status", cloud_compat.runtime_from_ibg_run_status,
                           gateway)

    @app.get("/api/cloud/power-info")
    def api_cloud_power_info(gateway: str = Depends(_gateway_q)):
        """Cloud ``get_power_info`` (raw 211) shape from local relay_status (1710)."""
        return _cloud_read("relay_status", cloud_compat.power_info_from_relay_status,
                           gateway)

    @app.get("/api/cloud/device-info")
    def api_cloud_device_info(gateway: str = Depends(_gateway_q)):
        """Cloud ``get_device_info`` passthrough from local device_info (1116)."""
        return _cloud_read("device_info", cloud_compat.device_info_passthrough, gateway)

    @app.get("/api/cloud/network")
    def api_cloud_network(gateway: str = Depends(_gateway_q)):
        """Cloud ``get_network_info`` shape (currentNetType/wifi/eth0/eth1/operator/
        awsStatus) from local network_interfaces (1118)."""
        return _cloud_read("network_interfaces", cloud_compat.network_from_interfaces,
                           gateway)

    def _redact_cloud_config(cc):
        """Keep the AWS-IoT endpoint/region; never render a secret. A credential field is shown
        as ``***set***`` when present, so the diagnostic says "configured" without leaking it."""
        if not isinstance(cc, dict):
            return None
        secret = ("pw", "pass", "secret", "key", "cert", "token", "cred", "psk", "sign")
        out = {}
        for k, v in cc.items():
            if any(t in str(k).lower() for t in secret):
                out[k] = "***set***" if v not in (None, "", 0) else None
            else:
                out[k] = v
        return out

    def _bridge_ip_toward(host: str) -> str | None:
        """The bridge's own LAN IP on the path to the aGate (UDP connect → getsockname; no
        packet is actually sent). None if it can't be resolved."""
        import socket
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.connect(client._split_hostport(host, get_settings().fwh_port))
                return s.getsockname()[0]
            finally:
                s.close()
        except Exception:  # noqa: BLE001
            return None

    def _active_link(conn) -> str | None:
        """Which physical link is carrying traffic, from the reliable per-link flags (1113)."""
        if not isinstance(conn, dict):
            return None
        if conn.get("wifiConnectRouterStatus") == 1:
            return "wifi"
        if conn.get("EthConnectRouterStatus") == 1:
            return "eth"
        if conn.get("4GConnectBSStatus") == 1:
            return "4g"
        return None

    @app.get("/api/network")
    def api_network(request: Request, gateway: str = Depends(_gateway_q)):
        """Consolidated on-LAN network diagnostics for the selected aGate — the local answer to
        the Cloud CLI's network view, plus reachability the cloud can't see. In one session:
        reachability (:9000/:502 + latency), the router→internet→cloud chain (1113), interfaces
        + signal (1118), switches (1119), AWS-IoT endpoint (1121, redacted). Plus a ``topology``
        block (nodes + edges + ports) for the Network diagram, and the bridge's uptime."""
        s = get_settings()
        host = _gw_host(gateway)
        gw = _gw_or_404(gateway)
        nb = client.network_bundle(s, host=host)
        # A fresh 1118 read: the 4G facts and the cached network state from it at once,
        # not at the poller's next 10-minute read. Never for a mock, as the poller.
        if (nb.get("reachability") or {}).get("sendmqtt_9000") and \
                isinstance(nb.get("interfaces_raw"), dict) and not getattr(gw, "is_mock", False):
            try:
                troubleshoot.note_fresh_network(gw, troubleshoot.net_state_from_reads(nb))
            except Exception as e:  # noqa: BLE001 — never fails the Network tab
                log.debug("[%s] Network probe not noted: %s", gw.id, e)
        # #1183: a change noted after this (not the one this read itself found) makes
        # these results stale; the Network tab compares the two.
        nb["probe_ts"] = time.time()
        raw_if = nb.pop("interfaces_raw", None)
        nb["interfaces"] = cloud_compat.network_from_interfaces(raw_if) if isinstance(raw_if, dict) else None
        nb["cloud"] = _redact_cloud_config(nb.get("cloud"))
        reach = nb.get("reachability") or {}
        # :502 judged against the time the aGate's link last came up: a success from
        # before an outage is "unknown", not green (#617). Still no :502 probe (#221).
        try:
            _ls = _ha_store().link_state(gateway) or {}
            _last_out = _ha_store().link_outages(gateway, leg="local_9000", limit=1)
        except Exception:  # noqa: BLE001 — link history is optional; never fail the diagram
            _ls, _last_out = {}, []
        _up_since = _last_out[0].get("ended_ts") if _last_out else None
        _link_up = bool(reach.get("sendmqtt_9000")) and _ls.get("state") != "down"
        reach["modbus_502_state"] = client.modbus_502_state(
            reach.get("modbus_502"), reach.get("modbus_502_at"),
            link_up=_link_up, up_since=_up_since)
        aws_connected = bool((nb.get("interfaces") or {}).get("awsStatus") == 1)
        cloud = nb.get("cloud") or {}
        host_ip = (host or "").split(":")[0]
        try:
            ha_rows = [ha_instances.redact(r) for r in _ha_store().ha_instances()]
        except Exception:  # noqa: BLE001 — HA roster is optional; never fail the diagram
            ha_rows = []
        try:
            from .publish import entities as _ent
            _grp = _ent.enabled_from_store(_ha_store())
            _cfgs, _, _ = _ent.discovery_configs("n", _ent.device_info("n", "s"),
                                                 "franklinwh", "homeassistant", _grp)
            ha_exposed = len(_cfgs)
        except Exception:  # noqa: BLE001 — count is a nicety; never fail the diagram
            ha_exposed = None
        # Prefer the ACTUAL count the running publisher pushed for THIS gateway (the synthetic
        # discovery_configs above uses a placeholder device, so it undercounts per-aPower/2-device
        # setups — that was the wrong "21 entities").
        _pub_n = getattr(gw, "published_entities", None)
        if _pub_n is not None:
            ha_exposed = _pub_n
        _mqtt_on = bool(s.mqtt_enabled)
        _mqtt_up = bool(getattr(gw, "mqtt_connected", False))
        if not (_mqtt_on and _mqtt_up):
            ha_exposed = None     # nothing is being published now: no stale count (#941)
        nb["topology"] = {
            # aGate ← LAN → Bridge ← browser/MQTT ; aGate → AWS IoT ; account → FleetView cloud
            "agate": {"ip": host_ip, "link": _active_link(nb.get("connectivity")),
                      # modbus_502 is deliberately NOT cast: None means "not probed"
                      # and bool() would turn that into a confident "down" (#30).
                      "ports": {"local_api_9000": bool(reach.get("sendmqtt_9000")),
                                "modbus_502": reach.get("modbus_502"),
                                "modbus_502_state": reach.get("modbus_502_state"),
                                "modbus_502_at": reach.get("modbus_502_at")},
                      "latency_ms": reach.get("latency_ms")},
            "bridge": {"ip": _bridge_ip_toward(host_ip), "http_port": s.http_port,
                       "uptime_s": round(time.time() - _STARTED_AT, 1),
                       "mqtt_connected": bool(getattr(gw, "mqtt_connected", False))},
            "browser": {"ip": request.client.host if request.client else None},
            "mqtt": {"host": s.mqtt_host, "port": s.mqtt_port,
                     "enabled": bool(s.mqtt_enabled),
                     "connected": bool(getattr(gw, "mqtt_connected", False))},
            "iot": {"endpoint": cloud.get("serverAddr"), "port": cloud.get("serverPort"),
                    "connected": aws_connected},   # aGate firmware → FranklinWH cloud (AWS IoT)
            "cloud_api": {"configured": bool(s.fwh_cloud_email),
                          "cf_pop": _latest_cf_pop()},   # FleetView/Cloud API CloudFront edge PoP
            # Home Assistant sees the aGate two ways: MQTT discovery (broker → HA) and a direct
            # REST link (bridge → HA) for actionable notifications + service calls.
            "home_assistant": {
                "install": "addon" if environment.IS_HA_ADDON else "standalone",
                "configured": bool(ha_rows),
                "count": len(ha_rows),
                "via_mqtt": bool(s.mqtt_enabled),
                "published_entities": ha_exposed,   # entities the bridge PUBLISHES to HA via MQTT discovery (NOT the exposed/read count)
                "instances": [{"name": r.get("name"),
                               "host": (urlparse(r.get("base_url") or "").netloc or None),
                               "enabled": bool(r.get("enabled")),
                               "has_token": bool(r.get("has_token"))}
                              for r in ha_rows if r.get("enabled")],
            },
            "links": _topology_links(gateway, s, reach,
                                     (nb.get("interfaces") or {}).get("awsStatus"), _ls, ha_rows,
                                     _mqtt_on, _mqtt_up, _pub_n),
        }
        return nb

    def _topology_links(gateway, s, reach, aws_status, link_state, ha_rows,
                        mqtt_on, mqtt_up, published):
        """Each Topology link's state (#941): ``up`` connected, ``down`` set up but not
        connected, ``lost`` connected earlier and not now, ``off`` not set up, ``unknown``
        not measured. The diagram colours them; nothing here touches a device."""
        dc_up = bool(reach.get("sendmqtt_9000"))
        dc = "up" if dc_up else ("lost" if (link_state or {}).get("last_ok_ts") else "down")
        mb = {"up": "up", "down": "down", "unknown": "unknown"}.get(reach.get("modbus_502_state"), "off")
        mqtt = "off" if not mqtt_on else ("up" if mqtt_up else ("lost" if published is not None else "down"))
        try:
            from . import providers as _prov
            auth = _prov.cloud_auth_status().get("state")
            held = _prov.cloud_hold().get("active")
        except Exception:  # noqa: BLE001 — never fail the diagram
            auth, held = None, False
        if not s.fwh_cloud_email:
            cloud = "off"
        elif held or auth in ("invalid", "locked"):
            cloud = "down"
        else:
            cloud = "up" if auth == "valid" else "unknown"
        enabled = [r for r in ha_rows if r.get("enabled")]
        if not enabled:
            ha = "off"
        else:
            from . import actionable
            n = actionable.notifier()
            try:
                st = n.listener_status() if n is not None else None
            except Exception:  # noqa: BLE001
                st = None
            if st is None:
                ha = "unknown"
            else:
                ha = "up" if any((st.get(r["id"]) or {}).get("connected") for r in enabled) else "down"
        # The aGate's own report; a field it didn't send is not evidence of a down link (#302).
        aws = "unknown" if aws_status is None else ("up" if aws_status == 1 else "down")
        return {"aws_iot": aws, "cloud_api": cloud,
                "direct_connect": dc, "modbus": mb, "web_ui": "up", "mqtt": mqtt,
                "ha_rest": ha, "ha_taps": ha,
                "ha_discovery": "off" if not mqtt_on else (mqtt if enabled else "off")}

    def _latest_cf_pop():
        """The most-recent CloudFront PoP the bridge's cloud calls hit, or None."""
        try:
            from . import cloud_pop
            return cloud_pop.summary(_ha_store(), window_days=30).get("current_pop")
        except Exception:  # noqa: BLE001
            return None

    @app.get("/api/cloud/pop")
    def api_cloud_pop(window_days: int = Query(30, ge=1, le=90),
                      period: str | None = Query(None, pattern="^(today|7d|30d|all)$")):
        """CloudFront PoP edge drill-down for the FleetView/Cloud API path — current PoP, PoP
        distribution, edge transitions, cache-hit rate — and the cloud call counters (``api``:
        calls by verb, errors by type, retries, token refreshes), aggregated from the
        background cloud poll. ``period`` (today / 7d / 30d / all kept) overrides
        ``window_days``; ``locations`` places each PoP at its city for the map. ``samples:0`` until the poller (needs cloud creds) has run at least once."""
        from . import cloud_pop
        s = get_settings()
        out = cloud_pop.summary(_ha_store(), window_days=window_days, period=period)
        out["cloud_creds"] = bool(s.fwh_cloud_email and s.fwh_cloud_password)
        return out

    @app.get("/api/diagnostics/connections")
    def api_diagnostics_connections(gateway: str = Depends(_gateway_q)):
        """This bridge's connections to the gateway's aGate over the last day, and which
        part opened them (#1095): open now, by part, peaks, opened in the last hour, a
        series of the open count. Recorded in-process; nothing is opened to answer. Only
        this bridge's own connections."""
        from . import conn_monitor
        gw = _gw_or_404(gateway)
        hosts = [(h or "").split(":")[0] for h in (gw.active_host, gw.configured_host)]
        return {"gateway": gw.id, **conn_monitor.snapshot(hosts)}

    @app.get("/api/diagnostics/connections/blackbox")
    def api_diagnostics_blackbox(gateway: str = Depends(_gateway_q)):
        """The black boxes (#1095): this bridge's connections to the aGate in the 15
        minutes before each drop-out, up to its recovery. Newest first, without events."""
        from . import conn_monitor
        return {"gateway": gateway, "boxes": conn_monitor.boxes(gateway),
                "before_s": conn_monitor.BOX_BEFORE_S, "kept": conn_monitor.BOX_KEEP}

    @app.get("/api/diagnostics/connections/blackbox/{box_id}")
    def api_diagnostics_blackbox_one(box_id: str, gateway: str = Depends(_gateway_q)):
        from . import conn_monitor
        b = conn_monitor.box(gateway, box_id)
        if b is None:
            raise HTTPException(status_code=404, detail="no such black box for this gateway")
        return b

    @app.get("/api/diagnostics/link")
    def api_diagnostics_link(gateway: str | None = Depends(_gateway_opt)):
        """Reachability and load (#123): per gateway (or the one named), a timed ping and a
        timed TCP connect to :9000, and how many TCP connections this bridge holds to it by
        port — Direct Connect :9000 and the aGate Modbus TCP Server :502 (counted from
        existing sockets, never opened). Plus the bridge process's CPU, memory, threads and
        open files. Read-only; mocks are listed without probing."""
        from . import diagnostics as _dg
        gws = [_gw_or_404(gateway)] if gateway else list(get_gateways() or [])
        rows = []
        for g in gws:
            host = (g.active_host or g.configured_host or "")
            row = {"id": g.id, "label": g.label, "is_mock": bool(g.is_mock)}
            if not g.is_mock and host:
                row.update(_dg.probe(host))
                row["connections"] = _dg.connections_to(host)
            rows.append(row)
        return {"gateways": rows, "bridge": _dg.resources(), "ts": time.time()}

    # -- Troubleshoot (#614): unreachable or on 4G --------------------------------
    def _is_admin(request: Request) -> bool:
        """Whether this viewer may reconnect: their role, or admin where nobody is signed
        in (Security off, not HA's sidebar) — as the security middleware decides."""
        p = getattr(request.state, "principal", None)
        return security.can(p["role"] if p else "admin", "POST",
                            "/api/troubleshoot/reconnect-wifi")

    def _cloud_why_not(gw: GatewayState) -> str | None:
        """Why the cloud can't be asked about this gateway, or None."""
        s = get_settings()
        if not (s.fwh_cloud_email and s.fwh_cloud_password):
            return "No FranklinWH cloud account in the bridge (Settings → Integrations)."
        refused = _cloud_target_refusal(gw)
        if refused:
            return refused
        if providers.cloud_auth_status().get("state") in ("locked", "invalid"):
            return "The FranklinWH cloud sign-in isn't working (Settings → Integrations)."
        return None

    @app.get("/api/troubleshoot/connectivity")
    def api_troubleshoot_connectivity(request: Request, gateway: str = Depends(_gateway_q)):
        """The Troubleshoot panel's verdict (#614): the bridge's own LAN link to the aGate,
        and what the FranklinWH cloud says it is connected through (Wi-Fi / Ethernet / 4G,
        online or offline). On 4G while the LAN works it publishes the AGATE_ON_4G fact.
        Read-only: connection type and status, and the stored Wi-Fi network's name for
        Reconnect to Wi-Fi — never its password. A cloud failure is shown, never a 500."""
        gw = _gw_or_404(gateway)
        lan = troubleshoot.lan_state(db.get_store(get_settings()), gw.id,
                                     poll_interval_s=get_settings().poll_interval)
        why = _cloud_why_not(gw)
        got, asked = None, False
        if why is None:
            s = get_settings()
            try:
                from . import cloud_status
                got = cloud_status.read_connectivity(s.fwh_cloud_email, s.fwh_cloud_password,
                                                     gw.serial)
            except Exception as e:  # noqa: BLE001 — shown in the panel
                log.warning("Cloud call failed: connectivity — %s: %s", type(e).__name__, e)
                why, asked = f"The FranklinWH cloud didn't answer: {type(e).__name__}", True
        cloud = troubleshoot.cloud_block(got, reason=why, asked=asked)
        v = troubleshoot.verdict(lan, cloud, (gw.last_state or {}).get("net_cloud_via"),
                                 getattr(gw, "net_read_ts", None))
        troubleshoot.note_cloud_verdict(gw.id, v, cloud)
        ssid = (got or {}).get("stored_ssid") if cloud.get("connection") == "4g" else None
        route = "cloud" if ssid else None
        # #999: when the aGate answers on the LAN, reconnect there (Direct Connect); the
        # cloud stays the route when it doesn't, as before.
        if v.get("code") == "on_4g" and lan.get("up"):
            try:
                from . import wifi_lan
                lan_ssid = wifi_lan.saved_ssid(get_settings(), gw.active_host or gw.configured_host)
            except Exception as e:  # noqa: BLE001 — the cloud route (or the app) remains
                log.info("[%s] Troubleshoot: saved Wi-Fi not read on the LAN: %s",
                         gw.id, type(e).__name__)
                lan_ssid = None
            if lan_ssid:
                ssid, route = lan_ssid, "lan"
        return {"gateway": gw.id, "label": gw.label or gw.id, "lan": lan, "cloud": cloud,
                "verdict": v, "stored_ssid": ssid, "can_reconnect": bool(ssid),
                "route": route, "admin": _is_admin(request), "checked_ts": time.time()}

    @app.get("/api/troubleshoot/health")
    def api_troubleshoot_health(gateway: str = Depends(_gateway_q)):
        """The panel's Health check (#614): LAN reachability, the local API (:9000), the
        aGate's own cloud link and the last good poll, each pass/fail. One fresh session;
        the Modbus TCP Server (aGate :502) is not probed."""
        gw = _gw_or_404(gateway)
        s = get_settings()
        check = client.link_check(s, host=gw.active_host or gw.configured_host)
        lan = troubleshoot.lan_state(db.get_store(get_settings()), gw.id,
                                     poll_interval_s=s.poll_interval)
        return {"gateway": gw.id, "checked_ts": time.time(),
                "checks": troubleshoot.health(check, lan, s.poll_interval,
                                                port=s.fwh_port)}

    @app.post("/api/troubleshoot/reconnect-wifi", status_code=202)
    def api_troubleshoot_reconnect_wifi(req: ReconnectWifiReq,
                                        gateway: str = Depends(_gateway_q)):
        """Reconnect to Wi-Fi (#614), admin only: franklinwh-cloud ``switch_to_wifi(ssid,
        password=None, confirm=True)`` puts the aGate back on the network it stores, with
        the password it stores. The library refuses without a fallback and confirms the
        link; that takes minutes, so this starts it (202) and GET gives the result.
        428 without confirm; 409 when the cloud can't act for this gateway or one is
        already running."""
        _guard_writes()
        _guard_consequential(req.confirm, "reconnect the aGate to Wi-Fi")
        gw = _gw_or_404(gateway)
        why = _cloud_why_not(gw)
        if why:
            raise HTTPException(status_code=409, detail=why)
        s = get_settings()
        from . import cloud_status
        email, pw, serial, ssid = s.fwh_cloud_email, s.fwh_cloud_password, gw.serial, req.ssid
        _audit("wifi_reconnect", gateway=gw.id, detail="stored Wi-Fi network (cloud)",
               result="started")

        def _done(res: dict) -> None:
            _audit("wifi_reconnect", gateway=gw.id, detail="stored Wi-Fi network (cloud)",
                   result=res["outcome"], ok=bool(res["ok"]))
            from . import wifi_auto          # a success starts automatic tries over (#999)
            wifi_auto.on_manual_result(gw.id, res)

        if not troubleshoot.start(gw.id, lambda: cloud_status.switch_wifi(email, pw, serial, ssid),
                                  on_done=_done):
            raise HTTPException(status_code=409, detail="A reconnect is already running.")
        return troubleshoot.job(gw.id)

    @app.get("/api/troubleshoot/reconnect-wifi")
    def api_troubleshoot_reconnect_status(gateway: str = Depends(_gateway_q)):
        """The last Reconnect to Wi-Fi for this gateway: ``state`` idle / running / done,
        and ``result`` when done."""
        return troubleshoot.job(_gw_or_404(gateway).id)

    # -- Network → Gateway to cloud (#999, #1078): reconnect on the LAN, over Direct Connect -------------
    def _wifi_admin(request: Request) -> bool:
        p = getattr(request.state, "principal", None)
        return security.can(p["role"] if p else "admin", "POST", "/api/network/wifi/reconnect")

    @app.get("/api/network/wifi")
    def api_network_wifi(request: Request, gateway: str = Depends(_gateway_q)):
        """The Wi-Fi tab (#999): the saved network's name (1111; its password is dropped as
        it is read, never returned), the link in use, whether another link takes over if
        Wi-Fi fails (the library's check), the last scan's signal for the saved network,
        and the running or last attempt. A failed read is shown, never a 500."""
        from . import wifi_lan
        gw = _gw_or_404(gateway)
        out: dict = {"gateway": gw.id, "admin": _wifi_admin(request),
                     "job": troubleshoot.job(gw.id)}
        try:
            out.update(wifi_lan.saved(get_settings(), gw.active_host or gw.configured_host, gw.id))
            from . import wifi_auto
            wifi_auto.note_ssid(gw.id, out.get("ssid"))
        except Exception as e:  # noqa: BLE001 — shown on the tab
            out.update(ssid=None, error=f"The aGate didn't answer: {type(e).__name__}")
        return out

    # -- Automatic Wi-Fi tries (#999 Phase 2) -----------------------------------------
    @app.get("/api/network/wifi/auto")
    def api_network_wifi_auto(gateway: str = Depends(_gateway_q)):
        """Automatic Wi-Fi tries for this gateway: on or off, the state (waiting,
        scheduled, trying, limit, paused, not_today, no_saved, four_g_only, off) and why,
        the next try, tries today, and the recent tries. No device read."""
        from . import wifi_auto
        return wifi_auto.status(db.get_store(get_settings()), _gw_or_404(gateway).id)

    @app.put("/api/network/wifi/auto")
    def api_network_wifi_auto_put(req: WifiAutoReq, gateway: str = Depends(_gateway_q)):
        """Admin only: turn automatic tries on or off for this gateway."""
        from . import wifi_auto
        _guard_writes()
        gid = _gw_or_404(gateway).id
        out = wifi_auto.set_enabled(db.get_store(get_settings()), gid, req.enabled)
        _audit("wifi_auto_setting", gateway=gid, detail="automatic Wi-Fi tries",
               result="on" if req.enabled else "off", ok=True)
        return out

    @app.post("/api/network/wifi/auto/resume")
    def api_network_wifi_auto_resume(gateway: str = Depends(_gateway_q)):
        """Admin only: Resume automatic tries after a pause or Not today, from the first
        step."""
        from . import wifi_auto
        _guard_writes()
        gid = _gw_or_404(gateway).id
        out = wifi_auto.resume(db.get_store(get_settings()), gid, by="ui")
        _audit("wifi_auto_resume", gateway=gid, detail="automatic Wi-Fi tries",
               result="resumed", ok=True)
        return out

    @app.post("/api/network/wifi/scan")
    def api_network_wifi_scan(gateway: str = Depends(_gateway_q)):
        """Admin only: one aGate Wi-Fi scan (1109, 12-15 s), ranked by signal, kept in
        memory for the check before Connect. It shows what the aGate hears."""
        from . import wifi_lan
        gw = _gw_or_404(gateway)
        try:
            return wifi_lan.scan(get_settings(), gw.active_host or gw.configured_host, gw.id)
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=f"The aGate didn't answer the scan: "
                                                        f"{type(e).__name__}") from None

    @app.get("/api/network/wifi/preflight")
    def api_network_wifi_preflight(ssid: str = Query(..., min_length=1, max_length=64),
                                   gateway: str = Depends(_gateway_q)):
        """The library's check before writing ``ssid``: another link must take over if it
        fails, and the last scan must see the network at 30 % or better. 409 before a scan."""
        from . import wifi_lan
        gw = _gw_or_404(gateway)
        try:
            got = wifi_lan.preflight(get_settings(), gw.active_host or gw.configured_host,
                                     gw.id, ssid)
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=f"The aGate didn't answer: "
                                                        f"{type(e).__name__}") from None
        if got is None:
            raise HTTPException(status_code=409, detail="Scan first: the check needs the "
                                                        "aGate's scan.")
        return got

    def _wifi_done(gw_id: str, action: str, detail: str):
        def _done(res: dict) -> None:
            _audit(action, gateway=gw_id, detail=detail, result=res["outcome"],
                   ok=bool(res["ok"]))
            from . import wifi_auto          # a success starts automatic tries over (#999)
            wifi_auto.on_manual_result(gw_id, res)
        return _done

    @app.post("/api/network/wifi/reconnect", status_code=202)
    def api_network_wifi_reconnect(req: ReconnectWifiReq, gateway: str = Depends(_gateway_q)):
        """Reconnect to the saved network on the LAN (#999), admin only: the library's
        ``switch_to_wifi(ssid, use_stored=True)`` re-sends the network and password the aGate
        stores, once, after its check, then confirms the link for up to 3 minutes. It starts
        here (202); GET gives the steps and the result. Never resent. 428 without confirm;
        409 while an attempt runs (on either route)."""
        _guard_writes()
        _guard_consequential(req.confirm, "reconnect the aGate to Wi-Fi")
        from . import wifi_lan
        gw = _gw_or_404(gateway)
        detail = "stored Wi-Fi network (LAN)"
        if troubleshoot.job(gw.id).get("state") == "running":
            raise HTTPException(status_code=409, detail="A reconnect is already running.")
        _audit("wifi_reconnect", gateway=gw.id, detail=detail, result="started")
        if not wifi_lan.start(get_settings(), gw.active_host or gw.configured_host, gw.id,
                              req.ssid, on_done=_wifi_done(gw.id, "wifi_reconnect", detail)):
            raise HTTPException(status_code=409, detail="A reconnect is already running.")
        return troubleshoot.job(gw.id)

    @app.get("/api/network/wifi/reconnect")
    def api_network_wifi_reconnect_status(gateway: str = Depends(_gateway_q)):
        """The running or last attempt for this gateway: ``state``, ``route``, ``steps``
        (times only) and ``result``."""
        return troubleshoot.job(_gw_or_404(gateway).id)

    @app.post("/api/network/wifi/connect", status_code=202)
    async def api_network_wifi_connect(request: Request, gateway: str = Depends(_gateway_q)):
        """Choose another network (#999), admin only: ``{ssid, password, confirm}`` sent to
        the aGate once through the library (1111, Configure), after its check against the
        last scan. The body is read here, not by a model, so no refusal can echo the
        password; it is never logged, stored, audited or returned."""
        _guard_writes()
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            body = None
        if not isinstance(body, dict):
            raise HTTPException(status_code=422, detail="Send {ssid, password, confirm}.")
        ssid, pw = body.get("ssid"), body.get("password")
        if not isinstance(ssid, str) or not 1 <= len(ssid) <= 32:
            raise HTTPException(status_code=422, detail="ssid: 1 to 32 characters.")
        if not isinstance(pw, str) or len(pw) > 63:
            raise HTTPException(status_code=422, detail="password: up to 63 characters.")
        _guard_consequential(body.get("confirm") is True, "connect the aGate to a Wi-Fi network")
        from . import wifi_lan
        gw = _gw_or_404(gateway)
        if wifi_lan.last_scan(gw.id) is None:
            raise HTTPException(status_code=409, detail="Scan first: the check needs the "
                                                        "aGate's scan.")
        detail = "chosen Wi-Fi network (LAN)"
        if troubleshoot.job(gw.id).get("state") == "running":
            raise HTTPException(status_code=409, detail="A reconnect is already running.")
        _audit("wifi_choose", gateway=gw.id, detail=detail, result="started")
        if not wifi_lan.start(get_settings(), gw.active_host or gw.configured_host, gw.id,
                              ssid, pw, on_done=_wifi_done(gw.id, "wifi_choose", detail)):
            raise HTTPException(status_code=409, detail="A reconnect is already running.")
        return troubleshoot.job(gw.id)

    @app.get("/api/network/ping")
    def api_network_ping(gateway: str = Depends(_gateway_q), count: int = Query(5, ge=1, le=20),
                         run: str = Query("", max_length=64)):
        """Latency test: N sendMqtt round-trips to the aGate in one session. Returns per-sample
        ms + min/avg/max + loss%. The on-LAN equivalent of a ping to the Direct-Connect API.
        ``run``: the live ping's id (Watch, #730): one run per gateway (409 while another
        is running), ended after 15 min (410)."""
        from . import live_ping
        s = get_settings()
        host = _gw_host(gateway)
        if run:
            got = live_ping.claim_run(_gw_or_404(gateway).id, run)
            if got == "busy":
                raise HTTPException(409, "Another live ping is running for this gateway")
            if got == "expired":
                raise HTTPException(410, "The live ping stopped by itself after 15 minutes")
        samples: list = []
        try:
            with client._client(s, host) as c:
                c.login()
                for _ in range(count):
                    try:
                        t0 = time.time()
                        c.power_flow()
                        samples.append(round((time.time() - t0) * 1000, 1))
                    except (OSError, TransportError, TimeoutError):
                        samples.append(None)
        except (OSError, TransportError, TimeoutError):
            samples = [None] * count
        ok = [x for x in samples if x is not None]
        return {"host": host, "count": count, "samples": samples,
                "min": min(ok) if ok else None,
                "avg": round(sum(ok) / len(ok), 1) if ok else None,
                "max": max(ok) if ok else None,
                "loss_pct": round(100 * (count - len(ok)) / count, 1) if count else 0}

    @app.post("/api/network/ping/stop")
    def api_network_ping_stop(gateway: str = Depends(_gateway_q), run: str = Query(..., max_length=64)):
        """Stop a live ping (#730): frees the gateway for another run at once."""
        from . import live_ping
        live_ping.release_run(_gw_or_404(gateway).id, run)
        return {"ok": True}

    def _four_g_view(gateway: str) -> dict:
        from . import troubleshoot
        gw = state.get_gateway(gateway) if gateway else state.default_gateway()
        net = (gw.last_state or {}) if gw else {}
        return {**troubleshoot.four_g_settings(gateway),
                "suggest_only": troubleshoot.suggest_4g_only(net),
                "on_4g_since": troubleshoot.on_4g_since(gateway)}

    @app.get("/api/network/4g")
    def api_network_4g(gateway: str = Depends(_gateway_q)):
        """The gateway's 4G settings (#944): ``only`` (a 4G-only site: no 4G alerts, 4G
        down is critical), ``after_min`` (the still-on-4G alert's threshold), whether the
        last network read looks like a 4G-only site (a suggestion to confirm), and when the
        current run on 4G began. No device read."""
        return _four_g_view(gateway)

    @app.put("/api/network/4g")
    def api_network_4g_put(req: FourGReq, gateway: str = Depends(_gateway_q)):
        from . import troubleshoot
        _guard_writes()
        store = db.get_store(get_settings())
        cfg = {k: dict(v) for k, v in troubleshoot._FOUR_G.items()}
        mine = cfg.setdefault(gateway, {})
        if req.only is not None:
            mine["only"] = bool(req.only)
        if req.after_min is not None:
            mine["after_min"] = int(req.after_min)
        troubleshoot.set_4g_settings(cfg)
        if store is not None:
            store.set_config("agate_4g", _json.dumps(cfg))
        _audit("agate_4g", gateway=gateway, detail=_json.dumps(mine), result="saved", ok=True)
        return _four_g_view(gateway)

    @app.get("/api/network/dropouts")
    def api_network_dropouts(gateway: str = Depends(_gateway_q), hours: int = Query(24, ge=1, le=168)):
        """Drop-outs of the aGate's Local API (:9000) in the last ``hours`` (#730), from the
        link history the poll cycle already records: no extra aGate traffic. A drop-out is
        recorded after ``LINK_STRIKES`` failed polls in a row; newest first."""
        store = _ha_store()
        gw = _gw_or_404(gateway).id
        since = time.time() - hours * 3600
        rows = []
        for o in store.link_outages(gw, leg="local_9000", limit=500):
            if o.get("ended_ts") is not None and float(o["ended_ts"]) < since:
                continue
            rows.append({"start": o["started_ts"], "end": o.get("ended_ts"),
                         "duration_s": o.get("duration_s"), "open": o.get("ended_ts") is None,
                         "attempts": o.get("attempts"), "error": o.get("last_error")})
        return {"gateway_id": gw, "hours": hours, "strikes": store.LINK_STRIKES, "dropouts": rows}

    @app.get("/api/grid")
    def api_grid(gateway: str = Depends(_gateway_q)):
        """Grid & Inverter profile (read-only): grid connection + import/export power-plane limits
        from install_profile (1701), and the inverter's real max charge/discharge kW from Modbus
        SunSpec 702 (1701's fhpRatePower reads 0 on this firmware, so it is not the source)."""
        from . import battery_control
        s = get_settings()
        host = _gw_host(gateway)
        try:
            prof = client.read(s, "install_profile", host=host) or {}
        except (OSError, TransportError, TimeoutError, ValueError):
            prof = {}
        p = prof.get("result") if isinstance(prof.get("result"), dict) else prof
        g = lambda k: (p.get(k) if isinstance(p, dict) and k in p else prof.get(k))  # noqa: E731
        # 1701 ratedGridVolt/ratedGridHz are region ENUM CODES (0/1), not literal V/Hz — the real
        # nominal + live values come from ibg_run_status (1708).
        try:
            run = client.read(s, "ibg_run_status", host=host) or {}
        except (OSError, TransportError, TimeoutError, ValueError):
            run = {}
        rp = run.get("result") if isinstance(run.get("result"), dict) else run
        rg = lambda k: (rp.get(k) if isinstance(rp, dict) and k in rp else run.get(k))  # noqa: E731
        _num = lambda v: (float(v) if isinstance(v, (int, float)) else None)  # noqa: E731
        line_v = _num(rg("gridLineVol"))
        chg_w, dis_w = (None, None)
        try:
            chg_w, dis_w = battery_control.cached_ratings((host or "").split(":")[0])
        except Exception:  # noqa: BLE001
            pass
        return {
            "grid_connection": {
                # isThreePhaseInstall is a SOLAR field, not a grid one. It sits beside
                # solarInstallState / solarInvManu / solarInvRatePower, and the AU/NZ
                # Commissioning Guide puts "Three Phase" under Solar Setting ->
                # "standalone three-phase SOLAR system". The grid service phase is a
                # separate System Parameters setting, "Grid phase system".
                "solar_three_phase": bool(g("isThreePhaseInstall")),
                # Kept under the old key so existing callers do not break, but it has
                # never meant the grid service and must not be read as such.
                "three_phase": bool(g("isThreePhaseInstall")),
                # "Grid phase system" (System Parameters). The enum is NOT established —
                # 0 on this single-phase site, which is consistent with 0 = single but
                # also with 0 = unset. Not used to derive ac_type until it is confirmed.
                "phase_con": g("gridPhaseConSet"), "phase_seq": g("gridPhaseSeqSet"),
                # electricSupply is the service/main amperage, airSwitchCur the aGate
                # air-switch rating (#425; service_amps held the air switch until then).
                "service_amps": g("electricSupply"),
                "air_switch_amps": g("airSwitchCur"),
                "electric_supply_raw": g("electricSupply"),   # kept for existing callers
                # Real freq/voltage from ibg_run_status (catalogue 1707), not the 1701
                # enum codes.
                "nominal_freq_hz": _num(rg("dspSettingFreq")),   # configured nominal, e.g. 50
                "live_freq_hz": _num(rg("gridFreq")),            # live grid frequency
                # THE service voltage — one reading of the thing itself (gridLineVol,
                # tenths). This is what grid-compliance curves are quoted against:
                # AS/NZS 4777.2 Volt-Watt starts at 253 V of SERVICE voltage.
                "grid_voltage_v": (round(line_v / 10, 1) if line_v else None),
                # The gateway also reports per-line voltages. TODAY this hardware is
                # US-centric and reports two, because its native layout is split-phase —
                # but FranklinWH have stated an international platform is coming with
                # NATIVE single- and three-phase support (for the European market,
                # Germany especially). So this is a LIST, not a pair: a consumer must
                # not assume two. On a single-phase service the two entries are halves
                # of one service, not separate conductors — which is why nothing here
                # says "legs" or "L1/L2" unless ac_type is genuinely split.
                # DEF-GRID-VOLTAGE-LEGS-AU.
                "line_voltages_v": [v for v in (_num(rg("gridVol1")),
                                                _num(rg("gridVol2")))
                                    if v is not None],
                # Kept so existing callers do not break; prefer line_voltages_v. Both
                # bake in "exactly two" and will be wrong on three-phase hardware.
                "half_voltage_v": _num(rg("gridVol1")),
                "half_voltage_2_v": _num(rg("gridVol2")),
                "leg_voltage_v": _num(rg("gridVol1")),
                # Phase topology of the GRID SERVICE. The only source used is the
                # ac_type the owner declared on this gateway's meter, because nothing
                # on the local channel establishes it:
                #   * isThreePhaseInstall is about the SOLAR system (above);
                #   * gridPhaseConSet is the right field but its enum is unconfirmed;
                #   * SunSpec M701 ACType would be authoritative and needs Modbus,
                #     which may be switched off.
                # None means not established. Nothing here guesses from voltage.
                "ac_type": _ac_type_for(gateway),
                "ac_type_source": _ac_type_source(gateway),
                "rated_hz_code": g("ratedGridHz"),               # 1701 enum, NOT a Hz value
            },
            "grid_limits": {
                "export_enable": bool(g("gridExportEnable")),
                "pcs_discharge": bool(g("isPcsDischgEn")),
                "kw_rate_power": g("kwRatePower"),           # -1 = unlimited
                "grid_soft_limit": g("gridSoftLimit"),        # -1 = unlimited (import)
                "grid_hard_limit": g("gridHardLimit"),        # -1 = unlimited (export)
            },
            "inverter": {
                "max_charge_kw": (round(chg_w / 1000, 2) if chg_w else None),
                "max_discharge_kw": (round(dis_w / 1000, 2) if dis_w else None),
                "source": ("Modbus SunSpec 702" if chg_w else None),
                "fhp_rate_power_1701": g("fhpRatePower"),      # reads 0 on this firmware — not the source
            },
        }

    def _cloud_power_control_crosscheck(gateway: str | None = None):
        """Independent WITNESS for a 1701 grid-limit write: the cloud's GLOBAL grid caps
        (globalGridChargeMax/DischargeMax, -1=unlimited). Best-effort — only when cloud creds
        exist AND the optional franklinwh-cloud lib is installed. NB a DIFFERENT storage plane
        (proven not to sync from local 1701), so it's context, not proof."""
        s = get_settings()
        if not (s.fwh_cloud_email and s.fwh_cloud_password):
            return {"available": False, "reason": "no cloud credentials"}
        refused = _cloud_target_refusal(_gw_or_404(gateway))
        if refused:                     # the witness is for THIS gateway or not at all (#379)
            return {"available": False, "reason": refused}
        try:
            from . import cloud_status
            pcs = cloud_status.read_power_control(
                s.fwh_cloud_email, s.fwh_cloud_password, _gw_or_404(gateway).serial)
            log.debug("Cloud call ok: get_power_control_settings")
            return {"available": True, "settings": pcs,
                    "note": "cloud GLOBAL caps — a separate plane; need not reflect a local 1701 write"}
        except Exception as e:  # noqa: BLE001 — the witness is optional; never fail the write
            log.warning("Cloud call failed: get_power_control_settings — %s: %s", type(e).__name__, e)
            return {"available": False, "reason": f"{type(e).__name__}: {e}"}

    @app.post("/api/grid/limits")
    def api_set_grid_limits(req: GridLimitsReq, gateway: str = Depends(_gateway_q)):
        """Write the 1701 grid import/export power-plane limits (the FWHAI PCS modal) by
        full-block read-modify-write with a self-verifying read-back. **Unverified local
        write** — see client.set_grid_limits. ``dry_run`` previews the exact frame. A real
        write needs ``confirm`` (428 otherwise) and is audited; when cloud creds exist it also
        returns the cloud global caps as an independent witness."""
        host = _gw_host(gateway)   # SAFETY: the write must hit the SELECTED gateway
        changes: dict = {}
        if req.grid_soft_limit is not None: changes["gridSoftLimit"] = req.grid_soft_limit
        if req.grid_hard_limit is not None: changes["gridHardLimit"] = req.grid_hard_limit
        if req.kw_rate_power is not None:   changes["kwRatePower"] = req.kw_rate_power
        if req.export_enable is not None:   changes["gridExportEnable"] = 1 if req.export_enable else 0
        if req.pcs_discharge is not None:   changes["isPcsDischgEn"] = 1 if req.pcs_discharge else 0
        if not changes:
            raise HTTPException(status_code=400, detail="no grid-limit fields to change")
        if not req.dry_run:
            _guard_consequential(req.confirm, "set grid import/export limits (UNVERIFIED write)")
        try:
            out = client.set_grid_limits(get_settings(), changes, host=host, dry_run=req.dry_run)
        except (OSError, TransportError, TimeoutError, ValueError) as e:
            if not req.dry_run:
                _audit("set_grid_limits", gateway=gateway, detail=str(changes), result=str(e), ok=False)
            raise HTTPException(status_code=502, detail=str(e))
        if req.cloud_crosscheck:
            out["cloud"] = _cloud_power_control_crosscheck(gateway)
        if not req.dry_run:
            _audit("set_grid_limits", gateway=gateway, detail=str(changes),
                   result=("ok" if out.get("ok") else "unverified/mismatch"), ok=bool(out.get("ok")))
        return out

    @app.get("/api/prices/related")
    def api_prices_related(entity: str = Query(..., description="ha:<instance>:<entity_id>")):
        """The other dynamic-pricing sensors of the same retailer integration, from one of
        them (Amber Electric today): setting -> entity, only ones that exist. Read from
        that Home Assistant's states, exposed or not. Nothing is saved here."""
        from . import dynamic_price
        parts = entity.split(":", 2)
        if len(parts) != 3 or parts[0] != "ha":
            raise HTTPException(status_code=422, detail="entity must be ha:<instance>:<entity_id>")
        st = _ha_store()
        inst = next((i for i in st.ha_instances() if i["id"] == parts[1]), None)
        if inst is None:
            raise HTTPException(status_code=404, detail="no such Home Assistant instance")
        try:
            states = ha_instances.states(inst["base_url"], inst.get("token"))
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=f"Couldn't read Home Assistant: {e}")
        found = dynamic_price.related(entity, states)
        labels = {a["setting"]: a["label"] for a in dynamic_price.ATTRIBUTES}
        names = dynamic_price.friendly_names(states, parts[1])     # #850: names, not ids
        return {"found": [{"setting": k, "label": labels.get(k, k), "entity": v,
                           "name": names.get(v)} for k, v in found.items()],
                "names": dynamic_price.family_names(entity) if found else {}}   # #870

    @app.get("/api/prices/summary")
    def api_prices_summary():
        """The Prices card (#870): the Dynamic tariff source's buy and sell price now, under
        the retailer's names, its descriptors and renewables, and the next 24 h forecast with
        its low and high. Never fails on an unreachable source: its values are null."""
        from . import dynamic_price
        try:
            store = _ha_store()
        except Exception:  # noqa: BLE001
            store = None
        return dynamic_price.summary(get_settings(), store, time.time())

    def _prices_context(gateway):
        """The gateway's meter, the site zone and where its prices come from (#916)."""
        from zoneinfo import ZoneInfo
        from . import billing_page, dynamic_price
        from .scheduler import _meter_for_gateway
        try:
            store = _ha_store()
        except Exception:  # noqa: BLE001
            store = None
        gw = gateway or getattr(state.default_gateway(), "id", None)   # the active gateway
        meter = _meter_for_gateway(store, gw) if store is not None else None
        tz = (billing_page._zone(store, {}, meter) if meter else None) or ZoneInfo("UTC")
        basis = dynamic_price.basis(get_settings(), store, meter, gw, time.time(), tz)
        return store, meter, tz, basis

    @app.get("/api/prices/source")
    def api_prices_source(gateway: str | None = Depends(_gateway_opt)):
        """Where the Prices tab's prices come from (#916): ``basis`` is ``billing`` (the
        bridge's billing plan), ``fwh_tou`` (the FranklinWH TOU rates), ``dynamic`` (the
        Dynamic tariff source, ``source`` ``ha`` or ``nem``) or null; the tab shows only
        with one (#893). Reads no device and no cloud."""
        from .scheduler import shared_dynamic_provider
        try:
            kind = _prices_context(gateway)[3][0]
        except Exception:  # noqa: BLE001
            kind = None
        return {"source": (shared_dynamic_provider(get_settings()) or {}).get("source"),
                "basis": kind}

    @app.get("/api/prices/days")
    def api_prices_days(gateway: str | None = Depends(_gateway_opt)):
        """The Prices tab (#893): today and tomorrow in the site's zone, the prices now, the
        48 h forecast and today's recorded prices for the gateway's meter, from the billing
        plan, the FranklinWH TOU rates or the Dynamic tariff source (#916). Never fails on
        an unreachable source: its values are null."""
        from . import dynamic_price
        store, meter, tz, basis = _prices_context(gateway)
        now = time.time()
        d = dynamic_price.days(get_settings(), store, now, tz,
                               meter_id=(meter or {}).get("id"), basis=basis)
        # Prices used (owner approved 2026-12-05): from what was just read, nothing more
        gw = gateway or getattr(state.default_gateway(), "id", None)
        d["prices_used"] = dynamic_price.prices_used(get_settings(), store, gw, now, 48, days=d)
        return d

    @app.get("/api/solar/export-value")
    def api_solar_export_value(gateway: str | None = Depends(_gateway_opt)):
        """What the solar sent to the grid is worth (#967): per hour today and tomorrow, the
        export price from the Prices tab's source (#916) and, for the hours so far, the
        solar exported (Energy Flow's solar-to-grid) and its value. The page shows it only
        when exporting is allowed (the Solar tab's export limit) and ``priced``."""
        import datetime as dt
        from . import dynamic_price, solar_export
        store, meter, tz, basis = _prices_context(gateway)
        now = time.time()
        d = dynamic_price.days(get_settings(), store, now, tz,
                               meter_id=(meter or {}).get("id"), basis=basis)
        sell_at = solar_export.sell_lookup((d.get("actual") or []) + (d.get("intervals") or []))
        day0 = int(dt.datetime.combine(dt.datetime.fromtimestamp(now, tz).date(), dt.time(),
                                       tz).timestamp())
        gw = gateway or getattr(state.default_gateway(), "id", None)
        mstore = db.get_store(get_settings())
        rows: list[dict] = []
        if mstore is not None and gw and state.get_gateway(gw) is not None and now > day0:
            raw = mstore.query(day0, int(now), db.history_bucket(day0, 60), gateway=_metrics_gw_key(gw))
            rows = [{**r, "home_w": r.get("load_w")} for r in raw]   # Energy Flow speaks home_w
        out = solar_export.hours(rows, tz, day0, sell_at, now)
        return {**out, "basis": d.get("basis"), "timezone": d.get("timezone")}

    @app.get("/api/tariff/spot")
    def api_tariff_spot(region: str | None = Query(None)):
        """Live dynamic-tariff price — the two providers in one view (see ``FEAT-BILLING-WHOLESALE``):
        the AusNEM built-in (AEMO NEM regional spot, c/kWh) and an HA price entity. Reports each
        plus the active source (HA entity wins over NEM when both are configured), and the exposed
        HA entities so the picker can offer them. Region defaults to the configured nem_region."""
        from . import aemo_nem
        st = get_settings()
        # The region is the site's (#582): Sites & Meters → Region, AU-NSW → NSW1.
        try:
            site_region = scheduler.site_nem_region(_ha_store(), None)
        except Exception:  # noqa: BLE001
            site_region = None
        reg = (region or (st.nem_region and (site_region or st.nem_region)) or "").upper()
        spot = aemo_nem.spot_price(reg) if reg else None
        # HA price provider (buy/sell in c/kWh) from the configured entities. Guarded: a store
        # or HA outage must not fail the endpoint — the AusNEM half still answers.
        ha_snap, ha_options = {}, []
        try:
            store = _ha_store()
            ha_snap = scheduler.ha_price_snapshot(st, store)
            ha_options = scheduler.ha_sensor_options(store)
        except Exception:  # noqa: BLE001
            pass
        ha = {
            "price_entity": st.tariff_price_entity or None,
            "feedin_entity": st.tariff_feedin_entity or None,
            "buy_c_kwh": ha_snap.get("tariff.spot_price"),
            "sell_c_kwh": ha_snap.get("tariff.feed_in_price"),
        }
        # Active source: HA entity if it resolved a buy price, else NEM if a spot exists
        if ha["buy_c_kwh"] is not None:
            active = {"source": "ha-entity", "buy_c_kwh": ha["buy_c_kwh"], "sell_c_kwh": ha["sell_c_kwh"]}
        elif spot:
            active = {"source": "nem", "buy_c_kwh": spot.get("price_c_kwh"), "sell_c_kwh": None}
        else:
            active = {"source": None, "buy_c_kwh": None, "sell_c_kwh": None}
        return {"region": reg or None, "regions": list(aemo_nem.REGIONS),
                "configured_region": st.nem_region or None, "spot": spot,
                "site_region": site_region,
                "ha": ha, "ha_options": ha_options,
                "billing_dynamic": bool(st.billing_dynamic),
                "active": active}

    @app.get("/api/host/timezone")
    def api_host_timezone():
        """The integration-host timezone (the bridge process's own zone: TZ env / /etc/localtime).
        Used for the bridge's system-of-record — audit trail, app logs, notification log,
        scheduler activity log, connection observations. Defaults to UTC unless TZ is set on the
        container. See docs/TIMEZONES.md."""
        now = _dt.datetime.now().astimezone()
        off = int(now.utcoffset().total_seconds() // 60) if now.utcoffset() else 0
        h, m = divmod(abs(off), 60)
        return {"available": True, "offset_minutes": off,
                "label": f"UTC{'+' if off >= 0 else '-'}{h}" + (f":{m:02d}" if m else ""),
                "tz_name": (now.tzname() or None), "host_time": now.strftime("%Y-%m-%d %H:%M:%S")}

    @app.get("/api/site/timezone")
    def api_site_timezone(gateway: str = Depends(_gateway_q)):
        """The site's timezone from the aGate (1201), so charts show aGate-local time — not the
        browser's (which may be in a different country). The authoritative offset is the aGate's
        own wall-clock minus UTC (DST-correct); ``timezoneStr`` is usually empty so we don't rely
        on an IANA name. Falls back to the ``timezone`` base-offset hours if the time won't parse."""
        host = _gw_host(gateway)
        if not host:                       # no gateway set up yet (#265): don't try
            return {"available": False}
        try:
            tl = client.read(get_settings(), "time_location", host=host)
        except (OSError, TransportError, TimeoutError, ValueError):
            return {"available": False}
        out = {"available": False, "agate_time": tl.get("time"),
               "base_offset_h": tl.get("timezone"), "dst": tl.get("DST"),
               "tz_str": (tl.get("timezoneStr") or None)}
        # One implementation of this, shared with the scheduler — which has to agree with
        # what this endpoint shows, or the UI explains a decision the scheduler did not make.
        off = site_time._offset_from_reading(tl or {})
        if off is not None:
            h, m = divmod(abs(int(off)), 60)
            out.update(offset_minutes=int(off), available=True,
                       label=f"UTC{'+' if off >= 0 else '-'}{h}" + (f":{m:02d}" if m else ""))
        return out

    # -- gated control writes (off unless allow_writes) -----------------------
    def _guard_writes():
        if not client.writes_enabled(get_settings()):
            raise HTTPException(status_code=403,
                                detail="writes are disabled (set allow_writes to enable)")

    def _guard_consequential(confirm: bool, action: str):
        """The global write-gate is gone; the physically consequential actions
        (operating-mode change, off-grid) instead require an explicit confirm — a
        428 the FWHAI-style confirm dialog satisfies. Not cosmetic: a raw API call
        without confirm is refused."""
        if not confirm:
            raise HTTPException(
                status_code=428,
                detail=f"'{action}' changes the physical gateway — re-send with confirm=true.")

    # Setup changes and tests are logged too, but are not commands to the aGate.
    _NOT_COMMANDS = frozenset({"worker_failed", "modbus_test", "gateway_add", "constants_update"})

    def _audit(action: str, *, gateway: str | None = None, detail: str = "",
               result: str = "", ok: bool | None = None) -> None:
        """Record one consequential control to BOTH the Audit Trail (structured, on the
        Control tab) and the app Logs stream (so every UI-initiated write is visible in
        one place). Never raises — auditing must never break a control action."""
        # 1 · app Logs — one line per action, WARNING on a known failure else INFO.
        try:
            msg = action + (f" · {detail}" if detail else "") + (f" → {result}" if result else "")
            (log.warning if ok is False else log.info)("control: %s", msg)
        except Exception:  # pragma: no cover
            pass
        # 2 · structured Audit Trail.
        try:
            store = db.get_store(get_settings())
            if store is not None:
                from . import command_feedback as _cf
                _o = _cf.outcome_of(result)
                store.log_control_event(action, gateway_id=gateway, source="ui",
                                        detail=detail, result=str(result)[:200], ok=ok,
                                        **({"outcome": _o} if _o else {}))
                # 3 · COMMAND_REFUSED (#271): every control_log row with ok=0. Not a
                # worker dying (WORKER_STALLED has it) nor a cloud sign-in, which is
                # not a command.
                if ok is False and action not in _NOT_COMMANDS \
                        and not action.startswith("cloud_"):
                    alerts.raise_event(store, gateway, "COMMAND_REFUSED", f"control: {msg}",
                                       title=alerts.command_alert_title(result))   # #1105
        except Exception:  # pragma: no cover — auditing must never break a control
            pass

    def _by(request: Request) -> str:
        """Who made a request, for the app log: the signed-in account, else where it came from."""
        p = getattr(request.state, "principal", None) or {}
        if p.get("username"):
            return f"by {p['username']}"
        return f"from {request.client.host}" if request.client else "by an unknown user"

    # Every cloud login attempt and hold change lands in the Audit Trail (2026-10-21).
    providers.AUDIT = _audit

    @app.post("/api/cloud/hold/clear")
    def api_cloud_hold_clear():
        """Lift the cloud sign-in hold. Only the owner, explicitly: the hold exists because
        FranklinWH rejected a sign-in, and the next wrong one may lock the account."""
        was = providers.cloud_hold()
        providers.clear_cloud_hold("user (Settings)")
        return {"ok": True, "was": was, "hold": providers.cloud_hold()}

    def _mode_outcome(res):
        """The mode write's outcome: a changed ``current_id`` confirms it; an unchanged one
        can't be told apart from asking for the mode it was already in."""
        b, a = res.get("current_id_before"), res.get("current_id_after")
        changed = (a != b) if None not in (a, b) else None
        return _outcome(res, confirmed=True if changed else None,
                        pending=("Sent; the mode reads back unchanged (it may already have "
                                 "been in that mode)." if changed is False else ""))

    @app.post("/api/mode")
    def api_set_mode(req: ModeReq, gateway: str = Depends(_gateway_q)):
        _guard_consequential(req.confirm, "set operating mode")
        host = _gw_host(gateway)   # SAFETY: the write must hit the SELECTED gateway
        if sed_switch.is_sed(req.mode):
            # #1145: through the FranklinWH cloud, or refused; never a local write.
            gw = _gw_or_404(gateway)
            why = sed_switch.refusal(get_settings(), gw)
            if why:
                _audit("set_mode", gateway=gateway, detail=f"mode={req.mode}", result=why, ok=False)
                raise HTTPException(status_code=409, detail=why)
            try:
                res = sed_switch.switch(get_settings(), gw, host)
            except (providers.ReserveLocked, providers.CloudLoginHeld) as e:
                _audit("set_mode", gateway=gateway, detail=f"mode={req.mode}", result=str(e), ok=False)
                raise HTTPException(status_code=409, detail=str(e))
            except Exception as e:  # noqa: BLE001 — transport/sign-in: a 502, never a 500
                _audit("set_mode", gateway=gateway, detail=f"mode={req.mode}", result=str(e), ok=False)
                raise HTTPException(status_code=502, detail=f"FranklinWH cloud: {e}")
            out = _outcome(res)
            _audit("set_mode", gateway=gateway, detail=f"mode={req.mode} (cloud)",
                   result=res, ok=bool(res.get("ok")))
            return out
        try:
            res = _mode_outcome(client.set_mode(get_settings(), req.mode, host=host))
            _audit("set_mode", gateway=gateway, detail=f"mode={req.mode}",
                   result=res, ok=bool(res.get("ok", True)) if isinstance(res, dict) else True)
            return res
        except client.UnknownMode as e:
            # #1170: the caller's value, not the aGate: 422, and no Command refused alert.
            raise HTTPException(status_code=422, detail=str(e))
        except (OSError, TransportError, TimeoutError, ValueError) as e:
            _audit("set_mode", gateway=gateway, detail=f"mode={req.mode}", result=str(e), ok=False)
            raise HTTPException(status_code=502, detail=str(e))

    @app.get("/api/offgrid/status")
    def api_offgrid_status(gateway: str | None = Depends(_gateway_opt)):
        """Every off-grid gateway (or just ``gateway``) for the off-grid pill's modal: why,
        since when, the reconnect SoC (user requested only), and the same metrics line as
        the off-grid push. ``notify``: a push is sent when the aGate switches."""
        s = get_settings()
        store = db.get_store(s)
        from . import constants, notify_engine
        cap = constants.values(store).get("battery_capacity_kwh") or None
        rows = []
        for gw in state.gateways():
            if gateway and gw.id != gateway:
                continue
            p = (gw.last_summary or {}).get("power") or {}
            if not p.get("off_grid"):
                continue
            kind = p.get("off_grid_kind")
            rows.append({
                "id": gw.id, "label": gw.label or gw.id, "ok": bool(gw.last_summary.get("ok")),
                "kind": kind,
                "reason": notify_engine.OFF_GRID_REASON.get(kind, "reason unknown"),
                "since": (gw.last_state or {}).get("off_grid_since"),
                "soc": p.get("soc"),
                "reconnect_soc": p.get("offgrid_reconnect_soc") if kind == "simulated" else None,
                "metrics": notify_engine.off_grid_metrics(p, cap)})
        return {"gateways": rows, "notify": notify_engine.notify_on(store, s)}

    @app.get("/api/offgrid/details")
    def api_offgrid_details(gateway: str = Depends(_gateway_q)):
        """The off-grid dialog's Details for one gateway: the cached summary plus a live
        read of the smart circuits (watts, V2L) and, when installed, the generator. Reads
        only; a read that fails leaves its rows out and says so in ``errors``."""
        from . import offgrid_details, system_setup
        s = get_settings()
        gw = _gw_or_404(gateway)
        host = _gw_host(gateway)
        errors: dict[str, str] = {}
        circ = gen = None
        try:
            circ = client.circuits(s, host=host, override=s.smart_circuit_count)
        except (OSError, TransportError, TimeoutError) as e:
            errors["circuits"] = str(e)
        # Installed as System Setup has it: what the gateway reported, or your answer (#701)
        try:
            gen_on = bool(system_setup.values(db.get_store(s), s, gw.id, host).get("generator_input"))
        except Exception:  # noqa: BLE001 — unknown: leave the generator rows out
            gen_on = False
        if gen_on:
            try:
                gen = client.generator(s, host=host)
            except (OSError, TransportError, TimeoutError) as e:
                errors["generator"] = str(e)
        v2l = None
        try:
            v2l = system_setup._overrides(db.get_store(s), gw.id).get("v2l")
        except Exception:  # noqa: BLE001 — no override: read it from the meter below
            pass
        if v2l is None and circ:
            car = circ.get("carsw") or {}
            used = sum(v for v in (car.get("export_lifetime_kwh"), car.get("import_lifetime_kwh"))
                       if isinstance(v, (int, float)))
            v2l = bool(car.get("enabled")) or used > 0
        return {"rows": offgrid_details.rows(gw.last_summary or {}, circuits=circ,
                                             generator=gen, v2l_installed=bool(v2l)),
                "errors": errors}

    @app.post("/api/offgrid")
    def api_set_offgrid(req: OffgridReq, gateway: str = Depends(_gateway_q)):
        _guard_consequential(req.confirm, "go off-grid / reconnect")
        host = _gw_host(gateway)   # SAFETY: the write must hit the SELECTED gateway
        action = "go_off_grid" if req.on else "reconnect_grid"
        detail = f"reconnect_soc={req.soc}%" if req.on else "reconnect to grid"
        # The site at the switch, from the cached summary (no extra read before a write).
        from . import offgrid_details
        gw = state.get_gateway(gateway)
        snap = offgrid_details.line(offgrid_details.rows(gw.last_summary if gw else {}))
        if snap:
            detail += f" · {snap}"
        try:
            res = client.set_offgrid(get_settings(), req.on, req.soc, host=host)
            _audit(action, gateway=gateway, detail=detail, result=res,
                   ok=bool(res.get("ok", True)) if isinstance(res, dict) else True)
            return res
        except (OSError, TransportError, TimeoutError) as e:
            _audit(action, gateway=gateway, detail=detail, result=str(e), ok=False)
            raise HTTPException(status_code=502, detail=str(e))

    @app.get("/api/ha/dashboard-yaml")
    def api_ha_dashboard_yaml(layout: str = Query("grouped"),
                              diagnostics: bool = Query(False),
                              instance_id: str | None = Query(None),
                              gateway: str = Depends(_gateway_q)):
        """A copy-paste Home Assistant dashboard card for the entities we publish.

        Every id is one Home Assistant actually reports. Entities we publish but cannot find
        in HA are returned under ``missing`` and are not written into the YAML — a guessed id
        produces a card full of dashes that looks like broken hardware.
        """
        if layout not in ("grouped", "single"):
            raise HTTPException(status_code=422, detail="layout must be 'grouped' or 'single'")
        gw = _gw_or_404(gateway)
        node = getattr(gw, "node", None) or (gw.serial or "agate").lower()
        s = get_settings()
        store = db.get_store(s)
        # only the aPowers this gateway reports, as publishing (#1048 VM check)
        from . import poller as _poller
        # … and not the entities the publisher leaves out for this gateway (#1055)
        try:
            skip = _poller.ha_skip(s, gw)
        except Exception:  # noqa: BLE001 — unknown: expect everything, as before
            skip = frozenset()
        rows = ha_dashboard.rows_for_node(node, entities.enabled_from_store(store),
                                          apowers=_poller.ha_apowers(s, gw), skip=skip)

        seen: set[str] = set()
        device_ids: set[str] = set()
        registry: dict[str, str] = {}
        errors: dict[str, str] = {}
        for inst in (store.ha_instances() if store else []):
            if not inst.get("enabled"):
                continue
            if instance_id and inst["id"] != instance_id:
                continue
            try:
                for st in ha_instances.states(inst["base_url"], inst.get("token")):
                    eid = st.get("entity_id")
                    if eid:
                        seen.add(eid)
            except Exception as e:  # noqa: BLE001 — one unreachable HA must not hide the rest
                errors[inst.get("name") or inst["id"]] = str(e)
                continue
            try:
                # The ids HA gave this gateway's device (#689): it names entities after
                # the device and entity name, not after the object_id we publish.
                device_ids.update(ha_instances.device_entity_ids(
                    inst["base_url"], inst.get("token"), _identity.device_ident(node)))
            except Exception:  # noqa: BLE001 — then object_id ids are all we can confirm
                pass
            try:
                # Each entity by the unique_id we publish, whatever HA named it (#1028).
                registry.update(ha_instances.entity_registry_ids(
                    inst["base_url"], inst.get("token")))
            except Exception:  # noqa: BLE001 — then the name match above is the fallback
                pass

        if not seen:
            # No ids to confirm against. Returning YAML here would mean composing ids from
            # object_id and hoping, which is the one thing this must never do.
            raise HTTPException(
                status_code=503,
                detail=("No Home Assistant entities could be read, so entity ids cannot be "
                        "confirmed. Add and enable a Home Assistant instance under "
                        "Home Assistant \u2192 Instances. "
                        + ("Errors: " + "; ".join(f"{k}: {v}" for k, v in errors.items())
                           if errors else "")).strip())

        found, missing = ha_dashboard.resolve_ids(rows, seen, device_ids, registry=registry)
        # Nothing found with a Home Assistant that answered: say what that means and what
        # to check, in plain words (#689).
        hint = ""
        if rows and not found:
            hint = ("Home Assistant has no entities from this gateway yet, so there is "
                    "nothing to put in the card. Check that publishing is on (MQTT tab) "
                    "and that the Home Assistant under Home Assistant \u2192 Instances is "
                    "the one that uses this bridge's MQTT broker.")
        return {
            "yaml": ha_dashboard.build_yaml(found, layout=layout, diagnostics=diagnostics),
            "node": node,
            "hint": hint,
            "found": len(found),
            "missing": [{"name": m["name"], "expected": m.get("device_entity_id")
                         or f"{m['domain']}.{m['object_id']}"}
                        for m in missing],
            "errors": errors,
        }

    @app.get("/api/control-log")
    def api_control_log(limit: int = 100, gateway: str | None = Depends(_gateway_opt),
                        action: str | None = Query(None)):
        """The control audit trail — consequential actions (off-grid / reconnect / reboot /
        mode / Modbus toggle), newest first. Read-only; empty list when the store is off."""
        try:
            store = db.get_store(get_settings())
            rows = store.control_log(limit=limit, gateway_id=gateway, action=action) if store else []
        except Exception:  # pragma: no cover
            rows = []
        return {"events": rows}

    @app.get("/api/modbus")
    def api_modbus_get(gateway: str = Depends(_gateway_q)):
        """Modbus (SunSpec 502) master switch + why it is / isn't usable. Live port-502
        reachability is already in the dashboard summary (``modbus_502``), so the UI reads
        that; this endpoint owns the enable flag."""
        from . import battery_control
        ok, why = battery_control.available()
        base = _modbus_host(gateway)
        eff_host, eff_port = battery_control.effective_target(base)
        ov = battery_control.host_override()
        return {"enabled": battery_control.is_enabled(), "available": ok, "reason": why,
                "resolved_host": eff_host or None, "resolved_port": eff_port,
                "unit_id": battery_control.unit_id_for(base),
                "unit_id_set": gateway in battery_control.unit_ids(),
                "host_override": ov["host"] or "", "port_override": ov["port"],
                "auto": not ov["host"]}

    @app.put("/api/modbus")
    def api_modbus_put(req: ModbusToggleReq, gateway: str = Depends(_gateway_q)):
        """Enable/disable the direct-Modbus path (ratings + force dispatch). Persisted."""
        from . import battery_control
        store = None
        try:
            store = db.get_store(get_settings())
        except Exception:  # pragma: no cover
            store = None
        if req.enabled is not None:
            battery_control.set_enabled(req.enabled)
            if store is not None:
                store.set_config("modbus_enabled", "1" if req.enabled else "0")
            _audit("modbus_toggle", detail=f"enabled={req.enabled}",
                   result="on" if req.enabled else "off", ok=True)
        if req.host_override is not None or req.port_override is not None:
            host_ov = (req.host_override or "").strip()
            port_ov = int(req.port_override or 0)
            battery_control.set_host_override(host_ov, port_ov)
            if store is not None:
                store.set_config("modbus_host_override", host_ov)
                store.set_config("modbus_port_override", str(port_ov or ""))
            _audit("modbus_host_override", detail=f"host={host_ov!r} port={port_ov or 502}",
                   result="set" if host_ov else "cleared", ok=True)
        if req.unit_id is not None and gateway:
            units = battery_control.unit_ids()
            if req.unit_id:
                units[gateway] = req.unit_id
            else:
                units.pop(gateway, None)            # 0: back to the default
            battery_control.set_unit_ids(units)
            if store is not None:
                store.set_config("modbus_unit_ids", _json.dumps(units))
            _audit("modbus_unit_id", gateway=gateway,
                   detail=f"unit={req.unit_id or battery_control.UNIT_ID}",
                   result="set" if req.unit_id else "default", ok=True)
        if req.enabled is not None or req.host_override is not None \
                or req.port_override is not None or req.unit_id is not None:
            _avail_invalidate()
        ov = battery_control.host_override()
        base = _modbus_host(gateway)
        eff_host, eff_port = battery_control.effective_target(base)
        return {"enabled": battery_control.is_enabled(),
                "resolved_host": eff_host or None, "resolved_port": eff_port,
                "unit_id": battery_control.unit_id_for(base),
                "unit_id_set": gateway in battery_control.unit_ids(),
                "host_override": ov["host"] or "", "port_override": ov["port"],
                "auto": not ov["host"]}

    # -- Modbus client (this bridge): pause with an expiry, and resume (#1024) ----------
    # The shape is shared with the Modbus Bridge (modbus-bridge#1): GET gives
    # {state, until, reason, by}; POST …/pause {minutes|until, reason, release_force?};
    # POST …/resume. The all-gateways routes act on every gateway; /api/gateways/{id}/…
    # on one.
    def _mb_store():
        try:
            return db.get_store(get_settings())
        except Exception:  # noqa: BLE001
            return None

    def _mb_save() -> None:
        st = _mb_store()
        if st is not None:
            try:
                _bc_mod.save_pauses(st)
            except Exception as e:  # noqa: BLE001
                log.warning("Modbus client (this bridge): could not store the pause: %s", e)

    def _mb_scope_label(scope: str) -> str:
        if scope == _bc_mod.ALL:
            return "all gateways"
        gw = state.get_gateway(scope)
        return gw.label if gw is not None else scope

    def _mb_ended(scope: str, rec: dict) -> None:
        """A pause that ran out: store the change and record it in the Audit trail."""
        _mb_save()
        _avail_invalidate()
        _audit("modbus_client_resume", gateway=scope or None,
               detail=(f"{_mb_scope_label(scope)}: the pause ended at "
                       f"{_bc_mod.hhmm(rec['until'], _bc_mod._host_of(scope or None))}"
                       + (f" ({rec['reason']})" if rec.get("reason") else "")),
               result="on", ok=True)

    _bc_mod.set_pause_sink(_mb_ended)

    def _mb_by(request: Request) -> str:
        p = getattr(request.state, "principal", None) or {}
        return p.get("username") or ("Home Assistant" if security.is_ingress(
            request.client.host if request.client else "", request.headers) else "admin")

    def _mb_view(gateway: str | None = None) -> dict:
        out = _bc_mod.client_state(gateway)
        if out["state"] == "paused":
            out["until_hhmm"] = _bc_mod.hhmm(out["until"],
                                                     _bc_mod._host_of(gateway))
        return out

    def _mb_get(request: Request, gateway: str | None = None) -> dict:
        out = _mb_view(gateway)
        p = getattr(request.state, "principal", None)
        out["admin"] = security.can(p["role"] if p else "admin", "POST",
                                    "/api/modbus/client/pause")
        if gateway is None:
            # Each gateway's own state, so a pause made for one gateway shows on the card.
            out["gateways"] = [{"id": g.id, "label": g.label, **_mb_view(g.id)}
                               for g in state.gateways()]
        return out

    def _mb_until(req: ModbusPauseReq, gateway: str | None) -> float:
        now = _bc_mod._now()
        if req.minutes is not None:
            if not 1 <= int(req.minutes) <= 1440:
                raise HTTPException(status_code=422, detail="minutes must be 1 to 1440")
            return now + int(req.minutes) * 60
        u = req.until
        if u in (None, ""):
            raise HTTPException(status_code=422, detail="give minutes or until")
        if isinstance(u, str) and re.fullmatch(r"\d{1,2}:\d{2}", u.strip()):
            h, m = (int(x) for x in u.strip().split(":"))
            if not (0 <= h <= 23 and 0 <= m <= 59):
                raise HTTPException(status_code=422, detail=f"not a time: {u!r}")
            tz = _bc_mod.site_tz(_bc_mod._host_of(gateway))
            here = _dt.datetime.fromtimestamp(now, tz)
            at = here.replace(hour=h, minute=m, second=0, microsecond=0)
            if at.timestamp() <= now:
                at += _dt.timedelta(days=1)       # the next one to come
            ts = at.timestamp()
        else:
            try:
                ts = float(u)
            except (TypeError, ValueError):
                raise HTTPException(status_code=422, detail=f"not a time: {u!r}")
        if not now < ts <= now + 86400:
            raise HTTPException(status_code=422,
                                detail="until must be in the next 24 hours")
        return ts

    def _mb_forces(gateway: str | None) -> list[dict]:
        """The forces this bridge holds that the pause would cover."""
        out = []
        for h in _bc_mod.held_hosts():
            gid = _bc_mod._gateway_id(h)
            if gateway is not None and gid != gateway:
                continue
            gw = state.get_gateway(gid) if gid else None
            out.append({"gateway_id": gid, "label": gw.label if gw is not None else h,
                        "host": h, "active": _bc_mod.current(h).get("active")})
        return out

    def _mb_pause(req: ModbusPauseReq, request: Request, gateway: str | None):
        if not _bc_mod.is_enabled():
            return JSONResponse(status_code=409, content={
                "detail": "The Modbus client (this bridge) is off: there is nothing to pause.",
                **_mb_view(gateway)})
        until = _mb_until(req, gateway)
        forces = _mb_forces(gateway)
        released = []
        if forces and not req.release_force:
            names = ", ".join(f["label"] for f in forces)
            return JSONResponse(status_code=409, content={
                "detail": f"A force is running on {names}: Release it first",
                "forces": forces, **_mb_view(gateway)})
        for f in forces:                       # Release and pause: the existing Release
            try:
                out = _bc_mod.run_command(
                    "Release", host=f["host"], gateway_id=f["gateway_id"],
                    store=_mb_store(), source="widget",
                    ended_by=f"released by {_mb_by(request)} (Release and pause)")
            except Exception as e:  # noqa: BLE001
                out = {"ok": False, "result": f"{type(e).__name__}: {e}"}
            ok = bool(out.get("ok"))
            _audit("release", gateway=f["gateway_id"],
                   detail=f"{f['active']} on {f['label']} (Release and pause)",
                   result=out.get("result", ""), ok=ok)
            released.append({"gateway_id": f["gateway_id"], "label": f["label"], "ok": ok,
                             "result": out.get("result", "")})
            if not ok:
                return JSONResponse(status_code=409, content={
                    "detail": (f"The force on {f['label']} was not released "
                               f"({out.get('result', '')}): not paused"),
                    "forces": forces, "released": released, **_mb_view(gateway)})
        rec = _bc_mod.pause(until=until, reason=req.reason, by=_mb_by(request),
                                    gateway=gateway)
        _mb_save()
        _avail_invalidate()
        host = _bc_mod._host_of(gateway)
        _audit("modbus_client_pause", gateway=gateway,
               detail=(f"{_mb_scope_label(gateway or _bc_mod.ALL)}: "
                       f"until {_bc_mod.hhmm(until, host)}"
                       + (f" ({rec['reason']})" if rec["reason"] else "")),
               result=f"paused; by {rec['by']}", ok=True)
        log.warning("Modbus client (this bridge) paused for %s until %s %s",
                    _mb_scope_label(gateway or _bc_mod.ALL),
                    _bc_mod.hhmm(until, host), _by(request))
        return {"ok": True, **_mb_view(gateway), "released": released}

    def _mb_resume(request: Request, gateway: str | None):
        ended = _bc_mod.resume(gateway)
        _mb_save()
        _avail_invalidate()
        if ended:
            _audit("modbus_client_resume", gateway=gateway,
                   detail=", ".join(_mb_scope_label(k) for k in ended) + ": resumed now",
                   result=f"on; by {_mb_by(request)}", ok=True)
        return {"ok": True, **_mb_view(gateway)}

    @app.get("/api/modbus/client")
    def api_modbus_client(request: Request):
        """The Modbus client (this bridge) for all gateways: on / paused / off (#1024)."""
        return _mb_get(request)

    @app.post("/api/modbus/client/pause")
    def api_modbus_client_pause(req: ModbusPauseReq, request: Request):
        """Pause the Modbus client (this bridge) on every gateway until a time: nothing
        opens the Modbus TCP Server (aGate :502) until then. Refused (409) while a force
        this bridge started is running, unless ``release_force``."""
        return _mb_pause(req, request, None)

    @app.post("/api/modbus/client/resume")
    def api_modbus_client_resume(request: Request):
        """End every pause now (all gateways, and each gateway's own)."""
        return _mb_resume(request, None)

    @app.get("/api/gateways/{gw_id}/modbus/client")
    def api_gw_modbus_client(gw_id: str, request: Request):
        """One gateway's Modbus client (this bridge): paused by its own pause or the
        all-gateways one (``scope``)."""
        return _mb_get(request, _gw_or_404(gw_id).id)

    @app.post("/api/gateways/{gw_id}/modbus/client/pause")
    def api_gw_modbus_client_pause(gw_id: str, req: ModbusPauseReq, request: Request):
        """Pause the Modbus client (this bridge) for one gateway until a time."""
        return _mb_pause(req, request, _gw_or_404(gw_id).id)

    @app.post("/api/gateways/{gw_id}/modbus/client/resume")
    def api_gw_modbus_client_resume(gw_id: str, request: Request):
        """End this gateway's own pause now (an all-gateways pause stays)."""
        return _mb_resume(request, _gw_or_404(gw_id).id)

    @app.post("/api/modbus/test")
    def api_modbus_test(gateway: str = Depends(_gateway_q)):
        """Live connect to the resolved Modbus target and report reachability + ratings."""
        from . import battery_control
        base = _modbus_host(gateway)
        eff_host, eff_port = battery_control.effective_target(base)
        target = f"{eff_host}:{eff_port}" if eff_host else None
        if not eff_host:
            return {"ok": False, "target": None, "reason": "no gateway host to reach over Modbus"}
        st = battery_control.status(base)   # live connect; applies the override via effective_target
        # A deliberate check is the freshest answer there is: show it everywhere (#223).
        _avail_cache[base] = {"ts": time.time(), "val": st}
        _audit("modbus_test", gateway=gateway, detail=f"port {eff_port}",
               result=("answered" if st.get("available") else (st.get("reason") or "no answer")),
               ok=bool(st.get("available")))
        return {"ok": bool(st.get("available")), "target": target,
                "reason": st.get("reason") or "",
                "max_charge_w": st.get("max_charge_w"),
                "max_discharge_w": st.get("max_discharge_w")}

    # -- cloud-aligned facade WRITES ------------------------------------------
    # Mirror franklinwh-cloud's write-method contracts, translated to local cmdTypes,
    # so FWHAI can call the bridge first and fall back to the Cloud API. All gated by
    # allow_writes (403 when off); device errors → 502 (never 500).
    @app.post("/api/cloud/set-mode")
    def api_cloud_set_mode(req: SetModeReq, gateway: str = Depends(_gateway_q)):
        """Cloud ``set_mode``. Maps requestedOperatingMode (cloud workMode 1=Time-of-Use /
        2=Self-Consumption / 3=Emergency Backup, or a name/alias) to the local mode write
        (1727). Reserve SoC is cloud-owned; backup-forever / next-mode / duration are
        cloud-only — any provided are surfaced in ``not_applied_locally`` (honest partial
        success), not silently pretended-applied."""
        _guard_consequential(req.confirm, "set operating mode (cloud)")
        host = _gw_host(gateway)   # SAFETY: the write must hit the SELECTED gateway
        local_mode, _wm = _resolve_cloud_mode(req.requestedOperatingMode)
        try:
            result = client.set_mode(get_settings(), local_mode, host=host)
        except (OSError, TransportError, TimeoutError, ValueError) as e:
            raise HTTPException(status_code=502, detail=str(e))
        not_applied = [name for name, val in (
            ("requestedSOC", req.requestedSOC),
            ("reqbackupForeverFlag", req.reqbackupForeverFlag),
            ("reqnextWorkMode", req.reqnextWorkMode),
            ("reqdurationMinutes", req.reqdurationMinutes),
        ) if val is not None]
        out = _mode_outcome(result)
        out["not_applied_locally"] = not_applied
        if not_applied:
            out["note"] = ("Reserve SoC is cloud-owned (the local API silently discards it); "
                           "backup-forever / next-mode / duration are cloud-only — set these "
                           "via the Cloud API. The operating-mode switch above was applied "
                           "locally.")
        return out

    @app.post("/api/cloud/grid-status")
    def api_cloud_grid_status(req: GridStatusReq, gateway: str = Depends(_gateway_q)):
        """Cloud ``set_grid_status``. Parses ``status`` against the cloud GridStatus
        names/values (NORMAL=0 / DOWN=1 / OFF=2); ``on = status != NORMAL`` → local
        set_offgrid (1723) with ``soc`` as the off-grid floor.

        Needs ``confirm`` (428 otherwise), exactly as ``POST /api/offgrid``: this route
        islands or reconnects the site, and it used to do so with only the write check,
        which always passes (GHSA-7jmj-vj3g-q2m3)."""
        _guard_writes()
        _guard_consequential(req.confirm, "go off-grid / reconnect (cloud-compatible route)")
        host = _gw_host(gateway)   # SAFETY: the write must hit the SELECTED gateway
        try:
            value = _grid_status_value(req.status)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        try:
            return _outcome(client.set_offgrid(get_settings(), value != 0, req.soc, host=host),
                            pending="Sent; the aGate switches over in a minute or two.")
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))

    @app.post("/api/cloud/smart-circuit/state")
    def api_cloud_smart_circuit_state(req: SmartCircuitStateReq,
                                      gateway: str = Depends(_gateway_q)):
        """Cloud ``set_smart_circuit_state`` → local 1409 full-block read-modify-write.
        Read-back self-verified: ``ok`` is True only when the re-read confirms the mode
        flipped. The write path was live-verified on a real aGate (2026-08-08: Sw2 toggled
        0→1→0, read-back confirmed each time). ``confirmed`` is this call's read-back and
        may be false on a delayed-apply — re-read to confirm."""
        _guard_writes()
        host = _gw_host(gateway)   # SAFETY: the write must hit the SELECTED gateway
        try:
            result = client.set_smart_circuit(get_settings(), req.circuit, req.turn_on,
                                              host=host)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))
        out = dict(result)
        out["hardware_verified"] = True   # write mechanism proven on live hardware (2026-08-08)
        out["hardware_note"] = ("write path live-verified on a real aGate; 'confirmed' is "
                                "this call's 1409 read-back (may be false on delayed-apply). "
                                "NB: SwXMode toggles the config flag — power only flows on a "
                                "circuit with a physical load (a bare/'test' switch reads 0 V).")
        return out

    _WORKMODE_NAME = {1: "tou", 2: "self", 3: "backup", 7: "sed"}

    def _require_cloud() -> dict:
        """Refuse a cloud-dependent call unless the credentials are known good.

        Without this a missing or wrong credential surfaces as a generic transport
        error, which reads like the feature is broken rather than not connected.
        The rule matches the UI: cloud features exist only while cloud auth is valid.
        """
        auth = providers.cloud_auth_status()
        state = auth.get("state")
        if state == "valid":
            return auth
        why = {
            "unconfigured": "no cloud credentials are configured",
            "locked": "cloud login is locked after repeated failures — "
                      "re-enter the credentials to clear it",
            "invalid": f"cloud credentials were rejected: {auth.get('error') or ''}",
            "unknown": "cloud credentials have not been checked yet — press Test",
        }.get(state, f"cloud is not connected ({state})")
        raise HTTPException(status_code=503, detail=f"Cloud not connected — {why}.")

    @app.get("/api/capabilities")
    def api_capabilities():
        """What this bridge can actually do right now, and why not where it cannot.

        Local features are always available. Cloud features exist only while the
        cloud credentials are valid — the UI uses this to disable them with a
        reason rather than offering a control that will fail.
        """
        auth = providers.cloud_auth_status()
        cloud_ok = auth.get("state") == "valid"
        cloud_why = None if cloud_ok else {
            "unconfigured": "No cloud credentials configured.",
            "locked": "Cloud login locked after repeated failures.",
            "invalid": "Cloud credentials were rejected.",
            "unknown": "Cloud credentials not checked yet.",
        }.get(auth.get("state"), "Cloud not connected.")
        return {
            "local": {
                # Every one of these is hardware-verified on this firmware.
                "set_mode": True,
                "smart_circuit_switch": True,
                "generator_config": True,
                "offgrid": True,
                "reboot": True,
            },
            "cloud": {
                "connected": cloud_ok,
                "state": auth.get("state"),
                "reason": cloud_why,
                "reserve_soc": cloud_ok,
                "tou_schedule": cloud_ok,
                "force_charge_discharge": cloud_ok,
            },
            # Proven impossible locally — probed, not assumed. Kept here so the UI
            # can explain rather than silently omit.
            "unavailable_locally": {
                "reserve_soc": "1405/1725/1727 accept the write and discard it",
                "tou_schedule": "1407 accepts the write and discards it",
                "smart_circuit_schedule": "1409 accepts the schedule write and discards it",
                "force_charge_discharge": "no dispatchId/gridChargeMax field exists locally",
            },
        }

    def _cloud_target_refusal(gw: GatewayState) -> str | None:
        return providers.cloud_target_refusal(
            get_settings(), serial=gw.serial,
            serial_locked=bool(getattr(gw, "serial_locked", False)), is_mock=bool(gw.is_mock))

    @app.get("/api/analytics/cloud")
    def api_analytics_cloud(period: str = "day5", date: str | None = None, refresh: bool = False,
                            gateway: str = Depends(_gateway_q),
                            from_: str | None = Query(None, alias="from"), to: str | None = None):
        """Analytics → Cloud (#215): the FranklinWH cloud's energy history for one period of
        the viewed gateway, as the shared franklinwh-ha-cloud-analytics payload. Read-only.
        ``period=custom&from=&to=`` (site-local ``YYYY-MM-DDTHH:MM``, the end not included)
        is a custom range (owner, 2026-11-10). Anything that stops it (no cloud account, a
        mock gateway, the cloud refusing) comes back as ``{"error": ...}`` for the panel to
        show; a bad period, date or range is a 400."""
        try:
            import franklinwh_ha_cloud_analytics as ca
        except ImportError:
            return {"error": "Cloud analytics isn't installed in this build."}
        gw = _gw_or_404(gateway)
        if period not in ca.PERIODS and period != "custom":
            raise HTTPException(status_code=400, detail=f"period is one of {', '.join(ca.PERIODS)}, custom")
        today = site_time.now_known(gw.active_host or gw.configured_host).date()
        span = None
        if period == "custom":
            try:
                span = (_dt.datetime.fromisoformat(from_ or ""), _dt.datetime.fromisoformat(to or ""))
            except ValueError:
                raise HTTPException(status_code=400, detail="from and to are YYYY-MM-DDTHH:MM") from None
            if span[1] <= span[0]:
                raise HTTPException(status_code=400, detail="to must be after from")
        try:
            on = _dt.date.fromisoformat(date) if date else today
        except ValueError:
            raise HTTPException(status_code=400, detail="date is YYYY-MM-DD") from None
        s = get_settings()
        if not (s.fwh_cloud_email and s.fwh_cloud_password):
            return {"error": "Add your FranklinWH cloud account in Settings to see the "
                             "cloud's energy history here."}
        refused = _cloud_target_refusal(gw)
        if refused:
            return {"error": refused}
        try:
            from . import cloud_status
            if span:
                return cloud_status.read_range(s.fwh_cloud_email, s.fwh_cloud_password,
                                               gw.serial, span[0], span[1], today, refresh)
            return cloud_status.read_energy(s.fwh_cloud_email, s.fwh_cloud_password,
                                            gw.serial, period, on, today, refresh)
        except Exception as e:  # noqa: BLE001 — shown in the panel, never a 500
            log.warning("Cloud call failed: energy history — %s: %s", type(e).__name__, e)
            return {"error": f"The FranklinWH cloud didn't answer: {type(e).__name__}: {e}"}

    @app.get("/api/analytics/cloud/since")
    def api_analytics_cloud_since(gateway: str = Depends(_gateway_q)):
        """The day the viewed aGate was activated on the FranklinWH cloud, where the
        cloud's history starts (owner, 2026-11-12): ``{"since": "YYYY-MM-DD"}``, or
        ``{"error": ...}`` as the Cloud view shows it. Read-only."""
        gw = _gw_or_404(gateway)
        s = get_settings()
        if not (s.fwh_cloud_email and s.fwh_cloud_password):
            return {"error": "No FranklinWH cloud account."}
        refused = _cloud_target_refusal(gw)
        if refused:
            return {"error": refused}
        try:
            from . import cloud_status
            return {"since": cloud_status.read_since(s.fwh_cloud_email, s.fwh_cloud_password,
                                                     gw.serial)}
        except Exception as e:  # noqa: BLE001 — shown in the card, never a 500
            log.warning("Cloud call failed: activation date — %s: %s", type(e).__name__, e)
            return {"error": f"The FranklinWH cloud didn't answer: {type(e).__name__}"}

    @app.get("/api/analytics/insights")
    def api_analytics_insights(source: str = "local", start: int | None = None,
                               end: int | None = None, period: str = "month",
                               date: str | None = None, objectives: str | None = None,
                               gateway: str = Depends(_gateway_q)):
        """Analytics → Explain (#588): the shown period's trends (against the previous period
        and the same one last year), findings and suggestions for the user's objectives, from
        franklinwh-ha-cloud-analytics ``insights``. ``source=local&start=&end=`` (epoch s)
        reads this bridge's samples; ``source=cloud&period=&date=`` the cloud's totals.
        ``objectives`` (comma-separated) defaults to the gateway's saved ones. Read-only:
        suggestions are never applied. Anything that stops it is ``{"error": ...}``."""
        try:
            import franklinwh_ha_cloud_analytics as ca
        except ImportError:
            return {"error": "Cloud analytics isn't installed in this build."}
        from . import analytics_insights as ai
        gw = _gw_or_404(gateway)
        s = get_settings()
        store = db.get_store(s)
        objs = ([o for o in objectives.split(",") if o] if objectives is not None
                else ai.saved_objectives(store, gw.id))
        bad = [o for o in objs if o not in ca.insights.OBJECTIVES]
        if bad:
            raise HTTPException(status_code=400, detail=f"unknown objective(s): {', '.join(bad)}")
        now_site = site_time.now_known(gw.active_host or gw.configured_host)
        today = now_site.date()
        compare = ""                            # #852: what an in-progress period is set against
        if source == "local":
            if start is None or end is None or end <= start:
                raise HTTPException(status_code=400, detail="start and end (epoch s), end after start")
            now = int(time.time())
            span = end - start
            back = (364 if span <= 7 * 86400 else 365) * 86400    # last year, same weekdays for a week

            def local(a, b):
                if min(b, now) <= a:
                    return None
                return ai.local_totals(api_metrics_energy(edges=f"{a},{b}", gateway=gateway),
                                       (min(b, now) - a) / 86400)
            current = local(start, end)
            # #852: a window still under way is set against the same elapsed span of the
            # previous one and last year's, never their whole.
            run = min(end, now) - start
            previous = local(start - span, start - span + run)
            last_year = local(start - back, start - back + run)
            if end > now:
                compare = (f"So far (to {now_site.strftime('%H:%M')}), against the same span "
                           "of the previous period and of last year.")
            month = _dt.datetime.fromtimestamp(start).month
        elif source == "cloud":
            if not (s.fwh_cloud_email and s.fwh_cloud_password):
                return {"error": "Add your FranklinWH cloud account in Settings to explain the "
                                 "cloud's history."}
            refused = _cloud_target_refusal(gw)
            if refused:
                return {"error": refused}
            p = ai.cloud_period(period)
            if p not in ca.PERIODS:
                raise HTTPException(status_code=400, detail=f"period is one of {', '.join(ca.PERIODS)}")
            try:
                on = _dt.date.fromisoformat(date) if date else today
            except ValueError:
                raise HTTPException(status_code=400, detail="date is YYYY-MM-DD") from None
            from . import cloud_status
            tomorrow = today + _dt.timedelta(days=1)

            def cloud(day, first=None):
                r = ca.resolve(p, day, today)
                days = (None if p == "lifetime"
                        else ai.bucket_days(p, r.start, first) if first is not None
                        else (min(r.next or tomorrow, tomorrow) - r.start).days)
                return ai.cloud_totals(cloud_status.read_energy(
                    s.fwh_cloud_email, s.fwh_cloud_password, gw.serial, p, day, today),
                    days, first)
            # #852: a period under way is compared on its whole buckets so far (hours, days
            # or months), with the same buckets of the previous period and last year.
            res = ca.resolve(p, on, today) if p != "lifetime" else None
            first = None
            if res and res.current:
                n, unit = ai.complete_buckets(p, res.start, now_site)
                if n:
                    first = n
                    compare = ("Today so far (to " + f"{n:02d}:00), against the same hours "
                               "of the previous day and of last year." if p == "dayhour" else
                               f"So far ({n} whole {unit[:-1] if n == 1 else unit}), against "
                               f"the same {unit} of the previous period and of last year.")
                else:
                    compare = (f"Too early in the period to compare: no whole "
                               f"{unit[:-1]} has passed yet.")
            try:
                current = cloud(on, first)
            except Exception as e:  # noqa: BLE001 — shown in the dialog, never a 500
                log.warning("Cloud call failed: explain — %s: %s", type(e).__name__, e)
                return {"error": f"The FranklinWH cloud didn't answer: {type(e).__name__}"}
            previous = last_year = None
            if res and not (res.current and first is None):
                try:
                    previous = cloud(res.prev, first) if res.prev else None
                    ly = on.replace(year=on.year - 1) if (on.month, on.day) != (2, 29) else on.replace(year=on.year - 1, day=28)
                    last_year = cloud(ly, first)
                except Exception as e:  # noqa: BLE001 — trends need them, the rest doesn't
                    log.info("Explain: an earlier cloud period wasn't read: %s", e)
            month = on.month
        else:
            raise HTTPException(status_code=400, detail="source is local or cloud")
        if current is None:                     # the objectives still show, to be picked
            return {"error": "No energy recorded for this period.",
                    "objectives": [{"id": o, "label": ca.insights.OBJECTIVES[o]} for o in objs],
                    "objective_choices": ca.insights.OBJECTIVES}
        site = ai.site(store, s, gw, _gw_host(gw.id), month)
        out = ca.insights.summarise(current, previous=previous, last_year=last_year, site=site,
                                    objectives=objs)
        missing = []                            # what would make the answer fuller
        if not site.get("capacity_kwh"):
            missing.append({"id": "capacity", "text": "Set the battery capacity (Settings → "
                            "Automation) for battery cycles and reserve sizes.", "tab": "settings"})
        if not site.get("tariff"):
            missing.append({"id": "tariff", "text": "Add your tariff (Billing & Utilities → Plans & meters → "
                            "your meter → + Add tariff) for "
                            "time-of-use advice and $ estimates.", "tab": "energy_costs",
                            "open": {"tab": "energy_costs", "billing": "plans"},
                            "link": "Open Billing & Utilities (Plans & meters)"})
        out.update(source=source, site=site, current=current, missing=missing, compare=compare,
                   objective_choices=ca.insights.OBJECTIVES)
        return out

    @app.put("/api/analytics/insights/objectives")
    def api_analytics_insights_objectives(body: InsightObjectivesBody,
                                          gateway: str = Depends(_gateway_q)):
        """Remember the gateway's objectives for Explain (#588)."""
        import franklinwh_ha_cloud_analytics as ca
        from . import analytics_insights as ai
        gw = _gw_or_404(gateway)
        bad = [o for o in body.objectives if o not in ca.insights.OBJECTIVES]
        if bad:
            raise HTTPException(status_code=400, detail=f"unknown objective(s): {', '.join(bad)}")
        store = db.get_store(get_settings())
        if store is None:
            raise HTTPException(status_code=503, detail="no store")
        ai.save_objectives(store, gw.id, body.objectives)
        return {"objectives": body.objectives}

    @app.post("/api/cloud/reserve")
    def api_cloud_reserve(req: ReserveReq, gateway: str = Depends(_gateway_q)):
        """Set a mode's reserve SoC via the cloud provider (hybrid phase 3) — the local API
        silently discards this write (reserve is cloud-owned), so it routes to the cloud
        ``updateSocV2``. Gated by allow_writes. 503 = no cloud provider configured · 501 =
        FWHAI path not wired · 422 = bad mode/soc · 502 = cloud unreachable/error."""
        _guard_writes()
        _require_cloud()
        mode = req.mode or _WORKMODE_NAME.get(req.workMode)
        soc = req.soc if req.soc is not None else req.requestedSOC
        if not mode or soc is None:
            raise HTTPException(status_code=422,
                                detail="provide mode (self/tou/backup/sed) + soc")
        detail = f"mode={mode} soc={soc}% (cloud updateSocV2)"
        # #351: write to the viewed gateway's own serial, never the configured cloud
        # gateway on its behalf. The audit row names the gateway actually written.
        # A missing cloud provider is reported first (503, from set_reserve).
        gw = _gw_or_404(gateway)
        gateway = gw.id
        has_provider = any(c.get("available") for c in
                           providers.reserve_provider(get_settings()).get("candidates", []))
        refused = _cloud_target_refusal(gw) if has_provider else None
        if refused:
            _audit("set_reserve", gateway=gateway, detail=detail, result=refused, ok=False)
            raise HTTPException(status_code=409, detail=refused)
        try:
            out = providers.set_reserve(get_settings(), mode, soc, serial=(gw.serial or "").upper())
        except providers.ReserveUnavailable as e:
            _audit("set_reserve", gateway=gateway, detail=detail, result=f"no cloud provider: {e}", ok=False)
            raise HTTPException(status_code=503, detail=str(e))
        except ValueError as e:
            _audit("set_reserve", gateway=gateway, detail=detail, result=f"invalid: {e}", ok=False)
            raise HTTPException(status_code=422, detail=str(e))
        except NotImplementedError as e:
            _audit("set_reserve", gateway=gateway, detail=detail, result=f"not wired: {e}", ok=False)
            raise HTTPException(status_code=501, detail=str(e))
        except Exception as e:  # noqa: BLE001 — cloud transport/auth failure
            _audit("set_reserve", gateway=gateway, detail=detail, result=f"cloud error: {e}", ok=False)
            raise HTTPException(status_code=502, detail=f"cloud reserve write failed: {e}")
        if not out.get("ok"):                     # #846: the cloud refused it
            _audit("set_reserve", gateway=gateway, detail=detail, result=out["detail"], ok=False)
            raise HTTPException(status_code=502, detail=f"Reserve not set: {out['detail']}.")
        # Accepted: read the reserve back from the aGate (1726, read-only) until it shows
        # the new value or the time runs out. The write is never re-sent.
        if "cloud_reads" in out:
            # #1111: Smart Energy Dispatch is confirmed from the cloud's own read-back; the
            # aGate's 1726 value doesn't follow a reserve-only write while SED is inactive.
            r = out["cloud_reads"]
            reads = None if r is None else int(round(float(r)))
            out["reads"], out["confirmed_by"] = reads, "cloud"
            out["confirmed"] = reads == out["requested_soc"]
            out["note"] = ("confirmed: the FranklinWH cloud shows the new reserve" if out["confirmed"]
                           else f"accepted, not confirmed: the FranklinWH cloud shows "
                                f"{'nothing' if reads is None else f'{reads}%'}")
            _audit("set_reserve", gateway=gateway, detail=detail, result=out["note"], ok=True)
            return out
        reads = None
        wait_s, limit_s = RESERVE_READBACK
        t0 = time.monotonic()
        while True:
            try:
                reads = client.reserve_for_workmode(get_settings(), out["workMode"],
                                                    host=_gw_host(gateway))
            except (OSError, TransportError, TimeoutError, ValueError):
                reads = None
            if reads == out["requested_soc"] or time.monotonic() - t0 >= limit_s:
                break
            time.sleep(wait_s)
        out["reads"] = reads
        out["confirmed"] = reads == out["requested_soc"]
        out["note"] = ("confirmed: the aGate shows the new reserve" if out["confirmed"] else
                       f"accepted by the cloud, not yet confirmed: the aGate shows "
                       f"{'nothing' if reads is None else f'{reads}%'} after {limit_s:.0f} s")
        _audit("set_reserve", gateway=gateway, detail=detail, result=out["note"], ok=True)
        return out

    @app.post("/api/cloud/validate")
    def api_cloud_validate():
        """Check the stored cloud credentials with one login + a permissioned read.

        Never auto-retried here — this is the explicit user action. Honours the
        breaker: after ``_MAX_AUTH_FAILS`` consecutive failures it refuses to attempt
        and returns ``state="locked"`` so a wrong password cannot be hammered into an
        account lock. Change the credentials (or PUT them again) to clear it.

        Returns the auth snapshot: ``state``, ``error``, ``checked_at``, ``age_s``,
        ``stale``, ``fail_count``, ``max_fails``. Not a write to the device, so it is
        deliberately not behind allow_writes.
        """
        out = providers.validate_cloud(get_settings())
        # A cloud API call made from a UI control — surface it on the Logs screen.
        state = (out or {}).get("state")
        err = (out or {}).get("error")
        msg = f"cloud credential check → {state}" + (f" ({err})" if err else "")
        (log.warning if state in ("invalid", "locked", "error") else log.info)("control: %s", msg)
        return out

    @app.get("/api/battery")
    def api_battery(gateway: str = Depends(_gateway_q),
                    id: int = Query(1, ge=1, le=32)):
        """Full BMS view for one aPower in a single aGate session.

        Cells (1705) + electrical (1703) + states (1835) + firmware (1833) + unit list
        (1105). Calling the four /api/cmd/* endpoints separately would open four
        sessions against a slow device on flaky wifi. Sub-reads are best-effort: a
        failed block is null with the reason under `errors`, so a marginal link still
        yields partial telemetry.

        `id` selects the aPower (devMap[].id from device_check).
        """
        return _read(lambda s, host: client.battery(s, host, id), gateway)

    # -- BMS recording sessions ----------------------------------------------
    # A bounded burst of full per-cell snapshots, persisted for later charting.
    # Runs in a background thread, NOT the poll loop: it samples far faster than
    # the 30s poll and must not perturb the long-run history.
    def _caller(request: Request) -> str:
        """Who sent this request, for the log: the signed-in account (or HA user), else
        the address it came from."""
        p = getattr(request.state, "principal", None)
        if p:
            return f"{p['username']} ({p['via']})"
        host = request.client.host if request.client else "unknown"
        return f"{host} (not signed in)"

    @app.post("/api/battery/record")
    def api_bms_record(req: BmsRecordReq, request: Request,
                       gateway: str = Depends(_gateway_q)):
        """Start a recording session. 409 if one is already running, 422 on bad
        parameters, 503 if metrics storage is disabled."""
        store = db.get_store(get_settings())
        if store is None:
            raise HTTPException(status_code=503,
                                detail="metrics storage is disabled (METRICS_ENABLED)")
        host = _gw_host(gateway)
        sn = None
        try:
            sn = ((client.battery(get_settings(), host, req.id).get("firmware") or {})
                  .get("fhp_sn"))
        except Exception:  # noqa: BLE001 — the serial is a label, not a requirement
            pass

        def _fetch():
            return client.battery(get_settings(), host, req.id).get("cells")

        try:
            return bms_record.get_recorder().start(
                store, _fetch, samples=req.samples, interval_s=req.interval_s,
                gateway_id=gateway, apower_sn=sn, dev_id=req.id, label=req.label,
                purge=(get_settings().bms_keep_days, get_settings().bms_max_mb),
                by=_caller(request))
        except ValueError as e:
            code = 409 if "already running" in str(e) else 422
            raise HTTPException(status_code=code, detail=str(e))

    @app.post("/api/battery/record/stop")
    def api_bms_record_stop(request: Request):
        """Finish the running session early. Safe to call when none is active."""
        return bms_record.get_recorder().stop(by=_caller(request))

    @app.get("/api/battery/record/status")
    def api_bms_record_status():
        """Progress of the running (or last) session: captured / planned / errors."""
        return bms_record.get_recorder().status()

    # Scheduled recordings (owner, 2026-11-11): the scheduler worker starts each one
    # that is due, once a day, on the site's clock.
    def _bms_schedules_out(store, gateway: str | None) -> dict:
        return {"schedules": store.bms_schedules(gateway) if store else []}

    @app.get("/api/battery/record/schedules")
    def api_bms_schedules(gateway: str = Depends(_gateway_q)):
        """This gateway's scheduled recordings: start time, minutes, interval, weekdays, unit."""
        return _bms_schedules_out(db.get_store(get_settings()), gateway)

    @app.post("/api/battery/record/schedules")
    async def api_bms_schedule_add(request: Request, gateway: str = Depends(_gateway_q)):
        """Add a scheduled recording for this gateway. 422 on a bad time, interval or day."""
        store = db.get_store(get_settings())
        if store is None:
            raise HTTPException(status_code=503,
                                detail="metrics storage is disabled (METRICS_ENABLED)")
        try:
            b = await request.json()
            hh, mm = (int(x) for x in str(b["at"]).split(":"))
            minutes, interval = int(b["minutes"]), float(b["interval_s"])
            days = [int(d) for d in b["days"]]
            dev = int(b.get("dev_id") or 1)
        except Exception:  # noqa: BLE001
            raise HTTPException(status_code=422,
                                detail="send at (HH:MM), minutes, interval_s, days, dev_id")
        if not (0 <= hh < 24 and 0 <= mm < 60):
            raise HTTPException(status_code=422, detail="at must be a time, HH:MM")
        if interval < bms_record.MIN_INTERVAL_S:
            raise HTTPException(status_code=422, detail=f"interval must be >= "
                                f"{bms_record.MIN_INTERVAL_S:g}s (the aGate is slow and shared)")
        if not (1 <= minutes <= 24 * 60):
            raise HTTPException(status_code=422, detail="minutes must be 1..1440")
        if not days or any(d < 0 or d > 6 for d in days):
            raise HTTPException(status_code=422, detail="days must be weekdays 0 (Mon)..6 (Sun)")
        store.add_bms_schedule(gateway_id=gateway, at=f"{hh:02d}:{mm:02d}", minutes=minutes,
                               interval_s=interval, days=days, dev_id=dev)
        _audit("bms_schedule", detail=f"{hh:02d}:{mm:02d} {minutes} min every {interval:g}s",
               result="ok", ok=True)
        return _bms_schedules_out(store, gateway)

    @app.post("/api/battery/record/schedules/{schedule_id}")
    async def api_bms_schedule_update(schedule_id: int, request: Request,
                                      gateway: str = Depends(_gateway_q)):
        """Switch a scheduled recording on or off."""
        store = db.get_store(get_settings())
        try:
            on = (await request.json())["enabled"]
        except Exception:  # noqa: BLE001
            raise HTTPException(status_code=422, detail="send enabled")
        if not isinstance(on, bool):
            raise HTTPException(status_code=422, detail="enabled must be true or false")
        if store is None or not store.update_bms_schedule(schedule_id, enabled=on):
            raise HTTPException(status_code=404, detail="no such schedule")
        return _bms_schedules_out(store, gateway)

    @app.delete("/api/battery/record/schedules/{schedule_id}")
    def api_bms_schedule_delete(schedule_id: int, gateway: str = Depends(_gateway_q)):
        store = db.get_store(get_settings())
        if store is None or not store.delete_bms_schedule(schedule_id):
            raise HTTPException(status_code=404, detail="no such schedule")
        return _bms_schedules_out(store, gateway)

    @app.get("/api/battery/sessions")
    def api_bms_sessions(limit: int = Query(200, ge=1, le=1000),
                         apower: str | None = Query(None)):
        """Recorded sessions, newest first, with real sample counts and spans."""
        store = db.get_store(get_settings())
        return {"sessions": store.bms_sessions(limit, apower) if store else []}

    @app.get("/api/battery/sessions/{session_id}")
    def api_bms_session(session_id: int):
        """One session with every snapshot, cell arrays parsed to lists."""
        store = db.get_store(get_settings())
        out = store.bms_session(session_id) if store else None
        if out is None:
            raise HTTPException(status_code=404, detail="no such session")
        return out

    @app.delete("/api/battery/sessions/{session_id}")
    def api_bms_session_delete(session_id: int):
        store = db.get_store(get_settings())
        if store is None or not store.delete_bms_session(session_id):
            raise HTTPException(status_code=404, detail="no such session")
        return {"ok": True, "deleted": session_id}

    # -- field-schema + command catalog (labelling metadata) ------------------
    # Static, no device I/O — the UI loads these once to label + group raw fields
    # (Device tab + dashboard Live Points) without hardcoding anything client-side.
    @app.get("/api/schema")
    def api_schema():
        """Reverse index ``raw_key -> {label, group, unit}`` (ported field schema).
        Used by the Device tab and Live Points to label/group raw device fields."""
        return fieldschema.FIELD_SCHEMA

    @app.get("/api/catalog")
    def api_catalog():
        """What each /api/cmd/<name> endpoint IS: ``name -> {description, cmd, write}``
        from ``franklinwh_direct_connect_api.catalog``. ``write`` marks cmdTypes with a known write
        recipe (catalog.WRITES). Never raises — degrades to {} on any import/attr error."""
        try:
            from franklinwh_direct_connect_api import catalog as _cat
            write_cmds = {w.get("cmd") for w in getattr(_cat, "WRITES", {}).values()}
            out: dict[str, dict] = {}
            for info in _cat.CATALOG.values():
                out[info.name] = {
                    "description": info.description,
                    "cmd": info.request,
                    "write": info.request in write_cmds,
                }
            return out
        except Exception as e:  # never 500 — the catalog is optional metadata
            log.warning("Catalog build failed: %s", e)
            return {}

    # -- full raw read surface: one GET per DirectConnectClient read method ------------
    # Registered in a loop (closure factory avoids late-binding) so OpenAPI lists
    # every /api/cmd/<name> individually. Live, on-demand reads — never auto-polled.
    for _name in sorted(client.READ_METHODS):
        def _mk(nm):
            def handler(response: Response, gateway: str = Depends(_gateway_q)):
                host = _gw_host(gateway)
                try:
                    payload, sent = client.read_with_request(get_settings(), nm, host=host)
                    # Provenance in a HEADER, not the body: the reading must stay
                    # exactly what the gateway returned so the table, JSON and CSV
                    # views are not polluted by bridge metadata.
                    if sent:
                        response.headers["X-FWH-Request"] = _json.dumps(
                            sent, separators=(",", ":"))
                    return payload
                except (OSError, TransportError, TimeoutError) as e:
                    raise HTTPException(status_code=502, detail=str(e))
                except ValueError as e:
                    raise HTTPException(status_code=404, detail=str(e))
            return handler
        app.add_api_route(f"/api/cmd/{_name}", _mk(_name), methods=["GET"],
                          name=f"cmd_{_name}", summary=f"Read {_name} (live)")

    # -- generic passthrough --------------------------------------------------
    @app.post("/api/call/{cmd}")
    def api_call(cmd: int, req: CallReq, gateway: str = Depends(_gateway_q)):
        """Issue any request cmdType with a dataArea of {opt, **data}. opt != 0 is a write
        and requires allow_writes."""
        if req.opt != 0:
            _guard_writes()
        host = _gw_host(gateway)
        data_area = {"opt": req.opt, **req.data}
        try:
            return client.call(get_settings(), cmd, data_area, host=host)
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))

    # -- extra gated writes ---------------------------------------------------
    #: Region -> service topology. Only regions whose convention is unambiguous are
    #: listed; anything else falls through to the default below.
    _AC_TYPE_BY_REGION = {"US": "split", "CA": "split",
                          "AU": "single", "NZ": "single",
                          "DE": "single", "GB": "single", "IE": "single"}

    #: What to assume when neither the owner nor the SKU says. Today roughly 99% of the
    #: installed base is US, so "split" is the best available default — stated as an
    #: assumption (see _ac_type_source), never as a finding.
    _AC_TYPE_DEFAULT = "split"

    def _gw_region(gw) -> str | None:
        """The SKU's country from the login manifest (devicedb maps SyHdVersion)."""
        try:
            from . import devicedb
            return (devicedb.gateway(getattr(gw, "sy_hd_version", None)) or {}).get("country")
        except Exception:  # noqa: BLE001
            return None

    def _ac_type_for(gateway: str | None) -> str | None:
        """single | split | three, or None when nobody has established it.

        Never guessed from the voltage level: that is the mirror-image bug the Modbus
        Bridge found on its own side, where a US 240 V split-phase site read as
        single-phase. Unknown is reported as unknown.
        """
        try:
            gw = get_gateway(gateway) if gateway else None
            if gw is None:
                return None
            # NB: deliberately does NOT consult three_phase/isThreePhaseInstall — that
            # is a solar field, and reading it as the grid service was the bug this
            # function was written to avoid. Nor the voltage level, which is the
            # mirror-image bug the Modbus Bridge found on its own side.
            # 1. What the owner declared. Always wins.
            m = scheduler._meter_for_gateway(_ha_store(), gw.id)
            t = (m or {}).get("ac_type")
            if t:
                return t
            # 2. The SKU's region. Today ~99% of the installed base is US, where the
            #    service IS split-phase and "L1/L2" is simply correct — so defaulting
            #    to neutral labelling everywhere would make the common case worse to
            #    serve the rare one. The region is a real signal (devicedb maps
            #    SyHdVersion -> country), not a guess from the readings.
            return _AC_TYPE_BY_REGION.get((_gw_region(gw) or "").upper(),
                                          _AC_TYPE_DEFAULT)
        except Exception:  # noqa: BLE001 — a label must never break the payload
            return None

    def _ac_type_source(gateway: str | None) -> str | None:
        """Where the ac_type came from, so a reader can weigh it."""
        try:
            gw = get_gateway(gateway) if gateway else None
            if gw is None:
                return None
            m = scheduler._meter_for_gateway(_ha_store(), gw.id)
            if (m or {}).get("ac_type"):
                return "declared on the meter"
            region = (_gw_region(gw) or "").upper()
            if region in _AC_TYPE_BY_REGION:
                return f"assumed from the {region} model — set it on the meter to be sure"
            return "assumed (US split-phase is the common case) — set it on the meter"
        except Exception:  # noqa: BLE001
            return None

    @app.post("/api/der-comms")
    def api_set_der_comms(req: DerCommsReq, gateway: str = Depends(_gateway_q)):
        """Write DER comms toggles (SunSpec Modbus / IEEE 2030.5). Delayed-apply — the
        device reply is not proof; verify at the interface level (:502 / status2030_5).

        **This is a gateway setting, not a bridge setting.** Disabling `sunsMdEn` stops
        the aGate listening for SunSpec Modbus from *every* client — the Modbus Bridge,
        Energipay, the installer's tools — not just this bridge. It is a cross-system
        outage from one API call, and nothing downstream would say why: those clients
        would simply start timing out.

        To stop **this bridge** using Modbus, use `PUT /api/modbus` instead; that is a
        local flag and touches no device. Disabling here therefore requires an explicit
        `confirm=true`, so it cannot be done by accident or by a client that assumed the
        two switches were the same thing.
        """
        _guard_writes()
        if req.sunspec_modbus is False and not req.confirm:
            raise HTTPException(
                status_code=409,
                detail="Disabling sunsMdEn stops the GATEWAY accepting SunSpec Modbus "
                       "from every client, not just this bridge — the Modbus Bridge and "
                       "any other integration would start timing out with no explanation. "
                       "To silence only this bridge use PUT /api/modbus. If you really "
                       "mean the gateway, repeat with confirm=true.")
        host = _gw_host(gateway)   # SAFETY: the write must hit the SELECTED gateway
        _onoff = {True: "on", False: "off"}
        detail = ", ".join(f"{k}={_onoff[v]}" for k, v in
                           (("sunspec_modbus", req.sunspec_modbus), ("ieee2030_5", req.ieee2030_5))
                           if v is not None)
        try:
            out = client.set_der_comms(get_settings(),
                                       sunspec_modbus=req.sunspec_modbus,
                                       ieee2030_5=req.ieee2030_5, host=host)
        except (OSError, TransportError, TimeoutError) as e:
            _audit("der_comms", gateway=gateway, detail=detail, result=str(e), ok=False)
            raise HTTPException(status_code=502, detail=str(e))
        ok = bool(out.get("ok", True)) if isinstance(out, dict) else True
        _audit("der_comms", gateway=gateway, detail=detail,
               result="sent (applies after a delay)" if ok else str(out), ok=ok)
        return _outcome(out, pending="Sent; the aGate applies it after a delay.")

    def _reboot_started(request: Request, gateway: str) -> None:
        """A requested reboot is running (#1077): open its window and send its push. The
        generic offline / online pushes are held back until it ends. Never raises."""
        try:
            from . import notify_engine, reboot_window
            p = getattr(request.state, "principal", None) or {}
            who = p.get("username") or ""
            reboot_window.start(gateway, by=who, source="ui")
            store = db.get_store(get_settings())
            gw = state.get_gateway(gateway)
            if store is not None:
                notify_engine.fire(store, "agate_rebooting",
                                   gateway=(gw.label if gw else None) or gateway,
                                   gateway_id=gateway, by=(f"by {who} " if who else ""),
                                   at=time.strftime("%H:%M"))
        except Exception as e:  # noqa: BLE001 — never fails the reboot itself
            log.warning("Reboot window not opened: %s", e)

    @app.post("/api/reboot")
    def api_reboot(req: RebootReq, request: Request, gateway: str = Depends(_gateway_q)):
        """Destructive — reboot the aGate. Needs confirm=true. The
        gateway drops the connection while it restarts and may trigger 4G failover."""
        _guard_writes()
        host = _gw_host(gateway)   # SAFETY: the write must hit the SELECTED gateway
        if not req.confirm:
            raise HTTPException(status_code=400, detail="reboot requires confirm=true")
        try:
            res = client.reboot(get_settings(), host=host)
            _audit("reboot_gateway", gateway=gateway, detail="restart aGate", result=res,
                   ok=bool(res.get("ok", True)) if isinstance(res, dict) else True)
            if not isinstance(res, dict) or res.get("ok", True):
                _reboot_started(request, gateway)
            return _outcome(res, pending="Restarting; the aGate is back in a few minutes.")
        except (OSError, TransportError, TimeoutError) as e:
            # The link drops as it restarts — a transport error here is expected; record
            # the request as sent (the reboot very likely took effect).
            _audit("reboot_gateway", gateway=gateway, detail="restart aGate",
                   result=f"link dropped (expected): {e}", ok=None)
            _reboot_started(request, gateway)
            raise HTTPException(status_code=502, detail=str(e))

    @app.post("/api/dispatch")
    def api_dispatch(req: DispatchReq):
        """``HYBRID-CAPABILITIES`` Phase 2 — battery dispatch (force charge/discharge/standby/
        release, target-SoC) via the resolved Modbus provider. This is a hard wall for the
        local API, so it delegates to an installed Modbus Bridge (whose watchdog makes it
        safe). Gated by allow_writes. 503 = no provider, 501 = library path not wired,
        422 = bad action, 409 = named gateway the bridge cannot address, 502 = provider
        unreachable."""
        _guard_writes()
        gw = _gw_or_404(req.gateway_id).id     # required: never the default gateway (#379)
        s = get_settings()
        try:
            # Before the provider probe signs in to the Modbus Bridge: a request that will
            # be refused must not reach the device (the 404 above has the same property).
            providers.ensure_gateway_targetable(s, gw or None)
        except providers.GatewayNotTargetable as e:
            raise HTTPException(status_code=409, detail=str(e))
        try:
            return providers.dispatch(
                s, req.action, power_w=req.power_w, power_pct=req.power_pct,
                duration_s=req.duration_s, target_soc=req.target_soc,
                gateway_id=gw or None)
        except providers.GatewayNotTargetable as e:
            raise HTTPException(status_code=409, detail=str(e))
        except providers.DispatchUnavailable as e:
            raise HTTPException(status_code=503, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        except NotImplementedError as e:
            raise HTTPException(status_code=501, detail=str(e))
        except (OSError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=f"dispatch provider unreachable: {e}")

    # -- MQTT tab -------------------------------------------------------------
    def _identity_view(gw) -> dict:
        v = _identity.view(db.get_store(get_settings()))
        return {**v, "node": gw.node, "move": (v.get("nodes") or {}).get(gw.node)}

    @app.get("/api/mqtt/config")
    def api_mqtt_config(gateway: str = Depends(_gateway_q)):
        s = get_settings()
        gw = _gw_or_404(gateway)
        return {
            "connected": gw.mqtt_connected,
            "enabled": s.mqtt_enabled,
            "host": s.mqtt_host,
            "port": s.mqtt_port,
            "prefix": _identity.prefix(s),
            "discovery_prefix": s.ha_discovery_prefix,
            # The HA ids (#252): which, why, and what this gateway's move did.
            "identity": _identity_view(gw),
        }

    @app.get("/api/mqtt/conflicts")
    def api_mqtt_conflicts(request: Request, gateway: str = Depends(_gateway_q)):
        """Scan the shared broker for other FranklinWH producers (a Modbus bridge, FWHAI, or a
        second Local bridge). On a shared broker each producer names the aGate under its own
        node, so the same device shows up as duplicate HA cards — this surfaces them (and any
        true identifier collision) so setup can warn. Read-only; ~2.5s broker sniff."""
        from .publish import mqtt_scan
        s = get_settings()
        if not s.mqtt_enabled:
            return {"ok": False, "error": "MQTT publishing is disabled — enable it to scan the broker"}
        gw = _gw_or_404(gateway)
        own_node = getattr(gw, "node", None) or (getattr(gw, "serial", "") or "agate").lower()
        res = mqtt_scan.scan_conflicts(s, own_node)
        _audit("mqtt_scan_conflicts", gateway=gw.id,
               detail=(f"{len(res.get('producers') or [])} producer(s), "
                       f"{res.get('foreign_count') or 0} other FranklinWH"
                       + (", identifier collision" if res.get("collision") else "")
                       if res.get("ok") else f"failed: {res.get('error')}"), result=_by(request))
        return res

    def _live_nodes() -> list[str]:
        """Every node id this bridge currently publishes — the keep-list for a purge.
        Covers all gateways, not just the selected one, so a multi-gateway install
        cannot have one gateway's purge delete another's entities."""
        # The bridge's own node (the heartbeat, #271) is always live, never an orphan.
        out = [entities.BRIDGE_NODE]
        for g in get_gateways():
            n = getattr(g, "node", None) or (getattr(g, "serial", "") or "")
            if n:
                out.append(str(n).lower())
        return out

    @app.get("/api/health/workers")
    def api_health_workers():
        """Every declared background worker: state, liveness, restart safety (BR-38).

        Declared, not discovered: enumerating raw asyncio tasks would fill this with
        framework plumbing and bury the three rows that matter. Anything doing
        background work without appearing here is itself the bug.

        `ok` is false when any worker is failed or has stopped beating. It does not
        feed /api/live — a failed worker deliberately does not fail the container
        (RUNTIME_DESIGN decision 4), because restarting the world hides the cause."""
        return _workers.registry.snapshot()

    # ── alerts (#271; shared spec v1 §4, franklinwh-modbus-bridge#324) ─────────
    @app.get("/api/alerts")
    def api_alerts(open: int = Query(0, ge=0, le=1),            # noqa: A002 — spec name
                   kind: str | None = Query(None, pattern="^(event|condition)$"),
                   since: float | None = Query(None),
                   limit: int = Query(100, ge=1, le=500)):
        """Stored alerts, newest first. `open=1` is what the UI shows: everything still
        owed an acknowledgement, plus conditions that are still active. Each row carries
        its delivery record so a list can say where it went."""
        st = db.get_store(get_settings())
        rows = st.alerts(open_only=bool(open), kind=kind, since=since, limit=limit) if st else []
        if st is not None:
            by_alert: dict = {}
            for d in st.alert_deliveries():
                by_alert.setdefault(d["alert_id"], []).append(d)
            now = time.time()
            for r in rows:
                r["deliveries"] = by_alert.get(r["id"], [])
                # Back but not yet confirmed (#614): the banner says "confirming".
                r["recovering"] = alerts.recovery(r, now=now)
                if r["code"] == "GATEWAY_UNREACHABLE" and not r.get("resolved_ts"):
                    r["drops"] = _drops(st, r, now)
        return {"alerts": rows}

    def _drops(st, row: dict, now: float) -> dict | None:
        """How many times the LAN link dropped during this open alert (#614): the outages
        that overlap it, and the span from the first one's start to now."""
        try:
            outs = [o for o in st.link_outages(row["gateway_id"], leg="local_9000", limit=100)
                    if o.get("ended_ts") is None
                    or float(o["ended_ts"]) >= float(row["opened_ts"])]
        except Exception:  # noqa: BLE001 — the count is a nicety; never fail the list
            return None
        if not outs:
            return None
        first = min(float(o["started_ts"]) for o in outs)
        return {"count": len(outs), "window_s": int(now - first)}

    @app.post("/api/alerts/bulk")
    def api_alerts_bulk(req: AlertBulk):
        """Acknowledge or dismiss several alerts (#1230), each by the single-alert rules.
        Alerts those rules don't allow are listed in ``skipped`` with the reason."""
        _guard_writes()
        if req.source not in alerts.ACK_SOURCES:
            raise HTTPException(400, f"source must be one of {', '.join(alerts.ACK_SOURCES)}")
        return alerts.bulk(_ha_store(), req.ids, req.action, req.source)

    @app.post("/api/alerts/{alert_id}/ack")
    def api_alert_ack(alert_id: int, req: AlertAck | None = None):
        """Acknowledge one alert, for everyone. A condition stays active (and on the red
        bar) until it resolves; acknowledging only stops the modal."""
        _guard_writes()
        source = (req.source if req else "api") or "api"
        if source not in alerts.ACK_SOURCES:
            raise HTTPException(400, f"source must be one of {', '.join(alerts.ACK_SOURCES)}")
        st = _ha_store()
        row = alerts.ack(st, alert_id, source)
        if row is None:
            raise HTTPException(404, f"no alert {alert_id}")
        return row

    @app.post("/api/alerts/{alert_id}/dismiss")
    def api_alert_dismiss(alert_id: int, req: AlertAck | None = None):
        """Dismiss one alert's bar, for everyone (#727). Also acknowledges it. A condition
        stays open and listed until it resolves; a new occurrence shows again."""
        _guard_writes()
        source = (req.source if req else "api") or "api"
        if source not in alerts.ACK_SOURCES:
            raise HTTPException(400, f"source must be one of {', '.join(alerts.ACK_SOURCES)}")
        row = alerts.dismiss(_ha_store(), alert_id, source)
        if row is None:
            raise HTTPException(404, f"no alert {alert_id}")
        return row

    def _pill_gateway(gateway: str | None):
        """The gateway the top bar's pill describes, and whether it is enabled: the named
        one (by id or locked serial), else the default. (None, True) with no gateway. A
        disabled gateway is not registered, so its roster row answers."""
        if gateway:
            if not _GW_REF.fullmatch(gateway):
                raise HTTPException(status_code=422,
                                    detail=f"not a gateway id or aGate serial: {gateway!r}")
            gw = state.get_gateway(gateway) or state.gateway_by_serial(gateway)
            if gw is None:
                _st = _gw_store()
                row = _st.gateway(gateway) if _st is not None else None
                if row is None:
                    raise HTTPException(status_code=404, detail=f"unknown gateway {gateway!r}")
                return None, bool(row.get("enabled")), row["id"]
        else:
            gw = state.default_gateway()
        return gw, True, (gw.id if gw is not None else None)

    @app.get("/api/status")
    def api_status(gateway: str | None = Query(
            None, description="Gateway id or aGate serial (optional; default gateway)")):
        """The bridge's derived status: the alert summary the top bar and Home Assistant
        read, and the alert monitor's own liveness. A stale monitor is reported here as
        data; it never fails /api/live (RUNTIME_DESIGN decision 4). ``link_state`` is the
        top bar's connection pill for the gateway (starting, online, reconnecting, offline,
        paused; None with no gateway), from the poller's state: no device is read.
        ``link``: the link in use and, on Wi-Fi, the network's name (#1183)."""
        from . import link_status
        st = db.get_store(get_settings())
        summary = st.alert_summary() if st else {"level": "ok", "open": 0, "latest_id": None,
                                               "changed_ts": None}
        gw, enabled, _gid = _pill_gateway(gateway)
        return {"alerts": summary, "alert_monitor": alerts.monitor_status(),
                "link_state": link_status.link_state(gw, enabled=enabled),
                "link": link_status.link_via(gw)}

    @app.get("/api/status/connections")
    def api_status_connections(gateway: str | None = Query(
            None, description="Gateway id or aGate serial (optional; default gateway)")):
        """The top bar's Status dialog (2026-12-05): the aGate link, its transport, Direct
        Connect, the Modbus client (this bridge), the Cloud API, MQTT and Home Assistant,
        each with its state, when it was last OK and the page that holds it. Read-only:
        last results only, so opening the dialog never probes the aGate."""
        from . import link_status
        gw, enabled, gid = _pill_gateway(gateway)
        return {"gateway": gid, "link_state": link_status.link_state(gw, enabled=enabled),
                "rows": link_status.rows(get_settings(), gw, _gw_store(), enabled=enabled)}

    def _dispatch_guard() -> str:
        """Why restarting the dispatch watchdog is unsafe right now, or "" if it is not.

        This firmware's hardware revert timer is cosmetic, so the software watchdog is
        the only thing that ends a force. Restarting it while one is in flight would
        drop the force's owner — a safety regression wearing a convenience button.
        """
        try:
            from . import battery_control
            cur = battery_control.current()
        except Exception:  # noqa: BLE001 — never let the guard itself fail open
            return "cannot determine dispatch state — refusing"
        active = (cur or {}).get("active")
        if active not in (None, "Not Active"):
            return (f"force active ({active}) — release it first, or restart "
                    "the bridge so boot reconcile re-adopts it")
        return ""

    @app.post("/api/health/workers/{name:path}/restart")
    def api_worker_restart(name: str):
        """Restart one worker, if that is safe *right now* (BR-37, design §5.4).

        Restartability and restart-safety are different questions: a worker may be
        restartable in principle and blocked at this moment because it is winding down,
        in a crash loop, or holding an in-flight force."""
        _guard_writes()
        w = _workers.registry.get(name)
        if w is None:
            raise HTTPException(404, f"no worker '{name}'")
        block = w.restart_block(guard=_dispatch_guard)
        if block:
            _audit("worker_restart", detail=name, result=f"refused: {block}", ok=False)
            raise HTTPException(409, block)
        try:
            w.note_restart()
            w.factory()
        except Exception as e:  # noqa: BLE001
            _audit("worker_restart", detail=name, result=str(e), ok=False)
            raise HTTPException(500, f"restart failed: {e}")
        _audit("worker_restart", detail=name, result="restarted", ok=True)
        return {"ok": True, "name": name, "restarts": w.restarts}

    @app.get("/api/mqtt/supervisor")
    def api_mqtt_supervisor():
        """Is a broker available from the Supervisor, and is publishing already on?

        Never returns the password. "available" means the Supervisor named a broker — it
        is not a claim that the broker accepted a connection.
        """
        s = get_settings()
        found = discover_mqtt()
        return {"addon": environment.IS_HA_ADDON,
                "available": bool(found.get("found")),
                "reason": found.get("error", ""),
                "host": found.get("host", ""), "port": found.get("port"),
                "username": found.get("username", ""),
                "publishing": bool(s.mqtt_enabled),
                "configured_host": (s.mqtt_host or "")}

    @app.post("/api/mqtt/supervisor/enable")
    def api_mqtt_supervisor_enable():
        """Adopt the Supervisor's broker and turn publishing ON. Explicit, never automatic.

        Enabling creates Home Assistant entities, so it is a decision, not a side effect of
        startup — the same reasoning that keeps mock gateways from publishing.
        """
        _guard_writes()
        found = discover_mqtt()
        if not found.get("found"):
            raise HTTPException(409, found.get("error") or "no MQTT service registered")
        live = get_settings()
        for key, val in (("mqtt_host", found["host"]), ("mqtt_port", int(found["port"])),
                         ("mqtt_username", found.get("username", "")),
                         ("mqtt_password", found.get("password", "")),
                         ("mqtt_tls", bool(found.get("ssl"))),
                         ("mqtt_enabled", True)):
            save_override(key, val)
            # Mutate the LIVE settings object as well as persisting it. Replacing the
            # singleton would leave every running poller holding the old one, which is
            # why this used to need a restart: the poller re-checks `settings.mqtt_enabled`
            # on its own retry tick and connects by itself once it turns true.
            setattr(live, key, val)
        _audit("mqtt_supervisor_enable", detail=f"{found['host']}:{found['port']}",
               result="enabled", ok=True)
        return {"ok": True, "host": found["host"], "port": found["port"],
                "restart_required": False,
                "note": "Publishing is on — the poller connects within a minute."}

    @app.get("/api/mqtt/orphans")
    def api_mqtt_orphans():
        """Dry run — what a purge would clear, and what it would leave alone.

        Retained discovery configs never expire, so a node this bridge no longer
        publishes (a changed serial, a torn-down mock, the old "agate" fallback)
        leaves Home Assistant re-creating dead entities on every restart. This
        reports them. Publishes nothing; ~2.5s broker sniff."""
        from .publish import mqtt_scan
        s = get_settings()
        if not s.mqtt_enabled:
            return {"ok": False, "error": "MQTT publishing is disabled — enable it to scan the broker"}
        return mqtt_scan.scan_orphans(s, _live_nodes())

    @app.post("/api/mqtt/orphans/purge")
    def api_mqtt_orphans_purge(
        expect: int = Query(..., description="orphan count from the dry run; a mismatch refuses"),
        confirm: bool = Query(False, description="must be true — this deletes retained topics"),
    ):
        """Clear this bridge's orphaned discovery configs. Destructive and audited.

        Two guards, because the broker is shared and a wrong ownership test would
        delete the Modbus bridge's or FWHAI's entities:
          * ``confirm=true`` must be passed explicitly;
          * ``expect`` must equal the orphan count a fresh scan finds, so the
            operator cannot confirm one set and have a different set deleted.
        Only configs whose device sw_version carries this bridge's own prefix are
        ever touched."""
        from .publish import mqtt_scan
        s = get_settings()
        if not s.mqtt_enabled:
            return {"ok": False, "error": "MQTT publishing is disabled"}
        if not confirm:
            return {"ok": False, "error": "refused: pass confirm=true — this clears retained "
                                          "discovery topics and cannot be undone from here"}
        res = mqtt_scan.purge_orphans(s, _live_nodes(), expect=expect)
        _audit("mqtt_purge_orphans",
               detail=f"expect={expect} cleared={res.get('cleared', 0)}",
               result=res.get("detail") or res.get("error", ""),
               ok=bool(res.get("ok")))
        return res

    def _mqtt_groups(store) -> list:
        """Enabled MQTT publish groups (global preference). Defaults when unset."""
        if store is None:
            return entities.default_groups()
        try:
            raw = store.get_config("mqtt_groups")
            g = _json.loads(raw) if raw else None
            return [x for x in g if x in entities.GROUPS] if isinstance(g, list) else entities.default_groups()
        except Exception:  # noqa: BLE001
            return entities.default_groups()

    @app.get("/api/mqtt/groups")
    def api_mqtt_groups():
        """The publish-group catalogue + which are enabled (opt-in optional data)."""
        return {"groups": entities.GROUPS, "enabled": _mqtt_groups(_gw_store()),
                "default": entities.default_groups()}

    @app.put("/api/mqtt/groups")
    def api_mqtt_groups_put(req: MqttGroupsBody, request: Request):
        """Set enabled groups; triggers a re-publish on every gateway so HA reflects it."""
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        enabled = [g for g in (req.groups or []) if g in entities.GROUPS]
        was = _mqtt_groups(st)
        st.set_config("mqtt_groups", _json.dumps(enabled))
        for g in get_gateways():
            g.republish_requested = True
        on = [g for g in enabled if g not in was]
        off = [g for g in was if g not in enabled]
        _audit("mqtt_groups", detail="; ".join(
            x for x in (f"on: {', '.join(on)}" if on else "", f"off: {', '.join(off)}" if off else "")
            if x) or "no change", result=f"{_by(request)}; re-publishing every gateway")
        return {"enabled": enabled, "groups": entities.GROUPS}

    @app.get("/api/mqtt/qos")
    def api_mqtt_qos():
        """The QoS for everything this bridge publishes and the HA commands it receives (#880)."""
        return {"qos": entities.qos(), "levels": list(entities.QOS_LEVELS)}

    @app.put("/api/mqtt/qos")
    def api_mqtt_qos_put(req: MqttQosBody, request: Request):
        """Switch the QoS (#880): saved, then every gateway's publisher reconnects and
        re-publishes at the new level (the heartbeat follows on its next message)."""
        st = _gw_store()
        if st is None:
            raise HTTPException(503, "metrics store is disabled")
        was = entities.qos()
        entities.set_qos(req.qos)
        st.set_config("mqtt_qos", str(req.qos))
        for g in get_gateways():
            g.mqtt_restart_requested = True
        _audit("mqtt_qos", detail=f"QoS {was} → {req.qos}",
               result=f"{_by(request)}; every gateway reconnects and re-publishes")
        return {"qos": req.qos, "was": was, "levels": list(entities.QOS_LEVELS)}

    @app.get("/api/mqtt/entities")
    def api_mqtt_entities(gateway: str = Depends(_gateway_q)):
        """Entities for the selected gateway (multi-gateway; mocks included). Values come
        from that gateway's last poll (so a mock shows its synthetic values); the row set
        reflects the enabled publish groups and includes the writable Controls. `publishing`
        says whether this gateway is actually sending to HA (a mock with publish_ha off is
        listed but not published)."""
        s = get_settings()
        gw = _gw_or_404(gateway)
        node = gw.node or "agate"
        prefix = _identity.prefix(s)
        state_topic = f"{prefix}/{node}/state"
        enabled = set(_mqtt_groups(_gw_store()))
        st = gw.last_state or {}
        rows = []
        # each aPower's rows only for the aPowers this gateway lists (#1030)
        no_unit = entities.apower_skip(getattr(gw, "apower_ids", None))
        for e in entities.ENTITIES:
            g = e.get("group", "core")
            if g not in enabled or e["key"] in no_unit:
                continue
            rows.append({"slug": e["key"], "name": e["name"], "ha_type": e.get("ha_type", "sensor"), "writable": False,
                         "group": g, "diagnostic": g == "diagnostic", "unit": e.get("unit"),
                         "value": st.get(e["key"]), "stat_key": e["key"], "state_topic": state_topic,
                         "command_topic": None, "options": []})
        if "controls" in enabled:
            for c in entities.CONTROLS:
                rows.append({"slug": c["key"], "name": c["name"], "ha_type": c["ha_type"], "writable": True,
                             "group": "controls", "diagnostic": False, "unit": None,
                             "value": st.get(c.get("state_key")), "stat_key": c.get("state_key"),
                             "state_topic": state_topic,
                             "command_topic": f"{prefix}/{node}/control/{c['key']}/set",
                             "options": c.get("options", [])})
        return {"entities": rows, "node": node, "publishing": bool(getattr(gw, "mqtt_connected", False)),
                "enabled_groups": sorted(enabled), "groups": entities.GROUPS}

    @app.post("/api/mqtt/republish")
    async def api_mqtt_republish(request: Request, gateway: str = Depends(_gateway_q)):
        """Publish this gateway to Home Assistant (again). If it was unpublished, turn
        publishing back ON for it (saved), so it stays published across restarts."""
        res = await _republish(gateway)
        _audit("mqtt_republish", gateway=gateway, detail=res["detail"],
               result=f"{_by(request)}; {'ok' if res['ok'] else 'not done'}")
        return res

    async def _republish(gateway: str) -> dict:
        s = get_settings()
        gw = _gw_or_404(gateway)
        if not s.mqtt_enabled:
            return {"ok": False, "detail": "MQTT is disabled"}
        if gw.is_mock:
            return {"ok": False, "detail": "A mock gateway is never published to Home Assistant."}
        st = _gw_store()
        row = st.gateway(gw.id) if st is not None else None
        if row is not None and not row.get("publish_ha"):
            row = st.update_gateway(gw.id, publish_ha=True)
            await _reconcile_gateway(row)
            return {"ok": True, "detail": "Publishing turned on — entities appear within a poll."}
        gw.republish_requested = True   # the RIGHT gateway's poller re-publishes
        return {"ok": True, "detail": "Re-publishing HA discovery…"}

    @app.post("/api/mqtt/unpublish")
    async def api_mqtt_unpublish(request: Request, gateway: str = Depends(_gateway_q),
                                 dry_run: bool = Query(False)):
        """Remove this gateway from Home Assistant and keep it removed (#119).

        Turns its publishing off (saved), waits for its poller to stop, then removes every
        retained topic this bridge can publish for it — discovery configs of all groups,
        state and availability — and reads the broker back. ``dry_run`` lists what would
        be removed and changes nothing. Republish turns publishing back on."""
        s = get_settings()
        gw = _gw_or_404(gateway)
        if not s.mqtt_enabled:
            return {"ok": False, "detail": "MQTT is disabled"}
        node = (gw.node or (gw.serial or "").lower() or "").strip()
        if not node or node == "agate":
            return {"ok": False, "detail": "this gateway's identity is not known yet — nothing "
                                           "has been published for it"}
        from .publish import purge as _purge
        if dry_run:
            return await asyncio.to_thread(_purge.purge, s, node, dry_run=True)
        st = _gw_store()
        row = st.update_gateway(gw.id, publish_ha=False) if st is not None else None
        gw.publish_ha = False
        # Stop the publisher BEFORE removing: a running poller would re-publish state and
        # availability on its next cycle and undo the purge.
        old = None
        await supervisor.stop_poller(gw.id)
        old = supervisor._stopping.get(gw.id)
        if old is not None and not old.done():
            await asyncio.wait({old}, timeout=supervisor.DEFER_WAIT_S)
        res = await asyncio.to_thread(_purge.purge, s, node)
        if row is not None:
            await _reconcile_gateway(row)     # keeps polling (and recording), not publishing
        _audit("mqtt_unpublish", gateway=gw.id,
               detail=f"node={node} removed={res.get('removed')} left={len(res.get('left') or [])}",
               result=f"{_by(request)}; " + ("ok" if res.get("ok") else "incomplete"),
               ok=bool(res.get("ok")))
        res["detail"] = (f"Removed {res['removed']} retained topic(s); publishing is off for this "
                         "gateway until you Republish." if res.get("ok") else
                         f"{len(res['left'])} topic(s) could not be removed — see 'left'.")
        return res

    @app.get("/api/mqtt/discover")
    def api_mqtt_discover(request: Request):
        """Ask the HA Supervisor for the Mosquitto broker's host/port/creds. In add-on
        mode creds are auto-applied at startup; this powers a Settings "Detect broker"
        button. Never 500s — returns {found:false, error} off-Supervisor."""
        d = discover_mqtt()
        _audit("mqtt_detect_broker",
               detail=(f"found {d.get('host')}:{d.get('port')}" if d.get("found")
                       else f"not found: {d.get('error') or 'no broker'}"), result=_by(request))
        return d

    # -- Notifications verify -------------------------------------------------
    @app.post("/api/notify/test")
    def api_notify_test():
        """Send a test persistent notification through the configured HA target so the
        user can verify notifications end-to-end. Informational — not gated by writes."""
        notifier = Notifier(get_settings())
        if not (notifier.enabled and notifier.token and notifier.base):
            return {"ok": False,
                    "detail": "No notification target configured (an HA instance under "
                              "Settings → Integrations, or ha_url + ha_token)."}
        try:
            notifier.notify("FranklinWH Direct Connect Bridge",
                            "Test notification from the bridge.")
            return {"ok": True, "detail": "Test notification sent to Home Assistant."}
        except Exception as e:  # noqa: BLE001 — notify already swallows, belt-and-braces
            return {"ok": False, "detail": str(e)}

    # -- Settings tab (read-only, effective config; never returns secrets) -----
    @app.get("/api/settings")
    def api_settings(gateway: str | None = Depends(_gateway_opt)):
        """Effective config. The host and MQTT link are per gateway: they come from
        ``?gateway=``, and without it the host is unknown (no default gateway, #379)."""
        s = get_settings()
        gw = get_gateway(gateway) if gateway else None
        return {
            "connection": {
                "host": (gw.active_host or gw.configured_host) if gw else None,
                "configured_host": s.fwh_host,
                "port": s.fwh_port,
                "timeout": s.fwh_timeout,
                "retries": s.fwh_retries,
                "subnet": s.fwh_subnet,
                "poll_interval": s.poll_interval,
            },
            "cloud": {
                # Credentials for the cloud-owned writes (reserve SoC). The password is
                # never returned — only whether one is set. `auth` carries the breaker
                # state plus how old the last real check is, so the UI can distinguish
                # "valid 30s ago" from "valid last week" (stale=true).
                "email": s.fwh_cloud_email or "",
                "password_set": bool(s.fwh_cloud_password),
                "gateway": s.fwh_cloud_gateway or "",
                "auth": providers.cloud_auth_status(),
                "hold": providers.cloud_hold(),
            },
            "mqtt": {
                "enabled": s.mqtt_enabled,
                "host": s.mqtt_host,
                "port": s.mqtt_port,
                "username": s.mqtt_username or "",
                "password_set": bool(s.mqtt_password),
                "tls": s.mqtt_tls,
                "tls_insecure": s.mqtt_tls_insecure,
                "client_certificate": bool(s.mqtt_certfile),
                "prefix": _identity.prefix(s),
                "discovery_prefix": s.ha_discovery_prefix,
                "connected": (gw.mqtt_connected if gw else
                              any(g.mqtt_connected for g in get_gateways())),
            },
            "control": {
                "read_only": s.read_only,
                # Global write-gate dropped (FEAT-WRITE-CONFIRM); consequential actions
                # confirm at the endpoint. Report open so the UI is writable.
                "allow_writes": client.writes_enabled(get_settings()),
                "log_level": s.log_level,
            },
            "notifications": {
                "ha_notify": s.ha_notify,
                "ha_url": s.ha_url,                      # not secret; the token never is returned
                "ha_token_set": bool(s.ha_token),
                # In the HA add-on the Supervisor token is auto-injected — ha_url/ha_token
                # are not needed. The UI uses this to explain (and de-emphasise) those fields.
                "supervisor": bool(os.environ.get("SUPERVISOR_TOKEN")),
            },
            "metrics": {
                "enabled": metrics_active(s),
                "mode": "explicit" if s.metrics_enabled is not None else "auto",
                "runtime": environment.RUNTIME,
            },
            "environment": {
                "runtime": environment.RUNTIME,
                "is_ha_addon": environment.IS_HA_ADDON,
            },
            "location": {
                "latitude": s.pv_latitude, "longitude": s.pv_longitude,
                "pv_kwp": s.pv_kwp, "pv_tilt": s.pv_tilt, "pv_azimuth": s.pv_azimuth,
                # pv_kwp is yours (None = not set); the forecast uses yours, else the
                # gateways' (#583).
                # What the GATEWAY says the array is (1903 solar_pv), so the forecast's
                # kWp can be taken from the installation instead of typed from memory.
                # Offered, not applied: an owner who deliberately set a different number
                # (a partly shaded array, a clipped inverter) must not have it overwritten.
                "derived_pv_kwp": _derived_pv_kwp(_default_site_gateways()),   # #675
            },
            "scheduler": {
                "dispatch_interrupt_policy": s.dispatch_interrupt_policy,
            },
            "prices": {                          # price events (#582)
                "price_spike_c": s.price_spike_c,
                "price_spike_entity": s.price_spike_entity,
                "demand_window_entity": s.demand_window_entity,
                **{k: getattr(s, k) for k in (
                    "tariff_price_forecast_entity", "tariff_feedin_forecast_entity",
                    "tariff_price_descriptor_entity", "tariff_feedin_descriptor_entity",
                    "tariff_renewables_entity", "price_buy_name", "price_sell_name")},
            },
        }

    # -- Settings tab (live write — scoped whitelist, P7) ---------------------
    @app.put("/api/settings")
    async def api_settings_update(request: Request):
        """Live-apply a small whitelist of runtime settings (allow_writes / log_level /
        ha_notify) and persist them to DATA_DIR so they survive a restart. Restart-only
        fields (host / broker / poll_interval / metrics) → 422. Returns the updated view.

        Effects are immediate: toggling ``allow_writes`` flips the write guard on the very
        next request (a runtime kill-switch); ``log_level`` re-levels the bridge logger."""
        editable = ("allow_writes, log_level, ha_notify, ha_url, ha_token, "
                    "fwh_cloud_email, fwh_cloud_password, fwh_cloud_gateway")
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            raise HTTPException(status_code=422, detail="request body must be JSON")
        if not isinstance(body, dict):
            raise HTTPException(status_code=422, detail="request body must be a JSON object")
        from .config import _OVERRIDE_KEYS
        unknown = [k for k in body if k not in _OVERRIDE_KEYS]
        if unknown:
            raise HTTPException(
                status_code=422,
                detail=(f"{', '.join(unknown)} is not live-editable — restart to change "
                        f"(set via env / the add-on Configuration tab). Live-editable "
                        f"keys: {editable}."))
        try:
            req = SettingsUpdate(**body)
        except Exception as e:  # noqa: BLE001 — surface validation as 422, never 500
            raise HTTPException(status_code=422, detail=str(e))
        s = get_settings()
        patch = req.model_dump(exclude_unset=True)
        before = {k: getattr(s, k, None) for k in patch}
        for key, value in patch.items():
            if key == "dispatch_interrupt_policy":
                pol = str(value or "").strip().lower()
                if pol not in ("none", "notify", "release", "resume"):
                    raise HTTPException(
                        status_code=422,
                        detail=(f"invalid dispatch_interrupt_policy {value!r}; expected "
                                f"one of none, notify, release, resume"))
                s.dispatch_interrupt_policy = pol
                save_override("dispatch_interrupt_policy", pol)
            elif key == "log_level":
                lvl = str(value or "").strip().lower()
                if lvl not in _LOG_LEVELS:
                    raise HTTPException(
                        status_code=422,
                        detail=(f"invalid log_level {value!r}; expected one of "
                                f"{', '.join(_LOG_LEVELS)}"))
                s.log_level = lvl
                logging.getLogger("franklinwh_direct_connect_bridge").setLevel(_LOG_LEVELS[lvl])
                save_override("log_level", lvl)
            elif key in ("ha_url", "ha_token"):  # standalone HA target — strings
                val = str(value or "")
                setattr(s, key, val)
                save_override(key, val)
            elif key in ("fwh_cloud_email", "fwh_cloud_password", "fwh_cloud_gateway"):
                # Strings, not booleans — the generic branch below would coerce them.
                val = str(value or "").strip()
                if key == "fwh_cloud_gateway":
                    # One of this bridge's gateways, or cleared; never an unknown serial (#379).
                    val = _known_serial(val) if val else ""
                changed = getattr(s, key, "") != val
                setattr(s, key, val)
                save_override(key, val)
                if changed:
                    # Audited without the value: which field changed, never what to.
                    providers.audit_cloud("cloud_settings", detail=f"{key} changed",
                                          result="saved", ok=True)
                    # Any credential change invalidates the previous verdict — including a
                    # LOCKED breaker, which is the intended way out of a lockout.
                    providers.reset_cloud_breaker()
            elif key in ("pv_latitude", "pv_longitude", "pv_kwp", "pv_tilt", "pv_azimuth"):
                # Numeric (float) — empty/None clears; the bool branch would coerce it.
                if value in (None, ""):
                    val = None
                else:
                    try:
                        val = float(value)
                    except (TypeError, ValueError):
                        raise HTTPException(status_code=422, detail=f"{key} must be a number")
                setattr(s, key, val)
                save_override(key, val)
            elif key == "price_spike_c":
                try:                             # c/kWh; empty or 0 switches it off (#582)
                    val = max(0.0, float(value or 0))
                except (TypeError, ValueError):
                    raise HTTPException(status_code=422, detail="price_spike_c must be a number")
                setattr(s, key, val)
                save_override(key, val)
            elif key in ("tariff_price_entity", "tariff_feedin_entity",
                         "price_spike_entity", "demand_window_entity",
                         "tariff_price_forecast_entity", "tariff_feedin_forecast_entity",
                         "tariff_price_descriptor_entity", "tariff_feedin_descriptor_entity",
                         "tariff_renewables_entity", "price_buy_name", "price_sell_name"):
                # HA scheduler-id strings, and the price names (#870) (ha:<inst>:<eid>) — not bools; empty clears.
                val = str(value or "").strip()
                setattr(s, key, val)
                save_override(key, val)
            elif key == "nem_region":
                # AEMO NEM region string (not a bool — the generic branch would coerce it).
                from . import aemo_nem
                val = str(value or "").strip().upper()
                if val and val not in aemo_nem.REGIONS:
                    raise HTTPException(status_code=422,
                                        detail=f"nem_region must be one of {', '.join(aemo_nem.REGIONS)} or empty")
                setattr(s, key, val)
                save_override("nem_region", val)
            else:  # allow_writes / ha_notify — booleans
                setattr(s, key, bool(value))
                save_override(key, bool(value))
        _audit_settings(before, s)
        return api_settings()

    # One Audit trail entry per changed key (#842). Secrets name the key, never the value;
    # the cloud sign-in keys are audited above by providers.audit_cloud.
    _SETTING_LABELS = {"allow_writes": "Allow writes", "ha_notify": "Push notifications",
                       "log_level": "Log level", "ha_url": "Home Assistant URL",
                       "ha_token": "Home Assistant token"}
    _SECRET_SETTINGS = frozenset({"ha_token"})

    def _audit_settings(before: dict, s) -> None:
        def shown(v):
            if isinstance(v, bool):
                return "on" if v else "off"
            return "—" if v in (None, "") else str(v)
        for key, old in before.items():
            if key.startswith("fwh_cloud_"):
                continue
            new = getattr(s, key, None)
            if new == old:
                continue
            label = _SETTING_LABELS.get(key, key)
            detail = (f"{label}: changed" if key in _SECRET_SETTINGS
                      else f"{label}: {shown(old)} → {shown(new)}")
            _audit("settings_change", detail=detail, result="saved", ok=True)

    # -- Logs tab (in-memory ring buffer, P6) ---------------------------------
    @app.get("/api/apower-specs")
    def api_apower_specs(gateway: str = Depends(_gateway_q)):
        """aPower model spec table (usable/rated kWh, kW) + the selected gateway's aPower count
        and model, so the UI can derive battery capacity = usable_kwh × count. Count and model
        come from the cached firmware (FHP_SN; PE_HW_VER via the catalogue, #496); the
        model's ratings from the cloud's aPower table when it names it (owner, 2026-12-05)."""
        from . import devicedb as _ddb, system_setup
        count, family = None, None
        models = _ddb.apower_specs()
        try:
            gw = _gw_or_404(gateway)
            # System Setup reads the aPowers from the login manifest (cached); the summary's
            # firmware block usually lacks FHP_SN / PE_HW_VER, so it is only the fallback.
            v = system_setup.values(_gw_store(), get_settings(), gw.id,
                                    gw.active_host or gw.configured_host)
            units = v.get("_apower_models")
            host = gw.active_host or gw.configured_host
            ap = system_setup.apower(_gw_store(), gw.id, host,
                                     system_setup._derive(get_settings(), host))   # cached
            if ap["source"] == "cloud" and ap["model"]:
                # The cloud's aPower table names this gateway's model (owner, 2026-12-05):
                # its ratings replace the datasheet's for that model in the picker.
                per = {k: round(ap[k] / ap["count"], 2) if ap[k] is not None else None
                       for k in ("rated_kwh", "charge_kw", "discharge_kw")}
                cloud_row = {"model": ap["model"], "usable_kwh": per["rated_kwh"],
                             "rated_kwh": per["rated_kwh"], "charge_kw": per["charge_kw"],
                             "discharge_kw": per["discharge_kw"], "source": "cloud"}
                models = [cloud_row] + [m for m in models if m["model"] != ap["model"]]
            if isinstance(units, list) and units:
                count = len(units)
                family = v.get("apower_model") or None
            else:
                fwb = (gw.last_summary or {}).get("firmware") or {}
                fhp = fwb.get("FHP_SN")
                count = len(fhp) if isinstance(fhp, list) else None
                fams = {(a or {}).get("family") for a in _ddb.apowers(fwb)}
                family = fams.pop() if len(fams) == 1 else None    # mixed or unknown: not guessed
        except Exception:  # noqa: BLE001
            count = None
        return {"models": models, "apower_count": count, "apower_model": family}

    @app.get("/api/support-info")
    def api_support_info():
        """A redacted diagnostic bundle to paste into a GitHub issue — models, firmware,
        counts, modes and settings, with NO serials, hosts, IPs, location, or credentials.
        Timestamped; carries no user identity."""
        import time as _t
        from . import devicedb, system_setup
        settings = get_settings()
        store = None
        try:
            store = db.get_store(settings)
        except Exception:  # noqa: BLE001
            store = None

        meta = {
            "generated_at": int(_t.time()),
            "software_version": __version__,
            "build": _asset_version(),
            "platform": environment.RUNTIME,
            "install_date": (store.get_config("install_date") if store else None),
            "install": install_identity.facts(store, __version__),
            "bridge_uptime_s": round(_t.time() - _STARTED_AT, 1),
            "updates": (store.version_history(limit=20) if store else []),
            "last_updated": (max((u.get("ts") or 0) for u in store.version_history(limit=1)) if store and store.version_history(limit=1) else None),
            "note": ("Redacted support bundle - no serials, hosts, location or credentials. "
                     "Safe to paste into a GitHub issue."),
        }

        # Gateways (redacted): model from devicedb (SyHdVersion), firmware VERSIONS only.
        gateways = []
        try:
            # The install-profile card, as a few lines (#496); no names, serials or hosts.
            from . import install_profile
            _install = {c["gateway_id"]: install_profile.summary(c) for c in _install_cards()}
        except Exception:  # noqa: BLE001 - the bundle must still be produced
            _install = {}
        for i, g in enumerate(get_gateways()):
            row = {"index": i + 1, "is_mock": bool(getattr(g, "is_mock", False)),
                   "enabled": bool(getattr(g, "enabled", True))}
            if g.is_mock:
                row["model"] = "aGate (mock)"
            else:
                try:
                    fw = client.firmware(settings, host=g.active_host or g.configured_host)
                    hw = fw.get("SyHdVersion")
                    m = devicedb.gateway(hw) or {}
                    row["model"] = m.get("model") or "unknown"
                    row["vendor_model"] = m.get("vendor_model")
                    row["country"] = m.get("country")
                    row["hardware_model_id"] = hw
                    row["air_switch_amps_catalog"] = m.get("amps")   # devicedb rating (not service)
                    row["firmware"] = {k: fw.get(k) for k in
                                       ("protocolVer", "IBG_VER", "APP_VER", "AWS_VER",
                                        "DCDC_VER", "INV_VER", "BMS_VER", "METER_VER")
                                       if fw.get(k)}
                    apow = fw.get("FHP_SN") or fw.get("FPGA_VER")
                    row["apower_count"] = len(apow) if isinstance(apow, list) else None
                    # Each aPower's model from its PE_HW_VER code (#496).
                    row["apower_models"] = [(a or {}).get("model") or "unknown"
                                            for a in devicedb.apowers(fw)] or None
                    row["contacted_at"] = int(_t.time())   # this read proves last contact
                except Exception:  # noqa: BLE001
                    row["model"] = "unknown (read failed)"
                # How it was found, and what Home Assistant saw (#1189). No serial.
                try:
                    from . import agate_identity
                    row["identity"] = agate_identity.support_view(
                        agate_identity.found(store, g.id))
                except Exception:  # noqa: BLE001 - the bundle must still be produced
                    pass
                _host = g.active_host or g.configured_host
                # SunSpec Model 1 nameplate (#1189 item 4), as last read on a connection the
                # Modbus client (this bridge) made anyway. No serial; nothing is read here.
                try:
                    from . import battery_control as _bc
                    _np = _bc.nameplate(_host)
                    row["nameplate"] = ({k: _np[k] for k in _bc._NAMEPLATE_FIELDS if _np.get(k)}
                                        if _np else "not read: the Modbus client (this bridge) "
                                                    "has not connected yet")
                except Exception:  # noqa: BLE001 - the bundle must still be produced
                    pass
                # Grid connection + import/export power-plane (1701) — service vs air-switch amps
                try:
                    prof = client.read(settings, "install_profile", host=_host) or {}
                    pp = prof.get("result") if isinstance(prof.get("result"), dict) else prof
                    gg = (lambda k: (pp.get(k) if isinstance(pp, dict) and k in pp else prof.get(k)))
                    grid = {
                        "service_amps": gg("electricSupply"),      # actual supply/main (e.g. 63A)
                        "air_switch_amps": gg("airSwitchCur"),     # aGate air-switch RATING (e.g. 100A)
                        "grid_export_enabled": bool(gg("gridExportEnable")),
                        "pcs_discharge_enabled": bool(gg("isPcsDischgEn")),
                        "import_limit_w": gg("gridSoftLimit"),     # -1 = unlimited
                        "export_limit_w": gg("gridHardLimit"),     # -1 = unlimited
                        "kw_rate_power": gg("kwRatePower"),
                    }
                    from . import battery_control as _bc
                    chg, dis = _bc.cached_ratings((_host or "").split(":")[0])
                    if chg:
                        grid["inverter_max_charge_kw"] = round(chg / 1000, 2)
                    if dis:
                        grid["inverter_max_discharge_kw"] = round(dis / 1000, 2)
                    row["grid"] = grid
                except Exception:  # noqa: BLE001
                    pass
                # Accessories: Smart Circuits (count) + Generator (if present)
                try:
                    sc = client.read(settings, "smart_circuits", host=_host) or {}
                    scp = sc.get("result") if isinstance(sc.get("result"), dict) else sc
                    if isinstance(scp, dict):
                        row["smart_circuits"] = sum(1 for i in range(1, 9) if scp.get(f"Sw{i}Name"))
                except Exception:  # noqa: BLE001
                    pass
                try:
                    gen = client.generator(settings, host=_host) or {}
                    # The feature switch and what the aGate reports; no "installed" verdict (#238).
                    row["generator"] = {"enabled": bool(gen.get("enabled")),
                                        "state": gen.get("state_name"),
                                        "evidence": gen.get("evidence")}
                except Exception:  # noqa: BLE001
                    pass
            # Non-identifying live state from cache
            ls = getattr(g, "last_state", {}) or {}
            row["operating_mode"] = ls.get("name") or (g.cloud_mode or None)
            row["run_status"] = ls.get("run_status")
            row["soc_pct"] = ls.get("soc")
            row["cloud_vpp"] = g.cloud_vpp
            row["cloud_programme"] = bool(g.cloud_programme)   # bool only (name may identify)
            row["install"] = _install.get(g.id)
            gateways.append(row)

        # System setup flags (non-PII hardware/config), per gateway: there is no default
        # gateway to stand for the site (#379).
        system = {}
        for g in state.gateways():
            try:
                ss = system_setup.snapshot(store, settings, g.id, _gw_host(g.id)) if store else {}
                system[g.id] = {k.replace("system.", ""): v for k, v in ss.items()}
            except Exception:  # noqa: BLE001
                system[g.id] = {}

        # Integration setup (counts + booleans; never ids/creds)
        integration = {
            "schedules": (len(store.schedules()) if store else 0),
            "ha_instances": (len(store.ha_instances()) if store else 0),
            "ha_exposed_entities": (len(store.ha_exposed_ids()) if store else 0),
            "mqtt_enabled": bool(settings.mqtt_enabled),
            "modbus_enabled": _bc_is_enabled(),
            "cloud_configured": bool(settings.fwh_cloud_email and settings.fwh_cloud_password),
            "nem_region": settings.nem_region or None,
            "dynamic_price_entity_set": bool(settings.tariff_price_entity),
            "writes_enabled": client.writes_enabled(settings),
        }

        # Billing (redacted: presence + kind only, no site/meter/utility names or addresses)
        billing = {"configured": False}
        try:
            if store:
                tariffs = store.tariffs() if hasattr(store, "tariffs") else []
                billing = {"configured": bool(tariffs), "tariff_count": len(tariffs or [])}
        except Exception:  # noqa: BLE001
            pass

        solar = {
            "pv_kwp": settings.pv_kwp, "tilt": settings.pv_tilt, "azimuth": settings.pv_azimuth,
            "forecast_configured": bool(settings.pv_latitude is not None
                                        and settings.pv_longitude is not None),
        }
        # The Notifications check (#464), redacted: statuses and kinds, no names or URLs.
        try:
            from . import notify_checks
            notifications = notify_checks.for_support(notify_checks.checks(store, settings))
        except Exception as e:  # noqa: BLE001
            notifications = [{"check": "error", "status": "fail", "detail": type(e).__name__}]
        return {"meta": meta, "gateways": gateways, "solar": solar, "system_setup": system,
                "integration": integration, "billing": billing,
                "notifications": notifications}

    @app.get("/api/disclaimer")
    def api_disclaimer(client_id: str | None = Query(None)):
        """Text + links for the first-connection legal-disclaimer modal (unofficial app).
        ``agreed`` is true once anyone has accepted on this installation (#303): asked once
        per install, not per browser. Until then, every load asks again. ``client_id`` is
        kept for the audit record that /api/disclaimer/ack writes."""
        try:
            st = db.get_store(get_settings())
            agreed = bool(st and st.disclaimer_agreed_by_anyone())
        except Exception:  # noqa: BLE001
            agreed = False
        return {
            "agreed": agreed,
            "title": "Unofficial software",
            "lines": [
                "This is an UNOFFICIAL app - NOT affiliated with, or endorsed by, FranklinWH.",
                "It talks to FranklinWH's undocumented Direct Connect (local) API and its cloud API "
                "- technically the SAME private API the official FranklinWH mobile app (and the FleetView "
                "installer portal) use, intended for those apps and not for third parties - plus the "
                "standard SunSpec Modbus TCP API (with undocumented FranklinWH extensions). Any of these "
                "may change, break, or become unavailable without notice.",
                "Provided AS-IS, without warranty of any kind. Use entirely at your own risk - "
                "the authors accept no liability for data loss, equipment damage, or service loss.",
                "Do NOT contact FranklinWH support about this app. Raise issues, defects, or "
                "feature requests on GitHub instead.",
                "Keep your system compliant with the settings your official FranklinWH app / "
                "installer configured. Using this tool to bypass safety, grid-compliance, or "
                "programme restrictions is at your own risk and is not condoned. Provided AS-IS "
                "for education/information; any use (personal or commercial) is permitted under the "
                "MIT Licence and entirely at your own risk. Please keep this notice with copies and "
                "forks (see Full terms).",
            ],
            "issues_url": DISCLAIMER_ISSUES_URL,
            "docs_url": BRIDGE_GUIDE_URL,
            "terms_url": "https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/LICENSE",
            "version": __version__,
        }

    @app.post("/api/disclaimer/ack")
    def api_disclaimer_ack(request: Request, req: DisclaimerAckReq):
        """Record that a user agreed to the disclaimer: persist to the DB (source of truth for
        don't-show-again) and write an agreement line to the durable log (audit trail)."""
        ip = (request.client.host if request.client else "unknown")
        cid = (req.client_id or "").strip()
        persisted = False
        if cid:
            try:
                st = db.get_store(get_settings())
                if st is not None:
                    st.record_disclaimer_ack(cid, ip=ip, version=__version__)
                    persisted = True
            except Exception:  # noqa: BLE001
                persisted = False
        # Audit line — WARNING so it stands out in the trail, like the Modbus bridge's notice.
        log.warning("User agreed to the unofficial-app disclaimer (client=%s, ip=%s, v=%s). %s",
                    cid or "?", ip, __version__, DISCLAIMER_LINE)
        return {"ok": True, "persisted": persisted}

    @app.get("/api/logs")
    def api_logs(limit: int = Query(1000, ge=1, le=5000),
                 offset: int = Query(0, ge=0),
                 level: str | None = Query(None),
                 since: float | None = Query(None),
                 until: float | None = Query(None),
                 source: str | None = Query(None),
                 q: str | None = Query(None)):
        """Bridge log lines, newest first, from the durable SQLite store (falls back to the
        in-memory ring when the store is disabled). Supports offset pagination + filters:
        ``level`` (minimum level), ``since``/``until`` (epoch-second window), ``source``
        (logger name), ``q`` (message substring). Returns ``total``/``has_more`` for the
        pager and the distinct ``sources``. Never 500s."""
        try:
            store = db.get_store(get_settings())
            if store is not None:
                min_lvl = logbuffer._LEVELS.get((level or "").strip().lower(), 0) if level else 0
                entries = store.logs(limit=limit, offset=offset, level_no_min=min_lvl,
                                     since=since, until=until, name=source, search=q)
                total = store.logs_count(level_no_min=min_lvl, since=since, until=until,
                                        name=source, search=q)
                return {"entries": logbuffer.with_short(entries), "total": total, "offset": offset, "limit": limit,
                        "has_more": (offset + len(entries)) < total,
                        "sources": store.log_sources()}
            # Fallback: in-memory ring (store disabled)
            return {"entries": logbuffer.with_short(
                        logbuffer.get_logs(limit=limit, level=level, since=since)),
                    "total": None, "offset": 0, "has_more": False, "sources": []}
        except Exception:  # noqa: BLE001
            return {"entries": [], "total": 0, "offset": 0, "has_more": False, "sources": []}

    # -- Metrics / history (local SQLite) -------------------------------------
    @app.get("/api/metrics")
    def api_metrics(
        range: str = Query("6h"),
        start: int | None = Query(None),
        end: int | None = Query(None),
        bucket: int | None = Query(None),
        points: int | None = Query(None),
        gateway: str = Depends(_gateway_q),
    ):
        """Time-series power history from the bridge's own SQLite store. Never 500s —
        returns an empty series when metrics are disabled or the DB is empty. Pass
        ``gateway`` to filter to one gateway's serial (multi-gateway)."""
        if start is not None and end is not None:
            span_key = range
        else:
            end = int(time.time())
            start = end - RANGE_SECONDS.get(range, RANGE_SECONDS["6h"])
            span_key = range
        # past 10 days only 5-minute rows are kept (#540): never read those finer
        b = db.history_bucket(start, _resolve_bucket(span_key, start, end, bucket, points))
        store = db.get_store(get_settings())
        if store is None:
            return {"enabled": False, "series": [], "count": 0}
        gw_key = _metrics_gw_key(gateway)
        series = store.query(start, end, b, gateway=gw_key)
        # where this gateway's history starts, so the page stops stepping back there
        return {"enabled": True, "range": range, "start": start, "end": end,
                "bucket_s": b, "count": len(series), "series": series,
                "first_ts": store.first_ts(gw_key)}

    @app.get("/api/energy/flow")
    def api_energy_flow(
        day: str | None = Query(None),
        start: float | None = Query(None),
        end: float | None = Query(None),
        gateway: str = Depends(_gateway_q),
    ):
        """Directional energy flows (the Sankey's data) for a local day or an
        explicit span. Flows are reconstructed from the bridge's power samples by a
        merit-order split — a well-founded estimate, not a meter (the gateway reports
        node scalars, never the arcs). ``quality.coverage`` says how much of the span
        actually had samples. Never 500s."""
        # 10 years: Analytics' Lifetime reads from the oldest sample (#543)
        _TARGET_BUCKETS, _MIN_BUCKET_S, _MAX_SPAN_DAYS = 720, 60, 3660
        if start is not None and end is not None:
            if end <= start:
                raise HTTPException(400, "end must be greater than start")
            if (end - start) > _MAX_SPAN_DAYS * 86400:
                raise HTTPException(400, f"Span cannot exceed {_MAX_SPAN_DAYS} days")
            span_start, span_end, label = float(start), float(end), "custom"
        else:
            # Local-midnight day (the gateway's own totals reset at local midnight).
            try:
                d = _dt.date.fromisoformat(day) if day else _dt.date.today()
            except ValueError:
                raise HTTPException(400, f"Invalid day '{day}' — expected YYYY-MM-DD") from None
            d0 = _dt.datetime.combine(d, _dt.time.min)
            span_start = d0.timestamp()
            span_end = (d0 + _dt.timedelta(days=1)).timestamp()
            label = d.isoformat()

        now = time.time()
        query_end = min(span_end, now)
        store = db.get_store(get_settings())
        rows: list[dict] = []
        if store is not None and query_end > span_start:
            bucket = db.history_bucket(int(span_start),
                                       max(_MIN_BUCKET_S, int((query_end - span_start) / _TARGET_BUCKETS)))
            raw = store.query(int(span_start), int(query_end), bucket, gateway=_metrics_gw_key(gateway))
            # The decomposition speaks `home_w`; our column is `load_w`.
            rows = [{**r, "home_w": r.get("load_w")} for r in raw]
        first_ts = store.first_ts(_metrics_gw_key(gateway)) if store is not None else None

        flows = _eflow.integrate(rows)
        nodes = _eflow.node_totals(flows)
        span_s = query_end - span_start
        return {
            "day": label, "start": span_start, "end": span_end, "gateway_id": gateway,
            "first_ts": first_ts,
            "flows": {k: v for k, v in flows.items()
                      if k not in ("residual_kwh", "covered_s", "samples")},
            "nodes": nodes,
            "quality": {
                "coverage": round(flows["covered_s"] / span_s, 3) if span_s > 0 else 0.0,
                "covered_s": flows["covered_s"], "samples": flows["samples"],
                "residual_kwh": flows["residual_kwh"],
            },
        }

    @app.get("/api/metrics/energy")
    def api_metrics_energy(
        edges: str = Query(..., description="slot boundaries, epoch seconds, comma-separated"),
        gateway: str = Depends(_gateway_q),
    ):
        """kWh per slot (an hour, day, month or year on the site's calendar; the page sends
        the boundaries), as Cloud shows it: home, solar, battery charged and discharged,
        grid imported and exported, plus each slot's average SoC. Summed from the power
        samples the same way as Energy Flow, so an estimate, not a meter. A slot with no
        samples is null, never 0."""
        import bisect
        try:
            e = [int(x) for x in edges.split(",")]
        except ValueError:
            raise HTTPException(400, "edges must be epoch seconds") from None
        if not 2 <= len(e) <= 400 or any(b <= a for a, b in zip(e, e[1:])):
            raise HTTPException(400, "edges: 2 to 400 increasing times")
        keys = ("home", "solar", "battery_discharge", "battery_charge", "grid_import", "grid_export")
        n = len(e) - 1
        series = {k: [None] * n for k in keys}
        soc: list = [None] * n
        out = {"unit": "kWh", "starts": e[:-1], "series": series, "soc": soc, "coverage": 0.0,
               "first_ts": None}
        store = db.get_store(get_settings())
        if store is None:
            return out
        gw_key = _metrics_gw_key(gateway)
        out["first_ts"] = store.first_ts(gw_key)
        end = min(e[-1], int(time.time()))
        if end <= e[0]:
            return out
        bucket = db.history_bucket(e[0], max(60, (end - e[0]) // 20000))
        rows = store.query(e[0], end, bucket, gateway=gw_key)
        slots: list[list[dict]] = [[] for _ in range(n)]
        for r in rows:
            i = bisect.bisect_right(e, r["ts"]) - 1
            if 0 <= i < n:
                slots[i].append({**r, "home_w": r.get("load_w")})
        covered = 0.0
        for i, rs in enumerate(slots):
            if not rs:
                continue
            flows = _eflow.integrate(rs + [{**rs[-1], "ts": min(e[i + 1], rs[-1]["ts"] + bucket)}])
            covered += flows["covered_s"]
            nodes = _eflow.node_totals(flows)
            for k in keys:
                series[k][i] = nodes[k]
            vals = [r["soc"] for r in rs if r.get("soc") is not None]
            soc[i] = round(sum(vals) / len(vals), 1) if vals else None
        out["coverage"] = round(covered / (end - e[0]), 3)            # of the time so far
        return out

    @app.get("/api/solar/forecast")
    def api_solar_forecast(force: bool = Query(False), gateway: str | None = Depends(_gateway_opt)):
        """Weather + PV production forecast from Open-Meteo, scaled to the PV array of the
        gateway's site (#675; the default site without a gateway). Needs the site's
        latitude/longitude; otherwise reports so."""
        from . import site_location, solar_forecast
        loc = site_location.for_gateway(get_settings(), _gw_store(), gateway)
        if not site_location.configured(loc):
            return {"configured": False,
                    "reason": "Set your location (latitude & longitude) in Settings "
                              "to enable the solar forecast."}
        if not loc["kwp"]:
            return {"configured": False,
                    "reason": "Please confirm your solar size in Settings → Location & Prices → "
                              "Location & Solar: the gateway hasn't reported it yet."}
        fc = solar_forecast.forecast(loc["latitude"], loc["longitude"], kwp=loc["kwp"],
                                     tilt=loc["pv_tilt"], azimuth=loc["pv_azimuth"], force=force,
                                     store=_gw_store())
        fill = None                    # will today's solar fill the battery? (#676)
        gw = state.get_gateway(gateway) if gateway else None
        if gw is not None:
            from . import constants, solar_fill
            try:
                soc = ((gw.last_summary or {}).get("power") or {}).get("soc")
                cap = constants.values(_gw_store()).get("battery_capacity_kwh")
                fill = solar_fill.assess(fc, soc=soc, capacity_kwh=cap, now_ts=time.time())
            except Exception:  # noqa: BLE001 — the forecast shows without it
                fill = None
        return {"configured": True, **fc, "fill": fill,
                "pv": {"kwp": loc["kwp"], "kwp_source": loc["kwp_source"],
                       "tilt": loc["pv_tilt"], "azimuth": loc["pv_azimuth"],
                       "lat": loc["latitude"], "lon": loc["longitude"],
                       "site_id": loc["site_id"]}}

    @app.post("/api/solar/sync-location")
    def api_solar_sync_location(gateway: str = Depends(_gateway_q)):
        """Read the aGate's own configured location (cmd 1201 time_location) and save it
        as the solar-forecast location — no cloud needed. NB the firmware key for
        latitude is misspelled 'laitude'."""
        host = _gw_host(gateway)
        try:
            tl = client.read(get_settings(), "time_location", host=host)
        except (OSError, TransportError, TimeoutError) as e:
            raise HTTPException(status_code=502, detail=str(e))
        lat = tl.get("laitude", tl.get("latitude"))
        lon = tl.get("longitude")
        if not lat or not lon:
            raise HTTPException(status_code=422, detail="the gateway did not report a location")
        from . import site_location           # into the gateway's site (#675)
        st = _gw_store()
        site = site_location.site_of_gateway(st, gateway)
        site_location.save(get_settings(), st, site,
                           {"latitude": float(lat), "longitude": float(lon)})
        return {"latitude": float(lat), "longitude": float(lon),
                "site_id": site["id"] if site else None,
                "postcode": tl.get("postcode"), "timezone": tl.get("timezone")}

    @app.get("/api/metrics/raw")
    def api_metrics_raw(
        start: int = Query(...),
        end: int = Query(...),
        gateway: str = Depends(_gateway_q),
    ):
        """Stored rows exactly as kept: every column plus ``poll``, every number each poll
        read. Polls older than ``db.POLL_RAW_DAYS`` come back in ``hourly`` as
        mean/min/max. For looking at values the charts don't show."""
        store = db.get_store(get_settings())
        if store is None:
            return {"enabled": False, "rows": [], "hourly": [], "count": 0}
        gw = _metrics_gw_key(gateway)
        rows = store.raw(start, end, gateway=gw)
        return {"enabled": True, "start": start, "end": end, "count": len(rows), "rows": rows,
                "hourly": store.poll_hourly(start, end, gateway=gw)}

    def _history_info() -> dict:
        """Local history for Settings (#540): on or off, how long it is kept, which of those
        an explicit env value locks, the database size and the expected growth."""
        from .config import RETENTION_CHOICES, env_locked
        s = get_settings()
        store = db.get_store(s)
        out = {"enabled": metrics_active(s),
               "retention_days": s.metrics_retention_days,
               "retention_choices": list(RETENTION_CHOICES),
               "locked": {"enabled": env_locked("metrics_enabled"),
                          "retention_days": env_locked("metrics_retention_days")},
               # measured from this database, per gateway
               "growth": store.growth(int(time.time())) if store is not None else {},
               # full resolution this long, then 5-minute rows (about a tenth as many)
               "full_resolution_days": db.POLL_RAW_DAYS,
               "is_ha_addon": environment.IS_HA_ADDON,
               # Battery recordings' purge limits and their size now (owner, 2026-11-11)
               "bms_keep_days": s.bms_keep_days, "bms_max_mb": s.bms_max_mb,
               "bms_bytes": store.bms_bytes() if store is not None else 0}
        if store is not None:
            out.update(store.info())
        return out

    @app.get("/api/metrics/info")
    def api_metrics_info():
        return _history_info()

    @app.put("/api/metrics/settings")
    async def api_metrics_settings(request: Request):
        """Turn Local history on or off and choose how long it is kept (#540). Applies now
        and is kept across restarts; an explicit env value wins (409). Turning it on or off
        restarts each gateway's poller so it starts or stops recording."""
        from .config import RETENTION_CHOICES, env_locked
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            raise HTTPException(status_code=422, detail="request body must be JSON")
        if not isinstance(body, dict) or not set(body) <= {"enabled", "retention_days",
                                                           "bms_keep_days", "bms_max_mb"}:
            raise HTTPException(status_code=422, detail="send enabled, retention_days, "
                                "bms_keep_days and/or bms_max_mb")
        s = get_settings()
        for key, lo, hi, what in (("bms_keep_days", 1, 3650, "days"),
                                  ("bms_max_mb", 1, 100_000, "MB")):
            if key in body:
                v = body[key]
                if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
                    raise HTTPException(status_code=422,
                                        detail=f"{key} must be a whole number of {what}, "
                                        f"{lo}..{hi}")
        for key in ("bms_keep_days", "bms_max_mb"):
            if key in body:
                setattr(s, key, body[key])
                save_override(key, body[key])
                _audit("bms_purge_limits", detail=f"{key}={body[key]}", result="ok", ok=True)
        if "retention_days" in body:
            days = body["retention_days"]
            if days not in RETENTION_CHOICES or isinstance(days, bool):
                raise HTTPException(status_code=422, detail="retention_days must be one of "
                                    + ", ".join(map(str, RETENTION_CHOICES)) + " (0 = forever)")
            if env_locked("metrics_retention_days"):
                raise HTTPException(status_code=409, detail="METRICS_RETENTION_DAYS is set for "
                                    "this install; change it there")
            s.metrics_retention_days = days
            save_override("metrics_retention_days", days)
            _audit("history_retention", detail=f"{days or 'forever'} days", result="ok", ok=True)
        if "enabled" in body:
            on = body["enabled"]
            if not isinstance(on, bool):
                raise HTTPException(status_code=422, detail="enabled must be true or false")
            if env_locked("metrics_enabled"):
                raise HTTPException(status_code=409, detail="METRICS_ENABLED is set for this "
                                    "install; change it there")
            changed = metrics_active(s) != on
            s.metrics_enabled = on
            save_override("metrics_enabled", on)
            _audit("history_enabled", detail="on" if on else "off", result="ok", ok=True)
            st = _gw_store()
            if changed and st is not None:
                for row in st.gateways():
                    await _reconcile_gateway(row)
        return _history_info()

    # ── Admin: storage insight + backup / restore / export (OPS-ADMIN-*) ──────
    import os as _os
    import re as _re

    def _backups_dir() -> str:
        d = _os.path.join(environment.DATA_DIR, "backups")
        _os.makedirs(d, exist_ok=True)
        return d

    _BACKUP_RE = _re.compile(r"^fwh-backup-\d{8}-\d{6}\.db$")

    def _safe_backup_path(name: str) -> str:
        """Resolve a backup filename to a path INSIDE the backups dir — rejects traversal."""
        if not _BACKUP_RE.match(name or ""):
            raise HTTPException(status_code=400, detail="invalid backup name")
        d = _backups_dir()
        p = _os.path.realpath(_os.path.join(d, name))
        if _os.path.dirname(p) != _os.path.realpath(d):
            raise HTTPException(status_code=400, detail="invalid backup path")
        return p

    def _human_bytes(n) -> str:
        if not isinstance(n, (int, float)):
            return "–"
        f = float(n)
        for unit in ("B", "KB", "MB", "GB"):
            if f < 1024 or unit == "GB":
                return f"{f:.0f} {unit}" if unit == "B" else f"{f:.1f} {unit}"
            f /= 1024
        return f"{f:.1f} GB"

    def _list_backups() -> list:
        d = _backups_dir()
        out = []
        for name in sorted(_os.listdir(d), reverse=True):
            if not _BACKUP_RE.match(name):
                continue
            try:
                st = _os.stat(_os.path.join(d, name))
            except OSError:
                continue
            out.append({"name": name, "bytes": st.st_size,
                        "human": _human_bytes(st.st_size), "mtime": st.st_mtime})
        return out

    @app.get("/api/admin/storage")
    def api_admin_storage():
        """DB disk-usage: total size + SQLite page accounting + per-table rows & span."""
        s = get_settings()
        store = db.get_store(s)
        if store is None:
            return {"enabled": False}
        stats = store.storage_stats()
        stats["db_human"] = _human_bytes(stats.get("db_bytes"))
        # the -wal/-shm files are part of what the database takes on disk (#540)
        for k in ("wal", "shm", "total"):
            stats[f"{k}_human"] = _human_bytes(stats.get(f"{k}_bytes"))
        for t in stats.get("tables") or []:
            t["bytes_human"] = _human_bytes(t.get("bytes")) if t.get("bytes") is not None else None
        stats["retention_days"] = s.metrics_retention_days
        stats["backups"] = _list_backups()
        return stats

    @app.post("/api/admin/vacuum")
    def api_admin_vacuum():
        """Compact the DB file (reclaim freed pages)."""
        store = db.get_store(get_settings())
        if store is None:
            raise HTTPException(status_code=503, detail="metrics store is off")
        new_bytes = store.vacuum()
        _audit("db_vacuum", detail="VACUUM", result=_human_bytes(new_bytes), ok=True)
        return {"ok": True, "db_bytes": new_bytes, "db_human": _human_bytes(new_bytes)}

    @app.post("/api/admin/backup")
    def api_admin_backup_create():
        """Create a consistent DB backup; keep the newest 10, prune older."""
        store = db.get_store(get_settings())
        if store is None:
            raise HTTPException(status_code=503, detail="metrics store is off")
        stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        name = f"fwh-backup-{stamp}.db"
        path = _os.path.join(_backups_dir(), name)
        size = store.backup_to(path)
        # Retain the newest 10.
        for old in _list_backups()[10:]:
            try:
                _os.remove(_os.path.join(_backups_dir(), old["name"]))
            except OSError:
                pass
        _audit("db_backup", detail=name, result=_human_bytes(size), ok=True)
        return {"ok": True, "name": name, "bytes": size, "human": _human_bytes(size)}

    @app.get("/api/admin/backups")
    def api_admin_backups():
        return {"backups": _list_backups()}

    @app.get("/api/admin/backup/{name}")
    def api_admin_backup_download(name: str):
        path = _safe_backup_path(name)
        if not _os.path.exists(path):
            raise HTTPException(status_code=404, detail="backup not found")
        return FileResponse(path, media_type="application/octet-stream", filename=name)

    @app.delete("/api/admin/backup/{name}")
    def api_admin_backup_delete(name: str):
        path = _safe_backup_path(name)
        if _os.path.exists(path):
            _os.remove(path)
            _audit("db_backup_delete", detail=name, ok=True)
        return {"ok": True}

    @app.post("/api/admin/backup/{name}/restore")
    def api_admin_backup_restore(name: str, req: RestoreReq):
        """Destructive — replace the live DB with a backup. Confirm-gated (428)."""
        _guard_consequential(req.confirm, "restore a database backup")
        path = _safe_backup_path(name)
        if not _os.path.exists(path):
            raise HTTPException(status_code=404, detail="backup not found")
        store = db.get_store(get_settings())
        if store is None:
            raise HTTPException(status_code=503, detail="metrics store is off")
        try:
            store.restore_from(path)
        except Exception as e:  # noqa: BLE001
            _audit("db_restore", detail=name, result=str(e), ok=False)
            raise HTTPException(status_code=500, detail=f"restore failed: {e}")
        _audit("db_restore", detail=name, result="ok", ok=True)
        return {"ok": True, "restored": name}

    @app.get("/api/admin/metrics/export")
    def api_admin_metrics_export(fmt: str = Query("csv"), hours: int = Query(24),
                                 gateway: str | None = Depends(_gateway_opt),
                                 start: int | None = Query(None),
                                 end: int | None = Query(None)):
        """Export power samples as CSV or JSON: between ``start`` and ``end`` (epoch
        seconds) when both are given, so a custom range exports what the chart shows
        (#145); otherwise over the last ``hours``."""
        store = db.get_store(get_settings())
        if store is None:
            raise HTTPException(status_code=503, detail="metrics store is off")
        now = int(time.time())
        if start is not None and end is not None:
            if end <= start:
                raise HTTPException(status_code=422, detail="end must be after start")
            start = max(start, end - 24 * 90 * 3600)        # same 90-day cap as hours
        else:
            start, end = now - max(1, min(hours, 24 * 90)) * 3600, now
        # A database export: no gateway means every real gateway's rows, never the default's.
        # Mock gateways' rows come out only when that gateway is named (#9).
        gw = _metrics_gw_key(gateway) if gateway else None
        rows = store.query(start, end, None, gateway=gw, with_gateway=True)
        if gw is None:
            mocks = {k for g in state.gateways() if g.is_mock for k in (g.id, g.serial) if k}
            rows = [r for r in rows if r.get("gateway_id") not in mocks]
        cols = ["ts", "soc", "grid_w", "solar_w", "battery_w", "load_w", "generator_w", "mode",
                "gateway_id"]                         # last, so existing columns keep their place (#9)
        stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        if fmt == "json":
            return StreamingResponse(
                iter([_json.dumps({"count": len(rows), "rows": rows})]),
                media_type="application/json",
                headers={"Content-Disposition": f"attachment; filename=fwh-metrics-{stamp}.json"})

        def _csv():
            yield ",".join(cols) + "\n"
            for r in rows:
                yield ",".join("" if r.get(c) is None else str(r.get(c)) for c in cols) + "\n"
        return StreamingResponse(
            _csv(), media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename=fwh-metrics-{stamp}.csv"})

    @app.get("/api/version")
    def api_version():
        """Version + asset token, so an open tab can notice a rebuild and offer a reload.

        ``asset`` tracks the actual front-end files (see :func:`_asset_version`), not
        ``__version__`` — a rebuild during development changes the files without
        touching the version string.
        """
        return {"version": __version__, "asset": _asset_version(),
                # Which SOURCE this container was built from. Compare it with the
                # working tree before believing a live test: tools/dev.sh does.
                "source_sha": os.environ.get("BRIDGE_SOURCE_SHA", "unknown")}

    def _base_path(request: Request) -> str:
        """The prefix the browser sees this page under, for ``<base href>``.

        Every asset and API call in the UI is RELATIVE and resolves against that tag, so
        this is the one value that decides whether the page can load its own CSS.

        Home Assistant serves an add-on panel under ``/api/hassio_ingress/<token>/`` and
        tells the add-on so with ``X-Ingress-Path``. Hardcoding "" published
        ``<base href="/">``, which sent every asset to the root of the HA host — outside
        ingress, so they 404ed and the panel rendered as unstyled HTML (reported
        2026-10-15, live add-on).

        The token rotates, so this must be read per request and never cached.
        """
        p = (request.headers.get("X-Ingress-Path") or "").strip()
        return p.rstrip("/") if p.startswith("/") else ""

    # FastAPI's own /docs and /redoc load the schema from root_path + "/openapi.json".
    # root_path is never set, so under ingress that was HA's root, not the bridge (#177).
    # Same pages, with the schema URL taken from X-Ingress-Path like <base href>.
    @app.get("/docs", include_in_schema=False)
    def swagger_ui(request: Request):
        base = _base_path(request)
        return get_swagger_ui_html(
            openapi_url=base + app.openapi_url, title=f"{app.title} - Swagger UI",
            oauth2_redirect_url=base + app.swagger_ui_oauth2_redirect_url)

    @app.get(app.swagger_ui_oauth2_redirect_url, include_in_schema=False)
    def swagger_ui_redirect():
        return get_swagger_ui_oauth2_redirect_html()

    @app.get("/redoc", include_in_schema=False)
    def redoc(request: Request):
        return get_redoc_html(openapi_url=_base_path(request) + app.openapi_url,
                              title=f"{app.title} - ReDoc")

    def _ui_ports() -> dict:
        """Direct Connect port (``fwh_port``) and the Modbus TCP Server port of the default
        gateway (the Modbus client card's override in Settings → Integrations, else ``modbus_port``)."""
        from . import battery_control
        gw = state.default_gateway()
        host = (gw.active_host or gw.configured_host) if gw else ""
        modbus = battery_control.effective_target(host)[1] if host else battery_control.default_port()
        return {"dc": get_settings().fwh_port, "modbus": modbus}

    def _pwa(request: Request) -> bool:
        """The installed app (#888): pip, container and standalone only. Never on the Home
        Assistant add-on, on any port, nor through ingress: HA and its Companion app are the
        phone app there, and a worker would sit on HA's origin (owner 2026-12-01)."""
        return not environment.IS_HA_ADDON and not request.headers.get("X-Ingress-Path")

    @app.get("/manifest.webmanifest", include_in_schema=False)
    def pwa_manifest(request: Request):
        if not _pwa(request):
            raise HTTPException(status_code=404)
        return Response((Path(__file__).parent / "static" / "manifest.json").read_text(),
                        media_type="application/manifest+json")

    @app.get("/sw.js", include_in_schema=False)
    def pwa_worker(request: Request):
        # Served from the root so its scope is the whole app; 404 on the add-on, which also
        # makes a browser drop a worker registered there earlier.
        if not _pwa(request):
            raise HTTPException(status_code=404)
        js = (Path(__file__).parent / "static" / "js" / "sw.js").read_text()
        return Response(js.replace("__VERSION__", _asset_version()),
                        media_type="text/javascript", headers={"Cache-Control": "no-cache"})

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request):
        resp = _TEMPLATES.TemplateResponse(
            request, "index.html",
            {"version": __version__, "base_path": _base_path(request),
             "cache_bust": _asset_version(), "pwa": _pwa(request),
             "host": get_settings().fwh_host,
             # The page opens on the default gateway (#383), and names it from its first
             # request: no call goes out before the gateway list has loaded (#379).
             "boot_gateway": (state.default_gateway().id if state.default_gateway() else ""),
             # The ports the labels show, from the settings: never typed into the UI.
             "ports": _ui_ports(),
             "docs_url": BRIDGE_DOCS_URL, "guide_url": BRIDGE_GUIDE_URL})
        # The HTML must never be cached: it carries the hashed asset URLs, so a stale
        # page pins the browser to stale JS no matter how good the asset hashing is.
        # This is what made three consecutive fixes look absent until a hard refresh.
        resp.headers["Cache-Control"] = "no-store, must-revalidate"
        return resp

    return app
