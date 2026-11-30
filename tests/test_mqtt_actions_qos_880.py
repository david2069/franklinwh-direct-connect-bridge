"""#880 (owner 2026-11-30): MQTT actions in one menu, each with a modal that says what it does,
why you'd use it and its downsides; a QoS setting (0, 1 or 2) for everything this bridge
publishes and the HA commands it receives; and every MQTT change or action in the app log,
with who did it."""
import logging
import pathlib
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import app as app_module
from franklinwh_direct_connect_bridge import db
from franklinwh_direct_connect_bridge import state as state_module
from franklinwh_direct_connect_bridge.config import Settings, get_settings
from franklinwh_direct_connect_bridge.publish import entities
from franklinwh_direct_connect_bridge.publish.mqtt_publisher import BridgeHeartbeat, MqttPublisher

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"


@pytest.fixture(autouse=True)
def _clean():
    state_module.reset_gateways()
    entities.set_qos(0)
    yield
    state_module.reset_gateways()
    entities.set_qos(0)


class _Client:
    def __init__(self):
        self.pubs, self.subs = [], []

    def publish(self, topic, payload=None, qos=0, retain=False):
        self.pubs.append((topic, qos, retain))

    def subscribe(self, t, qos=0):
        self.subs.append((t, qos))

    def unsubscribe(self, t):
        pass


def _pub():
    p = MqttPublisher(Settings(), "node1", {"identifiers": ["x"]},
                      command_handler=lambda k, v: None, groups=entities.default_groups())
    p.client = _Client()
    return p


# ── the publisher ───────────────────────────────────────────────────────────────────────
def test_qos_0_is_the_default_and_the_discovery_says_nothing():
    assert entities.qos() == 0
    p = _pub()
    p.publish_discovery(); p.publish_state({"soc": 50}); p.publish_availability(True)
    p._on_connect(p.client, None, None, 0)
    assert {q for _t, q, _r in p.client.pubs} == {0}
    assert p.client.subs == [(p.cmd_filter, 0)]
    assert all("qos" not in cfg for _t, cfg in p.configs)


def test_qos_1_goes_on_every_message_the_subscription_and_the_discovery():
    entities.set_qos(1)
    p = _pub()
    p.publish_discovery(); p.publish_state({"soc": 50}); p.publish_availability(True)
    p.publish_alerts({}); p.publish_tou({}); p.publish_load_forecast({})
    p._on_connect(p.client, None, None, 0)
    assert {q for _t, q, _r in p.client.pubs} == {1}
    assert all(r for _t, _q, r in p.client.pubs), "still retained"
    assert p.client.subs == [(p.cmd_filter, 1)]
    assert all(cfg["qos"] == 1 for _t, cfg in p.configs)


def test_the_heartbeat_follows_it_too():
    entities.set_qos(2)
    hb = BridgeHeartbeat(Settings())
    hb.client = _Client()
    hb._on_connect(hb.client, None, None, 0); hb.beat(0.0)
    assert {q for _t, q, _r in hb.client.pubs} == {2}


def test_only_0_1_and_2():
    with pytest.raises(ValueError):
        entities.set_qos(3)


# ── the API and the app log ─────────────────────────────────────────────────────────────
def _app(monkeypatch):
    monkeypatch.setattr(app_module, "get_settings", lambda: Settings(mqtt_enabled=True))
    a = state_module.register_gateway("10.0.0.5", "10.0.0.5", "Home")
    a.serial, a.node = "SN-A", "sn-a"
    b = state_module.register_gateway("10.0.0.6", "10.0.0.6", "Shed")
    b.serial, b.node = "SN-B", "sn-b"
    return TestClient(app_module.create_app()), a, b


def test_switching_qos_saves_it_restarts_every_publisher_and_is_logged(monkeypatch, caplog):
    c, a, b = _app(monkeypatch)
    assert c.get("/api/mqtt/qos").json()["qos"] == 0
    with caplog.at_level(logging.INFO):
        r = c.put("/api/mqtt/qos", json={"qos": 1})
    assert r.status_code == 200 and r.json()["qos"] == 1
    assert entities.qos() == 1 and c.get("/api/mqtt/qos").json()["qos"] == 1
    assert a.mqtt_restart_requested and b.mqtt_restart_requested
    line = [m for m in caplog.messages if "mqtt_qos" in m]
    assert line and "0 → 1" in line[0]
    st = db.get_store(get_settings())
    assert st.get_config("mqtt_qos") == "1"
    assert c.put("/api/mqtt/qos", json={"qos": 5}).status_code == 422


def test_the_saved_qos_is_read_at_start(monkeypatch):
    st = db.get_store(get_settings())
    st.set_config("mqtt_qos", "2")
    entities.load_qos(st)
    assert entities.qos() == 2
    st.set_config("mqtt_qos", "0")


@pytest.mark.parametrize("call,action", [
    (lambda c: c.put("/api/mqtt/groups", json={"groups": ["core"]}), "mqtt_groups"),
    (lambda c: c.post("/api/mqtt/republish?gateway=10.0.0.5"), "mqtt_republish"),
    (lambda c: c.get("/api/mqtt/discover"), "mqtt_detect_broker"),
    (lambda c: c.get("/api/mqtt/conflicts?gateway=10.0.0.5"), "mqtt_scan_conflicts"),
])
def test_every_mqtt_action_is_in_the_app_log(monkeypatch, caplog, call, action):
    c, _a, _b = _app(monkeypatch)
    monkeypatch.setattr(app_module, "discover_mqtt", lambda: {"found": False, "error": "no"})
    from franklinwh_direct_connect_bridge.publish import mqtt_scan
    monkeypatch.setattr(mqtt_scan, "scan_conflicts", lambda s, node: {"ok": True, "producers": []})
    with caplog.at_level(logging.INFO):
        assert call(c).status_code == 200
    assert any(action in m for m in caplog.messages), caplog.messages


def test_the_groups_line_says_what_went_on_and_off(monkeypatch, caplog):
    c, _a, _b = _app(monkeypatch)
    c.put("/api/mqtt/groups", json={"groups": entities.default_groups()})
    with caplog.at_level(logging.INFO):
        c.put("/api/mqtt/groups", json={"groups": ["core"]})
    line = [m for m in caplog.messages if "mqtt_groups" in m][-1]
    assert "off: " in line and "diagnostic" in line


# ── the tab ─────────────────────────────────────────────────────────────────────────────
def test_the_tab_has_one_actions_menu_and_a_dialog_and_no_toasts():
    html = (PKG / "templates" / "tabs" / "mqtt.html").read_text()
    js = (PKG / "static" / "js" / "mqtt_tab.js").read_text()
    assert 'data-testid="mqtt-actions"' in html and 'data-testid="mqtt-action-dialog"' in html
    assert 'data-testid="mqtt-qos"' in html
    for old in ('@click="detect()"', '@click="scanConflicts()"', '@click="republish()"',
                '@click="unpublish()"'):
        assert old not in html
    for key in ("detect", "conflicts", "republish", "unpublish", "qos"):
        assert f"{key}: {{" in js, key
    for part in ("what:", "why:", "impact:", "warnings:"):
        assert part in js
    assert "toast(" not in js
