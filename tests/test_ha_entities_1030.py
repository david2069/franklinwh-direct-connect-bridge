"""#1030 (owner 2026-12-04): the read-only Home Assistant entities Direct Connect can add.

Each value comes through the library call the issue names; the stubs below use the
answer shapes the library's catalogue records for them (1101 manifest, 1701
install_profile, 1705 battery_cells, 1709 relay_status, 1726 mode_list). Serials are
made up. Limits and relays change rarely, so 1701 and 1709 are read at most every
SLOW_READS_EVERY_S, never every poll; nothing here may call 1501, 1503, 1825 or write.
"""
import pathlib
import time
from types import SimpleNamespace

import pytest

from franklinwh_direct_connect_bridge import battery_control, client, config, poller, state
from franklinwh_direct_connect_bridge.publish import entities

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
BY_KEY = {e["key"]: e for e in entities.ENTITIES}
SN = "TESTAGATE00000001030"

#: 1702 on V12R02B60D00 (catalogue 1701): gridImportLimit present.
PROFILE_B60 = {"opt": 0, "result": 0, "electricSupply": 63, "airSwitchCur": 100,
               "kwRatePower": -1, "gridSoftLimit": -1, "gridHardLimit": 5000,
               "gridImportLimit": 7500, "gridExportEnable": 1, "isPcsDischgEn": 0,
               "fhpRatePower": 0}
#: ...on V12R02B30D06: no gridImportLimit.
PROFILE_B30 = {k: v for k, v in PROFILE_B60.items() if k != "gridImportLimit"}
RELAYS = {"opt": 0, "result": 0, "gridRelayAdhesion": 0, "gridRelayOpen": 1,
          "genRelayAdhesion": 0, "genRelayOpen": 1}
MODES = {"current_id": "a1", "list": [
    {"id": "a1", "name": "Time-of-Use", "reserved_soc": 20, "scheduling_type": 1},
    {"id": "b2", "name": "Self-Consumption", "reserved_soc": 15, "scheduling_type": 2},
    {"id": "c3", "name": "Emergency Backup", "reserved_soc": 100, "scheduling_type": 3}]}
FORBIDDEN = (1501, 1503, 1825)


# ── the entities ─────────────────────────────────────────────────────────────────────

def test_the_new_entities_names_groups_and_types():
    want = {
        "reserve_backup_pct": ("Emergency Backup Reserve SoC", "core", "sensor", "%"),
        "offgrid_reconnect_soc": ("Off-grid Reconnect SoC", "core", "sensor", "%"),
        "grid_soft_limit": ("Grid Soft Limit", "diagnostic", "sensor", None),
        "grid_hard_limit": ("Grid Hard Limit", "diagnostic", "sensor", None),
        "grid_import_limit": ("Grid Import Limit", "diagnostic", "sensor", None),
        "grid_export_enabled": ("Grid Export Enabled", "diagnostic", "binary_sensor", None),
        "pcs_discharge_enabled": ("PCS Discharge Enabled", "diagnostic", "binary_sensor", None),
        "relay_generator": ("Generator Relay", "diagnostic", "binary_sensor", None),
        "serial_number": ("Serial Number", "diagnostic", "sensor", None),
        "apower_count": ("aPower Count", "diagnostic", "sensor", None),
        "apower_1_soh_pct": ("aPower 1 SoH", "diagnostic", "sensor", "%"),
        "apower_2_temp_max_c": ("aPower 2 Max Cell Temperature", "diagnostic", "sensor", "°C"),
        "apower_2_temp_min_c": ("aPower 2 Min Cell Temperature", "diagnostic", "sensor", "°C"),
        "apower_1_voltage_v": ("aPower 1 Voltage", "diagnostic", "sensor", "V"),
        "apower_1_current_a": ("aPower 1 Current", "diagnostic", "sensor", "A"),
        "max_charge_w": ("Max Charge Power", "diagnostic", "sensor", "W"),
        "max_discharge_w": ("Max Discharge Power", "diagnostic", "sensor", "W"),
        "force_result": ("Battery Command Result", "core", "sensor", None),
        "force_elapsed_s": ("Battery Command Elapsed", "core", "sensor", "s"),
        "force_setpoint_w": ("Battery Command Setpoint", "core", "sensor", "W"),
    }
    for key, (name, group, ha_type, unit) in want.items():
        e = BY_KEY.get(key)
        assert e, key
        assert (e["name"], e["group"], e.get("ha_type", "sensor"), e["unit"]) == \
            (name, group, ha_type, unit), key
    # up to 15 aPowers per aGate (devicedb), six sensors each (SoC since 2026-12-05)
    assert sum(1 for e in entities.ENTITIES if e.get("apower")) == 90
    assert BY_KEY["apower_15_current_a"]["name"] == "aPower 15 Current"


def test_sources_ratings_and_force_feedback_are_the_modbus_clients():
    assert entities.MODBUS_SENSOR_KEYS == {
        "max_charge_w", "max_discharge_w", "force_result",
        "force_elapsed_s", "force_setpoint_w"}
    assert entities.MODBUS_SENSOR_KEYS <= entities.source_skip(cloud=True, modbus=False)
    assert BY_KEY["reserve_backup_pct"]["source"] == "local"
    assert BY_KEY["apower_1_soh_pct"]["source"] == "local"


def test_nothing_new_is_writable():
    keys = {c["key"] for c in entities.CONTROLS}
    assert not keys & set(BY_KEY)
    assert not any(k in keys for k in ("reserve_soc_backup", "grid_limits", "generator_relay"))


def test_discovery_puts_diagnostics_on_the_diagnostic_card():
    cfgs = dict(entities.discovery_configs("n", {}, "p", "d", list(entities.GROUPS))[0])
    assert cfgs["d/sensor/fwh_dc_n/serial_number/config"]["entity_category"] == "diagnostic"
    assert cfgs["d/binary_sensor/fwh_dc_n/relay_generator/config"]["device_class"] == "power"
    cur = cfgs["d/sensor/fwh_dc_n/apower_1_current_a/config"]
    assert cur["unit_of_measurement"] == "A" and cur["suggested_display_precision"] == 1
    assert "unit_of_measurement" not in cfgs["d/sensor/fwh_dc_n/grid_soft_limit/config"]


# ── the values ───────────────────────────────────────────────────────────────────────

def _summary(profile=PROFILE_B60):
    return {"ok": True, "power": {"offgrid_reconnect_soc": 20},
            "mode": {"modes": client.modes_from_list(MODES)},
            "firmware": {"IBG_SN": SN, "IBG_VER": "V12R02B60D00", "FHP_NUM": 2},
            "grid_limits": {k: profile[k] for k in client.GRID_LIMIT_FIELDS if k in profile},
            "relay_status": {"genRelayOpen": RELAYS["genRelayOpen"]}}


def test_state_from_one_poll():
    st = entities.state_payload(_summary())
    assert st["reserve_backup_pct"] == 100
    assert st["offgrid_reconnect_soc"] == 20
    assert st["serial_number"] == SN and st["apower_count"] == 2
    assert st["grid_soft_limit"] == "Unlimited"          # -1
    assert st["grid_hard_limit"] == "5 kW"               # W, shown as the Grid tab does
    assert st["grid_import_limit"] == "7.5 kW"
    assert st["grid_export_enabled"] == "ON" and st["pcs_discharge_enabled"] == "OFF"
    assert st["relay_generator"] == "ON"


def test_firmware_without_grid_import_limit_leaves_it_out():
    st = entities.state_payload(_summary(PROFILE_B30))
    assert "grid_import_limit" not in st
    assert st["grid_soft_limit"] == "Unlimited" and st["grid_hard_limit"] == "5 kW"


def test_nothing_read_publishes_nothing():
    st = entities.state_payload({"ok": True, "power": {}})
    for k in ("reserve_backup_pct", "serial_number", "apower_count", "grid_soft_limit",
              "grid_export_enabled", "relay_generator"):
        assert k not in st, k


def test_grid_limit_text():
    assert entities.grid_limit_text(-1) == "Unlimited"
    assert entities.grid_limit_text(0) == "0 kW"
    assert entities.grid_limit_text(3333) == "3.33 kW"
    assert entities.grid_limit_text(None) is None and entities.grid_limit_text(True) is None


class _Cells:
    """1705 battery_cells, as the catalogue records it, per 1105 id."""
    def device_ids(self):
        return [1, 2]

    def battery_cells(self, dev_id):
        return {"opt": 0, "result": 0, "id": dev_id, "batVolt": [3301.0, 3302.5],
                "batTemp": [24.0 + dev_id, 26.5 + dev_id, 25.0],
                "batTotalVolt": 52.8, "currGrp": -12.5, "batSoc": 70.0,
                "batSoh": 99.0 - dev_id, "alarmLevel": 0}

    def device_states(self, dev_id):
        return {"bmsState": 5}


def test_each_apower_from_the_device_read():
    units = client._apower_reads(_Cells())
    assert units[0]["temp_max_c"] == 27.5 and units[0]["temp_min_c"] == 25.0
    assert units[1]["temp_max_c"] == 28.5 and units[1]["voltage_v"] == 52.8
    out = entities.apower_payload(units)
    assert out["apower_1_soh_pct"] == 98.0 and out["apower_2_soh_pct"] == 97.0
    assert out["apower_1_current_a"] == 12.5             # its size, as System view
    assert out["apower_2_voltage_v"] == 52.8
    assert not any(k.startswith("apower_3_") for k in out)


def test_only_the_listed_apowers_are_published():
    skip = entities.apower_skip([1, 2])
    assert "apower_1_soh_pct" not in skip and "apower_2_current_a" not in skip
    assert "apower_3_soh_pct" in skip and "apower_15_voltage_v" in skip
    assert entities.apower_skip(None) == frozenset(
        e["key"] for e in entities.ENTITIES if e.get("apower"))
    gw = state.GatewayState(id="g1030", serial="SN", serial_locked=True)
    assert "apower_1_soh_pct" in poller.ha_skip(config.Settings(), gw)
    gw.apower_ids = [1]
    sk = poller.ha_skip(config.Settings(), gw)
    assert "apower_1_soh_pct" not in sk and "apower_2_soh_pct" in sk


# ── the reads: library calls only, the slow ones cached ─────────────────────────────

class _Gateway:
    """A stub aGate for summary(): the library's named reads, counted."""
    def __init__(self, profile=PROFILE_B60):
        self.profile = profile
        self.calls: list[str] = []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def _n(self, name, reply):
        self.calls.append(name)
        return dict(reply)

    def login(self):
        return self._n("login", {"opt": 0, "result": 0, "IBG_SN": SN, "IBG_VER": "V12R02B60D00",
                                 "FHP_NUM": 2, "FHP_SN": ["AP1", "AP2"]})

    def power_flow(self):
        return self._n("power_flow", {"soc": 60.0, "p_fhp": 0, "run_status": 0})

    def mode_list(self):
        return self._n("mode_list", MODES)

    def der_comms(self):
        return self._n("der_comms", {"sunsMdEn": 1, "enable": 0})

    def smart_circuits(self):
        return self._n("smart_circuits", {})

    def ibg_run_status(self):
        return self._n("ibg_run_status", {})

    def offgrid(self):
        return self._n("offgrid", {"offgridSet": 0, "offgridSoc": 20, "offgridState": 2})

    def install_profile(self):
        return self._n("install_profile", self.profile)

    def relay_status(self):
        return self._n("relay_status", RELAYS)

    def call(self, cmd, *a, **k):
        raise AssertionError(f"raw cmdType {cmd} sent")


@pytest.fixture
def gateway(monkeypatch):
    gw = _Gateway()
    monkeypatch.setattr(client, "_client", lambda s, host=None: gw)
    monkeypatch.setattr(client.discover, "ping", lambda *a, **k: True)
    now = [1000.0]
    monkeypatch.setattr(client, "_slow_now", lambda: now[0])
    gw.now = now
    return gw


def test_summary_reads_the_limits_and_relays_through_the_library(gateway):
    summ = client.summary(config.Settings(), "192.0.2.30")
    assert summ["ok"], summ.get("error")
    assert summ["grid_limits"]["gridImportLimit"] == 7500
    assert summ["relay_status"] == {"genRelayOpen": 1}
    assert summ["firmware"]["FHP_NUM"] == 2


def test_limits_and_relays_are_not_read_every_poll(gateway):
    for _ in range(3):
        client.summary(config.Settings(), "192.0.2.30")
    assert gateway.calls.count("install_profile") == 1
    assert gateway.calls.count("relay_status") == 1
    assert gateway.calls.count("power_flow") == 3
    gateway.now[0] += client.SLOW_READS_EVERY_S
    summ = client.summary(config.Settings(), "192.0.2.30")
    assert gateway.calls.count("install_profile") == 2
    assert summ["grid_limits"]["gridSoftLimit"] == -1      # served from the cache between
    client.forget_slow_reads("192.0.2.30")                 # after a reconnect: afresh
    client.summary(config.Settings(), "192.0.2.30")
    assert gateway.calls.count("relay_status") == 3


def test_a_gateway_without_grid_import_limit(gateway):
    gateway.profile = PROFILE_B30
    summ = client.summary(config.Settings(), "192.0.2.31")
    assert "gridImportLimit" not in summ["grid_limits"]
    assert "grid_import_limit" not in entities.state_payload(summ)


def test_no_forbidden_or_write_command_is_in_the_new_code():
    src = (PKG / "client.py").read_text()
    body = src[src.index("def _slow_reads"):src.index("def set_der_comms")]
    for cmd in FORBIDDEN:
        assert str(cmd) not in body
    assert "c.call(" not in body and "opt\": 1" not in body
    fb = (PKG / "battery_control.py").read_text()
    fb = fb[fb.index("def force_feedback"):]
    assert "_connect(" not in fb.split("def ha_ratings")[0]


# ── the Modbus client's ratings and force ────────────────────────────────────────────

def test_ratings_only_while_the_modbus_client_is_on(monkeypatch):
    monkeypatch.setattr(battery_control, "cached_ratings", lambda host: (5000, 4800))
    monkeypatch.setattr(battery_control, "_ENABLED", False)
    assert battery_control.ha_ratings("192.0.2.40") == {}
    monkeypatch.setattr(battery_control, "_ENABLED", True)
    assert battery_control.ha_ratings("192.0.2.40") == {"max_charge_w": 5000,
                                                        "max_discharge_w": 4800}
    monkeypatch.setattr(battery_control, "cached_ratings", lambda host: (None, None))
    assert battery_control.ha_ratings("192.0.2.40") == {}       # unreachable: unknown


def test_force_feedback_from_the_force_the_bridge_holds(monkeypatch):
    battery_control.reset_staged()
    assert battery_control.force_feedback("192.0.2.50") == {}
    battery_control.STAGED["result"] = "released"
    assert battery_control.force_feedback("192.0.2.50") == {"force_result": "Released"}
    monkeypatch.setitem(battery_control._active, "192.0.2.50", {
        "command": "Force Discharge", "watts": -3000, "host": "192.0.2.50",
        "started": time.time() - 125, "duration_s": 0})
    fb = battery_control.force_feedback("192.0.2.50")
    assert fb["force_setpoint_w"] == -3000
    assert 124 <= fb["force_elapsed_s"] <= 127
    assert "force_elapsed_s" not in battery_control.force_feedback("192.0.2.51")
    battery_control.reset_staged()


def test_the_poller_publishes_them():
    src = (PKG / "poller.py").read_text()
    assert "entities.apower_payload(" in src and "_bc.force_feedback(" in src
    assert "_bc.ha_ratings" in src and "client.forget_slow_reads(" in src
    # ...and after a Battery Command, now in ha_commands (2026-12-05)
    assert "_bc.force_feedback(" in (PKG / "ha_commands.py").read_text()


def test_smart_circuit_switches_keep_their_names():
    """Checked for #1030: the switches are named Smart Circuit 1-3, not by the 1409
    names. Noted on the issue; not changed here."""
    assert [c["name"] for c in entities.CONTROLS if c.get("circuit")] == [
        "Smart Circuit 1", "Smart Circuit 2", "Smart Circuit 3"]


def test_apower_soh_shows_one_decimal_other_percent_sensors_unchanged():
    """A real aGate reports SoH as 94.699997 %; HA showed every digit."""
    soh = {"key": "apower_1_soh_pct", "unit": "%"}
    assert entities.display_precision(soh) == 1
    assert entities.display_precision({"key": "apower_3_soh_pct", "unit": "%"}) == 1
    assert entities.display_precision({"key": "soc", "unit": "%"}) == 1
    assert entities.display_precision({"key": "reserve_soc_pct", "unit": "%"}) is None
