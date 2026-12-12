"""#1183 (owner, 2026-12-12): after a Wi-Fi change the Network tab kept showing the probe
from before it ("the internet past it isn't reachable", "probed just now") for minutes,
while the aGate was back on the internet. Nothing told the tab its results were out of date.

Now the bridge notes each network change (a Wi-Fi change it sent, a read finding a
different link or cloud state, the aGate stopping or starting to answer) and serves it with
the link history the tab polls; the probe carries its own time; the tab re-probes after a
newer change, every 2 minutes while on screen, and marks old results out of date.
"""
import pathlib
import time

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import alerts, client, config, net_changes, state, troubleshoot
from franklinwh_direct_connect_bridge import app as app_module

PKG = pathlib.Path(app_module.__file__).parent


def _reads(net_type, aws=1):
    return {"connectivity": {"wifiConnectRouterStatus": 1 if net_type == 3 else 0,
                             "4GConnectBSStatus": 1 if net_type == 4 else 0,
                             "routerStatus": 1, "netStatus": 1, "awsStatus": aws},
            "interfaces_raw": {"result": {"commSetPara": {
                "currentNetType": net_type, "awsStatus": aws, "netStatus": 1,
                "routerStatus": 1, "wifiStaticIP": "0.0.0.0"}}},
            "switches": {"result": {"wifiNetSwitch": 1, "4GNetSwitch": 1}},
            "cloud": None}


def _state(net_type, aws=1):
    return troubleshoot.net_state_from_reads(_reads(net_type, aws))


@pytest.fixture
def gw(monkeypatch):
    state.reset_gateways()
    alerts.reset()
    troubleshoot.reset()
    troubleshoot.set_4g_settings({})
    net_changes.reset()
    monkeypatch.setattr(troubleshoot, "gateway_name", lambda gid: "House", raising=False)
    g = state.register_gateway("gw-a", "10.0.0.1", "A")
    yield g
    net_changes.reset()
    alerts.reset()
    troubleshoot.reset()
    state.reset_gateways()


# ── the changes ────────────────────────────────────────────────────────────────

def test_the_first_read_is_not_a_change(gw):
    troubleshoot.note_local_network(gw.id, True, _state(3))
    assert net_changes.last(gw.id) is None


def test_the_same_link_again_is_not_a_change(gw):
    troubleshoot.note_local_network(gw.id, True, _state(3))
    troubleshoot.note_local_network(gw.id, True, _state(3))
    assert net_changes.last(gw.id) is None


def test_a_read_on_a_different_link_is_a_change(gw):
    troubleshoot.note_local_network(gw.id, True, _state(4), now=100.0)
    troubleshoot.note_local_network(gw.id, True, _state(3), now=200.0)
    got = net_changes.last(gw.id)
    assert got == {"ts": 200.0, "reason": "the link changed from 4G to Wi-Fi"}


def test_the_agate_cloud_link_coming_back_is_a_change(gw):
    troubleshoot.note_local_network(gw.id, True, _state(3, aws=0))
    troubleshoot.note_local_network(gw.id, True, _state(3, aws=1))
    assert "cloud link changed to connected" in net_changes.last(gw.id)["reason"]


def test_a_read_with_the_lan_down_notes_nothing(gw):
    troubleshoot.note_local_network(gw.id, True, _state(4))
    troubleshoot.note_local_network(gw.id, False, _state(3))
    assert net_changes.last(gw.id) is None


def test_one_gateway_does_not_mark_another(gw):
    troubleshoot.note_local_network("gw-a", True, _state(4))
    troubleshoot.note_local_network("gw-b", True, _state(3))
    assert net_changes.last("gw-a") is None and net_changes.last("gw-b") is None


@pytest.mark.parametrize("ok", [True, False])
def test_a_wifi_change_from_this_bridge_is_a_change(gw, monkeypatch, ok):
    monkeypatch.setattr(troubleshoot, "schedule_confirm_read", lambda gid, delay_s=None: None)
    res = ({"preflight": {"passed": True}, "write_ack": {"result": 0},
            "verification": {"state": "connected", "elapsed_s": 40.0}} if ok else
           {"preflight": {"passed": False, "reasons": ["weak"]}})
    assert troubleshoot.start(gw.id, lambda: res, route="lan")
    for _ in range(300):
        if troubleshoot.job(gw.id)["state"] == "done":
            break
        time.sleep(0.01)
    assert net_changes.last(gw.id)["reason"].startswith("a Wi-Fi change")


def test_the_poller_notes_the_agate_stopping_and_starting_to_answer():
    # The poller's transitions are deep in its loop; both must note a change.
    src = (PKG / "poller.py").read_text()
    down = src.index('"[%s] Link down after %d consecutive failed probes: %s"')
    up = src.index('"[%s] Link recovered after %s"')
    assert 'net_changes.note(gw.id, "the aGate stopped answering")' in src[down:down + 400]
    assert "net_changes.note(gw.id, \"the aGate answered again after \"" in src[up:up + 400]


# ── served to the tab ──────────────────────────────────────────────────────────

@pytest.fixture
def api(gw, monkeypatch):
    monkeypatch.setattr(config, "_settings", config.get_settings())
    yield TestClient(app_module.create_app())


def _bundle(net_type):
    return {"host": "10.0.0.1", "reachability": {"host": "10.0.0.1", "ping": True,
                                                 "sendmqtt_9000": True, "latency_ms": 5.0,
                                                 "modbus_502": None, "modbus_502_at": None},
            **_reads(net_type)}


def test_the_probe_carries_its_time_after_its_own_read(api, gw, monkeypatch):
    troubleshoot.note_local_network(gw.id, True, _state(4))
    monkeypatch.setattr(client, "network_bundle", lambda s, host=None: _bundle(3))
    t0 = time.time()
    net = api.get("/api/network?gateway=gw-a").json()
    changed = net_changes.last(gw.id)             # the probe's own read found the change
    assert changed is not None
    assert net["probe_ts"] >= changed["ts"] >= t0  # so these results are not stale


def test_the_link_history_serves_the_last_change(api, gw):
    assert api.get("/api/health/link?gateway=gw-a").json()["network_changed"] is None
    net_changes.note(gw.id, "the aGate answered again after 2m", now=123.0)
    got = api.get("/api/health/link?gateway=gw-a").json()["network_changed"]
    assert got == {"ts": 123.0, "reason": "the aGate answered again after 2m"}


# ── the tab ────────────────────────────────────────────────────────────────────

JS = (PKG / "static/js/network_tab.js").read_text()
HTML = (PKG / "templates/tabs/network.html").read_text()


def test_the_age_moves_on_by_itself():
    # ranText used Date.now(), which Alpine never re-renders: "probed just now" for ever.
    body = JS[JS.index("ranText() {"):JS.index("ranText() {") + 600]
    assert "this.now - this.ranAt" in body and "Date.now()" not in body
    assert "this.now = Date.now()" in JS


def test_the_tab_probes_again_by_itself():
    assert "const AUTO_PROBE_MS = 120000;" in JS
    assert "this.now - this.ranAt >= AUTO_PROBE_MS) this.load()" in JS
    assert "visibilitychange" in JS
    assert "setTimeout(() => { if (this._onScreen()) this.load(); }, AFTER_CHANGE_MS)" in JS


def test_a_newer_change_probes_again_once():
    body = JS[JS.index("async loadLink()"):JS.index("async loadLink()") + 900]
    assert "this._newerChange()" in body and "this._probedFor !== c.ts" in body
    assert "c.ts > at" in JS


def test_old_results_are_marked_and_lose_their_colours():
    assert 'data-testid="network-stale" x-text="staleText()"' in HTML
    assert ":style=\"staleText() ? 'filter:grayscale(1)' : ''\"" in HTML
    assert "const STALE_AFTER_MIN = 5;" in JS
