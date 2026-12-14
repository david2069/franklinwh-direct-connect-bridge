"""Per-gateway runtime state + a small ordered registry.

Each :class:`GatewayState` holds one gateway's *active* aGate host (may change via
re-discovery), its identity (serial), last-seen firmware (OTA-change detection), and the
poller-maintained caches the REST layer serves. The registry keeps gateways in insertion
order. There is no implicit gateway: every caller names the one it means (#379).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

#: Bridge process start (module import ≈ process start): the Network tab's uptime and the
#: scheduler's ``bridge.uptime_min`` (#944).
STARTED_AT = time.time()


@dataclass
class GatewayState:
    id: str                             # bridge-generated, never changes (#381)
    label: str = ""
    configured_host: str = ""
    active_host: str | None = None      # overrides configured_host once re-discovered
    port: int = 9000                    # per-gateway port (9000 real; ephemeral for in-proc mock)
    is_mock: bool = False               # in-process emulator gateway (Phase 2)
    publish_ha: bool = True             # publish this gateway to MQTT/HA (never a mock, #711)
    serial: str | None = None           # the LOCKED serial once the roster has one (#381)
    serial_locked: bool = False
    #: Why this gateway was stopped: its aGate reported a serial other than the locked one,
    #: or one another gateway owns (#381). Cleared only by a restart, which re-checks.
    identity_error: str | None = None
    firmware: str | None = None

    # MQTT / poller runtime state (read by the REST layer for the MQTT + Settings tabs)
    mqtt_connected: bool = False        # last-known broker connection state
    node: str = ""                      # resolved device node (serial or "agate")
    last_state: dict = field(default_factory=dict)   # last published power/state dict
    #: Debounced link verdict from the recorded history ("up"/"down"/"unknown"),
    #: NOT the last sample. One timed-out login used to flip the UI to Offline
    #: while Modbus was up and the data fresh (RUNTIME_DESIGN §6.9).
    link_state: str = "unknown"
    #: Failed polls in a row, as the poller counts them (the top bar's pill, 2026-12-05).
    fail_streak: int = 0
    state_ts: float = 0.0               # when last_state was written — the scheduler
                                        # reads this snapshot, so its AGE decides whether
                                        # a schedule may be evaluated against it at all
    last_summary: dict = field(default_factory=dict) # last-good full /api/summary (poller-cached)
    #: Smart-circuit/V2L metering and the generator, read every 60 s for the scheduler
    #: (#698); None until read, or when the last read failed.
    device_extras: dict | None = None
    #: The aPower ids (1105) the last good device read listed, kept through a failed read
    #: so Home Assistant's per-aPower entities don't come and go (#1030); None until read.
    apower_ids: list | None = None
    #: Their serials (1105 devSN) by id, read with them, for each aPower's HA device.
    apower_serials: dict | None = None
    #: Their own firmware (1833 bms_ver) by id, for each aPower's HA device; read at start
    #: and every poller.APOWER_FW_EVERY_S, kept through a failed read. None until read.
    apower_firmware: dict | None = None
    #: When 1833 was last tried for them (poller.refresh_apower_firmware).
    apower_firmware_ts: float = 0.0
    #: When the poller last read the aGate's network (1118), so the Troubleshoot verdict
    #: can say how old the aGate's own 4G report is (#728); None until read.
    net_read_ts: float | None = None
    #: The ``net_*`` keys of the latest network read, whoever made it (the poller, the
    #: Network tab's probe, the read after a reconnect); the poller publishes these.
    net_state: dict = field(default_factory=dict)
    republish_requested: bool = False   # UI → poller: re-publish HA discovery
    unpublish_requested: bool = False   # UI → poller: clear entities from HA
    mqtt_restart_requested: bool = False   # UI → poller: reconnect + re-publish (QoS, #880)
    rediscover_requested: bool = False  # Re-discover button → poller: sweep on the next failure
    # FORCE truth from the Modbus M704 WSet state (the aGate 1301 run_status does NOT surface
    # a dispatch — it stays Charging/Discharging). Set by the VPP monitor loop; None until
    # first observed / when Modbus is unavailable. Read by the summary + roster for the badge.
    vpp_active: bool | None = None
    #: Another controller's force found in the registers while programme 9 shows (#1216):
    #: franklinwh-modbus dispatch_source() {"kind", "mode", "w", "target_soc_pct", "ts"}.
    remote_force: dict | None = None
    # Authoritative run-status / VPP from the Cloud API (cloud_status.poll). The local/Modbus
    # APIs can't identify a VPP — only the cloud can (effective_mode + run_status/tou_mode==9).
    # None until first cloud read; stale reads (see cloud_status.STALE_AFTER_S) are ignored.
    cloud_vpp: bool | None = None       # cloud says a VPP programme is dispatching now
    cloud_mode: str = ""                # cloud effective_mode label ("VPP Mode"/"Self-Consumption")
    cloud_programme: str | None = None  # enrolled VPP programme / partner name
    # System view → Alarms (owner, 2026-11-11). None = not read. The cloud's active gateway
    # alarms (franklinwh-cloud get_gateway_alarm) arrive with the cloud status pass; each
    # aPower's 1705 alarmLevel and the aGate's 1829 event count with the poller's slow read.
    cloud_alarms: list | None = None
    cloud_alarms_ts: float = 0.0
    # Storm Hedge (#1047): the cloud's progressing storm list, read with the cloud status
    # pass. None = not read (or the read failed); see cloud_messages.storm_now for staleness.
    # aPower S MPPT and remote solar (round 3): cloud_status.solar_hw from the same pass.
    # None = not read; published only while fresh (cloud_status.STALE_AFTER_S).
    cloud_solar: dict | None = None
    cloud_solar_ts: float | None = None
    cloud_storm_active: bool | None = None
    cloud_storm_ts: float | None = None
    apower_alarms: dict | None = None   # aPower id -> alarmLevel (0 = none)
    apower_soh: dict | None = None      # aPower id -> state of health % (same read)
    agate_events: int | None = None     # 1829 event_block num
    device_alarms_ts: float = 0.0
    published_entities: int | None = None  # count actually published to HA via MQTT discovery
    sy_hd_version: int | None = None    # 1101 SyHdVersion -> gateway model (devicedb)
    cloud_ts: float = 0.0               # when the cloud value was last read (freshness)

    def __post_init__(self) -> None:
        # A mock is never published to Home Assistant (#711): its synthetic energy would
        # put a fake FranklinWH device, and its statistics, in the user's HA.
        if self.is_mock:
            self.publish_ha = False


# -- ordered registry (module-level; the app/poller/REST layer share one) --------
# Python dicts preserve insertion order, so a plain dict is an ordered registry.
_gateways: dict[str, GatewayState] = {}
#: The roster's stored default (#182). Insertion order is NOT the default: re-registering a
#: gateway (any edit, restart or republish) moves it to the end of the dict.
_default_id: str | None = None


def register_gateway(id: str, host: str, label: str | None = None, *,
                     port: int = 9000, is_mock: bool = False,
                     publish_ha: bool = True, serial: str | None = None) -> GatewayState:
    """Create (or return the existing) gateway for ``id``. Idempotent — registering an
    already-known id returns the same instance so the poller/REST share one object."""
    gw = _gateways.get(id)
    if gw is None:
        gw = GatewayState(id=id, configured_host=host, active_host=host,
                          label=label or host or id, port=port, is_mock=is_mock,
                          publish_ha=publish_ha,
                          serial=serial or None, serial_locked=bool(serial))
        _gateways[id] = gw
    return gw


def unregister_gateway(id: str) -> None:
    """Forget one gateway (roster delete)."""
    _gateways.pop(id, None)


def get_gateway(id: str) -> GatewayState | None:
    return _gateways.get(id)


def gateway_by_serial(serial: str | None) -> GatewayState | None:
    """The gateway whose LOCKED serial is ``serial`` (case-insensitive), or None. Only a
    locked serial counts: it is unique (#381), so it can only ever name one gateway."""
    ref = (serial or "").strip().upper()
    if not ref:
        return None
    return next((g for g in _gateways.values()
                 if g.serial_locked and (g.serial or "").upper() == ref), None)


def gateways() -> list[GatewayState]:
    """All registered gateways, in insertion order."""
    return list(_gateways.values())


def set_default(id: str | None) -> None:
    """Record which gateway the roster marks as the default (#182)."""
    global _default_id
    _default_id = id or None


def default_gateway() -> GatewayState | None:
    """The roster's default gateway when it is registered, else the first registered one
    (env-configured and single-gateway setups have no roster flag), or None if empty."""
    gw = _gateways.get(_default_id) if _default_id else None
    if gw is not None:
        return gw
    for gw in _gateways.values():
        return gw
    return None


def reset_gateways() -> None:
    """Test hook — forget all registered gateways."""
    global _default_id
    _gateways.clear()
    _default_id = None
