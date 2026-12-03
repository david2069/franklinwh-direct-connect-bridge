"""#944 (owner 2026-12-03): the aGate's network state, and the bridge's uptime and health,
as Scheduler values for conditions and messages. Network values come from the same read
as the Home Assistant diagnostic entities (every 10 min); a value not read yet is no value."""
import datetime as dt
import pathlib
import time

import pytest

from franklinwh_direct_connect_bridge import alerts, db, state
from franklinwh_direct_connect_bridge import scheduler as sch

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
NOW = dt.datetime(2026, 12, 3, 12, tzinfo=dt.timezone.utc)
NET = {"net_in_use": "4G", "net_cloud_via": "4G", "net_if_wifi": "Available",
       "net_if_4g": "Active", "net_if_eth0": "Off", "net_if_eth1": "Off",
       "net_wifi_signal": 70, "net_4g_signal": 21, "net_cloud": "Connected"}


@pytest.fixture
def env(tmp_path):
    state.reset_gateways(); alerts.reset()
    g = state.register_gateway("g1", "192.0.2.10", "g1")
    store = db.MetricsStore(str(tmp_path / "m.db"))
    yield g, store
    state.reset_gateways(); alerts.reset()


def _snap(store, st):
    return sch.build_snapshot(None, store, st, host=None, gateway_id="g1", now=NOW)


def test_network_values_come_from_the_network_read(env):
    g, store = env
    s = _snap(store, dict(NET))
    assert (s["net.in_use"], s["net.cloud_via"]) == ("4G", "4G")
    assert (s["net.wifi"], s["net.4g"], s["net.eth0"], s["net.eth1"]) == ("Available", "Active", "Off", "Off")
    assert (s["net.wifi_signal"], s["net.4g_signal"], s["net.cloud"]) == (70, 21, "Connected")


def test_a_network_value_not_read_yet_is_no_value(env):
    g, store = env
    s = _snap(store, {})
    for k in ("net.in_use", "net.cloud_via", "net.wifi", "net.4g", "net.eth0", "net.eth1",
              "net.wifi_signal", "net.4g_signal", "net.cloud", "net.on_4g_min"):
        assert s[k] is None, k


def test_minutes_on_4g_count_from_the_fact(env):
    g, store = env
    alerts.set_condition("g1", "AGATE_ON_4G", True, now=NOW.timestamp() - 45 * 60)
    assert _snap(store, dict(NET))["net.on_4g_min"] == 45
    alerts.set_condition("g1", "AGATE_ON_4G", False, now=NOW.timestamp())
    assert _snap(store, {**NET, "net_cloud_via": "WiFi", "net_in_use": "WiFi"})["net.on_4g_min"] == 0


def test_bridge_and_gateway_values(env):
    g, store = env
    g.link_state, g.state_ts = "up", NOW.timestamp() - 12
    s = _snap(store, {})
    assert s["gateway.online"] == 1 and s["gateway.last_poll_age_s"] == 12
    assert isinstance(s["bridge.uptime_min"], int) and s["bridge.uptime_min"] >= 0
    g.link_state, g.state_ts = "down", 0.0
    s = _snap(store, {})
    assert s["gateway.online"] == 0 and s["gateway.last_poll_age_s"] is None
    g.link_state = "unknown"
    assert _snap(store, {})["gateway.online"] is None


def test_open_alerts_for_this_gateway(env):
    g, store = env
    s = _snap(store, {})
    assert (s["alerts.open"], s["alerts.critical"]) == (0, 0)
    alerts.raise_event(store, "g1", "COMMAND_REFUSED", "x", now=time.time())
    alerts.raise_event(store, "g1", "SCHEDULE_MISSED", "y", now=time.time())
    alerts.raise_event(store, "other", "COMMAND_REFUSED", "z", now=time.time())
    s = _snap(store, {})
    assert (s["alerts.open"], s["alerts.critical"]) == (2, 1)


def test_health_status_is_the_health_reports_verdict(env):
    g, store = env
    assert _snap(store, {})["health.status"] is None          # no report yet
    for level, want in (("green", "ok"), ("amber", "warning"), ("red", "critical")):
        store.save_health_report("daily", "2026-12-03", time.time(), level, "h", "{}", keep_days=30)
        assert _snap(store, {})["health.status"] == want


def test_offered_in_two_groups_with_their_refresh_rate():
    ids = sch.known_sensor_ids()
    for k in ("net.in_use", "net.on_4g_min", "bridge.uptime_min", "gateway.online",
              "gateway.last_poll_age_s", "alerts.open", "alerts.critical", "health.status"):
        assert k in ids, k
    assert all("10 min" in l for i, l in sch.NET_SENSORS if i != "net.on_4g_min")
    src = (PKG / "app.py").read_text()
    assert '"group": "Network"' in src and '"group": "Bridge & health"' in src
