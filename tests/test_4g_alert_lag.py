"""The 4G alerts stayed open up to ~12 min after the aGate was back on Wi-Fi (owner,
2026-12-05): the AGATE_ON_4G / AGATE_STILL_ON_4G facts came only from the poller's
10-minute network read. Now a fresh reading of 1118 currentNetType feeds the same facts at
once: the Network tab's probe, and one read shortly after a reconnect reports connected.
The write's own success never changes a fact; the resolve_s hold stays; the transport is
never taken from awsStatus / netStatus / routerStatus."""
import time

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import alerts, client, db, state, troubleshoot
from franklinwh_direct_connect_bridge import app as app_module
from franklinwh_direct_connect_bridge import config

#: The real scheduler, taken at import: conftest replaces it for every test.
REAL_SCHEDULE = troubleshoot.schedule_confirm_read


def _reads(net_type, *, flags_on=True):
    """One session's network reads. The status flags say the opposite of currentNetType
    when ``flags_on`` is False, to prove they are not used for the transport."""
    on = 1 if flags_on else 0
    return {"connectivity": {"wifiConnectRouterStatus": 1 if net_type == 3 else 0,
                             "4GConnectBSStatus": 1 if net_type == 4 else 0,
                             "routerStatus": on, "netStatus": on, "awsStatus": on},
            "interfaces_raw": {"result": {"commSetPara": {
                "currentNetType": net_type, "awsStatus": on, "netStatus": on,
                "routerStatus": on, "wifiStaticIP": "0.0.0.0"}}},
            "switches": {"result": {"wifiNetSwitch": 1, "4GNetSwitch": 1}},
            "cloud": None}


@pytest.fixture
def gw(monkeypatch):
    state.reset_gateways()
    alerts.reset()
    troubleshoot.reset()
    troubleshoot.set_4g_settings({})
    monkeypatch.setattr(troubleshoot, "gateway_name", lambda gid: "House", raising=False)
    g = state.register_gateway("gw-a", "10.0.0.1", "A")
    yield g
    alerts.reset()
    troubleshoot.reset()
    state.reset_gateways()


def _on_4g(g, now):
    troubleshoot.note_local_network(g.id, True, troubleshoot.net_state_from_reads(_reads(4)),
                                    now=now)
    assert alerts.facts()[(g.id, "AGATE_ON_4G")]["bad"] is True


def _connected():
    return {"preflight": {"passed": True}, "write_ack": {"result": 0},
            "verification": {"state": "connected", "elapsed_s": 40.0}}


def _wait_done(gid):
    for _ in range(300):
        if troubleshoot.job(gid)["state"] == "done":
            return troubleshoot.job(gid)["result"]
        time.sleep(0.01)
    raise AssertionError("the reconnect never finished")


# ── 1. a reconnect: one confirming read, the facts from it, no 10-minute wait ──
def test_a_reconnect_clears_the_facts_from_the_confirming_read(gw, monkeypatch):
    _on_4g(gw, now=time.time() - 40 * 60)
    troubleshoot.note_local_network(gw.id, True, troubleshoot.net_state_from_reads(_reads(4)))
    assert alerts.facts()[(gw.id, "AGATE_STILL_ON_4G")]["bad"] is True
    gw.last_state = {"soc": 50, "net_cloud_via": "4G"}
    assert troubleshoot.on_4g_since(gw.id) is not None
    scheduled = []
    monkeypatch.setattr(troubleshoot, "schedule_confirm_read",
                        lambda gid, delay_s=None: scheduled.append(gid))
    reads = []
    monkeypatch.setattr(client, "network_light",
                        lambda s, host=None: reads.append(host) or _reads(3))
    assert troubleshoot.start(gw.id, _connected, route="lan")
    assert _wait_done(gw.id)["ok"] is True
    # The write's success alone changes nothing: the read comes later.
    assert scheduled == [gw.id] and reads == []
    assert alerts.facts()[(gw.id, "AGATE_ON_4G")]["bad"] is True
    assert troubleshoot.confirm_read(gw.id) is True          # what the timer runs
    assert reads == ["10.0.0.1"]
    assert alerts.facts()[(gw.id, "AGATE_ON_4G")]["bad"] is False
    assert alerts.facts()[(gw.id, "AGATE_STILL_ON_4G")]["bad"] is False
    assert troubleshoot.on_4g_since(gw.id) is None           # Link history: no "On 4G since"
    assert gw.last_state["net_cloud_via"] == "WiFi" and gw.last_state["soc"] == 50
    assert gw.net_state["net_cloud_via"] == "WiFi" and gw.net_read_ts


def test_the_confirming_read_is_scheduled_shortly_after_a_connected_result(gw, monkeypatch):
    assert 30 <= troubleshoot.CONFIRM_READ_S <= 60
    timers = []

    class _T:
        def __init__(self, delay, fn, args=()):
            timers.append((delay, fn, args)); self.daemon = False
        def start(self): pass

    monkeypatch.setattr(troubleshoot.threading, "Timer", _T)
    t = REAL_SCHEDULE(gw.id)
    assert timers == [(troubleshoot.CONFIRM_READ_S, troubleshoot.confirm_read, (gw.id,))]
    assert t.daemon is True


def test_a_failed_reconnect_schedules_no_read(gw, monkeypatch):
    scheduled = []
    monkeypatch.setattr(troubleshoot, "schedule_confirm_read",
                        lambda gid, delay_s=None: scheduled.append(gid))
    res = {**_connected(), "verification": {"state": "timeout", "elapsed_s": 180.0}}
    assert troubleshoot.start(gw.id, lambda: res)
    assert _wait_done(gw.id)["ok"] is False
    assert scheduled == []


def test_the_confirming_read_still_on_4g_keeps_the_facts(gw, monkeypatch):
    _on_4g(gw, now=1000.0)
    monkeypatch.setattr(client, "network_light", lambda s, host=None: _reads(4))
    assert troubleshoot.confirm_read(gw.id) is True
    f = alerts.facts()[(gw.id, "AGATE_ON_4G")]
    assert f["bad"] is True and f["since"] == 1000.0         # the run is not restarted


def test_a_failed_confirming_read_leaves_the_facts(gw, monkeypatch):
    _on_4g(gw, now=1000.0)

    def boom(s, host=None):
        raise OSError("no answer")
    monkeypatch.setattr(client, "network_light", boom)
    assert troubleshoot.confirm_read(gw.id) is False
    assert alerts.facts()[(gw.id, "AGATE_ON_4G")]["bad"] is True


def test_never_a_confirming_read_for_a_mock(gw, monkeypatch):
    gw.is_mock = True
    monkeypatch.setattr(client, "network_light",
                        lambda s, host=None: (_ for _ in ()).throw(AssertionError("read")))
    assert troubleshoot.confirm_read(gw.id) is False


# ── 2. the resolve_s hold stays; its clock starts from the fresh reading ─────
def test_a_fresh_wifi_reading_resolves_after_the_hold(gw):
    store = db.get_store(config.get_settings())
    t0 = 10_000.0
    _on_4g(gw, now=t0)
    spec = alerts.CATALOGUE["AGATE_ON_4G"]
    assert spec["resolve_s"] == 120                          # unchanged
    opened = alerts.evaluate(store, now=t0 + spec["open_s"])
    assert [(x["code"], x["change"]) for x in opened] == [("AGATE_ON_4G", "opened")]
    t1 = t0 + 1500
    assert troubleshoot.note_fresh_network(
        gw, troubleshoot.net_state_from_reads(_reads(3)), now=t1) is True
    assert alerts.facts()[(gw.id, "AGATE_ON_4G")]["since"] == t1
    assert alerts.evaluate(store, now=t1 + spec["resolve_s"] - 1) == []
    done = alerts.evaluate(store, now=t1 + spec["resolve_s"])
    assert [(x["code"], x["change"]) for x in done] == [("AGATE_ON_4G", "resolved")]


def test_a_fresh_reading_still_on_4g_keeps_it_open(gw):
    store = db.get_store(config.get_settings())
    _on_4g(gw, now=10_000.0)
    alerts.evaluate(store, now=10_300.0)
    troubleshoot.note_fresh_network(gw, troubleshoot.net_state_from_reads(_reads(4)),
                                    now=11_000.0)
    assert alerts.facts()[(gw.id, "AGATE_ON_4G")] == {
        **alerts.facts()[(gw.id, "AGATE_ON_4G")], "bad": True, "since": 10_000.0}
    assert alerts.evaluate(store, now=12_000.0) == []


def test_nothing_read_notes_nothing(gw):
    _on_4g(gw, now=1.0)
    assert troubleshoot.note_fresh_network(gw, {}) is False
    assert alerts.facts()[(gw.id, "AGATE_ON_4G")]["bad"] is True


# ── 3. the Network tab's probe feeds the facts and the cached state ──────────
@pytest.fixture
def api(gw, monkeypatch):
    monkeypatch.setattr(config, "_settings", config.get_settings())
    yield TestClient(app_module.create_app())


def _bundle(net_type):
    return {"host": "10.0.0.1", "reachability": {"host": "10.0.0.1", "ping": True,
                                                 "sendmqtt_9000": True, "latency_ms": 5.0,
                                                 "modbus_502": None, "modbus_502_at": None},
            **_reads(net_type)}


def test_the_network_probe_showing_wifi_clears_the_fact(api, gw, monkeypatch):
    _on_4g(gw, now=time.time() - 30 * 60)
    gw.last_state = {"net_cloud_via": "4G"}
    monkeypatch.setattr(client, "network_bundle", lambda s, host=None: _bundle(3))
    r = api.get("/api/network?gateway=gw-a")
    assert r.status_code == 200
    assert alerts.facts()[(gw.id, "AGATE_ON_4G")]["bad"] is False
    assert gw.last_state["net_cloud_via"] == "WiFi" and gw.net_state["net_cloud_via"] == "WiFi"
    assert api.get("/api/network/4g?gateway=gw-a").json()["on_4g_since"] is None


def test_the_network_probe_still_on_4g_keeps_the_fact(api, gw, monkeypatch):
    since = time.time() - 30 * 60
    _on_4g(gw, now=since)
    monkeypatch.setattr(client, "network_bundle", lambda s, host=None: _bundle(4))
    assert api.get("/api/network?gateway=gw-a").status_code == 200
    f = alerts.facts()[(gw.id, "AGATE_ON_4G")]
    assert f["bad"] is True and f["since"] == since
    assert api.get("/api/network/4g?gateway=gw-a").json()["on_4g_since"] == since


def test_an_unanswered_probe_notes_nothing(api, gw, monkeypatch):
    _on_4g(gw, now=1.0)
    b = {**_bundle(3), "interfaces_raw": None}
    b["reachability"] = {**b["reachability"], "sendmqtt_9000": False}
    monkeypatch.setattr(client, "network_bundle", lambda s, host=None: b)
    assert api.get("/api/network?gateway=gw-a").status_code == 200
    assert alerts.facts()[(gw.id, "AGATE_ON_4G")]["bad"] is True


# ── 4. the transport only from currentNetType, never the status flags ────────
@pytest.mark.parametrize("flags_on", [True, False])
def test_the_4g_decision_ignores_aws_net_and_router_status(gw, flags_on):
    troubleshoot.note_local_network(
        gw.id, True, troubleshoot.net_state_from_reads(_reads(4, flags_on=flags_on)), now=1.0)
    assert alerts.facts()[(gw.id, "AGATE_ON_4G")]["bad"] is True
    troubleshoot.note_local_network(
        gw.id, True, troubleshoot.net_state_from_reads(_reads(3, flags_on=not flags_on)),
        now=2.0)
    assert alerts.facts()[(gw.id, "AGATE_ON_4G")]["bad"] is False


def test_the_status_flags_alone_never_decide_the_transport(gw):
    """No currentNetType: whatever awsStatus / netStatus / routerStatus say, no transport,
    so the last fact stands."""
    _on_4g(gw, now=1.0)
    r = _reads(3)
    del r["interfaces_raw"]["result"]["commSetPara"]["currentNetType"]
    ns = troubleshoot.net_state_from_reads(r)
    assert ns["net_cloud_via"] is None
    troubleshoot.note_local_network(gw.id, True, ns, now=2.0)
    assert alerts.facts()[(gw.id, "AGATE_ON_4G")]["bad"] is True
