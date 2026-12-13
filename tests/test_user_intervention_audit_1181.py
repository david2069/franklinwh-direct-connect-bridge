"""#1181 part A: a person stepping in on the battery is recorded, and every dispatch end
says how it ended.

- Scheduler Stop writes exactly one Audit trail entry (ok, failed, or nothing to stop).
- Deleting a schedule while its force runs writes one; deleting an idle one writes none.
- The web UI's Battery command (Force and Release, the top bar's Release included) writes
  one, with who sent it.
- The dispatch-end History line and notification say how it ended ("stopped by admin from
  the Scheduler", "ran to the end (…)", "released from Home Assistant"); nothing extra
  when another controller ended it.
- The dispatch-start line in percent mode says the percentage and the watts sent.
"""
import time

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import app as app_module
from franklinwh_direct_connect_bridge import battery_control as bc
from franklinwh_direct_connect_bridge import db, state, vpp_monitor
from franklinwh_direct_connect_bridge.db import MetricsStore

FORCE = {"kind": "force", "direction": "discharge", "unit": "pct", "power": 50}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(bc, "_watch", lambda *a, **k: None)
    bc._clear_active()
    getattr(bc, "_ended", {}).clear()
    yield
    bc._clear_active()
    getattr(bc, "_ended", {}).clear()


@pytest.fixture
def st(tmp_path, monkeypatch):
    s = MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(db, "get_store", lambda _s: s)
    return s


def _schedule_with_force(st, sid="b"):
    st.create_schedule(sid=sid, name="Evening", spec={"gateway_id": "gw-b", "fire_at": "14:00",
                                                     "duration_min": 60, "action": dict(FORCE)})
    st.record_dispatch(schedule_id=sid, name="Evening", gateway_id="gw-b", host="10.0.0.2",
                       direction="discharge", watts=-50, power_mode="pct", target_soc=0,
                       window_start_ts=1, window_end_ts=None)


def _audit_rows(st, action):
    return [r for r in st.control_log(limit=50) if r["action"] == action]


def _execute_ok(calls):
    return lambda cmd, **kw: (calls.append((cmd, kw)), {"ok": True, "result": "released",
                                                       "active": "Not Active"})[1]


# -- Scheduler Stop ------------------------------------------------------------------------
def test_stop_writes_one_audit_entry_and_says_who(st, monkeypatch):
    calls = []
    monkeypatch.setattr(bc, "execute", _execute_ok(calls))
    _schedule_with_force(st)
    out = TestClient(app_module.create_app()).post("/api/schedules/b/stop").json()
    assert out["stopped"] is True
    rows = _audit_rows(st, "schedule_stop")
    assert len(rows) == 1
    assert rows[0]["ok"] in (1, True) and "'Evening' stopped" in rows[0]["detail"]
    assert rows[0]["gateway_id"] == "gw-b"
    assert calls[0][1]["ended_by"].startswith("stopped ") and \
        calls[0][1]["ended_by"].endswith("from the Scheduler")


def test_a_failed_stop_writes_one_failed_entry(st, monkeypatch):
    monkeypatch.setattr(bc, "execute", lambda cmd, **kw: {"ok": False, "result": "timed out"})
    _schedule_with_force(st)
    out = TestClient(app_module.create_app()).post("/api/schedules/b/stop").json()
    assert out["stopped"] is False
    rows = _audit_rows(st, "schedule_stop")
    assert len(rows) == 1 and rows[0]["ok"] in (0, False)
    assert "timed out" in rows[0]["result"]


def test_stop_with_nothing_running_is_recorded_as_such(st, monkeypatch):
    monkeypatch.setattr(bc, "execute", lambda *a, **k: pytest.fail("nothing to release"))
    st.create_schedule(sid="b", name="Evening", spec={"gateway_id": "gw-b", "fire_at": "14:00",
                                                     "duration_min": 60, "action": dict(FORCE)})
    TestClient(app_module.create_app()).post("/api/schedules/b/stop")
    rows = _audit_rows(st, "schedule_stop")
    assert len(rows) == 1 and "no active dispatch" in rows[0]["result"]


# -- Delete --------------------------------------------------------------------------------
def test_delete_with_a_running_force_is_audited(st, monkeypatch):
    calls = []
    monkeypatch.setattr(bc, "execute", _execute_ok(calls))
    _schedule_with_force(st)
    TestClient(app_module.create_app()).delete("/api/schedules/b")
    rows = _audit_rows(st, "schedule_delete")
    assert len(rows) == 1 and "running force released" in rows[0]["detail"]
    assert "deleted" in calls[0][1]["ended_by"]


def test_delete_of_an_idle_schedule_is_not_a_battery_write(st, monkeypatch):
    st.create_schedule(sid="b", name="Evening", spec={"gateway_id": "gw-b", "fire_at": "14:00",
                                                     "duration_min": 60, "action": dict(FORCE)})
    TestClient(app_module.create_app()).delete("/api/schedules/b")
    assert _audit_rows(st, "schedule_delete") == []


# -- the web UI's Battery command ----------------------------------------------------------
def test_ui_battery_command_is_audited_with_who(st, monkeypatch):
    state.reset_gateways()
    state.register_gateway("gw1", "192.0.2.10", "Home")
    state.set_default("gw1")
    from franklinwh_direct_connect_bridge import config
    monkeypatch.setattr(config.get_settings(), "allow_writes", True, raising=False)
    monkeypatch.setattr(config.get_settings(), "read_only", False, raising=False)
    seen = []
    monkeypatch.setattr(bc, "run_command", lambda value, **kw: (seen.append((value, kw)), {
        "ok": True, "result": "released", "active": "Not Active"})[1])
    c = TestClient(app_module.create_app())
    r = c.post("/api/battery/command?gateway=gw1", json={"slug": "battery_command", "value": "Release"})
    if r.status_code != 200:
        pytest.fail(f"{r.status_code} {r.text}")
    rows = _audit_rows(st, "battery_command")
    assert len(rows) == 1 and rows[0]["detail"].startswith("Release ")
    assert seen[0][1]["ended_by"].endswith("(Battery)")
    # a dry run is not a write: no entry
    c.post("/api/battery/command?gateway=gw1&dry=1", json={"slug": "battery_command", "value": "Release"})
    assert len(_audit_rows(st, "battery_command")) == 1
    state.reset_gateways()


# -- how it ended --------------------------------------------------------------------------
def test_ended_how_is_read_once_and_only_while_recent():
    bc.note_end("10.0.0.2", "stopped by admin from the Scheduler")
    assert bc.ended_how("10.0.0.2") == "stopped by admin from the Scheduler"
    assert bc.ended_how("10.0.0.2") is None                 # once
    bc.note_end("10.0.0.2", "old")
    assert bc.ended_how("10.0.0.2", now=time.time() + bc.ENDED_NOTE_S + 1) is None


def test_the_watchdog_says_ran_to_the_end_or_why(monkeypatch):
    monkeypatch.setattr(bc, "_connect", lambda host: (type("C", (), {
        "reset_control_state": lambda self: None})(), None))
    monkeypatch.setattr(bc, "_close", lambda c: None)
    bc._release_now("10.0.0.2", 1.0, "duration 600s reached")
    assert bc.ended_how("10.0.0.2") == "ran to the end (duration 600s reached)"
    bc._release_now("10.0.0.2", 1.0, "target reached (SoC 20% ≤ 20%)")
    assert bc.ended_how("10.0.0.2") == "released by the watchdog: target reached (SoC 20% ≤ 20%)"


def _vpp_end(monkeypatch, store, host="10.0.0.2"):
    fired = []
    from franklinwh_direct_connect_bridge import notify_engine
    monkeypatch.setattr(notify_engine, "fire", lambda st_, ev, **kw: fired.append((ev, kw)))
    vpp_monitor._last.pop(host, None)
    vpp_monitor.check(host, store, snapshot={"vpp": False, "soc": 50}, label="Home")
    vpp_monitor.check(host, store, snapshot={"vpp": True, "soc": 50}, label="Home")
    vpp_monitor.check(host, store, snapshot={"vpp": False, "soc": 49}, label="Home")
    return [kw for ev, kw in fired if ev == "dispatch_end"]


def test_dispatch_end_notification_says_who_stopped_it(st, monkeypatch):
    bc.note_end("10.0.0.2", "stopped by admin from the Scheduler")
    ends = _vpp_end(monkeypatch, st)
    assert ends and ends[-1]["how"] == ", stopped by admin from the Scheduler"
    from franklinwh_direct_connect_bridge import actionable
    msg = actionable.templates().render("dispatch_end", **ends[-1])[1]
    assert "battery dispatch ended" in msg and "stopped by admin from the Scheduler" in msg


def test_dispatch_end_by_another_controller_says_nothing_extra(st, monkeypatch):
    ends = _vpp_end(monkeypatch, st)
    assert ends and ends[-1]["how"] == ""


# -- the dispatch-start line ---------------------------------------------------------------
class _FakeModbus:
    def send_command(self, cmd, dry_run=False): return True, "sent"
    def read_control_status(self): return {"wset_enabled": False}


def test_dispatch_start_in_percent_mode_says_percent_and_watts(monkeypatch):
    events = []
    monkeypatch.setattr(bc, "_connect", lambda host: (_FakeModbus(), lambda **kw: kw))
    monkeypatch.setattr(bc, "_close", lambda c: None)
    monkeypatch.setattr(bc, "_ratings", lambda c: (5000, 5000))
    monkeypatch.setattr(bc, "_arm_watchdog", lambda *a, **k: None)
    monkeypatch.setattr(bc, "_ENABLED", True)
    monkeypatch.setattr(bc, "available", lambda host=None: (True, ""))
    monkeypatch.setattr(bc, "_gate", lambda host=None: (True, ""))
    out = bc.execute("Force Discharge", host="10.0.0.2", power_pct=100, power_mode="pct",
                     on_event=lambda s, d: events.append((s, d)))
    assert out.get("ok"), out
    start = [d for s, d in events if s == "dispatch-start"][0]
    assert start.startswith("Force Discharge — 5000 W (100 % of the 5000 W rating)")
    assert "power_mode=" not in start
