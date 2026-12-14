"""#1183 part 2: the bridge says which Wi-Fi network the aGate is on.

The name is 1111 ``wifi_SSID``, read in the poller's 10-minute network read (never every
poll), the Network tab's read and the read that confirms a reconnect. A confirmed join
updates it at once. While a join is still being checked the UI says "joining <name>"
rather than showing the new name as current. The 1111 reply carries the Wi-Fi password:
the bridge keeps only the name.
"""
import asyncio
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import (app as app_module, client, config, link_status,
                                              poller, state, troubleshoot, wifi_lan)
from franklinwh_direct_connect_bridge.state import GatewayState

PKG = Path(__file__).resolve().parents[1] / "src/franklinwh_direct_connect_bridge"
PASSWORD = "not-a-real-password-1183"


@pytest.fixture(autouse=True)
def _clean():
    wifi_lan.reset()
    yield
    wifi_lan.reset()


class _FakeConn:
    """A Direct Connect client whose 1111 answers with a name and a password."""

    def __init__(self, ssid="Example-Net", fail_1111=False):
        self.ssid, self.fail_1111, self.calls = ssid, fail_1111, []

    def __enter__(self): return self
    def __exit__(self, *a): return False
    def login(self): self.calls.append("login")
    def connectivity(self): self.calls.append(1113); return {}
    def network_interfaces(self): self.calls.append(1118); return {}
    def network_switches(self): self.calls.append(1119); return {}
    def cloud_config(self): self.calls.append(1121); return {}

    def wifi_config(self):
        self.calls.append(1111)
        if self.fail_1111:
            raise TimeoutError("no answer")
        return {"wifi_SSID": self.ssid, "wifi_Password": PASSWORD}


# -- the read -----------------------------------------------------------------------------
def test_the_network_read_returns_the_name_and_never_the_password(monkeypatch):
    fake = _FakeConn()
    monkeypatch.setattr(client, "_client", lambda s, host=None: fake)
    got = client.network_light(config.get_settings(), "192.0.2.10")
    assert got["wifi_ssid"] == "Example-Net"
    assert 1111 in fake.calls
    assert PASSWORD not in repr(got)


def test_no_name_saved_is_none(monkeypatch):
    monkeypatch.setattr(client, "_client", lambda s, host=None: _FakeConn(ssid=""))
    got = client.network_light(config.get_settings(), "192.0.2.10")
    assert "wifi_ssid" in got and got["wifi_ssid"] is None


def test_a_failed_1111_leaves_the_name_out_and_the_rest_of_the_read(monkeypatch):
    fake = _FakeConn(fail_1111=True)
    monkeypatch.setattr(client, "_client", lambda s, host=None: fake)
    got = client.network_light(config.get_settings(), "192.0.2.10")
    assert "wifi_ssid" not in got                     # unknown, not "none saved"
    assert {1113, 1118, 1119, 1121} <= set(fake.calls)


# -- the poller: only the 10-minute read, never every poll ----------------------------------
class _Pub:
    def __init__(self, *a, **k): pass
    def start(self): pass
    def stop(self): pass
    def is_connected(self): return False
    def publish_state(self, st): pass
    def publish_availability(self, online): pass
    def set_skip(self, skip): pass
    def publish_alerts(self, payload): pass


def _run_polls(monkeypatch, net_reads, seconds=1.2):
    s = config.get_settings()
    monkeypatch.setattr(s, "mqtt_enabled", False)
    monkeypatch.setattr(s, "poll_interval", 0.1)
    monkeypatch.setattr(poller, "MqttPublisher", _Pub)
    monkeypatch.setattr(poller.client, "firmware", lambda *a, **k: {"IBG_SN": "SN1183"})
    polls = []
    monkeypatch.setattr(poller.client, "summary",
                        lambda *a, **k: polls.append(1) or {"ok": True, "power": {"soc": 50}})

    def light(settings, host=None):
        net_reads.append(host)
        return {"connectivity": None, "interfaces_raw": None, "switches": None,
                "cloud": None, "wifi_ssid": "Example-Net"}
    monkeypatch.setattr(poller.client, "network_light", light)
    import franklinwh_direct_connect_bridge.ha_supervisor as hs
    monkeypatch.setattr(hs, "apply_supervisor_mqtt", lambda *a, **k: None)
    for name in ("device_alarms", "der_comms"):
        if hasattr(poller.client, name):
            monkeypatch.setattr(poller.client, name, lambda *a, **k: {})
    gw = GatewayState(id="g1183", label="t", configured_host="127.0.0.1:1",
                      active_host="127.0.0.1:1")

    async def go():
        stop = asyncio.Event()
        t = asyncio.create_task(poller.run_gateway(s, gw, stop))
        await asyncio.sleep(seconds)
        stop.set()
        await asyncio.wait_for(t, timeout=10)
    asyncio.run(go())
    return gw, polls


def test_the_poller_reads_the_name_once_not_every_poll(monkeypatch):
    reads = []
    gw, polls = _run_polls(monkeypatch, reads)
    assert len(polls) >= 3                            # several polls ran
    assert len(reads) == 1                            # one network read (NET_EVERY_S)
    assert poller.NET_EVERY_S >= 300
    assert wifi_lan.name("g1183") == {"ssid": "Example-Net", "joining": None}


# -- a join --------------------------------------------------------------------------------
class _JoinConn:
    """What the library's switch_to_wifi drives: the 1111 write, then reads."""

    def __init__(self, new):
        self.new = new

    def call(self, cmd, data=None): return {"result": 0}
    def network_interfaces(self): return {"wifiStaticIP": "192.0.2.50"}
    def wifi_config(self): return {"wifi_SSID": self.new, "wifi_Password": PASSWORD}


def test_joining_until_the_join_is_confirmed_then_the_new_name():
    gid = "gw-join"
    wifi_lan.note_read(gid, "Old-Net")
    steps = wifi_lan._Steps(_JoinConn("New-Net"), "New-Net", lambda **kw: None, gid)
    steps.call(1111, {"opt": 1, "wifi_SSID": "New-Net"})
    assert wifi_lan.name(gid) == {"ssid": "Old-Net", "joining": "New-Net"}
    # 1111 already names the new network; a read now must not show it as current
    wifi_lan.note_read(gid, "New-Net")
    assert wifi_lan.name(gid)["ssid"] == "Old-Net"
    steps.network_interfaces()
    steps.wifi_config()                               # joined, with an address
    assert wifi_lan.name(gid)["ssid"] == "New-Net"


def test_a_finished_attempt_clears_joining_even_when_it_failed(monkeypatch):
    gid = "gw-fail"
    wifi_lan.note_read(gid, "Old-Net")

    class _C(_JoinConn):
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def login(self): pass

    monkeypatch.setattr(client, "_client", lambda s, host=None: _C("New-Net"))
    monkeypatch.setattr(wifi_lan.dcnet, "network_state", lambda c: {})
    monkeypatch.setattr(wifi_lan.dcnet, "network_write_preflight",
                        lambda *a, **k: {"passed": True})

    def switch(c, ssid, password, **kw):
        c.call(1111, {"opt": 1})
        assert wifi_lan.name(gid)["joining"] == "New-Net"
        raise TimeoutError("never joined")
    monkeypatch.setattr(wifi_lan.dcnet, "switch_to_wifi", switch)
    with pytest.raises(wifi_lan._Failed):
        wifi_lan._run(config.get_settings(), "192.0.2.10", gid, "New-Net", None, None)
    assert wifi_lan.name(gid) == {"ssid": "Old-Net", "joining": None}


def test_the_confirming_read_after_a_reconnect_updates_the_name(monkeypatch):
    state.reset_gateways()
    g = state.register_gateway("gw-c", "192.0.2.10", "A")
    monkeypatch.setattr(client, "network_light", lambda s, host=None: {
        "connectivity": None, "interfaces_raw": None, "switches": None, "cloud": None,
        "wifi_ssid": "Example-Net"})
    troubleshoot.confirm_read(g.id)
    assert wifi_lan.name(g.id)["ssid"] == "Example-Net"
    state.reset_gateways()


# -- what the top bar reads ----------------------------------------------------------------
def _gw(**kw) -> GatewayState:
    g = GatewayState(id="gw1", label="Home", configured_host="192.0.2.10")
    for k, v in kw.items():
        setattr(g, k, v)
    return g


@pytest.mark.parametrize("raw,word", [("WiFi", "Wi-Fi"), ("Ethernet 0", "Ethernet"),
                                      ("Ethernet 1", "Ethernet"), ("4G", "4G"), (None, None)])
def test_link_via_words(raw, word):
    g = _gw(net_state={"net_cloud_via": raw} if raw else {})
    assert link_status.link_via(g)["via"] == word


def test_link_via_with_no_gateway():
    assert link_status.link_via(None) == {"via": None, "wifi_ssid": None, "wifi_joining": None}


def test_api_status_carries_the_link_and_no_password():
    from franklinwh_direct_connect_bridge import alerts
    alerts.reset()
    state.reset_gateways()
    c = TestClient(app_module.create_app())
    g = state.register_gateway("gw1", "192.0.2.10", "Home")
    state.set_default("gw1")
    g.last_summary, g.state_ts = {"ok": True, "power": {"soc": 80}}, 1000.0
    g.net_state = {"net_cloud_via": "WiFi"}
    wifi_lan.note_read("gw1", "Example-Net")
    body = c.get("/api/status").json()
    assert body["link"] == {"via": "Wi-Fi", "wifi_ssid": "Example-Net", "wifi_joining": None}
    assert PASSWORD not in repr(body)
    state.reset_gateways()
    alerts.reset()


# -- the pill's text (run in a browser engine) ---------------------------------------------
sync_api = pytest.importorskip("playwright.sync_api")


def _getter(src: str, name: str) -> str:
    m = re.search(r"\n    get " + name + r"\(\) \{.*?\n    \},", src, re.S)
    assert m, name
    return m.group(0).strip().rstrip(",")


@pytest.fixture(scope="module")
def page():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="chrome", headless=True)
        except Exception:  # noqa: BLE001
            try:
                b = p.chromium.launch(headless=True)
            except Exception as e:  # noqa: BLE001
                pytest.skip(f"no browser: {e}")
        yield b.new_page()
        b.close()


_VIAS = [
    # key, linkVia, pill (no network name: owner 2026-12-14), full (hover text and Status dialog)
    ("online", {"via": "Wi-Fi", "wifi_ssid": "Example-Net", "wifi_joining": None},
     "Online · Wi-Fi", "Online · Wi-Fi Example-Net"),
    ("online", {"via": "Wi-Fi", "wifi_ssid": "Old-Net", "wifi_joining": "New-Net"},
     "Online · Wi-Fi · joining", "Online · Wi-Fi · joining New-Net"),
    ("online", {"via": "Wi-Fi", "wifi_ssid": None, "wifi_joining": None},
     "Online · Wi-Fi", "Online · Wi-Fi"),
    ("online", {"via": "Ethernet", "wifi_ssid": "Example-Net", "wifi_joining": None},
     "Online · Ethernet", "Online · Ethernet"),
    ("online", {"via": "4G", "wifi_ssid": "Example-Net", "wifi_joining": None},
     "Online · 4G", "Online · 4G"),
    ("online", None, "Online", "Online"),
    ("reconnecting", {"via": "Wi-Fi", "wifi_ssid": "Example-Net", "wifi_joining": None},
     "Reconnecting", "Reconnecting"),
]


def _link_obj(key, via):
    src = (PKG / "static/js/app.js").read_text()
    return "({ linkLabels: { online: 'Online', reconnecting: 'Reconnecting' }, linkKey: %r, " \
           "linkVia: %s, get linkLabel() { return this.linkLabels[this.linkKey]; }, " \
           "%s, %s, %s, %s })" % (
               key, "null" if via is None else __import__("json").dumps(via),
               _getter(src, "linkViaText"), _getter(src, "linkViaShort"),
               _getter(src, "linkPill"), _getter(src, "linkFull"))


@pytest.mark.parametrize("key,via,pill,full", _VIAS)
def test_pill_text_has_no_network_name(page, key, via, pill, full):
    assert page.evaluate(f"() => {_link_obj(key, via)}.linkPill") == pill


@pytest.mark.parametrize("key,via,pill,full", _VIAS)
def test_hover_and_dialog_text_has_the_name(page, key, via, pill, full):
    assert page.evaluate(f"() => {_link_obj(key, via)}.linkFull") == full


def test_the_hover_text_and_the_dialogs_agate_row_use_the_full_text():
    src = (PKG / "static/js/app.js").read_text()
    title = _getter(src, "linkTitle")
    assert "${this.linkFull}" in title and "linkPill" not in title
    assert "let t = r.key === 'agate' ? this.linkFull : r.state;" in src


def test_the_pill_uses_the_text_and_truncates_on_a_phone():
    top = (PKG / "templates/partials/topbar.html").read_text()
    assert 'x-text="$store.app.linkPill"' in top and 'class="truncate"' in top
    assert ':title="$store.app.linkTitle"' in top
    assert "$store.app.linkFull + '. Open the status" in top


def test_network_tab_shows_the_name_next_to_active_and_saved_network():
    js = (PKG / "static/js/network_tab.js").read_text()
    html = (PKG / "templates/tabs/network.html").read_text()
    assert "get wifiNameText()" in js and "get savedNetworkText()" in js
    assert "wifiNameText" in html and 'x-text="savedNetworkText"' in html
    assert "'WiFi'" not in js                          # the glossary's Wi-Fi
