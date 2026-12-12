"""#999 Phase 1: put the aGate back on Wi-Fi over the LAN (Direct Connect).

The aGate is a fake Direct Connect client answering with the shapes the library recorded
(franklinwh-direct-connect-api 0.10.0 ``network`` module docstring: 1109 ``wifi_Info``,
1111 ``wifi_SSID``/``wifi_Pw``/``ap_SSID``/``ap_Pw``, 1113 ``currentNetType`` 3 Wi-Fi / 4 4G,
1117 ``wifiStaticIP``/``operatorRSSI``, 1119 switches). The library's own functions run over
it, except where a test stubs ``switch_to_wifi`` with a recorded result to reach an outcome
(timeout, no reply). No real aGate, no library emulator (it doesn't emulate these commands).
"""
import logging
import pathlib
import time

import pytest
from fastapi.testclient import TestClient
from franklinwh_direct_connect_api import network as dcnet
from franklinwh_direct_connect_api.transport import WriteUnconfirmed

from franklinwh_direct_connect_bridge import (alerts, app as app_module, client as client_mod,
                                               config, db, environment, logbuffer, security,
                                               state, tls, troubleshoot, wifi_lan)

PKG = pathlib.Path(app_module.__file__).parent
STORED_PW = "St0redWifiPassw0rd"          # what 1111 returns for the saved network
TYPED_PW = "Typ3dNewPassw0rd!"             # what a user types in Choose another network
G = "gateway=gw-a"


class FakeAGate:
    """A Direct Connect session to an aGate on 4G whose Wi-Fi has no route out. After a
    1111 write it joins (address, SSID) on the first poll and moves its traffic to Wi-Fi on
    the second, unless ``joins`` is False."""

    def __init__(self, *, wifi_switch=1, g4_switch=1, joins=True, ssid="Home-2G"):
        self.ssid, self.joins = ssid, joins
        self.type_id, self.wifi_ip = 4, "0.0.0.0"
        self.sw = {"ethernet0NetSwitch": 0, "ethernet1NetSwitch": 0,
                   "wifiNetSwitch": wifi_switch, "4GNetSwitch": g4_switch}
        self.writes: list[dict] = []
        self.polls_after_write = 0
        self.scans = 0

    # the session
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def login(self):
        return {}

    # reads
    def connectivity(self):
        if self.writes:
            self.polls_after_write += 1
            if self.joins and self.polls_after_write >= 1:
                self.wifi_ip = "192.0.2.42"
            if self.joins and self.polls_after_write >= 2:
                self.type_id = 3
        return {"currentNetType": self.type_id, "wifiConnectRouterStatus": 1,
                "EthConnectRouterStatus": 0, "4GConnectBSStatus": 1 if self.type_id == 4 else 0,
                "WifiSignalStrength": 64, "4GSignalStrength": 18}

    def network_interfaces(self):
        return {"currentNetType": self.type_id, "wifiStaticIP": self.wifi_ip,
                "operatorRSSI": 18 if self.sw["4GNetSwitch"] else 0, "awsStatus": 1}

    def network_switches(self):
        return dict(self.sw)

    def wifi_config(self):
        return {"wifi_SSID": self.ssid, "wifi_Pw": STORED_PW, "ap_SSID": "FWH-AP",
                "ap_Pw": "ap-" + STORED_PW}

    def call(self, cmd, data=None):
        if cmd == 1109:
            self.scans += 1
            return {"result": 0, "wifi_Info": [
                {"wifi_SSID": "Home-2G", "wifi_RSSI": 64, "wifi_Safety": 1},
                {"wifi_SSID": "Garage-Ext", "wifi_RSSI": 41, "wifi_Safety": 1},
                {"wifi_SSID": "Neighbour-Guest", "wifi_RSSI": 22, "wifi_Safety": 0}]}
        if cmd == 1111:
            self.writes.append(dict(data))
            self.ssid = data["wifi_SSID"]
            return {"opt": 1, "result": 0}
        raise AssertionError(f"unexpected cmd {cmd}")


@pytest.fixture
def env(monkeypatch):
    state.reset_gateways()
    alerts.reset()
    troubleshoot.reset()
    wifi_lan.reset()
    monkeypatch.delenv("FWH_CLOUD_EMAIL", raising=False)
    monkeypatch.delenv("FWH_CLOUD_PASSWORD", raising=False)
    monkeypatch.setattr(config, "_settings", None)
    s = config.get_settings()
    state.register_gateway("gw-a", "10.0.0.1", "A")
    agate = FakeAGate()
    monkeypatch.setattr(client_mod, "_client", lambda s, host=None: agate)
    monkeypatch.setattr(dcnet.time, "sleep", lambda s: None)     # the library's poll wait
    store = db.get_store(s)
    logbuffer.set_store(store)
    yield {"agate": agate, "store": store, "mp": monkeypatch,
           "c": TestClient(app_module.create_app())}
    alerts.reset()
    troubleshoot.reset()
    wifi_lan.reset()
    monkeypatch.setattr(config, "_settings", None)
    state.reset_gateways()


def _wait(c):
    for _ in range(300):
        d = c.get("/api/network/wifi/reconnect?" + G).json()
        if d["state"] == "done":
            return d
        time.sleep(0.02)
    raise AssertionError("never finished")


def _audit(c):
    return [e for e in c.get("/api/control-log?limit=50").json()["events"]
            if e["action"].startswith("wifi_")]


# ── the Wi-Fi tab's read ─────────────────────────────────────────────────────
def test_saved_network_and_what_takes_over(env):
    d = env["c"].get("/api/network/wifi?" + G).json()
    assert d["ssid"] == "Home-2G"
    assert d["active"]["key"] == "4g"
    assert d["preflight"]["passed"] is True and d["preflight"]["fallback"] == "4g"
    assert d["scan"] is None                        # nothing scanned yet
    assert "admin" in d and d["job"]["state"] == "idle"
    assert STORED_PW not in str(d)


def test_scan_ranks_networks_and_feeds_the_saved_card(env):
    r = env["c"].post("/api/network/wifi/scan?" + G)
    assert r.status_code == 200
    nets = r.json()["networks"]
    assert [n["ssid"] for n in nets] == ["Home-2G", "Garage-Ext", "Neighbour-Guest"]
    assert nets[0]["secured"] is True and nets[2]["secured"] is False
    assert nets[2]["usable"] is False and nets[0]["usable"] is True        # under 30 %
    assert r.json()["min_signal_pct"] == 30
    d = env["c"].get("/api/network/wifi?" + G).json()
    assert d["scan"]["saved_signal_pct"] == 64 and d["scan"]["ts"]


def test_preflight_for_another_network_needs_a_scan_and_a_signal(env):
    c = env["c"]
    r = c.get("/api/network/wifi/preflight?ssid=Garage-Ext&" + G)
    assert r.status_code == 409 and "Scan" in r.json()["detail"]
    c.post("/api/network/wifi/scan?" + G)
    ok = c.get("/api/network/wifi/preflight?ssid=Garage-Ext&" + G).json()
    assert ok["passed"] is True and ok["fallback"] == "4g" and ok["target_signal_pct"] == 41
    weak = c.get("/api/network/wifi/preflight?ssid=Neighbour-Guest&" + G).json()
    assert weak["passed"] is False and any("below" in x for x in weak["reasons"])
    hidden = c.get("/api/network/wifi/preflight?ssid=Hidden-Net&" + G).json()
    assert hidden["passed"] is False and any("not seen" in x for x in hidden["reasons"])


# ── Reconnect to the saved network ───────────────────────────────────────────
def test_reconnect_over_the_lan_end_to_end(env):
    """The library's switch_to_wifi(use_stored=True) runs over the fake aGate: one 1111
    write with the stored password, then the steps the dialog shows."""
    c = env["c"]
    r = c.post("/api/network/wifi/reconnect?" + G, json={"ssid": "Home-2G", "confirm": True})
    assert r.status_code == 202 and r.json()["route"] == "lan"
    d = _wait(c)
    res, st = d["result"], d["steps"]
    assert res["ok"] is True and res["outcome"] == "connected" and res["ip"] == "192.0.2.42"
    assert st["checked_ts"] and st["fallback"] == "4g"
    assert st["sent_ts"] and st["joined_ts"] and st["ip"] == "192.0.2.42"
    assert st["sent_ts"] <= st["joined_ts"]
    w = env["agate"].writes
    assert len(w) == 1 and w[0]["opt"] == 1 and w[0]["wifi_SSID"] == "Home-2G"
    assert w[0]["wifi_Pw"] == STORED_PW           # sent back to the aGate, nowhere else
    assert STORED_PW not in str(d)
    rows = _audit(c)
    assert {(e["action"], e["detail"], e["result"]) for e in rows} >= {
        ("wifi_reconnect", "stored Wi-Fi network (LAN)", "started"),
        ("wifi_reconnect", "stored Wi-Fi network (LAN)", "connected")}


def test_refused_check_sends_nothing(env):
    env["agate"].sw["4GNetSwitch"] = 0              # no other link would take over
    c = env["c"]
    c.post("/api/network/wifi/reconnect?" + G, json={"ssid": "Home-2G", "confirm": True})
    res = _wait(c)["result"]
    assert res["ok"] is False and res["outcome"] == "refused" and res["reasons"]
    assert env["agate"].writes == []


def test_not_confirmed_in_3_minutes_is_never_resent(env):
    calls = []

    def fake_switch(client, ssid, password=None, **kw):
        calls.append(kw)
        return {"requested": {"ssid": ssid, "password_source": "the aGate (stored)"},
                "preflight": {"passed": True, "fallback": "4g", "reasons": []},
                "write_ack": {"opt": 1, "result": 0},
                "verification": {"state": "timeout", "elapsed_s": 180.0, "polls": 36,
                                 "last_known": {"type_id": 4, "ip": None,
                                                "ssid_matches": True}}}

    env["mp"].setattr(dcnet, "switch_to_wifi", fake_switch)
    c = env["c"]
    c.post("/api/network/wifi/reconnect?" + G, json={"ssid": "Home-2G", "confirm": True})
    res = _wait(c)["result"]
    assert res["ok"] is False and res["outcome"] == "timeout" and res["use_app"] is True
    assert "Not confirmed in 3 minutes" in res["message"]
    assert len(calls) == 1 and calls[0]["use_stored"] is True
    time.sleep(0.1)
    assert len(calls) == 1                          # never resent on its own


def test_no_reply_to_the_write_is_not_resent(env):
    def no_reply(cmd, data=None):
        if cmd == 1111:
            env["agate"].writes.append(dict(data))
            raise WriteUnconfirmed(1111, TimeoutError("timed out"))
        return FakeAGate.call(env["agate"], cmd, data)

    env["agate"].joins = False
    env["mp"].setattr(env["agate"], "call", no_reply)
    env["mp"].setattr(wifi_lan, "TIMEOUT_S", 0)
    c = env["c"]
    c.post("/api/network/wifi/reconnect?" + G, json={"ssid": "Home-2G", "confirm": True})
    d = _wait(c)
    assert d["steps"]["sent_ts"] and d["steps"]["sent_unconfirmed"] is True
    assert d["result"]["ok"] is False and len(env["agate"].writes) == 1


def test_reconnect_needs_confirm_and_the_stored_network(env):
    c = env["c"]
    assert c.post("/api/network/wifi/reconnect?" + G, json={"ssid": "Home-2G"}).status_code == 428
    c.post("/api/network/wifi/reconnect?" + G, json={"ssid": "Other", "confirm": True})
    res = _wait(c)["result"]
    assert res["outcome"] == "ssid_changed" and env["agate"].writes == []


def test_one_attempt_at_a_time(env):
    troubleshoot._jobs["gw-a"] = {"state": "running", "result": None}
    r = env["c"].post("/api/network/wifi/reconnect?" + G, json={"ssid": "Home-2G", "confirm": True})
    assert r.status_code == 409


# ── Choose another network ───────────────────────────────────────────────────
def test_connect_to_another_network_with_a_typed_password(env, caplog):
    caplog.set_level(logging.DEBUG)
    c = env["c"]
    c.post("/api/network/wifi/scan?" + G)
    r = c.post("/api/network/wifi/connect?" + G,
               json={"ssid": "Garage-Ext", "password": TYPED_PW, "confirm": True})
    assert r.status_code == 202
    d = _wait(c)
    assert d["result"]["outcome"] == "connected"
    w = env["agate"].writes
    assert len(w) == 1 and w[0]["wifi_SSID"] == "Garage-Ext" and w[0]["wifi_Pw"] == TYPED_PW
    rows = _audit(c)
    assert ("wifi_choose", "chosen Wi-Fi network (LAN)", "connected") in {
        (e["action"], e["detail"], e["result"]) for e in rows}
    bodies = [r.text, str(d), c.get("/api/network/wifi?" + G).text,
              c.get("/api/network/wifi/reconnect?" + G).text, c.get("/api/logs").text,
              c.get("/api/control-log").text]
    for b in bodies:
        assert TYPED_PW not in b and STORED_PW not in b
    assert TYPED_PW not in caplog.text and STORED_PW not in caplog.text
    assert all(TYPED_PW not in str(e) for e in logbuffer.get_logs(limit=5000))
    assert all(TYPED_PW not in str(e) for e in env["store"].control_log(limit=200))


@pytest.mark.parametrize("body", [
    {"password": TYPED_PW, "confirm": True},                         # no SSID
    {"ssid": "Garage-Ext", "password": TYPED_PW * 10, "confirm": True},   # too long
    {"ssid": "Garage-Ext", "password": TYPED_PW},                    # no confirm
    ["Garage-Ext", TYPED_PW],                                         # not an object
])
def test_a_refused_request_never_echoes_the_password(env, body):
    c = env["c"]
    c.post("/api/network/wifi/scan?" + G)
    r = c.post("/api/network/wifi/connect?" + G, json=body)
    assert r.status_code in (409, 422, 428)
    assert TYPED_PW not in r.text and env["agate"].writes == []


def test_connect_needs_a_scan_and_a_passing_check(env):
    c = env["c"]
    r = c.post("/api/network/wifi/connect?" + G,
               json={"ssid": "Garage-Ext", "password": TYPED_PW, "confirm": True})
    assert r.status_code == 409 and TYPED_PW not in r.text
    c.post("/api/network/wifi/scan?" + G)
    c.post("/api/network/wifi/connect?" + G,
           json={"ssid": "Neighbour-Guest", "password": TYPED_PW, "confirm": True})
    res = _wait(c)["result"]
    assert res["outcome"] == "refused" and env["agate"].writes == []


def test_an_error_message_never_carries_the_password(env):
    def boom(client, ssid, password=None, **kw):
        raise RuntimeError(f"transport choked on {password}")

    env["mp"].setattr(dcnet, "switch_to_wifi", boom)
    c = env["c"]
    c.post("/api/network/wifi/scan?" + G)
    c.post("/api/network/wifi/connect?" + G,
           json={"ssid": "Garage-Ext", "password": TYPED_PW, "confirm": True})
    d = _wait(c)
    assert d["result"]["outcome"] == "error" and TYPED_PW not in str(d)


# ── admin only ───────────────────────────────────────────────────────────────
ING = {"X-Ingress-Path": "/api/hassio_ingress/x", "X-Remote-User-Name": "dana"}


@pytest.mark.security_on
@pytest.mark.parametrize("path", ["reconnect", "connect", "scan"])
def test_a_non_admin_cannot_scan_or_write(env, path, monkeypatch):
    monkeypatch.setattr(environment, "IS_HA_ADDON", True)
    monkeypatch.setattr(tls, "running", lambda: True)
    security.set_enabled(env["store"], True)
    c = TestClient(app_module.create_app(), client=("172.30.32.2", 5000))
    h = dict(ING, **{"X-Remote-User-Groups": "system-users"})
    r = c.post(f"/api/network/wifi/{path}?" + G, headers=h,
               json={"ssid": "Home-2G", "password": TYPED_PW, "confirm": True})
    assert r.status_code == 403 and env["agate"].writes == [] and env["agate"].scans == 0
    assert c.get("/api/network/wifi?" + G, headers=h).json()["admin"] is False
    admin = dict(ING, **{"X-Remote-User-Groups": "system-admin"})
    assert c.get("/api/network/wifi?" + G, headers=admin).json()["admin"] is True


# ── Troubleshoot picks the route ─────────────────────────────────────────────
def _lan_up(store):
    store.record_link_probe("gw-a", "ok")


def test_troubleshoot_uses_the_lan_when_the_agate_answers(env):
    _lan_up(env["store"])
    troubleshoot.note_local_network("gw-a", True, {"net_cloud_via": "4G"})
    gw = state.get_gateway("gw-a")
    gw.last_state = {"net_cloud_via": "4G"}
    gw.net_read_ts = time.time()
    d = env["c"].get("/api/troubleshoot/connectivity?" + G).json()
    assert d["verdict"]["code"] == "on_4g"
    assert d["route"] == "lan" and d["stored_ssid"] == "Home-2G" and d["can_reconnect"] is True
    assert STORED_PW not in str(d)


def test_troubleshoot_keeps_the_cloud_route_when_the_lan_read_fails(env):
    _lan_up(env["store"])
    gw = state.get_gateway("gw-a")
    gw.last_state = {"net_cloud_via": "4G"}
    gw.net_read_ts = time.time()

    def dead(s, host=None):
        raise OSError("no route")

    env["mp"].setattr(client_mod, "_client", dead)
    d = env["c"].get("/api/troubleshoot/connectivity?" + G).json()
    assert d["route"] is None and d["can_reconnect"] is False     # no cloud account either


# ── the UI ───────────────────────────────────────────────────────────────────
def test_the_wifi_subtab_follows_the_mock():
    html = (PKG / "templates/tabs/network.html").read_text()
    js = (PKG / "static/js/network_tab.js").read_text()
    app_js = (PKG / "static/js/app.js").read_text()
    assert 'data-testid="network-view-wifi"' in html and "view === 'wifi'" in html
    assert "{ id: 'wifi', label: 'Gateway to cloud' }" in app_js     # renamed in #1078; id kept
    assert "'overview', 'interfaces', 'wifi', 'cloud'" in js
    # The interface state is the Topology pills' and the Interfaces table's rule, reused.
    fn = js[js.index("get wifiLinks()"):]
    fn = fn[:fn.index("\n    },")]
    assert "this.links" in fn and "tri(" not in fn and "statusOk(" not in fn
    for needle in ("Saved network", "If Wi-Fi fails", "takes over", "Choose another network…",
                   "available, standby"):
        assert needle in html, needle
    # Buttons for admins only.
    assert 'x-show="wifi && wifi.admin"' in html
    # Real icons in the state colour, in the rows and the strip: no letter badges.
    assert html.count('x-html="wifiIcon(l.key)"') == 1 and "wifiIcon(inUse.key)" in html
    assert "? 'W' :" not in html
    icon = js[js.index("wifiIcon(key)"):]
    icon = icon[:icon.index("\n    },")]
    assert icon.count("<svg") == 1 and "currentColor" in icon


def test_the_dialogs_follow_the_mock():
    html = (PKG / "templates/partials/wifi_dialogs.html").read_text()
    js = (PKG / "static/js/wifi.js").read_text()
    idx = (PKG / "templates/index.html").read_text()
    assert '{% include "partials/wifi_dialogs.html" %}' in idx and "static/js/wifi.js" in idx
    for needle in ("Choose a Wi-Fi network", "Scan again", "too weak",
                   "Type its name", "Show", "Sent to the aGate once. The bridge doesn't keep, log or show it.",
                   "Check before sending", "Another link takes over if this fails",
                   "Signal at least", "Waiting for its internet to move off 4G", "Try again",
                   "dialog_msg("):
        assert needle in html, needle
    # The progress dialog has one Close, at the bottom, as the command dialog (#847).
    prog = html[html.index('data-testid="wifi-progress-dialog"'):]
    assert prog.count("closeProgress()\"") == 2      # the backdrop and the one button
    assert prog.index("Try again") < prog.index("'Hide' : 'Close'")
    # Connect stays off until the check passes; the result never goes to a toast.
    assert ':disabled="!$store.wifi.canConnect"' in html
    assert "toast(" not in js
    # The password lives only in the open dialog: never stored in the browser.
    assert "localStorage" not in js and "sessionStorage" not in js
    # Never resent by itself: following an attempt only reads.
    follow = js[js.index("async _follow()"):]
    follow = follow[:follow.index("\n    },")]
    assert "_post(" not in follow and "POST" not in follow
    # A typed password is cleared as soon as it is sent.
    conn = js[js.index("    connect() {"):]
    assert conn.index("this.pw = ''") < conn.index("this._post(")


def test_troubleshoot_shows_the_route_and_choose():
    html = (PKG / "templates/partials/troubleshoot.html").read_text()
    for needle in ("Route", "Your LAN (Direct Connect)", "FranklinWH cloud",
                   "Choose another network…",
                   "When the aGate isn't on your LAN, this uses the FranklinWH cloud, as today."):
        assert needle in html, needle


def test_no_2_4_ghz_only_claim():
    """Owner, 2026-12-12: the aGate joins 5 GHz networks; the official app lists them and a
    5 GHz join went through. FranklinWH's documents conflict on this (franklinwh-cloud #53).
    The UI and the guide must not say the aGate joins 2.4 GHz only."""
    import re
    root = PKG.parents[1]
    files = [*PKG.glob("templates/**/*.html"), *PKG.glob("static/js/*.js"),
             *(root / "docs/guide").glob("*.md")]
    bad = re.compile(r"2\.4\s*GHz[^.\n]{0,40}only|only[^.\n]{0,20}2\.4\s*GHz|5\s*GHz-only", re.I)
    hits = [f"{f.name}: {m.group(0)}" for f in files for m in bad.finditer(f.read_text())]
    assert hits == []
