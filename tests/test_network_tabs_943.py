"""#943 + #941 (owner 2026-12-02): the Network page in three sub-tabs (Overview, Interfaces,
Cloud) with sidebar children and one compact Status card; the Topology names protocols
rather than ports, colours each link by its state (connected / enabled but down / lost /
not configured), says [Not configured], shows a published count only while MQTT is
connected, and draws the Home Assistant link per install type, one arrow per direction."""
import pathlib
import re
import time

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import app as app_module, client as client_mod, config, environment, db, state
from franklinwh_direct_connect_bridge.db import MetricsStore

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
HTML = (PKG / "templates/tabs/network.html").read_text()
JS = (PKG / "static/js/network_tab.js").read_text()
APP = (PKG / "static/js/app.js").read_text()

GW = "gw-943"
G = f"gateway={GW}"
BUNDLE = {
    "host": "1.2.3.4",
    "reachability": {"host": "1.2.3.4", "ping": True, "sendmqtt_9000": True,
                     "latency_ms": 42.0, "modbus_502": None, "ok": True},
    "connectivity": {"result": {"routerStatus": 1, "netStatus": 1, "awsStatus": 1}},
    "interfaces_raw": {"commSetPara": {"currentNetType": 1, "awsStatus": 1}},
    "switches": None, "cloud": None,
}


@pytest.fixture(autouse=True)
def _gateway():
    state.register_gateway(GW, "1.2.3.4", "Home")
    yield
    state.unregister_gateway(GW)


def _topo(tmp_path, monkeypatch, bundle=None, store=None):
    st = store or MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(environment, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "_settings", None)
    monkeypatch.setattr(db, "get_store", lambda s: st)
    monkeypatch.setattr(client_mod, "network_bundle", lambda s, host=None: dict(bundle or BUNDLE))
    return TestClient(app_module.create_app()).get("/api/network?" + G).json()["topology"]


def test_every_link_has_a_state(tmp_path, monkeypatch):
    t = _topo(tmp_path, monkeypatch)
    links = t["links"]
    for k in ("aws_iot", "cloud_api", "direct_connect", "modbus", "web_ui", "mqtt",
              "ha_rest", "ha_taps", "ha_discovery"):
        assert links[k] in ("up", "down", "lost", "off", "unknown"), k
    assert links["direct_connect"] == "up" and links["web_ui"] == "up"
    assert links["mqtt"] == "off"                      # MQTT disabled by default
    assert links["ha_rest"] == "off" and links["ha_taps"] == "off"   # no HA instance
    assert t["home_assistant"]["install"] in ("addon", "standalone")


def test_an_unreported_aws_iot_link_is_unknown_not_down(tmp_path, monkeypatch):
    b = {**BUNDLE, "interfaces_raw": {"commSetPara": {"currentNetType": 1}}}
    assert _topo(tmp_path, monkeypatch, b)["links"]["aws_iot"] == "unknown"
    assert _topo(tmp_path, monkeypatch)["links"]["aws_iot"] == "up"


def test_no_published_count_while_mqtt_is_off(tmp_path, monkeypatch):
    t = _topo(tmp_path, monkeypatch)
    assert t["mqtt"]["enabled"] is False
    assert t["home_assistant"]["published_entities"] is None


def test_the_web_ui_port_is_the_configured_one(tmp_path, monkeypatch):
    monkeypatch.setenv("HTTP_PORT", "18601")
    t = _topo(tmp_path, monkeypatch)
    assert t["bridge"]["http_port"] == 18601


def test_a_direct_connect_link_that_was_up_is_lost_not_down(tmp_path, monkeypatch):
    down = {**BUNDLE, "reachability": {**BUNDLE["reachability"], "sendmqtt_9000": False, "ok": False}}
    assert _topo(tmp_path, monkeypatch, down)["links"]["direct_connect"] == "down"
    st = MetricsStore(str(tmp_path / "m2.db"))
    with st._lock:
        st._conn.execute("INSERT INTO link_state(gateway_id, leg, state, last_ok_ts) VALUES (?,?,?,?)",
                         (GW, "local_9000", "down", time.time() - 600))
        st._conn.commit()
    assert _topo(tmp_path, monkeypatch, down, store=st)["links"]["direct_connect"] == "lost"


def _svg():
    a = HTML.index('<svg viewBox="0 0 980')
    return HTML[a:HTML.index("</svg>", a)]


def test_the_page_has_three_sub_tabs_and_sidebar_children():
    for v in ("overview", "interfaces", "cloud"):
        assert f'data-testid="network-view-{v}"' in HTML, v
    assert re.search(r"network:\s*\[\{ id: 'overview', label: 'Overview' \}", APP)
    assert "group === 'network'" in APP and "fwh-open-network" in APP and "fwh-open-network" in JS


def test_interfaces_come_first_on_their_sub_tab():
    assert HTML.index("<!-- Interfaces (cloud-CLI parity") < HTML.index("<!-- Ping test -->") < HTML.index("Link history")


def test_one_status_card_with_the_same_rows():
    assert 'data-testid="net-status"' in HTML
    assert '<div class="card-label">Connectivity</div>' not in HTML
    status = HTML[HTML.index('data-testid="net-status"'):]
    status = status[:status.index("</template>", status.index("statusRows"))]
    assert "statusRows" in status
    for row in ("Router / LAN", "Internet", "FranklinWH cloud (AWS IoT)", "Ping", "Direct Connect",
                "Modbus TCP Server"):
        assert row in JS, row


def test_topology_labels_name_protocols_not_ports():
    svg = _svg()
    texts = " ".join(re.findall(r"<text[^>]*>([^<]*)</text>", svg))
    texts += " ".join(re.findall(r"<text[^>]*x-text=\"([^\"]*)\"", svg))
    for bad in (":8883", ":8101", ":9000", ":502", "ports.dc + ' Local", "ports.modbus + ' Modbus"):
        assert bad not in texts, bad
    assert "Direct Connect Bridge (this integration)" in svg
    # nor in the page's other labels (#936 wording): ports appear only as configuration detail
    for bad in ("Direct-Connect API (:", "Local API (:"):
        assert bad not in HTML, bad
    assert "[Not configured]" in svg or "'[Not configured]'" in JS


def test_link_colours_follow_the_state():
    m = re.search(r"stateColor\(s\)\s*\{[^}]*\}", JS)
    assert m, "stateColor"
    body = m.group(0)
    assert "#34d399" in body and "#ef4444" in body and "#f59e0b" in body and "#475569" in body
    svg = _svg()
    assert "edgeColor(" not in svg and svg.count("stateColor(") >= 7


def test_the_home_assistant_link_is_drawn_per_direction_and_install():
    svg = _svg()
    assert "links.ha_rest" in svg and "links.ha_taps" in svg and "links.ha_discovery" in svg
    assert 'marker-end="url(#net-arrow)"' in svg
    assert "haVia()" in svg and "Supervisor" in JS
