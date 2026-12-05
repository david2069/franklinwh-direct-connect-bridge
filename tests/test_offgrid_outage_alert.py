"""Off-grid: grid outage alert, and Recent notifications in the Open alerts dialog
(owner 2026-12-05).

The top-bar alerts did not show the 15:57 off-grid: off-grid was a notification only. A
grid outage is now the OFF_GRID_OUTAGE condition, from the same off_grid_kind the notify
engine words its push with. A user-requested (simulated) off-grid stays a notification
only, and an unknown kind is no alert. The dialog also lists the last 24 h of sends from
the delivery log, which the badge does not count.
"""
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import alerts, app as app_module, config, db, notify_links

PKG = Path(alerts.__file__).parent
CODE = "OFF_GRID_OUTAGE"


@pytest.fixture
def st(tmp_path):
    alerts.reset()
    yield db.MetricsStore(str(tmp_path / "m.db"))
    alerts.reset()


def _summ(off_grid, kind=None, ok=True, **extra):
    p = {"off_grid": off_grid, "off_grid_kind": kind, **extra}
    return {"ok": ok, "power": p}


def _open(st):
    return [a for a in st.alerts(open_only=True) if a["code"] == CODE and not a["resolved_ts"]]


# ── the alert ──────────────────────────────────────────────────────────────────
def test_the_catalogue_entry_is_a_critical_condition():
    spec = alerts.CATALOGUE[CODE]
    assert spec["kind"] == alerts.CONDITION and spec["severity"] == alerts.CRITICAL
    assert spec["title"] == "Off-grid: grid outage"


def test_an_outage_opens_it(st):
    assert alerts.off_grid_outage("gw1", _summ(True, "outage"), now=100.0) is True
    alerts.evaluate(st, now=100.0)
    rows = _open(st)
    assert len(rows) == 1 and rows[0]["gateway_id"] == "gw1"
    assert rows[0]["severity"] == "critical" and rows[0]["title"] == "Off-grid: grid outage"
    assert rows[0]["opened_ts"] == 100.0


def test_a_user_requested_off_grid_is_not_an_alert(st):
    assert alerts.off_grid_outage("gw1", _summ(True, "simulated"), now=100.0) is False
    alerts.evaluate(st, now=1000.0)
    assert _open(st) == []


def test_an_unknown_kind_is_not_an_alert_and_publishes_nothing(st):
    assert alerts.off_grid_outage("gw1", _summ(True, None), now=100.0) is None
    alerts.evaluate(st, now=1000.0)
    assert _open(st) == [] and ("gw1", CODE) not in alerts.facts()


def test_no_reading_publishes_nothing(st):
    assert alerts.off_grid_outage("gw1", {"ok": False, "power": {}}, now=1.0) is None
    assert alerts.off_grid_outage("gw1", {"ok": True, "power": {}}, now=1.0) is None
    assert alerts.off_grid_outage("gw1", _summ(False, None, agate_starting=True), now=1.0) is None
    assert ("gw1", CODE) not in alerts.facts()


def test_it_resolves_when_the_grid_returns(st):
    alerts.off_grid_outage("gw1", _summ(True, "outage"), now=100.0)
    alerts.evaluate(st, now=100.0)
    alerts.off_grid_outage("gw1", _summ(False, None), now=500.0)
    hold = alerts.CATALOGUE[CODE]["resolve_s"]
    alerts.evaluate(st, now=500.0 + hold)
    assert _open(st) == []
    row = next(a for a in st.alerts() if a["code"] == CODE)
    assert row["resolved_ts"] == 500.0


def test_it_resolves_when_the_kind_stops_being_outage(st):
    alerts.off_grid_outage("gw1", _summ(True, "outage"), now=100.0)
    alerts.evaluate(st, now=100.0)
    alerts.off_grid_outage("gw1", _summ(True, "simulated"), now=300.0)
    alerts.evaluate(st, now=300.0 + alerts.CATALOGUE[CODE]["resolve_s"])
    assert _open(st) == []


def test_one_episode_is_one_alert(st):
    for t in range(100, 2000, 30):
        alerts.off_grid_outage("gw1", _summ(True, "outage"), now=float(t))
        alerts.evaluate(st, now=float(t))
    # an unknown reading mid-episode neither resolves nor reopens it
    alerts.off_grid_outage("gw1", _summ(True, None), now=2000.0)
    alerts.evaluate(st, now=2500.0)
    assert len([a for a in st.alerts() if a["code"] == CODE]) == 1
    assert len(_open(st)) == 1


def test_an_open_outage_survives_a_restart(st, tmp_path):
    alerts.off_grid_outage("gw1", _summ(True, "outage"), now=100.0)
    alerts.evaluate(st, now=100.0)
    alerts.reset()                                   # the bridge restarts: facts are gone
    st2 = db.MetricsStore(str(tmp_path / "m.db"))
    alerts.off_grid_outage("gw1", _summ(True, "outage"), now=900.0)
    alerts.evaluate(st2, now=900.0)
    rows = [a for a in st2.alerts() if a["code"] == CODE]
    assert len(rows) == 1 and not rows[0]["resolved_ts"] and rows[0]["opened_ts"] == 100.0


def test_the_poller_publishes_the_fact():
    src = (PKG / "poller.py").read_text()
    assert "alerts.off_grid_outage(gw.id, summ)" in src


def test_the_dialog_explains_it_and_links_the_same_place_as_a_notification():
    js = (PKG / "static/js/alerts.js").read_text()
    assert f"{CODE}: {{" in js
    assert CODE in notify_links.ALERT_LINKS


# ── Recent notifications ──────────────────────────────────────────────────────
def _send(st, ts, event, title, message, deliveries, direction="SENT"):
    st._conn.execute(
        "INSERT INTO notify_ledger (ts, direction, event, gateway, title, message, detail) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (ts, direction, event, "Home", title, message, json.dumps(deliveries)))
    st._conn.commit()


def test_recent_sends_are_the_last_24_hours_newest_first_one_row_per_send(st):
    now = 1_000_000.0
    _send(st, now - 25 * 3600, "soc_low", "Old", "too old", [{"target": "a::p", "ok": True}])
    _send(st, now - 3600, "off_grid", "FranklinWH off-grid", "OFF-GRID",
          [{"target": "a::phone", "ok": True}, {"target": "a::pad", "ok": False}])
    _send(st, now - 60, "on_grid", "FranklinWH on-grid", "back", [{"target": "a::phone", "ok": True}])
    sends = st.notify_recent(now - 24 * 3600)
    assert [s["title"] for s in sends] == ["FranklinWH on-grid", "FranklinWH off-grid"]
    off = sends[1]
    assert off["ok"] == 0 and off["failed"] == ["pad"] and off["devices"] == ["phone", "pad"]
    assert sends[0]["ok"] == 1 and sends[0]["failed"] == []


def test_a_send_that_reached_no_device_is_one_row_not_failed(st):
    _send(st, 100.0, "test", "T", "m", [], direction="SKIPPED")
    s, = st.notify_recent(0)
    assert s["ok"] is None and s["devices"] == ["(no devices)"]


@pytest.fixture
def api():
    alerts.reset()
    store = db.get_store(config.get_settings())
    yield TestClient(app_module.create_app()), store
    alerts.reset()


def test_the_api_returns_24_hours_and_leaves_the_badge_count_alone(api):
    c, st = api
    before = c.get("/api/status").json()["alerts"]
    now = time.time()
    _send(st, now - 30 * 3600, "soc_low", "Old one", "old", [{"target": "a::p", "ok": True}])
    _send(st, now - 120, "off_grid", "Newer", "n1", [{"target": "a::p", "ok": True}])
    _send(st, now - 10, "on_grid", "Newest", "n2", [{"target": "a::p", "ok": False}])
    body = c.get("/api/notify/recent").json()
    titles = [s["title"] for s in body["sends"]]
    assert titles[:2] == ["Newest", "Newer"] and "Old one" not in titles
    assert body["hours"] == 24
    assert c.get("/api/status").json()["alerts"] == before


def test_the_dialog_shows_them_read_only_below_the_alerts():
    html = (PKG / "templates/partials/alerts.html").read_text()
    dialog = html[html.index("Open alerts, from the top-bar badge"):]
    assert dialog.index('data-testid="alert-row"') < dialog.index("Recent notifications")
    assert "No notifications in the last 24 hours." in dialog
    assert 'data-testid="recent-notification"' in dialog
    assert "logsView = 'notify'" in html or "openNotifyLog()" in dialog
    js = (PKG / "static/js/alerts.js").read_text()
    assert "api/notify/recent" in js
    # no toasts from the dialog
    assert "toast" not in js.split("HELP: {")[0].replace("Routine results stay as toasts", "")
