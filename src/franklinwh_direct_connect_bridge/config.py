"""Bridge configuration (env / HA add-on options via pydantic-settings)."""

from __future__ import annotations

import json
import os
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from . import environment


class Settings(BaseSettings):
    """Runtime config. Read from env (and, in the HA add-on, from options→env).

    Env names are the field names upper-cased (e.g. ``FWH_HOST``).
    """

    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    # aGate / local API
    fwh_host: str = ""                   # single-gateway shorthand / default
    # Multi-gateway (reads/monitoring): comma-separated list, each ``host`` or ``host=Label``
    # (e.g. "10.0.0.5=Home,10.0.0.6=Shed"). Wins over fwh_host when set.
    fwh_hosts: str = ""
    fwh_port: int = 9000
    modbus_port: int = 502               # the aGate's Modbus TCP Server (Settings → Integrations can override)
    fwh_timeout: float = 20.0
    fwh_retries: int = 2
    fwh_subnet: str = ""                 # for re-discovery; blank = derive host's /24

    # bridge service
    http_host: str = "0.0.0.0"
    http_port: int = 8101
    #: The HTTPS port (#457 phase 2): the same web UI and API, over HTTPS. 0 = off.
    https_port: int = 8102
    #: Your own certificate and key (PEM). Unset = a self-signed one in DATA_DIR/tls. On
    #: the add-on a bare file name is looked up in Home Assistant's /ssl folder.
    ssl_certfile: str = ""
    ssl_keyfile: str = ""
    #: Docker and pip: the first admin account, made on start while no admin exists (#457).
    admin_username: str = ""
    admin_password: str = ""
    #: Docker and pip quick start: ``off`` on the first start makes a new install start with
    #: Security off (no sign-in); read only then. Turn it on under Settings → Admin → Security.
    security: str = ""

    @property
    def security_quick_start(self) -> bool:
        return self.security.strip().lower() in ("off", "0", "false", "no")
    poll_interval: int = 30
    #: Scheduler cadence (RUNTIME_DESIGN decision 2): fixed and configurable, not derived
    #: from poll_interval. Predictable beats clever — and a schedule window shorter than
    #: this cannot be guaranteed to fire, which is validated rather than left to chance.
    scheduler_tick_s: int = 15
    # Smart circuits: "auto" detects from the payload (see circuits.py), or pin the
    # count — "0" none installed, "2" AU, "3" US. The firmware always returns three
    # Sw* blocks, so detection is evidence-based and always overridable.
    smart_circuit_count: str = "auto"
    log_level: str = "info"
    read_only: bool = True
    allow_writes: bool = False

    # MQTT (optional)
    mqtt_enabled: bool = False
    mqtt_host: str = "core-mosquitto"
    mqtt_port: int = 1883
    mqtt_username: str = ""
    mqtt_password: str = ""
    # TLS to the broker (#995). CA file empty = the system's CAs; a certificate and key =
    # mutual TLS. On the add-on a bare file name is looked up in Home Assistant's /ssl.
    # Insecure skips the certificate check (a broker with a self-signed certificate).
    mqtt_tls: bool = False
    mqtt_ca_certfile: str = ""
    mqtt_certfile: str = ""
    mqtt_keyfile: str = ""
    mqtt_tls_insecure: bool = False
    # "" = the identity's own: fwh_dc, or franklinwh-local until the move (#252).
    mqtt_prefix: str = ""
    ha_discovery_prefix: str = "homeassistant"

    # Metrics / history (local SQLite). Tri-state: None = auto (see ``metrics_active``);
    # True/False = explicit override from env / add-on options.
    metrics_enabled: bool | None = None
    # Under DATA_DIR: /data in the add-on and Docker, ./data for a pip install, where a fixed
    # /data stopped the bridge starting (#410). Read at construction, like the overrides file.
    metrics_db: str = Field(default_factory=lambda: str(Path(environment.DATA_DIR) / "metrics.db"))
    # 365d costs ~130 MB at a 30s poll (measured: 0.35 MB/day, ~0.67 with the tiers
    # column). Keeping a year locally removes the only reason the gateway's own
    # ~105-day history looked like the longer record.
    metrics_retention_days: int = 365
    # Battery recordings (owner, 2026-11-11): finished recordings older than this many days,
    # and the oldest past this many MB, are deleted. Set in Settings next to Local history.
    bms_keep_days: int = 90
    bms_max_mb: int = 200

    # Home Assistant notifications (non-actionable). In the HA add-on the supervisor
    # provides SUPERVISOR_TOKEN + http://supervisor/core/api automatically; standalone can
    # set ha_url + ha_token.
    ha_notify: bool = True
    ha_url: str = ""
    ha_token: str = ""

    # Location + PV array for the Open-Meteo solar/weather forecast (FEAT-WEATHER-SOLAR).
    # lat/lon unset = feature off. Azimuth uses Open-Meteo's convention (0=S, -90=E, 90=W).
    pv_latitude: float | None = None
    pv_longitude: float | None = None
    pv_kwp: float | None = None       # yours; None = the gateways' own size (#583)
    nem_region: str = ""              # AEMO NEM region for wholesale spot (NSW1/QLD1/SA1/TAS1/VIC1)
    tariff_price_entity: str = ""     # HA entity (ha:<inst>:<eid>) -> tariff.spot_price (buy, dynamic)
    tariff_feedin_entity: str = ""    # HA entity (ha:<inst>:<eid>) -> tariff.feed_in_price (sell, dynamic)
    # Price events (#582): a price spike at or above this many c/kWh (0 = off), or from an
    # HA binary_sensor; a demand / peak window from an HA entity (wins over the tariff's).
    price_spike_c: float = 0.0
    price_spike_entity: str = ""
    demand_window_entity: str = ""
    # The other generic dynamic-pricing attributes (dynamic_price): HA entities, empty = none.
    tariff_price_forecast_entity: str = ""
    tariff_feedin_forecast_entity: str = ""
    tariff_price_descriptor_entity: str = ""
    tariff_feedin_descriptor_entity: str = ""
    tariff_renewables_entity: str = ""
    # The retailer's own names for the buy and sell price (#870), e.g. Amber "General" /
    # "Feed-in"; empty = Buy / Sell.
    price_buy_name: str = ""
    price_sell_name: str = ""
    billing_dynamic: bool = False     # price BILLING at the live wholesale rate (spot/feed-in), not the static tariff
    pv_tilt: float = 20.0
    pv_azimuth: float = 0.0

    #: How to handle a scheduled battery dispatch left in-flight by a bridge
    #: restart (none | notify | release | resume). 'release' (the default, #199) releases
    #: only a force this bridge recorded and never closed; 'notify' never touches the
    #: battery — it only alerts.
    dispatch_interrupt_policy: str = "release"

    # Hybrid capability providers — fill the local hard walls (battery dispatch, cloud-only
    # writes) by delegating to an installed sibling bridge's REST API, else a library.
    # See BACKLOG HYBRID-CAPABILITIES. Phase 1 = detection only (no writes yet).
    modbus_bridge_url: str = ""       # REST base of an installed FranklinWH Modbus Bridge (dispatch)
    # Its control endpoints require a session AND the "control" capability. A viewer
    # account signs in and still cannot dispatch — see modbus_bridge.py (#56).
    modbus_bridge_username: str = ""
    modbus_bridge_password: str = ""
    fwhai_url: str = ""               # REST base of an installed FWHAI (reserve / cloud-only writes)
    modbus_host: str = ""             # aGate host for the franklinwh-modbus library fallback (:502)
    fwh_cloud_email: str = ""         # franklinwh-cloud library fallback credentials
    fwh_cloud_password: str = ""
    fwh_cloud_gateway: str = ""       # cloud gateway serial (optional)


def gateway_list(settings: Settings) -> list[tuple[str, str]]:
    """The effective ``[(host, label), ...]`` gateway list.

    Precedence: parse ``fwh_hosts`` when set (each entry ``host`` or ``host=Label``);
    else fall back to the single ``fwh_host`` (label = host); else an empty list.
    """
    raw = (settings.fwh_hosts or "").strip()
    if raw:
        out: list[tuple[str, str]] = []
        for part in raw.split(","):
            part = part.strip()
            if not part:
                continue
            if "=" in part:
                host, _, label = part.partition("=")
                host, label = host.strip(), label.strip()
            else:
                host, label = part, part
            if host:
                out.append((host, label or host))
        if out:
            return out
    if settings.fwh_host:
        return [(settings.fwh_host, settings.fwh_host)]
    return []


def metrics_active(settings: Settings) -> bool:
    """Should the bridge RECORD power/energy history in its local store?

    Explicit ``metrics_enabled`` (True/False) always wins. Unset means **on**.

    It used to mean "off as an add-on with MQTT on", on the reasoning that Home
    Assistant's recorder keeps the published entities' history. But the bridge's own
    charts (dashboard Power History, Analytics, costs) read only the local store, so
    they went empty on every add-on install once publishing was on (#136). Opting out
    is ``metrics_enabled: false``.
    """
    if settings.metrics_enabled is not None:
        return settings.metrics_enabled
    return True


# -- live-editable overrides (P7) --------------------------------------------
# Only these keys can be changed at runtime via PUT /api/settings and persisted to
# a small JSON file in DATA_DIR. Everything else needs a restart (env / add-on options).
_OVERRIDE_KEYS = {"allow_writes", "log_level", "ha_notify", "ha_url", "ha_token",
                  # Cloud reserve-control credentials (HYBRID Phase 3) — live-editable so the
                  # user can enter them in Settings without a restart. Stored in overrides.json
                  # (plaintext, on the protected data volume); never returned by the API.
                  "fwh_cloud_email", "fwh_cloud_password", "fwh_cloud_gateway",
                  # Location + PV array for the solar/weather forecast (live-editable).
                  "pv_latitude", "pv_longitude", "pv_kwp", "pv_tilt", "pv_azimuth",
                  "nem_region",   # AEMO NEM wholesale spot region (live-editable)
                  "tariff_price_entity", "tariff_feedin_entity",   # HA dynamic-price provider
                  "billing_dynamic",   # price billing at the live wholesale rate
                  "price_spike_c", "price_spike_entity", "demand_window_entity",   # #582
                  "tariff_price_forecast_entity", "tariff_feedin_forecast_entity",
                  "tariff_price_descriptor_entity", "tariff_feedin_descriptor_entity",
                  "tariff_renewables_entity",                                       # dynamic_price
                  "price_buy_name", "price_sell_name",                              # #870
                  "dispatch_interrupt_policy",
                  # MQTT publishing, live-editable so the add-on can adopt the Supervisor's
                  # broker in one click instead of sending the user to the add-on options
                  # and a restart. Enabling it CREATES Home Assistant entities, so it stays
                  # an explicit action, never something startup decides.
                  "mqtt_enabled", "mqtt_host", "mqtt_port", "mqtt_username", "mqtt_password",
                  "mqtt_tls",
                  # Local history on/off and how long it is kept, from Settings (#540).
                  "metrics_enabled", "metrics_retention_days",
                  # Battery recordings' purge limits (owner, 2026-11-11).
                  "bms_keep_days", "bms_max_mb"}

#: Settings saved from the UI that an explicit env value (or add-on option, which becomes
#: one) still beats: the env value is the deployment's decision, so the UI shows it locked.
_ENV_WINS = {"metrics_enabled": "METRICS_ENABLED",
             "metrics_retention_days": "METRICS_RETENTION_DAYS"}

#: How long Local history can be kept, in days; 0 keeps it forever (#540).
RETENTION_CHOICES = (90, 365, 730, 0)


def env_locked(key: str) -> bool:
    """True when ``key`` is set explicitly in the environment, so Settings can't change it."""
    var = _ENV_WINS.get(key)
    return bool(var) and var in os.environ


def overrides_path() -> Path:
    """Where runtime overrides persist — a JSON file alongside the metrics DB in DATA_DIR.
    Read at call time so tests can monkeypatch ``environment.DATA_DIR``."""
    return Path(environment.DATA_DIR) / "overrides.json"


def load_overrides() -> dict:
    """The persisted overrides as a dict. Safe: a missing/unreadable/malformed file → {}."""
    try:
        p = overrides_path()
        if not p.exists():
            return {}
        data = json.loads(p.read_text())
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 — config load must never raise
        return {}


def apply_overrides(settings: Settings) -> None:
    """Set only the whitelisted keys from the overrides file onto ``settings``. Persisted
    overrides win over env for those keys. Unknown/restart-only keys are ignored."""
    data = load_overrides()
    for key in _OVERRIDE_KEYS:
        if key in data and not env_locked(key):
            try:
                setattr(settings, key, data[key])
            except Exception:  # noqa: BLE001 — a bad value must not break startup
                pass


def save_override_raw(key: str, value) -> None:
    """Merge ``{key: value}`` into the overrides file WITHOUT the whitelist check.

    For internal bridge state that must persist but is not a user-editable setting
    (e.g. the cloud-auth breaker), so it cannot be set through ``PUT /api/settings``
    and is not applied onto ``Settings`` by :func:`apply_overrides`. Keys are
    conventionally underscore-prefixed. Best-effort; never raises.
    """
    data = load_overrides()
    data[key] = value
    try:
        p = overrides_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2))
        tmp.replace(p)
    except Exception:  # noqa: BLE001 — persistence is best-effort
        pass


def save_override(key: str, value) -> None:
    """Merge ``{key: value}`` into the overrides file (atomic-ish). Non-whitelisted keys
    are ignored. Best-effort — a write failure never raises to the caller."""
    if key not in _OVERRIDE_KEYS:
        return
    data = load_overrides()
    data[key] = value
    try:
        p = overrides_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2))
        tmp.replace(p)
    except Exception:  # noqa: BLE001
        pass


_settings: Settings | None = None


def settings_file() -> Path:
    """What ``franklinwh-direct-connect-bridge setup`` saves (Docker and pip): ``KEY=value``
    lines in DATA_DIR. Environment variables win over it; the add-on never reads it."""
    return Path(environment.DATA_DIR) / "bridge.env"


def load_settings() -> Settings:
    """Settings from the environment, then the setup file for whatever it leaves unset."""
    f = settings_file()
    if not environment.account_feature("settings_file") or not f.is_file():
        return Settings()
    return Settings(_env_file=str(f))


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = load_settings()
        # Persisted runtime overrides win over env for the whitelisted keys.
        apply_overrides(_settings)
    return _settings
