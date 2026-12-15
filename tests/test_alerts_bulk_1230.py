"""#1230 (owner, 2026-12-16): Open alerts — several alerts acknowledged or dismissed at once,
counts by severity and a severity filter. Each alert follows the single-alert rules."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import alerts, app as app_module, config, db

PKG = Path(app_module.__file__).parent
JS = (PKG / "static/js/alerts.js").read_text()
PARTIAL = (PKG / "templates/partials/alerts.html").read_text()


@pytest.fixture
def api():
    alerts.reset()
    store = db.get_store(config.get_settings())
    yield TestClient(app_module.create_app()), store
    alerts.reset()


def _condition(st, code, now):
    alerts.set_condition("gw1", code, True, now=0.0)
    return next(r["id"] for r in alerts.evaluate(st, now=now) if r["code"] == code)


@pytest.fixture
def three(api):
    """A critical event, a warning condition still active and a resolved warning one."""
    c, st = api
    crit = alerts.raise_event(st, "gw1", "COMMAND_REFUSED", "Force rejected", now=1.0)
    active = _condition(st, "AGATE_ON_4G", 400.0)
    alerts.set_condition("gw1", "MQTT_DOWN", True, now=0.0)
    gone = next(r["id"] for r in alerts.evaluate(st, now=400.0) if r["code"] == "MQTT_DOWN")
    alerts.set_condition("gw1", "MQTT_DOWN", False, now=500.0)
    alerts.evaluate(st, now=1000.0)
    assert st.alert(gone)["resolved_ts"] is not None
    return c, st, crit, active, gone


def test_bulk_ack_takes_the_warnings_and_skips_the_critical_one(three):
    c, st, crit, active, gone = three
    r = c.post("/api/alerts/bulk", json={"ids": [crit, active, gone], "action": "ack", "source": "ui"})
    assert r.status_code == 200
    body = r.json()
    assert body["done"] == [active, gone]
    assert body["skipped"] == [{"id": crit, "reason": "critical: acknowledge it in its own dialog"}]
    assert st.alert(crit)["acked_ts"] is None
    assert st.alert(active)["acked_by"] == "source:ui" and st.alert(gone)["acked_ts"]


def test_bulk_ack_skips_already_acknowledged_and_unknown_ids_once_each(three):
    c, st, crit, active, gone = three
    c.post(f"/api/alerts/{active}/ack", json={"source": "ui"})
    body = c.post("/api/alerts/bulk", json={"ids": [active, 9999, gone, gone],
                                            "action": "ack"}).json()
    assert body["done"] == [gone]
    assert body["skipped"] == [{"id": active, "reason": "already acknowledged"},
                               {"id": 9999, "reason": "not found"}]
    assert st.alert(gone)["acked_by"] == "source:api"


def test_bulk_dismiss_only_active_conditions(three):
    c, st, crit, active, gone = three
    body = c.post("/api/alerts/bulk", json={"ids": [crit, active, gone],
                                            "action": "dismiss", "source": "ui"}).json()
    assert body["done"] == [active]
    assert [s["id"] for s in body["skipped"]] == [crit, gone]
    assert all(s["reason"] == "not an active condition with its bar shown" for s in body["skipped"])
    row = st.alert(active)
    assert row["dismissed_ts"] and row["acked_ts"]                # dismissing also acknowledges
    again = c.post("/api/alerts/bulk", json={"ids": [active], "action": "dismiss"}).json()
    assert again["done"] == [] and again["skipped"][0]["id"] == active


def test_bulk_input_errors(api):
    c, _ = api
    assert c.post("/api/alerts/bulk", json={"ids": [], "action": "ack"}).status_code == 422
    assert c.post("/api/alerts/bulk", json={"ids": [1], "action": "delete"}).status_code == 422
    assert c.post("/api/alerts/bulk", json={"ids": list(range(501)), "action": "ack"}).status_code == 422
    assert c.post("/api/alerts/bulk", json={"ids": [1], "action": "ack",
                                            "source": "nobody"}).status_code == 400


def test_bulk_ack_dismisses_the_home_assistant_notification_like_a_single_ack(three):
    _, st, crit, active, gone = three
    st.queue_delivery(active, alerts.CH_HA_CREATE)       # it went to Home Assistant
    alerts.bulk(st, [active], "ack", "ui", now=2000.0)
    assert alerts.CH_HA_DISMISS in [d["channel"] for d in st.alert_deliveries(active)]


# ── the dialog (markup and store; no JS runtime here) ─────────────────────────────
def test_the_dialog_lists_the_filtered_rows_with_a_checkbox_each():
    lst = PARTIAL[PARTIAL.index("<!-- Open alerts"):]
    assert 'x-for="a in $store.alerts.shown"' in lst
    assert 'x-model="$store.alerts.selected[a.id]"' in lst
    assert "get shown() { return this.list.filter(a => this.sevShown[a.severity] !== false); }" in JS


def test_counts_by_severity_cover_the_whole_list():
    assert 'data-testid="alerts-counts"' in PARTIAL
    assert "$store.alerts.count(s)" in PARTIAL
    assert "count(sev) { return this.list.filter(a => a.severity === sev).length; }" in JS
    assert "severities: ['critical', 'warning']" in JS
    assert set(JS.split("severities: [")[1].split("]")[0].replace("'", "").split(", ")) == \
        {alerts.CRITICAL, alerts.WARNING}


def test_the_severity_filter_is_a_multi_select_drop_down():
    assert "{% call device_multiselect('$store.alerts.sevSummary'" in PARTIAL
    assert 'x-model="$store.alerts.sevShown[s]"' in PARTIAL


def test_select_all_and_the_actions_use_only_the_rows_shown():
    assert "get picked() { return this.shown.filter(a => this.selected[a.id]); }" in JS
    assert "pickAll(on) { for (const a of this.shown) this.selected[a.id] = on; }" in JS
    assert "canAck(a) { return !a.acked_ts && a.severity !== 'critical'; }" in JS
    assert "get pickedDismiss() { return this.picked.filter(a => this.canDismiss(a)); }" in JS
    assert "$store.alerts.bulk('ack')" in PARTIAL and "$store.alerts.bulk('dismiss')" in PARTIAL
    bulk = JS[JS.index("    async bulk(action) {"):JS.index("    bulkText(d) {")]
    assert "'api/alerts/bulk'" in bulk and "this.ackMsg" in bulk      # result stays in the dialog
    assert "toast" not in bulk
    # A done row is unticked, not deleted: a deleted key left its checkbox showing ticked.
    assert "for (const id of d.done) this.selected[id] = false;" in bulk


def test_labels_are_sentence_case():
    for label in ("Select all", "Acknowledge selected (", "Dismiss selected (", ">Severity<"):
        assert label in PARTIAL, label
