"""Every Home Assistant entity has its own icon (owner 2026-12-06), matched to FWHAI's where
the entity is the same. Each icon must exist in Material Design Icons (tests/data, from
@mdi/svg 7.4.47), and every discovery config carries one, except the few listed below that
rely on Home Assistant's device-class icon on purpose. Made-up serials; no broker.
"""
import pathlib

import pytest

from franklinwh_direct_connect_bridge.publish import entities, identity

NODE = "testagate0009"
SN = "TESTAGATE0009"

_NAMES = pathlib.Path(__file__).resolve().parent / "data" / "mdi_icon_names.txt"
MDI = frozenset(line.strip() for line in _NAMES.read_text().splitlines()
                if line.strip() and not line.startswith("#"))

#: Left on Home Assistant's device-class icon, by key, with the reason.
DEVICE_CLASS_ICON = {
    # battery: HA draws the battery filled to the level (battery-10 … battery), which says
    # more than any fixed icon.
    "soc": "battery level icon",
    **{f"apower_{n}_soc_pct": "battery level icon" for n in range(1, 16)},
    # problem: HA shows check-circle when OK and alert-circle on a problem, both states.
    "bridge_problem": "problem on/off icon",
}

#: The FWHAI icons the owner's diagnostics show for the same entities (★ the exceptions).
FWHAI = {
    "reserve_soc_tou": "mdi:battery-clock",
    "reserve_soc_self": "mdi:battery-charging-50",
    "off_grid": "mdi:transmission-tower-off",
    "battery_command": "mdi:lightning-bolt",
    "battery_command_power": "mdi:flash",
    "battery_command_duration": "mdi:timer-outline",
    "battery_command_target_soc": "mdi:battery-arrow-up",
    "operating_mode": "mdi:state-machine",
    "control_lock": "mdi:shield-lock-outline",
    "lock_grid": "mdi:transmission-tower-off",
    "lock_operating_mode": "mdi:cog-off-outline",
    "lock_battery_dispatch": "mdi:battery-lock",
    "mode": "mdi:state-machine",
    "status_grid_status": "mdi:transmission-tower",
    "battery_status": "mdi:battery-sync",
    "reserve_backup_pct": "mdi:battery-lock",
    "tou_dispatch_now": "mdi:calendar-clock",
    "tou_dispatch_next": "mdi:calendar-arrow-right",
    "tou_dispatch_next_start": "mdi:calendar-arrow-right",
    "tou_dispatch_next_end": "mdi:calendar-arrow-left",
    "tou_dispatch_remaining": "mdi:timer-sand",
    "tou_tariff_now": "mdi:tag-text-outline",
    "tou_tariff_next": "mdi:tag-text-outline",
    "grid_to_battery_w": "mdi:transmission-tower",
    "solar_to_battery_w": "mdi:solar-panel",
    "solar_to_grid_w": "mdi:solar-power",
    "battery_to_grid_w": "mdi:battery-arrow-up",
    "generator_w": "mdi:engine",
    "generator_state": "mdi:engine",
    "generator_today_kwh": "mdi:engine",
    **{f"circuit_{n}_power_w": "mdi:electric-switch" for n in (1, 2, 3)},
    **{f"circuit_{n}_today_kwh": "mdi:lightning-bolt" for n in (1, 2, 3)},     # ★
    "solar_today_kwh": "mdi:solar-power-variant",
    "grid_import_today_kwh": "mdi:transmission-tower-import",
    "grid_export_today_kwh": "mdi:transmission-tower-export",
    "battery_charge_today_kwh": "mdi:battery-arrow-up",
    "battery_discharge_today_kwh": "mdi:battery-arrow-down",
    "mppt_active_power_w": "mdi:solar-power",
    "mppt_total_power_w": "mdi:solar-power",
    "remote_solar_pv1_w": "mdi:solar-panel",
    "remote_solar_pv2_w": "mdi:solar-panel",
    "storm_hedge_active": "mdi:weather-lightning",
    "device_firmware": "mdi:chip",
    "serial_number": "mdi:identifier",
    "apower_count": "mdi:battery-plus-variant",                                  # ★
    "max_charge_w": "mdi:arrow-down-bold",
    "max_discharge_w": "mdi:arrow-up-bold",
    "generator_enabled": "mdi:engine",
    "relay_generator": "mdi:engine",
    "grid_import_limit": "mdi:transmission-tower-import",
    "grid_export_enabled": "mdi:transmission-tower-export",
    "relay_grid2": "mdi:electric-switch",
    "relay_main1": "mdi:electric-switch",
    "relay_main2": "mdi:electric-switch",
    "relay_black_start": "mdi:power-plug",
    "relay_solar_pv1": "mdi:solar-panel",
    "relay_solar_pv2": "mdi:solar-panel-large",
    "mppt_status": "mdi:solar-power",
    "site_timezone": "mdi:map-clock",
    "net_wifi_signal": "mdi:wifi",
    "net_4g_signal": "mdi:signal-cellular-3",
    "net_in_use": "mdi:network",
    "last_restart": "mdi:restart",
}

#: The bridge device's icons set before this change: kept.
BRIDGE_KEPT = {
    "bridge_version": "mdi:information-outline",
    "cloud_api": "mdi:cloud-outline",
    "modbus_client": "mdi:lan-connect",
    "bridge_warnings_24h": "mdi:alert-outline",
    "bridge_errors_24h": "mdi:alert-circle-outline",
    "most_frequent_problem": "mdi:format-list-numbered",
}


@pytest.fixture(autouse=True)
def _ids():
    identity.set_mode("fwh_dc")
    yield
    identity.set_mode(None)


def _gateway_cfgs(model=None):
    dev = entities.device_info(NODE, SN, "V1", model=model)
    apowers = {n: {"serial": f"TESTAP{n:04d}"} for n in range(1, 16)}
    cfgs, _s, _a = entities.discovery_configs(NODE, dev, "fwh_dc", "homeassistant",
                                              list(entities.GROUPS), apowers=apowers)
    return cfgs


def _bridge_cfgs():
    return ([entities.heartbeat_config("fwh_dc", "homeassistant"),
             entities.bridge_problem_config("fwh_dc", "homeassistant"),
             entities.bridge_version_config("fwh_dc", "homeassistant")]
            + entities.bridge_status_configs("fwh_dc", "homeassistant"))


def _all():
    """(key, config) for every discovery config the bridge publishes."""
    return [(t.split("/")[-2], c) for t, c in _gateway_cfgs() + _bridge_cfgs()]


def _icon(key, cfgs=None):
    hits = [c for t, c in (cfgs or _gateway_cfgs() + _bridge_cfgs())
            if t.endswith(f"/{key}/config")]
    assert hits, key
    return hits[0].get("icon")


def test_names_file_is_the_mdi_set():
    assert len(MDI) > 7000
    assert {"battery", "flash", "solar-power", "transmission-tower"} <= MDI


def test_every_discovery_config_has_an_icon():
    missing = [k for k, c in _all() if "icon" not in c and k not in DEVICE_CLASS_ICON]
    assert missing == []


def test_device_class_exceptions_have_a_device_class_and_no_icon():
    for k, c in _all():
        if k in DEVICE_CLASS_ICON:
            assert "icon" not in c, k
            assert c.get("device_class"), k


def test_every_icon_exists_in_mdi():
    bad = []
    for k, c in _all():
        icon = c.get("icon")
        if icon is None:
            continue
        if not icon.startswith("mdi:") or icon[4:] not in MDI:
            bad.append((k, icon))
    for model in ("aGate X-01-AU", "aGate X-20"):
        for t, c in _gateway_cfgs(model):
            if c.get("icon") and c["icon"][4:] not in MDI:
                bad.append((t, c["icon"]))
    assert bad == []


@pytest.mark.parametrize("key,icon", sorted(FWHAI.items()))
def test_fwhai_icons(key, icon):
    assert _icon(key) == icon


@pytest.mark.parametrize("key,icon", sorted(BRIDGE_KEPT.items()))
def test_bridge_device_icons_kept(key, icon):
    assert _icon(key) == icon


@pytest.mark.parametrize("n", [1, 2, 3])
def test_smart_circuit_socket_follows_the_agate_model(n):
    key = f"smart_circuit_{n}"
    assert _icon(key, _gateway_cfgs("aGate X-01-AU")) == "mdi:power-socket-au"
    assert _icon(key, _gateway_cfgs("aGate X-20")) == "mdi:power-socket-us"
    assert _icon(key, _gateway_cfgs(None)) == "mdi:power-socket-us"


def test_icons_do_not_change_identity():
    """The icon is display only: unique ids, object ids, names and device classes are as
    the entity definitions give them."""
    by_key = {e["key"]: e for e in entities.ENTITIES + entities.CONTROLS}
    for t, c in _gateway_cfgs():
        key = t.split("/")[-2]
        assert c["unique_id"] == identity.unique_id(NODE, key)
        assert c["object_id"] == f"franklinwh_{NODE}_{key}"
        e = by_key.get(key)
        if e and e.get("device_class"):
            assert c["device_class"] == e["device_class"]
