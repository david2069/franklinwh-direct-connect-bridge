"""Owner 2026-12-03 (#968): Health gets a Network link when a failing check is likely a
network problem, and a timeline of the checks: by day for the daily report, by week for
the weekly report. Run now already builds a report on demand (one per card)."""
import datetime as dt
import json
import pathlib

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import alerts, health_report as hr
from franklinwh_direct_connect_bridge.db import MetricsStore

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"


@pytest.fixture
def st(tmp_path):
    s = MetricsStore(str(tmp_path / "m.db"))
    yield s
    s.close()


def ts(day, hh=7):
    return dt.datetime.strptime(f"{day} {hh:02d}:00", "%Y-%m-%d %H:%M").timestamp()


def _save(st, day, level, hh=7, kind="daily"):
    return st.save_health_report(kind, day, ts(day, hh), level, f"{level} on {day}", "{}", 400)


def _report(link=(), open_alerts=()):
    return {"link": list(link), "alerts": {"open": list(open_alerts)}}


# ── the Network link ──────────────────────────────────────────────────────────
def test_failed_polls_point_to_the_network():
    r = _report(link=[{"gateway": "gw1", "name": "Home", "probes": 200, "failed": 20,
                       "failed_share": 0.1}])
    assert hr.network_suspects(r) == [{"gateway": "gw1", "name": "Home",
                                       "why": "10% of polls failed"}]


def test_a_few_failed_polls_or_too_few_polls_do_not():
    r = _report(link=[{"gateway": "gw1", "name": "Home", "probes": 200, "failed": 2,
                       "failed_share": 0.01},
                      {"gateway": "gw2", "name": "Shed", "probes": 10, "failed": 10,
                       "failed_share": 1.0}])
    assert hr.network_suspects(r) == []


def test_an_open_unreachable_alert_points_to_the_network():
    r = _report(link=[{"gateway": "gw1", "name": "Home", "probes": 0, "failed": 0,
                       "failed_share": None}],
                open_alerts=[{"code": "GATEWAY_UNREACHABLE", "title": "Gateway unreachable",
                              "gateway": "gw1", "severity": "critical"},
                             {"code": "MQTT_DOWN", "title": "MQTT down", "gateway": None,
                              "severity": "warning"}])
    assert hr.network_suspects(r) == [{"gateway": "gw1", "name": "Home",
                                       "why": "Gateway unreachable"}]


def test_a_weekly_or_old_report_has_no_suspects():
    assert hr.network_suspects({"kind": "weekly", "gateways": []}) == []


# ── the timeline ──────────────────────────────────────────────────────────────
def test_daily_timeline_is_one_cell_a_day_latest_report_wins(st):
    _save(st, "2026-11-28", "green")
    _save(st, "2026-11-30", "amber")
    later = _save(st, "2026-11-30", "red", hh=9)          # Run now later the same day
    t = hr.timeline(st, ts("2026-11-30", 10), kind="daily", count=4)
    assert [c["period"] for c in t] == ["2026-11-27", "2026-11-28", "2026-11-29", "2026-11-30"]
    assert [c["level"] for c in t] == [None, "green", None, "red"]
    assert t[-1]["id"] == later and t[-1]["headline"] == "red on 2026-11-30"


def test_weekly_timeline_sums_the_days_of_each_week(st):
    for day, level in (("2026-11-17", "green"), ("2026-11-18", "amber"),   # Mon 16 Nov week
                       ("2026-11-23", "green"), ("2026-11-24", "green"),   # Mon 23 Nov week
                       ("2026-11-25", "red")):
        _save(st, day, level)
    wk = _save(st, "2026-11-23", "info", hh=8, kind="weekly")              # that week's report
    t = hr.timeline(st, ts("2026-11-30", 10), kind="weekly", count=3)
    assert [c["period"] for c in t] == ["2026-11-16", "2026-11-23", "2026-11-30"]
    assert t[0]["level"] == "amber" and t[0]["counts"] == {"green": 1, "amber": 1, "red": 0}
    assert t[1]["level"] == "red" and t[1]["days"] == 3 and t[1]["id"] == wk
    assert t[2]["level"] is None and t[2]["days"] == 0


# ── REST and UI ───────────────────────────────────────────────────────────────
def test_api_timeline_and_network_on_the_report():
    from franklinwh_direct_connect_bridge import app as app_module
    alerts.reset()
    c = TestClient(app_module.create_app())
    made = c.post("/api/health/report/run").json()
    got = c.get("/api/health/report").json()["report"]
    assert got["id"] == made["id"] and got["network"] == []
    t = c.get("/api/health/timeline?kind=daily&count=7").json()["timeline"]
    assert len(t) == 7 and t[-1]["id"] == made["id"]
    assert len(c.get("/api/health/timeline?kind=weekly").json()["timeline"]) == 12
    assert c.get("/api/health/timeline?kind=hourly").status_code == 422


def test_health_tab_has_the_timeline_and_the_network_button():
    html = (PKG / "templates/tabs/health.html").read_text()
    js = (PKG / "static/js/health_tab.js").read_text()
    for tid in ("health-timeline-daily", "health-timeline-weekly", "health-open-network"):
        assert tid in html
    assert "api/health/timeline" in js and "setActiveTab('network')" in js
