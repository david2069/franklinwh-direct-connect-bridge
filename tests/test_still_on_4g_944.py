"""#944 (owner 2026-12-02, an optional extra alert). The FranklinWH app keeps no history
of the aGate's link retries: on 2 Dec it stayed on 4G with Wi-Fi available until the
owner reconnected it by hand.

1. AGATE_STILL_ON_4G: on 4G longer than a threshold (default 30 min, per gateway).
2. "This site uses 4G only" (per gateway): neither 4G alert fires. Suggested (never set)
   when Wi-Fi is off or down and Ethernet isn't up.
3. On a 4G-only site, 4G not active is critical (AGATE_4G_DOWN).
4. The 4G run's start, for Network's link history."""
import json
import pathlib

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import alerts, troubleshoot
from franklinwh_direct_connect_bridge import app as app_module
from franklinwh_direct_connect_bridge import db, state

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"


def _net(via="4G", wifi="Available", eth="Off", g4="Active", wsig=70, gsig=21):
    return {"net_cloud_via": via, "net_if_wifi": wifi, "net_if_eth0": eth, "net_if_eth1": "Off",
            "net_if_4g": g4, "net_wifi_signal": wsig, "net_4g_signal": gsig, "net_cloud": "Connected"}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    alerts.reset(); troubleshoot.set_4g_settings({})
    monkeypatch.setattr(troubleshoot, "gateway_name", lambda gid: "House", raising=False)
    yield
    alerts.reset(); troubleshoot.set_4g_settings({})


def _fact(code, gid="gw"):
    return alerts.facts().get((gid, code))


def test_still_on_4g_after_the_threshold():
    troubleshoot.note_local_network("gw", True, _net(), now=1000)
    assert not _fact("AGATE_STILL_ON_4G")["bad"]
    troubleshoot.note_local_network("gw", True, _net(), now=1000 + 29 * 60)
    assert not _fact("AGATE_STILL_ON_4G")["bad"]
    troubleshoot.note_local_network("gw", True, _net(), now=1000 + 31 * 60)
    f = _fact("AGATE_STILL_ON_4G")
    assert f["bad"] and "House" in f["detail"] and "Wi-Fi is available" in f["detail"] and "70" in f["detail"]
    troubleshoot.note_local_network("gw", True, _net(via="WiFi"), now=1000 + 40 * 60)
    assert not _fact("AGATE_STILL_ON_4G")["bad"]


def test_the_threshold_is_per_gateway():
    troubleshoot.set_4g_settings({"gw": {"after_min": 10}})
    troubleshoot.note_local_network("gw", True, _net(), now=0)
    troubleshoot.note_local_network("gw", True, _net(), now=11 * 60)
    assert _fact("AGATE_STILL_ON_4G")["bad"]


def test_a_4g_only_site_gets_neither_4g_alert_but_a_critical_one_when_4g_is_down():
    troubleshoot.set_4g_settings({"gw": {"only": True}})
    troubleshoot.note_local_network("gw", True, _net(wifi="Off"), now=0)
    troubleshoot.note_local_network("gw", True, _net(wifi="Off"), now=3 * 3600)
    assert not _fact("AGATE_ON_4G")["bad"] and not _fact("AGATE_STILL_ON_4G")["bad"]
    assert not _fact("AGATE_4G_DOWN")["bad"]
    troubleshoot.note_local_network("gw", True, _net(via=None, wifi="Off", g4="Down", gsig=None), now=3 * 3600 + 30)
    assert _fact("AGATE_4G_DOWN")["bad"]
    assert alerts.CATALOGUE["AGATE_4G_DOWN"]["severity"] == alerts.CRITICAL


def test_4g_only_is_suggested_never_set():
    assert troubleshoot.suggest_4g_only(_net(wifi="Off", eth="Off")) is True
    assert troubleshoot.suggest_4g_only(_net(wifi="Down", eth="Down")) is True
    assert troubleshoot.suggest_4g_only(_net(wifi="Available")) is False
    assert troubleshoot.suggest_4g_only(_net(wifi="Off", eth="Active")) is False
    troubleshoot.note_local_network("gw", True, _net(wifi="Off"), now=0)
    assert not troubleshoot.four_g_settings("gw").get("only")


def test_the_api_reads_and_saves_the_settings(tmp_path, monkeypatch):
    st = db.MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(db, "get_store", lambda *a, **k: st)
    state.reset_gateways()
    gw = state.register_gateway("gA", "10.0.0.1", "House")
    gw.last_state = _net(wifi="Off")
    c = TestClient(app_module.create_app())
    d = c.get("/api/network/4g?gateway=gA").json()
    assert d["only"] is False and d["after_min"] == 30 and d["suggest_only"] is True
    r = c.put("/api/network/4g?gateway=gA", json={"only": True, "after_min": 45})
    assert r.status_code == 200 and r.json()["only"] is True and r.json()["after_min"] == 45
    assert json.loads(st.get_config("agate_4g", "{}")) == {"gA": {"only": True, "after_min": 45}}
    assert c.put("/api/network/4g?gateway=gA", json={"after_min": 2}).status_code == 422
    state.reset_gateways()


def test_the_ui_has_the_setting_and_the_link_history_line():
    html = (PKG / "templates/tabs/network.html").read_text()
    for tid in ("net-4g-only", "net-4g-after", "net-4g-suggest", "net-on-4g-since"):
        assert f'data-testid="{tid}"' in html, tid
    js = (PKG / "static/js/alerts.js").read_text()
    assert "AGATE_STILL_ON_4G: {" in js and "AGATE_4G_DOWN: {" in js
