"""The top bar's connection pill (owner 2026-12-05): real states, hover text and a Status
dialog. The state is worked out server-side from what the poller already knows; the rows
are last results only, so opening the dialog never reaches a device."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import (alerts, app as app_module, client, config, db,
                                              link_status, state)
from franklinwh_direct_connect_bridge.state import GatewayState

PKG = Path(__file__).resolve().parents[1] / "src/franklinwh_direct_connect_bridge"


def _gw(**kw) -> GatewayState:
    g = GatewayState(id="gw1", label="Home", configured_host="192.0.2.10")
    for k, v in kw.items():
        setattr(g, k, v)
    return g


GOOD = {"ok": True, "latency_ms": 42, "power": {"soc": 80}}


# -- the state, one test per state ---------------------------------------------------------
def test_starting_up_before_the_first_poll():
    assert link_status.link_state(_gw()) == "starting"


def test_starting_up_while_first_polls_fail_below_the_link_down_rule():
    g = _gw(last_summary={"ok": False, "error": "timed out"}, fail_streak=2)
    assert link_status.link_state(g) == "starting"


def test_starting_up_on_an_all_zero_start_up_frame():
    g = _gw(last_summary={"ok": True, "power": {"agate_starting": True}}, state_ts=1.0)
    assert link_status.link_state(g) == "starting"


def test_online_on_a_good_poll():
    assert link_status.link_state(_gw(last_summary=GOOD, state_ts=1.0)) == "online"


def test_reconnecting_after_a_good_poll_below_three_failures():
    g = _gw(last_summary={**GOOD, "ok": False, "stale": True, "last_good": True},
            state_ts=1.0, fail_streak=1)
    assert link_status.link_state(g) == "reconnecting"
    g.fail_streak = 2
    assert link_status.link_state(g) == "reconnecting"


def test_offline_at_three_failures_or_when_the_link_is_down():
    g = _gw(last_summary={**GOOD, "ok": False, "stale": True, "last_good": True},
            state_ts=1.0, fail_streak=3)
    assert link_status.link_state(g) == "offline"
    g.fail_streak, g.link_state = 1, "down"
    assert link_status.link_state(g) == "offline"
    # never read at all, and down: offline too, not starting for ever
    assert link_status.link_state(_gw(last_summary={"ok": False}, fail_streak=3)) == "offline"


def test_offline_when_stopped_for_its_identity():
    assert link_status.link_state(_gw(last_summary=GOOD, state_ts=1.0,
                                      identity_error="not its aGate")) == "offline"


def test_paused_when_the_gateway_is_disabled():
    assert link_status.link_state(None, enabled=False) == "paused"
    assert link_status.link_state(_gw(last_summary=GOOD), enabled=False) == "paused"


def test_no_gateway_is_no_state():
    assert link_status.link_state(None) is None


def test_labels_and_levels_one_spelling():
    assert link_status.LABELS == {"starting": "Starting up", "online": "Online",
                                  "reconnecting": "Reconnecting", "offline": "Offline",
                                  "paused": "Paused", "rebooting": "Rebooting"}   # #1077
    assert link_status.LEVELS == {"starting": "warn", "online": "ok", "reconnecting": "warn",
                                  "offline": "error", "paused": "warn", "rebooting": "warn"}


# -- the endpoints -------------------------------------------------------------------------
@pytest.fixture
def api(monkeypatch):
    alerts.reset()
    state.reset_gateways()
    store = db.get_store(config.get_settings())
    c = TestClient(app_module.create_app())
    yield c, store
    state.reset_gateways()
    alerts.reset()


def test_status_has_link_state_for_the_default_or_named_gateway(api):
    c, st = api
    assert c.get("/api/status").json()["link_state"] is None          # no gateway yet
    g = state.register_gateway("gw1", "192.0.2.10", "Home")
    state.set_default("gw1")
    assert c.get("/api/status").json()["link_state"] == "starting"
    g.last_summary, g.state_ts = dict(GOOD), 1.0
    assert c.get("/api/status").json()["link_state"] == "online"
    assert c.get("/api/status?gateway=gw1").json()["link_state"] == "online"
    # the alert summary is unchanged beside it
    assert c.get("/api/status").json()["alerts"]["open"] == 0


def test_status_says_paused_for_a_disabled_gateway(api):
    c, st = api
    st.create_gateway(gw_id="gw2", label="Shed", host="192.0.2.11", enabled=False)
    assert c.get("/api/status?gateway=gw2").json()["link_state"] == "paused"


def test_connections_rows_are_read_only(api, monkeypatch):
    c, st = api
    g = state.register_gateway("gw1", "192.0.2.10", "Home")
    state.set_default("gw1")
    g.last_summary, g.state_ts = dict(GOOD), 1000.0
    g.net_state = {"net_cloud_via": "Wi-Fi"}

    def boom(*a, **k):
        raise AssertionError("the Status dialog must not reach a device")
    for name in ("summary", "network_light", "network_bundle", "probe", "ping"):
        if hasattr(client, name):
            monkeypatch.setattr(client, name, boom)
    r = c.get("/api/status/connections")
    assert r.status_code == 200
    body = r.json()
    assert body["gateway"] == "gw1" and body["link_state"] == "online"
    rows = {x["key"]: x for x in body["rows"]}
    assert list(rows) == ["agate", "transport", "direct_connect", "modbus", "cloud", "mqtt", "ha"]
    assert rows["agate"]["state"] == "Online" and rows["agate"]["level"] == "ok"
    assert rows["agate"]["latency_ms"] == 42 and rows["agate"]["last_ok_ts"] == 1000.0
    assert rows["transport"]["state"] == "Wi-Fi"
    assert rows["modbus"]["label"] == "Modbus client (this bridge)"
    assert rows["cloud"]["label"] == "Cloud API" and rows["cloud"]["state"] == "Not set up"
    # never bare "Modbus" (CLAUDE.md naming)
    assert all(x["label"] != "Modbus" for x in body["rows"])
    # each row says which page holds it
    assert {k: v["page"] for k, v in rows.items()} == {
        "agate": "network/overview", "transport": "network/interfaces",
        "direct_connect": "network/overview", "modbus": "control/control-battery",
        "cloud": "settings/settings-cloud-api", "mqtt": "mqtt", "ha": "ha"}
    # read-only: no write verb
    assert c.post("/api/status/connections").status_code == 405


def test_connections_without_a_gateway(api):
    c, _ = api
    body = c.get("/api/status/connections").json()
    assert body["gateway"] is None and body["link_state"] is None
    assert [x["key"] for x in body["rows"]][-4:] == ["modbus", "cloud", "mqtt", "ha"]


# -- the UI --------------------------------------------------------------------------------
def test_topbar_pill_uses_the_link_state_and_opens_the_status_dialog():
    top = (PKG / "templates/partials/topbar.html").read_text()
    i = top.index("<!-- Connection (LOCKED) -->")
    pill = top[i:i + 1500]
    assert 'style="order:-2"' in pill
    # #1183: the pill shows the state and, while online, the link ("Online · Wi-Fi <name>")
    assert "$store.app.linkPill" in pill and "$store.app.linkLevel" in pill
    js_ = (PKG / "static/js/app.js").read_text()
    assert "get linkPill()" in js_ and "this.linkLabel" in js_
    assert "$store.app.openStatus()" in pill and ":title=" in pill
    dlg = (PKG / "templates/partials/status_dialog.html").read_text()
    assert 'role="dialog"' in dlg and "toast" not in dlg.lower()
    idx = (PKG / "templates/index.html").read_text()
    assert '{% include "partials/status_dialog.html" %}' in idx
    js = (PKG / "static/js/app.js").read_text()
    for label in ("Starting up", "Online", "Reconnecting", "Offline", "Paused"):
        assert f"'{label}'" in js
    # opening the dialog reads /api/status/connections and nothing else
    i = js.index("async openStatus(")
    body = js[i:i + 800]
    assert "api/status/connections" in body and "api/network" not in body
