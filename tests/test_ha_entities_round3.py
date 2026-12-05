"""Home Assistant entities, round 3 (owner 2026-12-05, from the FWHAI comparison).

1. Site Timezone: the aGate's zone (the site's zone name when it agrees, else the offset).
2. Grid Charging Battery, Solar Charging Battery, Solar Export to Grid, Battery Export to
   Grid: split as the Energy Flow view splits them (energy_flow.split_sample).
3. Available and Total Capacity, from System Setup's usable capacity.
4. TOU Dispatch Remaining, Next Start, Next End, from the TOU copy.
5. Bridge Warnings / Errors (24h), Most Frequent Problem (normalised, no PII), Last Restart.
6. Solar PV Relay 1 and 2 (1707 solarRelayStatus, pvRelay2). No aPowerBox relay: no local
   reply carries it.
7. aPower S MPPT and remote solar, cloud only, gated on the model / solar type and the cloud.
Unknown is unavailable, never 0. Serials and addresses are made up; no real aGate, cloud or
Home Assistant.
"""
import datetime as dt
import pathlib
import types

import pytest

from franklinwh_direct_connect_bridge import (alerts, cloud_status, cloud_tou, config,
                                              ha_dashboard as hd, logbuffer, poller,
                                              providers, state, system_setup)
from franklinwh_direct_connect_bridge.publish import entities, identity

from test_cloud_tou import api, blk  # noqa: F401  (the TOU API fixture)
from test_cloud_tou_rates_656 import TZ, detail

NODE = "testagate0003"
SN = "TESTAGATE0003"
BY_KEY = {e["key"]: e for e in entities.ENTITIES}
NEW_STATE_KEYS = ("grid_to_battery_w", "solar_to_battery_w", "solar_to_grid_w",
                  "battery_to_grid_w", "available_capacity_kwh", "total_capacity_kwh",
                  "site_timezone", "relay_solar_pv1", "relay_solar_pv2")
TOU_NEW = ("tou_dispatch_remaining", "tou_dispatch_next_start", "tou_dispatch_next_end")
MPPT = ("mppt_active_power_w", "mppt_total_power_w", "mppt_status", "dc_solar_enabled",
        "mppt_export_enabled")
REMOTE = ("remote_solar_pv1_w", "remote_solar_pv2_w")
BRIDGE_DIAG = ("bridge_warnings_24h", "bridge_errors_24h", "most_frequent_problem",
               "last_restart")


@pytest.fixture(autouse=True)
def _ids():
    identity.set_mode("fwh_dc")
    yield
    identity.set_mode(None)


def _cfgs(skip=frozenset()):
    dev = entities.device_info(NODE, SN, "V1")
    return dict(entities.discovery_configs(NODE, dev, "fwh_dc", "homeassistant",
                                           list(entities.GROUPS), skip=skip)[0])


def _cfg(key, skip=frozenset()):
    hits = [c for t, c in _cfgs(skip).items() if t.endswith(f"/{key}/config")]
    return hits[0] if hits else None


def _unavailable_when_null(c, field):
    """Available only while the gateway is and ``field`` is not null."""
    assert "availability_topic" not in c and c["availability_mode"] == "all"
    tpl = c["availability"][1]["value_template"]
    assert f"value_json.{field} is not none" in tpl


# ── names, units, sources ────────────────────────────────────────────────────────────────
def test_the_new_entities_and_their_definitions():
    want = {
        "site_timezone": ("Site Timezone", None, None, "diagnostic", "local"),
        "grid_to_battery_w": ("Grid Charging Battery", "W", "power", "power", "local"),
        "solar_to_battery_w": ("Solar Charging Battery", "W", "power", "power", "local"),
        "solar_to_grid_w": ("Solar Export to Grid", "W", "power", "power", "local"),
        "battery_to_grid_w": ("Battery Export to Grid", "W", "power", "power", "local"),
        "available_capacity_kwh": ("Available Capacity", "kWh", "energy_storage", "core", "local"),
        "total_capacity_kwh": ("Total Capacity", "kWh", "energy_storage", "diagnostic", "local"),
        "tou_dispatch_remaining": ("TOU Dispatch Remaining", "min", "duration", "core", "cloud"),
        "tou_dispatch_next_start": ("TOU Dispatch Next Start", None, "timestamp", "core", "cloud"),
        "tou_dispatch_next_end": ("TOU Dispatch Next End", None, "timestamp", "core", "cloud"),
        "relay_solar_pv1": ("Solar PV Relay 1", None, "power", "diagnostic", "local"),
        "relay_solar_pv2": ("Solar PV Relay 2", None, "power", "diagnostic", "local"),
        "mppt_active_power_w": ("MPPT Active Power", "W", "power", "power", "cloud"),
        "mppt_total_power_w": ("MPPT Total Power", "W", "power", "power", "cloud"),
        "mppt_status": ("MPPT Status", None, None, "diagnostic", "cloud"),
        "dc_solar_enabled": ("DC Solar Enabled", None, None, "diagnostic", "cloud"),
        "mppt_export_enabled": ("MPPT Export Enabled", None, None, "diagnostic", "cloud"),
        "remote_solar_pv1_w": ("Remote Solar PV1", "W", "power", "power", "cloud"),
        "remote_solar_pv2_w": ("Remote Solar PV2", "W", "power", "power", "cloud"),
    }
    for key, (name, unit, dc, group, source) in want.items():
        e = BY_KEY[key]
        assert (e["name"], e["unit"], e["device_class"], e["group"], e["source"]) == \
            (name, unit, dc, group, source), key
    for key in ("relay_solar_pv1", "relay_solar_pv2", "dc_solar_enabled", "mppt_export_enabled"):
        assert BY_KEY[key]["ha_type"] == "binary_sensor"
    assert "relay_apbox" not in BY_KEY                   # no local reply carries it


def test_every_new_entity_is_unavailable_while_unknown():
    for key in NEW_STATE_KEYS:
        c = _cfg(key)
        assert c["state_topic"] == f"fwh_dc/{NODE}/state", key
        _unavailable_when_null(c, key)
    for key in TOU_NEW:
        c = _cfg(key)
        assert c["state_topic"] == f"fwh_dc/{NODE}/tou"
        _unavailable_when_null(c, BY_KEY[key]["value_key"])
    for key in MPPT + REMOTE:
        c = _cfg(key)
        assert c["state_topic"] == f"fwh_dc/{NODE}/cloud_solar"
        _unavailable_when_null(c, key)


def test_existing_unique_ids_are_unchanged_and_keys_unique():
    keys = [e["key"] for e in entities.ENTITIES + entities.CONTROLS]
    assert len(keys) == len(set(keys))
    for key in ("soc", "grid_w", "relay_main1", "relay_black_start", "tou_dispatch_now",
                "tou_dispatch_next", "active_alarms", "apower_1_soc_pct", "operating_mode"):
        assert identity.unique_id(NODE, key) == f"fwh_dc_{NODE}_{key}"
    # the old relays keep their keys and stay what they were
    assert entities.RELAY_KEYS == {"mainRelay1Status": "relay_main1",
                                   "mainRelay2Status": "relay_main2",
                                   "gridRelay2": "relay_grid2",
                                   "blackStartRelay": "relay_black_start"}


# ── 1. Site Timezone ─────────────────────────────────────────────────────────────────────
def test_site_timezone_is_the_zone_when_it_agrees_else_the_offset():
    p = entities.site_payload({}, capacity_kwh=None, offset_min=660,
                              zone="Australia/Sydney", zone_offset_min=660)
    assert (p["site_timezone"], p["site_utc_offset"]) == ("Australia/Sydney", "+11:00")
    p = entities.site_payload({}, capacity_kwh=None, offset_min=600,
                              zone="Australia/Sydney", zone_offset_min=660)
    assert (p["site_timezone"], p["site_utc_offset"]) == ("UTC+10:00", "+10:00")
    p = entities.site_payload({}, capacity_kwh=None, offset_min=-330)
    assert (p["site_timezone"], p["site_utc_offset"]) == ("UTC-05:30", "-05:30")
    p = entities.site_payload({}, capacity_kwh=None, offset_min=None)
    assert p["site_timezone"] is None and p["site_utc_offset"] is None
    c = _cfg("site_timezone")
    assert c["json_attributes_topic"] == c["state_topic"]
    assert "'utc_offset': value_json.site_utc_offset" in c["json_attributes_template"]


def test_site_time_keeps_the_last_offset_without_a_read():
    from franklinwh_direct_connect_bridge import site_time
    site_time.reset_cache()
    assert site_time.last_offset("10.0.0.9") is None
    site_time._last["10.0.0.9"] = 660
    try:
        assert site_time.last_offset("10.0.0.9") == 660
    finally:
        site_time.reset_cache()


# ── 2. power flows ───────────────────────────────────────────────────────────────────────
def test_flows_are_split_as_the_energy_flow_view_splits_them():
    # solar 3 kW: 1 kW to the house, 1.5 kW into the battery, 0.5 kW exported
    p = entities.flow_payload({"solar_w": 3000, "load_w": 1000, "battery_w": -1500,
                               "grid_w": -500})
    assert p == {"grid_to_battery_w": 0, "solar_to_battery_w": 1500, "solar_to_grid_w": 500,
                 "battery_to_grid_w": 0}
    # night: the grid charges the battery 2 kW and serves the house 0.5 kW
    p = entities.flow_payload({"solar_w": 0, "load_w": 500, "battery_w": -2000, "grid_w": 2500})
    assert p["grid_to_battery_w"] == 2000 and p["solar_to_battery_w"] == 0
    # the battery exports 3 kW, 1 kW of it to the house
    p = entities.flow_payload({"solar_w": 0, "load_w": 1000, "battery_w": 3000, "grid_w": -2000})
    assert p["battery_to_grid_w"] == 2000 and p["solar_to_grid_w"] == 0


def test_a_flow_with_an_unknown_reading_is_null_not_zero():
    p = entities.flow_payload({"solar_w": 3000, "load_w": None, "battery_w": -1500,
                               "grid_w": -500})
    assert p == dict.fromkeys(entities.FLOW_KEYS)


def test_the_state_carries_the_flows():
    st = entities.state_payload({"power": {"solar_w": 2000, "load_w": 500, "battery_w": -1500,
                                           "grid_w": 0, "soc": 50}})
    assert st["solar_to_battery_w"] == 1500 and st["grid_to_battery_w"] == 0


# ── 3. capacity ──────────────────────────────────────────────────────────────────────────
def test_capacity_is_usable_kwh_and_that_times_soc():
    p = entities.site_payload({"soc": 50.0}, capacity_kwh=27.2, offset_min=None)
    assert (p["total_capacity_kwh"], p["available_capacity_kwh"]) == (27.2, 13.6)
    p = entities.site_payload({"soc": None}, capacity_kwh=27.2, offset_min=None)
    assert (p["total_capacity_kwh"], p["available_capacity_kwh"]) == (27.2, None)
    p = entities.site_payload({"soc": 50.0}, capacity_kwh=None, offset_min=None)
    assert (p["total_capacity_kwh"], p["available_capacity_kwh"]) == (None, None)
    assert _cfg("available_capacity_kwh")["suggested_display_precision"] == 2
    assert _cfg("total_capacity_kwh")["entity_category"] == "diagnostic"


def test_the_poller_takes_the_capacity_from_system_setup(monkeypatch):
    gw = state.GatewayState(id="g1", configured_host="10.0.0.9")
    monkeypatch.setattr(poller, "get_store", lambda s: None)
    monkeypatch.setattr(system_setup, "cached_capacity_kwh", lambda st, gid, host: 13.6)
    p = poller._site_payload(config.Settings(), gw, {"soc": 100.0})
    assert (p["total_capacity_kwh"], p["available_capacity_kwh"]) == (13.6, 13.6)
    monkeypatch.setattr(system_setup, "cached_capacity_kwh", lambda st, gid, host: None)
    assert poller._site_payload(config.Settings(), gw, {"soc": 100.0})["total_capacity_kwh"] is None


# ── 4. TOU ───────────────────────────────────────────────────────────────────────────────
def test_tou_remaining_and_the_next_dispatchs_times():
    copy = {"schedule": cloud_tou.schedule(detail()), "checked_ts": 1_763_000_000.0}
    now = dt.datetime(2026, 11, 16, 16, 30, tzinfo=TZ)        # in the 15:00-21:00 block
    p = cloud_tou.ha_payload(copy, now)
    assert p["dispatch_remaining_min"] == 270
    assert p["dispatch_next_start"] == "2026-11-16T21:00:00+11:00"
    assert p["dispatch_next_end"] == "2026-11-17T00:00:00+11:00"


# ── 5. the bridge's log and restart ──────────────────────────────────────────────────────
def test_normalising_strips_numbers_addresses_serials_and_emails():
    n = logbuffer.normalise
    assert n("[gw-1a2b3c] poll failed (3 in a row): 192.168.1.20:9000 timed out") == \
        "poll failed (<n> in a row): <ip> timed out"
    assert n("aGate TESTAGATE0003 at 10.0.0.9 answered in 4.25 s") == \
        "aGate <id> at <ip> answered in <n> s"
    assert n("login for someone@example.com refused") == "login for <email> refused"
    assert n("aPower 10050012A0B0000001 cell 2 hot") == "aPower <id> cell <n> hot"   # pii: allow — made-up serial
    assert n("mac aa:bb:cc:dd:ee:ff via http://10.0.0.1/x") == "mac <mac> via <url>"
    assert n("x" * 500).endswith("…") and len(n("x" * 500)) == 120


def test_problem_stats_count_24h_and_name_the_most_repeated(monkeypatch):
    now = 1_000_000.0
    rows = [{"ts": now - 90000, "level": "ERROR", "message": "old one"},          # > 24 h
            {"ts": now - 60, "level": "WARNING", "message": "[g1] poll failed (1 in a row)"},
            {"ts": now - 50, "level": "WARNING", "message": "[g2] poll failed (2 in a row)"},
            {"ts": now - 40, "level": "ERROR", "message": "MQTT connect failed (10.0.0.2)"},
            {"ts": now - 30, "level": "CRITICAL", "message": "crashed"},
            {"ts": now - 20, "level": "INFO", "message": "fine"}]
    monkeypatch.setattr(logbuffer, "_BUFFER", __import__("collections").deque(rows))
    s = logbuffer.problem_stats(now)
    assert (s["warnings"], s["errors"]) == (2, 2)
    assert (s["top"], s["top_count"]) == ("poll failed (<n> in a row)", 2)
    monkeypatch.setattr(logbuffer, "_BUFFER", __import__("collections").deque())
    assert logbuffer.problem_stats(now) == {"warnings": 0, "errors": 0, "top": None,
                                            "top_count": 0}


def test_bridge_diagnostics_are_on_the_bridge_device():
    cfgs = dict(entities.bridge_status_configs("fwh_dc", "homeassistant"))
    want = {"bridge_warnings_24h": ("Bridge Warnings (24h)", None),
            "bridge_errors_24h": ("Bridge Errors (24h)", None),
            "most_frequent_problem": ("Most Frequent Problem", None),
            "last_restart": ("Last Restart", "timestamp")}
    for key, (name, dc) in want.items():
        c = cfgs[f"homeassistant/sensor/fwh_dc_bridge/{key}/config"]
        assert c["name"] == name and c.get("device_class") == dc
        assert c["state_topic"] == "fwh_dc/fwh_dc_bridge/diagnostics"
        assert c["device"]["identifiers"] == [entities.BRIDGE_IDENT]
        assert c["entity_category"] == "diagnostic" and c["unique_id"] == \
            f"franklinwh_fwh_dc_bridge_{key}"
    assert "'count': value_json.most_frequent_problem_count" in \
        cfgs["homeassistant/sensor/fwh_dc_bridge/most_frequent_problem/config"][
            "json_attributes_template"]
    p = entities.bridge_diagnostics_payload({"warnings": 3, "errors": 1, "top": "x",
                                             "top_count": 2}, 0.0)
    assert p == {"bridge_warnings_24h": 3, "bridge_errors_24h": 1,
                 "most_frequent_problem": "x", "most_frequent_problem_count": 2,
                 "last_restart": "1970-01-01T00:00:00+00:00"}
    assert entities.bridge_diagnostics_payload({}, 0.0)["most_frequent_problem"] == "None"


def test_the_monitor_publishes_the_diagnostics_every_heartbeat(monkeypatch):
    class HB:
        def __init__(self): self.diag = []
        def start(self): pass
        def is_connected(self): return True
        def beat(self, now): pass
        def publish_status(self, p): pass
        def publish_version(self, p): pass
        def publish_diagnostics(self, p): self.diag.append(p)
        def stop(self): pass

    class S:
        mqtt_enabled = True
        fwh_cloud_email = fwh_cloud_password = ""
    hb = HB()
    mon = alerts.AlertMonitor(S(), store_fn=lambda: None, notifier=None,
                              heartbeat_factory=lambda: hb)
    monkeypatch.setattr(state, "STARTED_AT", 3600.0)
    for t in (0.0, 15.0, 30.0, 61.0):
        mon.run_once(now=t)
    assert len(hb.diag) == 2
    assert hb.diag[0]["last_restart"] == "1970-01-01T01:00:00+00:00"


# ── 6. solar relays ──────────────────────────────────────────────────────────────────────
def test_solar_relays_from_1707_and_null_while_not_read():
    st = entities.state_payload({"power": {}, "relays": {"solarRelayStatus": 1, "pvRelay2": 0}})
    assert (st["relay_solar_pv1"], st["relay_solar_pv2"]) == ("ON", "OFF")
    st = entities.state_payload({"power": {}, "relays": {}})
    assert st["relay_solar_pv1"] is None and st["relay_solar_pv2"] is None
    assert {"relay_solar_pv1", "relay_solar_pv2"} <= entities.MOCK_ABSENT_KEYS


def test_the_poll_copies_both_solar_relays():
    src = (pathlib.Path(poller.__file__).parent / "client.py").read_text()
    assert '"solarRelayStatus", "pvRelay2", "blackStartRelay"' in src


# ── 7. MPPT and remote solar ─────────────────────────────────────────────────────────────
def test_install_skip_publishes_mppt_only_for_an_apower_s():
    for model in ("aPower X", "aPower 2", None, ""):
        assert set(MPPT) <= entities.install_skip(apower_model=model, solar_type="ac"), model
    assert not set(MPPT) & entities.install_skip(apower_model="aPower S", solar_type="ac")
    assert set(REMOTE) <= entities.install_skip(apower_model="aPower S", solar_type="ac")
    assert not set(REMOTE) & entities.install_skip(apower_model="aPower X", solar_type="remote")


def _gw():
    return state.GatewayState(id="g1", configured_host="10.0.0.9", serial=SN)


@pytest.mark.parametrize("model,cloud,present", [
    ("aPower S", True, True), ("aPower S", False, False), ("aPower X", True, False),
    (None, True, False)])
def test_ha_skip_gates_mppt_on_the_model_and_the_cloud(monkeypatch, model, cloud, present):
    monkeypatch.setattr(providers, "cloud_can_write", lambda *a, **k: cloud)
    monkeypatch.setattr(poller, "_apower_model", lambda s, g: model)
    monkeypatch.setattr(system_setup, "cached_solar_type", lambda st, gid, host: "ac")
    monkeypatch.setattr(poller, "_smart_dispatch_set_up", lambda s, g: False)
    skip = poller.ha_skip(config.Settings(), _gw())
    assert (not set(MPPT) & skip) is present
    assert set(REMOTE) <= skip
    assert (_cfg("mppt_active_power_w", skip) is not None) is present


def test_ha_skip_publishes_remote_solar_with_the_cloud_on_a_remote_solar_site(monkeypatch):
    monkeypatch.setattr(providers, "cloud_can_write", lambda *a, **k: True)
    monkeypatch.setattr(poller, "_apower_model", lambda s, g: "aPower X")
    monkeypatch.setattr(system_setup, "cached_solar_type", lambda st, gid, host: "remote")
    monkeypatch.setattr(poller, "_smart_dispatch_set_up", lambda s, g: False)
    skip = poller.ha_skip(config.Settings(), _gw())
    assert not set(REMOTE) & skip and set(MPPT) <= skip


def test_the_cloud_pass_gives_mppt_and_remote_solar_in_watts():
    cur = types.SimpleNamespace(mppt_active_power=1.234, mppt_all_power=2.5, mppt_status=3,
                                mppt_en_flag=True, mppt_export_en=0,
                                remote_solar_pv1=0.8, remote_solar_pv2=0.0)
    assert cloud_status.solar_hw(cur) == {
        "mppt_active_power_w": 1234, "mppt_total_power_w": 2500, "mppt_status": 3,
        "dc_solar_enabled": "ON", "mppt_export_enabled": "OFF",
        "remote_solar_pv1_w": 800, "remote_solar_pv2_w": 0}
    assert cloud_status.solar_hw(types.SimpleNamespace()) == {}
    # a non-aPower S site: runtimeData's mppt*/remoteSolar* are null, never published as 0
    nulls = types.SimpleNamespace(mppt_active_power=None, mppt_all_power=None, mppt_status=None,
                                  remote_solar_pv1=None, remote_solar_pv2=None)
    assert cloud_status.solar_hw(nulls) == {}
    assert entities.cloud_solar_payload(cloud_status.solar_hw(nulls), 0.0, 1.0, 900) == \
        dict.fromkeys(entities.CLOUD_SOLAR_KEYS)


def test_poll_returns_the_solar_fields_from_the_same_get_stats(monkeypatch):
    s = config.Settings()
    monkeypatch.setattr(s, "fwh_cloud_email", "e")
    monkeypatch.setattr(s, "fwh_cloud_password", "p")
    monkeypatch.setattr(providers, "_load_breaker", lambda: None)
    monkeypatch.setattr(providers, "_save_breaker", lambda: None)
    monkeypatch.setattr(providers, "_cloud_auth", {"state": "valid"})
    cur = types.SimpleNamespace(run_status=0, tou_mode=0, effective_mode="Self-Consumption",
                                run_status_desc="", mppt_active_power=0.5)
    calls = []

    def _read(email, password, gateway):
        calls.append(1)
        return cur, [], None, None
    monkeypatch.setattr(cloud_status, "_read_sync", _read)
    d = cloud_status.poll(s)
    assert d["solar_hw"] == {"mppt_active_power_w": 500} and calls == [1]


def test_cloud_solar_payload_is_null_when_stale_or_unread():
    hw = {"mppt_active_power_w": 500, "remote_solar_pv1_w": 0}
    p = entities.cloud_solar_payload(hw, 100.0, 200.0, 900)
    assert p["mppt_active_power_w"] == 500 and p["remote_solar_pv1_w"] == 0
    assert p["mppt_status"] is None                       # not in this read: unavailable
    assert set(p) == entities.CLOUD_SOLAR_KEYS
    assert entities.cloud_solar_payload(hw, 100.0, 100.0 + 901, 900) == \
        dict.fromkeys(entities.CLOUD_SOLAR_KEYS)
    assert entities.cloud_solar_payload(None, None, 0.0, 900) == \
        dict.fromkeys(entities.CLOUD_SOLAR_KEYS)


def test_the_poller_publishes_cloud_solar_without_a_cloud_read():
    src = pathlib.Path(poller.__file__).read_text()
    assert 'pub.publish_own("cloud_solar", entities.cloud_solar_payload(' in src
    assert "get_stats(" not in src and "cloud_status.poll(" not in src


# ── the dashboard card and the docs ──────────────────────────────────────────────────────
def test_the_dashboard_card_has_the_new_entities():
    rows = {r["key"]: r for r in hd.rows_for_node(NODE, list(entities.GROUPS))}
    for k in NEW_STATE_KEYS + TOU_NEW + MPPT + REMOTE + BRIDGE_DIAG:
        assert k in rows, k
    assert rows["last_restart"]["device_entity_id"] == \
        "sensor.franklinwh_direct_connect_bridge_last_restart"


def test_the_guide_lists_every_new_entity():
    doc = (pathlib.Path(__file__).resolve().parents[1] / "docs/guide/ha-entities.md").read_text()
    for k in NEW_STATE_KEYS + TOU_NEW + MPPT + REMOTE + BRIDGE_DIAG:
        assert f"`{k}`" in doc, k
