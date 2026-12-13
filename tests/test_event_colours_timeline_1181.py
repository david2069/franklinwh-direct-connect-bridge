"""#1181 part B: one colour code for events, and Timeline marks.

Failure red, a person stepping in bold violet, resume green, routine rows unstyled: the
same rule (``$store.app.eventKind``) for the Audit trail, schedule History and the Bridge
log, from shared CSS classes. The Timeline marks where a window was stopped, paused or
failed, with who and when in the tooltip.
"""
import json
import re
from pathlib import Path

import pytest

from franklinwh_direct_connect_bridge import scheduler

PKG = Path(__file__).resolve().parents[1] / "src/franklinwh_direct_connect_bridge"
MIDNIGHT = 1_000_000.0


def _ev(status, mins, result="", sid="s1", gw="gw1"):
    return {"ts": MIDNIGHT + mins * 60, "schedule_id": sid, "name": "Evening",
            "status": status, "result": result, "gateway_id": gw}


# -- Timeline marks ------------------------------------------------------------------------
def test_marks_stop_pause_and_failure_with_who_and_when():
    rows = [_ev("stopped", 14 * 60 + 32, "dispatch released by admin: released"),
            _ev("paused", 15 * 60, "paused by admin — control released, run kept"),
            _ev("error", 16 * 60, "stop: release failed, the force may still be running: timed out"),
            _ev("fired", 13 * 60)]
    m = scheduler.timeline_marks(rows, MIDNIGHT, "gw1")["s1"]
    assert [(x["status"], x["kind"]) for x in m] == [("stopped", "user"), ("paused", "user"),
                                                     ("error", "fail")]
    assert m[0]["min"] == 14 * 60 + 32
    assert m[0]["text"] == "Stopped at 14:32: dispatch released by admin: released"


def test_no_mark_for_a_stop_with_nothing_running_or_before_today():
    rows = [_ev("stopped", 60, "no active dispatch to stop"),
            {**_ev("stopped", 0, "dispatch released by admin"), "ts": MIDNIGHT - 60}]
    assert scheduler.timeline_marks(rows, MIDNIGHT, "gw1") == {}


def test_marks_are_per_gateway_and_all_on_the_site_row():
    rows = [_ev("stopped", 60, "released by admin", gw="gw1"),
            _ev("stopped", 90, "released by admin", gw="gw2")]
    assert len(scheduler.timeline_marks(rows, MIDNIGHT, "gw1")["s1"]) == 1
    assert len(scheduler.timeline_marks(rows, MIDNIGHT, None)["s1"]) == 2


def test_timeline_template_draws_the_marks_with_a_tooltip():
    html = (PKG / "templates/tabs/scheduler.html").read_text()
    assert 'data-testid="timeline-mark"' in html and ':title="mk.text"' in html
    assert "seg.marks" in html


def test_timeline_api_carries_the_marks(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from franklinwh_direct_connect_bridge import app as app_module, db, state
    from franklinwh_direct_connect_bridge.db import MetricsStore
    st = MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(db, "get_store", lambda s: st)
    state.reset_gateways()
    state.register_gateway("gw1", "192.0.2.10", "Home")
    state.set_default("gw1")
    st.create_schedule(sid="s1", name="Evening", spec={
        "gateway_id": "gw1", "fire_at": "00:00", "duration_min": 1439,
        "action": {"kind": "force", "direction": "discharge", "unit": "pct", "power": 50}})
    st.log_schedule_event("s1", "Evening", "stopped", "dispatch released by admin: released")
    try:
        body = TestClient(app_module.create_app()).get("/api/schedules/timeline?gateway=gw1").json()
    finally:
        state.reset_gateways()
    segs = [s for s in body["lanes"][0]["segments"] if s["schedule_id"] == "s1"]
    assert segs and segs[0]["marks"] and segs[0]["marks"][0]["kind"] == "user"


# -- the classes ---------------------------------------------------------------------------
def test_the_classes_exist_in_the_css():
    css = (PKG / "static/css/design-system.css").read_text()
    for k in ("fail", "user", "resume"):
        assert f".ev-row.ev-{k}" in css and f".chip.ev-{k}" in css


def test_all_three_logs_use_the_shared_rule():
    logs = (PKG / "templates/tabs/logs.html").read_text()
    sched = (PKG / "templates/tabs/scheduler.html").read_text()
    js = (PKG / "static/js/logs_tab.js").read_text()
    assert "row.r.kind ? 'ev-row ev-' + row.r.kind" in logs            # Audit trail
    assert "$store.app.evRowClass({ level: r.e.level" in logs          # Bridge log
    assert "$store.app.evRowClass({ status: e.status" in sched          # History
    assert "app.eventKind({ action: e.action" in js and "kind: app.eventKind ?" in js


# -- eventKind, run in a browser engine ----------------------------------------------------
sync_api = pytest.importorskip("playwright.sync_api")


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


def _method(src: str, name: str) -> str:
    m = re.search(r"\n    " + name + r"\(e\) \{.*?\n    \},", src, re.S)
    assert m, name
    return m.group(0).strip().rstrip(",")


CASES = [
    # Audit trail
    ({"action": "schedule_stop", "ok": 1, "source": "ui"}, "user"),
    ({"action": "schedule_stop", "ok": 0, "source": "ui"}, "fail"),
    ({"action": "schedule_delete", "ok": 1, "source": "ui"}, "user"),
    ({"action": "schedule_pause", "ok": 1, "source": "ui"}, "user"),
    ({"action": "schedule_resume", "ok": 1, "source": "ui"}, "resume"),
    ({"action": "schedule_resume", "ok": 0, "source": "ui"}, "fail"),
    ({"action": "battery_command", "ok": 1, "source": "ui"}, "user"),
    ({"action": "battery_command", "ok": 1, "source": "ha"}, "user"),
    ({"action": "battery_command", "ok": 1, "source": "scheduler"}, ""),
    ({"action": "release", "ok": 1, "source": "shutdown"}, ""),
    ({"action": "set_mode", "ok": 1, "source": "ui"}, ""),
    ({"action": "set_mode", "ok": None, "source": "ui"}, ""),
    # schedule History
    ({"status": "stopped", "result": "dispatch released by admin"}, "user"),
    ({"status": "paused", "result": "paused by admin"}, "user"),
    ({"status": "resumed", "result": ""}, "resume"),
    ({"status": "error", "result": "release failed"}, "fail"),
    ({"status": "orphan", "result": ""}, "fail"),
    ({"status": "dispatch-end", "result": "released — stopped by admin from the Scheduler"}, "user"),
    ({"status": "dispatch-end", "result": "released — ran to the end (duration 600s reached)"}, ""),
    ({"status": "fired", "result": ""}, ""),
    # Bridge log
    ({"level": "ERROR", "message": "anything"}, "fail"),
    ({"level": "WARNING", "message": "Schedule 'x' did not finish [gw]: stopped by hand."}, "user"),
    ({"level": "INFO", "message": "control: schedule_stop · 'x' stopped by admin → released"}, "user"),
    ({"level": "INFO", "message": "control: schedule_resume · s1 → resumed"}, "resume"),
    ({"level": "WARNING", "message": "control: battery_command · Release by admin → Modbus client is off"}, "fail"),
    ({"level": "WARNING", "message": "Alert #1 COMMAND_REFUSED: control: battery_command"}, "fail"),
    ({"level": "WARNING", "message": "Poll took 12 s"}, ""),
    ({"level": "INFO", "message": "Poll recovered"}, ""),
]


@pytest.mark.parametrize("e,want", CASES, ids=[f"{i}-{w or 'routine'}" for i, (_, w) in enumerate(CASES)])
def test_event_kind(page, e, want):
    src = (PKG / "static/js/app.js").read_text()
    obj = "({ %s })" % _method(src, "eventKind")
    assert page.evaluate(f"(e) => {obj}.eventKind(e)", e) == want
