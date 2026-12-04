"""#1024 Phase 1: pause the Modbus client (this bridge) with an expiry, and resume it.

While paused nothing opens the Modbus TCP Server (aGate :502): ``available()`` says why,
and ``_connect`` is never reached. The pause ends by itself at its time (an injectable
clock here; no real sleeps), survives a restart, is refused while a force is running
(unless Release and pause), and scheduler forces that come due are recorded as missed.
"""
import datetime as dt

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import app as app_module
from franklinwh_direct_connect_bridge import battery_control as bc
from franklinwh_direct_connect_bridge import db, state
from franklinwh_direct_connect_bridge import scheduler as sch
from franklinwh_direct_connect_bridge.db import MetricsStore

T0 = 1_800_000_000.0          # a fixed "now" for the injectable clock


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    bc.set_clock(c)
    bc.reset_pauses()
    yield c
    bc.set_clock(None)
    bc.reset_pauses()


@pytest.fixture
def gws():
    state.reset_gateways()
    state.register_gateway("gw-a", "192.0.2.10", "Home")
    state.register_gateway("gw-b", "192.0.2.20", "Shed")
    was = bc.is_enabled()
    bc.set_enabled(True)
    yield
    bc.set_enabled(was)
    state.reset_gateways()


@pytest.fixture
def no_connect(monkeypatch):
    """Every call that would open :502 is recorded here, and fails the test."""
    calls = []

    def _spy(host):
        calls.append(host)
        raise AssertionError(f"_connect({host!r}) called while paused")
    monkeypatch.setattr(bc, "_connect", _spy)
    monkeypatch.setattr(bc, "_lib", lambda: (object, object))
    return calls


# ── battery_control: the gate ──────────────────────────────────────────────────
def test_paused_means_not_available_with_the_time_and_reason(clock, gws):
    bc.pause(until=T0 + 1800, reason="live test", by="owner")
    ok, why = bc.available()
    assert ok is False
    assert "paused until " in why and "(live test)" in why
    hhmm = bc.hhmm(T0 + 1800, "192.0.2.10")
    assert f"paused until {hhmm} (live test)" in why
    assert bc.client_state()["state"] == "paused"


def test_nothing_opens_502_while_paused(clock, gws, no_connect):
    bc.pause(until=T0 + 900, reason="test")
    host = "192.0.2.10"
    assert bc.capability(host)["ready"] is False
    assert bc.status(host)["available"] is False
    assert bc.cached_ratings(host) == (None, None)
    assert bc.execute("Force Charge", host=host, power_pct=50)["ok"] is False
    assert bc.execute("Release", host=host)["ok"] is False
    assert no_connect == []


def test_connect_itself_refuses_while_paused(clock, gws, monkeypatch):
    """The last line: even a caller that skips available() never builds a controller."""
    built = []
    monkeypatch.setattr(bc, "_lib", lambda: (lambda *a, **k: built.append(a), object))
    bc.pause(until=T0 + 900)
    with pytest.raises(bc.PausedError):
        bc._connect("192.0.2.10")
    assert built == []


def test_the_pause_ends_by_itself_at_its_time(clock, gws):
    ended = []
    bc.set_pause_sink(lambda scope, rec: ended.append((scope, rec["reason"])))
    try:
        bc.pause(until=T0 + 900, reason="window")
        clock.t = T0 + 899
        assert bc.available()[0] is False
        clock.t = T0 + 900
        assert bc.available()[0] is True
        assert bc.client_state()["state"] == "on"
        assert ended == [(bc.ALL, "window")]
        bc.available()                                  # reported once only
        assert len(ended) == 1
    finally:
        bc.set_pause_sink(None)


def test_a_gateway_pause_covers_only_that_gateway(clock, gws):
    bc.pause(until=T0 + 900, reason="aGate A test", gateway="gw-a")
    assert bc.available("192.0.2.10")[0] is False
    assert bc.available("192.0.2.20")[0] is True
    assert bc.client_state("gw-a")["state"] == "paused"
    assert bc.client_state("gw-b")["state"] == "on"
    assert bc.client_state()["state"] == "on"           # all gateways: not paused


def test_off_wins_over_paused(clock, gws):
    bc.pause(until=T0 + 900)
    bc.set_enabled(False)
    try:
        assert bc.client_state()["state"] == "off"
    finally:
        bc.set_enabled(True)


def test_pauses_are_stored_and_reloaded(clock, gws, tmp_path):
    st = MetricsStore(str(tmp_path / "m.db"))
    bc.pause(until=T0 + 900, reason="all", by="owner")
    bc.pause(until=T0 + 600, reason="one", by="owner", gateway="gw-b")
    bc.save_pauses(st)
    assert float(st.get_config("modbus_pause_until")) == T0 + 900
    assert st.get_config("modbus_pause_reason") == "all"
    assert st.get_config("modbus_pause_by") == "owner"
    bc.reset_pauses()
    bc.load_pauses(st)
    assert bc.client_state()["state"] == "paused"
    assert bc.pauses()["gw-b"]["reason"] == "one"
    # an expired one is dropped on load
    bc.reset_pauses()
    clock.t = T0 + 901
    bc.load_pauses(st)
    assert bc.client_state()["state"] == "on"


# ── the API ────────────────────────────────────────────────────────────────────
@pytest.fixture
def api(tmp_path, monkeypatch, clock, gws):
    st = MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(db, "get_store", lambda *a, **k: st)
    return TestClient(app_module.create_app()), st


def test_get_has_the_shared_shape(api):
    c, _ = api
    d = c.get("/api/modbus/client").json()
    assert {"state", "until", "reason", "by"} <= set(d)
    assert d["state"] == "on" and d["until"] is None


def test_pause_for_minutes_then_resume(api):
    c, st = api
    d = c.post("/api/modbus/client/pause", json={"minutes": 30, "reason": "live test"}).json()
    assert d["state"] == "paused" and d["until"] == T0 + 1800 and d["reason"] == "live test"
    assert c.get("/api/modbus/client").json()["state"] == "paused"
    assert float(st.get_config("modbus_pause_until")) == T0 + 1800
    assert bc.available()[0] is False
    d = c.post("/api/modbus/client/resume").json()
    assert d["state"] == "on"
    assert bc.available()[0] is True
    assert (st.get_config("modbus_pause_until") or "") == ""
    acts = [e["action"] for e in c.get("/api/control-log").json()["events"]]
    assert "modbus_client_pause" in acts and "modbus_client_resume" in acts


def test_pause_until_a_time_on_the_gateway_clock(api):
    c, _ = api
    when = dt.datetime.fromtimestamp(T0 + 2 * 3600, bc.site_tz("192.0.2.10"))
    d = c.post("/api/modbus/client/pause", json={"until": when.strftime("%H:%M")}).json()
    assert d["state"] == "paused"
    assert abs(d["until"] - (T0 + 2 * 3600)) < 60


def test_pause_needs_a_time(api):
    c, _ = api
    assert c.post("/api/modbus/client/pause", json={"reason": "x"}).status_code == 422
    assert c.post("/api/modbus/client/pause", json={"minutes": 0}).status_code == 422
    assert c.post("/api/modbus/client/pause", json={"minutes": 5000}).status_code == 422


def test_pause_refused_while_off(api):
    c, _ = api
    bc.set_enabled(False)
    try:
        r = c.post("/api/modbus/client/pause", json={"minutes": 15})
        assert r.status_code == 409
    finally:
        bc.set_enabled(True)


def test_pause_refused_while_a_force_is_running(api, monkeypatch):
    c, _ = api
    monkeypatch.setattr(bc, "held_hosts", lambda: ["192.0.2.10"])
    monkeypatch.setattr(bc, "current", lambda h=None: {"active": "Force Charge"})
    r = c.post("/api/modbus/client/pause", json={"minutes": 15})
    assert r.status_code == 409
    d = r.json()
    assert d["detail"] == "A force is running on Home: Release it first"
    assert d["forces"][0]["gateway_id"] == "gw-a"
    assert bc.client_state()["state"] == "on"


def test_release_and_pause(api, monkeypatch):
    c, _ = api
    held = ["192.0.2.10"]
    monkeypatch.setattr(bc, "held_hosts", lambda: list(held))
    monkeypatch.setattr(bc, "current", lambda h=None: {"active": "Force Charge" if held else "Not Active"})
    sent = []

    def _execute(cmd, **k):
        sent.append((cmd, k.get("host")))
        held.clear()
        return {"ok": True, "confirmed": True, "result": "released", "active": "Not Active"}
    monkeypatch.setattr(bc, "execute", _execute)
    d = c.post("/api/modbus/client/pause",
               json={"minutes": 15, "reason": "test", "release_force": True}).json()
    assert sent == [("Release", "192.0.2.10")]
    assert d["state"] == "paused"
    assert d["released"][0]["ok"] is True
    acts = [e["action"] for e in c.get("/api/control-log").json()["events"]]
    assert "release" in acts and "modbus_client_pause" in acts


def test_release_and_pause_stays_on_when_the_release_fails(api, monkeypatch):
    c, _ = api
    monkeypatch.setattr(bc, "held_hosts", lambda: ["192.0.2.10"])
    monkeypatch.setattr(bc, "current", lambda h=None: {"active": "Force Charge"})
    monkeypatch.setattr(bc, "execute", lambda cmd, **k: {"ok": False, "result": "timeout"})
    r = c.post("/api/modbus/client/pause", json={"minutes": 15, "release_force": True})
    assert r.status_code == 409
    assert "timeout" in r.json()["detail"]
    assert bc.client_state()["state"] == "on"


def test_per_gateway_routes(api, monkeypatch):
    c, _ = api
    d = c.post("/api/gateways/gw-b/modbus/client/pause", json={"minutes": 15}).json()
    assert d["state"] == "paused"
    assert c.get("/api/gateways/gw-b/modbus/client").json()["state"] == "paused"
    assert c.get("/api/gateways/gw-a/modbus/client").json()["state"] == "on"
    assert bc.available("192.0.2.20")[0] is False and bc.available("192.0.2.10")[0] is True
    # a force on the OTHER gateway does not block this one's pause
    monkeypatch.setattr(bc, "held_hosts", lambda: ["192.0.2.20"])
    monkeypatch.setattr(bc, "current", lambda h=None: {"active": "Force Charge"})
    assert c.post("/api/gateways/gw-a/modbus/client/pause", json={"minutes": 15}).status_code == 200
    monkeypatch.setattr(bc, "held_hosts", lambda: [])
    assert c.post("/api/gateways/gw-b/modbus/client/resume").json()["state"] == "on"
    assert c.post("/api/gateways/nope/modbus/client/pause", json={"minutes": 5}).status_code == 404


def test_all_gateways_resume_clears_every_pause(api):
    c, _ = api
    c.post("/api/gateways/gw-b/modbus/client/pause", json={"minutes": 15})
    c.post("/api/modbus/client/pause", json={"minutes": 15})
    c.post("/api/modbus/client/resume")
    assert bc.client_state()["state"] == "on" and bc.client_state("gw-b")["state"] == "on"


def test_a_restart_stays_paused(tmp_path, monkeypatch, clock, gws):
    st = MetricsStore(str(tmp_path / "m.db"))
    st.set_config("modbus_enabled", "1")
    st.set_config("modbus_pause_until", str(T0 + 900))
    st.set_config("modbus_pause_reason", "live test")
    st.set_config("modbus_pause_by", "owner")
    monkeypatch.setattr(db, "get_store", lambda *a, **k: st)
    from franklinwh_direct_connect_bridge import supervisor

    async def _noop(*a, **k):
        return None
    monkeypatch.setattr(supervisor, "start_poller", _noop)
    monkeypatch.setattr(supervisor, "stop_poller", _noop)
    with TestClient(app_module.create_app()) as c:
        d = c.get("/api/modbus/client").json()
    assert d["state"] == "paused" and d["reason"] == "live test" and d["by"] == "owner"


# ── the scheduler ──────────────────────────────────────────────────────────────
NOW = dt.datetime(2026, 10, 21, 12, 5)


@pytest.fixture
def sched(tmp_path, clock, gws):
    s = MetricsStore(str(tmp_path / "s.db"))
    s.create_schedule(sid="f1", name="noon charge", spec={
        "fire_at": "12:00", "duration_min": 60, "gateway_id": "gw-a",
        "action": {"kind": "force", "direction": "charge", "unit": "pct", "power": 50}})
    for d in (sch._window_inside, sch._window_key, sch._gated_day, sch._dwell_since):
        d.clear()
    return s


def _tick(st, monkeypatch, now=NOW):
    ran = []
    monkeypatch.setattr(sch, "run_action", lambda a, **k: ran.append(a) or "force charge: ok")
    sch.tick(settings=None, client=None, store=st, state={"soc": 50}, host="192.0.2.10",
             gateway_id="gw-a", now=now, modbus_host="")
    return ran


def test_a_force_due_while_paused_is_missed_not_retried(sched, monkeypatch):
    bc.pause(until=T0 + 900, reason="live test")
    assert _tick(sched, monkeypatch) == []
    occ = sched.occurrences_for("f1")[0]
    assert occ["status"] == "missed"
    assert "Modbus client paused" in occ["reason"]
    # resume: no catch-up burst for the missed run
    bc.resume()
    assert _tick(sched, monkeypatch, NOW + dt.timedelta(minutes=1)) == []
    assert sched.occurrences_for("f1")[0]["status"] == "missed"


def test_a_force_runs_when_not_paused(sched, monkeypatch):
    assert len(_tick(sched, monkeypatch)) == 1


def test_another_gateways_pause_does_not_skip_this_one(sched, monkeypatch):
    bc.pause(until=T0 + 900, gateway="gw-b")
    assert len(_tick(sched, monkeypatch)) == 1
