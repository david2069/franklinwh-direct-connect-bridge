"""Scheduler values for Storm Hedge, the FranklinWH app messages, the grid-charge alert and
the bridge's own links (#1047 follow-up, owner 2026-12-05).

``storm.active`` follows the Home Assistant entity (None when not read or older than 15
min); ``app_message.*`` and ``app_messages.new`` come from the #1047 store and counter;
``alert.grid_charge_self`` is the GRID_CHARGE_SELF_CONSUMPTION alert open for the gateway;
``modbus.status`` / ``modbus.last_update`` / ``cloud.last_update`` reuse the #1051 helpers
behind the Modbus Client and Cloud API entities.
"""
import datetime as dt

import pytest

from franklinwh_direct_connect_bridge import (alerts, battery_control, cloud_messages,
                                              cloud_status, db, state)
from franklinwh_direct_connect_bridge import scheduler as sch

NOW = dt.datetime(2026, 12, 5, 17, 5, tzinfo=dt.timezone(dt.timedelta(hours=11)))
TS = NOW.timestamp()
NEW = ("storm.active", "app_message.last", "app_message.last_time", "app_messages.new",
       "alert.grid_charge_self", "modbus.status", "modbus.last_update", "cloud.last_update")


@pytest.fixture
def env(tmp_path, monkeypatch):
    state.reset_gateways(); alerts.reset(); cloud_messages.reset()
    g = state.register_gateway("g1", "192.0.2.10", "Garage aGate")
    store = db.MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(cloud_status, "LAST_OK_TS", None)
    monkeypatch.setattr(battery_control, "ha_client_status", lambda: (None, None))
    yield g, store
    state.reset_gateways(); alerts.reset(); cloud_messages.reset()


def _snap(store):
    return sch.build_snapshot(None, store, {}, host=None, gateway_id="g1", now=NOW)


def test_the_values_are_offered_in_the_picker():
    ids = sch.known_sensor_ids()
    for k in NEW:
        assert k in ids, k
    cloud = dict(sch.CLOUD_SENSORS)
    for k in ("storm.active", "app_message.last", "app_message.last_time", "app_messages.new"):
        assert "(from the FranklinWH cloud)" in cloud[k] or "from the FranklinWH cloud" in cloud[k]
    health = dict(sch.HEALTH_SENSORS)
    assert "cloud.connected" in health                       # unchanged
    for k in ("alert.grid_charge_self", "modbus.status", "modbus.last_update",
              "cloud.last_update"):
        assert k in health, k
    assert "Modbus client (this bridge)" in health["modbus.status"]
    assert "Modbus client (this bridge)" in health["modbus.last_update"]
    for k in ("app_message.last", "app_message.last_time", "modbus.status",
              "modbus.last_update", "cloud.last_update"):
        assert k in sch.TEXT_VALUES, k
    assert "storm.active" not in sch.TEXT_VALUES


def test_nothing_read_is_no_value(env):
    g, store = env
    s = _snap(store)
    for k in ("storm.active", "app_message.last", "app_message.last_time",
              "modbus.status", "modbus.last_update", "cloud.last_update"):
        assert s[k] is None, k
    assert s["app_messages.new"] == 0
    assert s["alert.grid_charge_self"] == 0


def test_storm_active_follows_the_ha_entity_rule(env):
    g, store = env
    g.cloud_storm_active, g.cloud_storm_ts = True, TS - 60
    assert _snap(store)["storm.active"] == 1
    g.cloud_storm_active = False
    assert _snap(store)["storm.active"] == 0
    g.cloud_storm_active, g.cloud_storm_ts = True, TS - 16 * 60   # older than 15 min
    assert _snap(store)["storm.active"] is None


def test_last_app_message_and_new_since_start(env):
    g, store = env
    store.add_cloud_messages("g1", [
        {"msg_id": "1", "title": "Storm Hedge started", "content": "x", "type": 3,
         "sub_type": 17, "time": "2026-12-04 23:00:00"},
        {"msg_id": "2", "title": "Emergency Backup Activated", "content": "y", "type": 3,
         "sub_type": 17, "time": "2026-12-04 19:42:10"}], TS)   # UTC: 06:42 at +11
    cloud_messages._NEW_SINCE_START["g1"] = 2
    s = _snap(store)
    assert s["app_message.last"] == "Emergency Backup Activated"
    assert s["app_message.last_time"] == "06:42"
    assert s["app_messages.new"] == 2
    assert sch.substitute("%app_message.last% at %app_message.last_time%", s) == \
        "Emergency Backup Activated at 06:42"


def test_grid_charge_alert_open_for_this_gateway(env):
    g, store = env
    aid = store.insert_alert(gateway_id="g1", kind="condition", severity="warning",
                             code="GRID_CHARGE_SELF_CONSUMPTION", title="t", message="m",
                             opened_ts=TS - 60)
    store.insert_alert(gateway_id="g2", kind="condition", severity="warning",
                       code="GRID_CHARGE_SELF_CONSUMPTION", title="t", message="m",
                       opened_ts=TS - 60)
    assert _snap(store)["alert.grid_charge_self"] == 1
    store.resolve_alert(aid, resolved_ts=TS)
    assert _snap(store)["alert.grid_charge_self"] == 0


def test_bridge_links_reuse_the_ha_entity_helpers(env, monkeypatch):
    g, store = env
    monkeypatch.setattr(battery_control, "ha_client_status",
                        lambda: ("Paused", TS - 3600))
    monkeypatch.setattr(cloud_status, "LAST_OK_TS", TS - 120)
    s = _snap(store)
    assert s["modbus.status"] == "Paused"
    assert s["modbus.last_update"] == "16:05"               # HH:MM, the gateway's clock
    assert s["cloud.last_update"] == "17:03"
    for st in ("Connected", "Off", "Error"):
        monkeypatch.setattr(battery_control, "ha_client_status", lambda st=st: (st, None))
        assert _snap(store)["modbus.status"] == st


def test_storm_hedge_notify_preset_is_notify_only():
    p = next(p for p in sch.PRESETS if p["id"] == "storm_hedge_notify")
    assert p["spec"]["action"]["kind"] == ""
    assert p["spec"]["conditions"] == [{"sensor": "storm.active", "op": "==", "value": 1}]
    assert p["spec"]["ha_actions"]
