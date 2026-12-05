"""#1047: the FranklinWH app's messages and Storm Hedge through the cloud, and a local
alert for grid charging in Self-Consumption that nothing on the bridge explains.

The cloud client is mocked entirely (no network, no login): the bridge's
``cloud_status._client_for`` is replaced by a fake whose methods answer in the shapes
franklinwh-cloud 0.6.5 documents (``docs/franklinwh_openapi.json``):
``get_notifications`` returns the ``result`` list of ``{id, title, type, subType, content,
creationTime, ...}``; ``get_progressing_storm_list`` returns the whole envelope
``{code, message, result (nullable), success}``.

The local fixture is the shape of the 2026-12-04 evidence on #420 (23:02): battery
−5.0 kW (charging), grid +5.47 kW (import), mode Self-Consumption. No serials.
"""
import types

import pytest

from franklinwh_direct_connect_bridge import (alerts, cloud_messages as cm, cloud_status,
                                              grid_charge_watch as gcw, notify, notify_engine,
                                              notify_links, state)
from franklinwh_direct_connect_bridge.db import MetricsStore
from franklinwh_direct_connect_bridge.publish import entities


# ── fakes ────────────────────────────────────────────────────────────────────────
def _msg(i, title="Emergency Backup Activated", content="Storm Hedge started Emergency "
         "Backup.", t="2026-12-04 23:00:00"):
    # gatewayId / gatewayName are in the real shape; the bridge must not keep them.
    return {"id": i, "title": title, "type": 3, "subType": 17, "gatewayId": "SERIAL-X",
            "gatewayName": "Home", "content": content, "userMessageId": 1000 + i,
            "readStatus": 0, "creationTime": t, "displayTime": t}


class FakeCloud:
    def __init__(self, messages=None, storm=None, msg_exc=None, storm_exc=None):
        self.messages = messages if messages is not None else []
        self.storm = storm if storm is not None else {"code": 200, "result": None,
                                                       "success": True}
        self.msg_exc, self.storm_exc = msg_exc, storm_exc
        self.calls: list[str] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get_notifications(self, pageNum=1, pageSize=10):
        self.calls.append("get_notifications")
        if self.msg_exc:
            raise self.msg_exc
        return list(self.messages)

    async def get_progressing_storm_list(self):
        self.calls.append("get_progressing_storm_list")
        if self.storm_exc:
            raise self.storm_exc
        return self.storm


@pytest.fixture
def cloud(monkeypatch):
    fake = FakeCloud()
    sources = []

    async def _client_for(email, password, gateway, source="status"):
        sources.append(source)
        return fake

    monkeypatch.setattr(cloud_status, "_client_for", _client_for)
    fake.sources = sources
    cm.reset()
    yield fake
    cm.reset()


@pytest.fixture
def st(tmp_path):
    return MetricsStore(str(tmp_path / "m.db"))


SETTINGS = types.SimpleNamespace(fwh_cloud_email="a@example.com", fwh_cloud_password="pw",
                                 fwh_cloud_gateway="", ha_notify=True)


@pytest.fixture
def gw(monkeypatch):
    g = state.GatewayState(id="gw1", label="Home", configured_host="h1", active_host="h1")
    monkeypatch.setitem(state._gateways, "gw1", g)
    return g


@pytest.fixture
def fired(monkeypatch):
    out = []
    monkeypatch.setattr(notify_engine, "fire",
                        lambda store, event, **kw: out.append((event, kw)) or 1)
    return out


# ── Storm Hedge: the progressing storm list ──────────────────────────────────────
@pytest.mark.parametrize("env, want", [
    ({"code": 200, "result": None, "success": True}, False),
    ({"code": 200, "result": [], "success": True}, False),
    ({"code": 200, "result": [{"id": 7, "eventType": "Winter Storm Warning"}],
      "success": True}, True),
    ({"code": 500, "result": None, "success": False}, None),
    (None, None),
    ("nonsense", None),
])
def test_storm_state_from_the_envelope(env, want):
    assert cm.storm_state(env) is want


# ── messages: normalised, stored, deduplicated ───────────────────────────────────
def test_a_message_keeps_the_app_text_and_drops_the_gateway_identifiers():
    row = cm.normalise(_msg(5))
    assert row == {"msg_id": "5", "title": "Emergency Backup Activated",
                   "content": "Storm Hedge started Emergency Backup.", "type": 3,
                   "sub_type": 17, "time": "2026-12-04 23:00:00",
                   "ts": 1796425200.0}                     # creationTime is UTC
    assert cm.normalise({"title": "no id"}) is None
    assert cm.normalise("junk") is None


def test_the_first_pass_seeds_without_announcing(st):
    assert cm.ingest(st, "gw1", [_msg(1), _msg(2)], now=100.0) == []
    assert [r["msg_id"] for r in st.cloud_messages("gw1")] == ["2", "1"]


def test_an_empty_first_pass_still_seeds(st):
    assert cm.ingest(st, "gw1", [], now=100.0) == []
    new = cm.ingest(st, "gw1", [_msg(1)], now=200.0)
    assert [r["msg_id"] for r in new] == ["1"]


def test_only_new_ids_are_announced_and_a_restart_does_not_resend(st, tmp_path):
    cm.ingest(st, "gw1", [_msg(1)], now=100.0)
    new = cm.ingest(st, "gw1", [_msg(2), _msg(1)], now=200.0)
    assert [r["msg_id"] for r in new] == ["2"]
    st2 = MetricsStore(str(tmp_path / "m.db"))      # the bridge restarts: same file
    assert cm.ingest(st2, "gw1", [_msg(2), _msg(1)], now=300.0) == []


def test_each_gateway_has_its_own_messages(st):
    cm.ingest(st, "gw1", [_msg(1)], now=100.0)
    assert cm.ingest(st, "gw2", [_msg(1)], now=100.0) == []        # gw2 seeds on its own
    assert [r["msg_id"] for r in st.cloud_messages("gw2")] == ["1"]


def test_the_list_is_newest_first(st):
    cm.ingest(st, "gw1", [_msg(1)], now=100.0)
    cm.ingest(st, "gw1", [_msg(3), _msg(2)], now=200.0)
    assert [r["msg_id"] for r in st.cloud_messages("gw1")] == ["3", "2", "1"]
    row = st.cloud_messages("gw1")[0]
    assert "SERIAL-X" not in str(row) and "gatewayName" not in row


# ── one pass of the watcher, on the cloud loop's client ──────────────────────────
def test_a_pass_announces_new_messages_and_sets_storm_hedge(st, cloud, gw, fired):
    cloud.messages = [_msg(1)]
    cm.run_pass(st, SETTINGS, gw, now=1000.0)                   # seeds
    assert fired == [] and gw.cloud_storm_active is False
    assert cloud.sources == ["messages"]                        # the shared login path
    cloud.messages = [_msg(2, title="Emergency Backup Deactivated", content="Back to "
                           "Self-Consumption."), _msg(1)]
    cloud.storm = {"code": 200, "result": [{"id": 9}], "success": True}
    cm.run_pass(st, SETTINGS, gw, now=1300.0)
    assert [(e, kw["title"], kw["message"]) for e, kw in fired] == [
        ("cloud_message", "Emergency Backup Deactivated", "Back to Self-Consumption.")]
    assert fired[0][1]["gateway"] == "Home" and fired[0][1]["gateway_id"] == "gw1"
    assert gw.cloud_storm_active is True and gw.cloud_storm_ts == 1300.0


def test_a_failed_message_read_still_reads_the_storm_list(st, cloud, gw, fired):
    cloud.msg_exc = RuntimeError("boom")
    cloud.storm = {"code": 200, "result": [{"id": 1}], "success": True}
    out = cm.run_pass(st, SETTINGS, gw, now=10.0)
    assert out["messages"] is None and gw.cloud_storm_active is True and fired == []


def test_a_400_is_never_asked_again(st, cloud, gw, fired):
    cloud.storm = {"code": 400, "message": "bad request", "result": None, "success": False}
    cm.run_pass(st, SETTINGS, gw, now=10.0)
    assert gw.cloud_storm_active is None
    cloud.calls.clear()
    cm.run_pass(st, SETTINGS, gw, now=400.0)
    assert "get_progressing_storm_list" not in cloud.calls
    assert "get_notifications" in cloud.calls


def test_a_400_raised_by_the_message_read_stops_it(st, cloud, gw, fired):
    cloud.msg_exc = RuntimeError("HTTP 400 Bad Request")
    cm.run_pass(st, SETTINGS, gw, now=10.0)
    cloud.calls.clear()
    cm.run_pass(st, SETTINGS, gw, now=400.0)
    assert cloud.calls == ["get_progressing_storm_list"]


def test_no_credentials_no_cloud_call(st, cloud, gw):
    s = types.SimpleNamespace(fwh_cloud_email="", fwh_cloud_password="", fwh_cloud_gateway="")
    assert cm.run_pass(st, s, gw, now=1.0) is None
    assert cloud.calls == []


def test_a_login_failure_raises_to_the_loop(st, monkeypatch, gw):
    async def _client_for(*a, **k):
        raise RuntimeError("Incorrect password")
    monkeypatch.setattr(cloud_status, "_client_for", _client_for)
    with pytest.raises(RuntimeError):
        cm.run_pass(st, SETTINGS, gw, now=1.0)


def test_a_stale_storm_reading_is_unknown(gw):
    gw.cloud_storm_active, gw.cloud_storm_ts = True, 1000.0
    assert cm.storm_now(gw, now=1000.0 + 60) is True
    assert cm.storm_now(gw, now=1000.0 + cm.STORM_STALE_S + 1) is None
    assert cm.storm_now(None, now=1.0) is None


# ── the notification ─────────────────────────────────────────────────────────────
def test_the_notification_title_names_the_bridge_and_franklinwh():
    from franklinwh_direct_connect_bridge import actionable
    title, message = actionable.templates().render(
        "cloud_message", gateway="Home", title="Emergency Backup Activated",
        message="Storm Hedge started Emergency Backup.")
    # Not "FranklinWH" in a title (owner 2026-12-01): "App:" says where it came from.
    assert notify.brand(title) == "FWH Direct Bridge · App: Emergency Backup Activated"
    assert message == "Storm Hedge started Emergency Backup. [Home]"


def test_the_triggers_default_on_and_the_cloud_one_is_marked():
    cfg = notify_engine.config(None)["triggers"]
    assert cfg["cloud_messages"]["enabled"] is True and cfg["cloud_messages"]["cloud"] is True
    assert cfg["grid_charge_self"]["enabled"] is True and "cloud" not in cfg["grid_charge_self"]
    assert notify_engine.TRIGGER["cloud_message"] == "cloud_messages"


def test_the_events_open_a_known_place():
    assert notify_links.EVENT_LINKS["cloud_message"] == "logs"
    assert notify_links.EVENT_LINKS["grid_charge_self"] == f"alert:{gcw.CODE}"


# ── Home Assistant ───────────────────────────────────────────────────────────────
def test_the_ha_entities_are_cloud_sourced_on_their_own_topic():
    by = {e["key"]: e for e in entities.ENTITIES}
    sh, lm = by["storm_hedge_active"], by["last_franklinwh_message"]
    assert sh["name"] == "Storm Hedge Active" and sh["ha_type"] == "binary_sensor"
    assert lm["name"] == "Last FranklinWH Message"
    for e in (sh, lm):
        assert e["source"] == "cloud" and e["topic"] == "franklinwh_app"
    assert {"storm_hedge_active", "last_franklinwh_message"} <= entities.source_keys("cloud")
    cfgs, _s, _a = entities.discovery_configs(
        "fwh_dc_x", {"identifiers": ["x"]}, "franklinwh", "homeassistant")
    ids = {c["unique_id"]: (t, c) for t, c in cfgs}
    t, c = next(v for k, v in ids.items() if k.endswith("storm_hedge_active"))
    assert t.startswith("homeassistant/binary_sensor/") and c["state_topic"].endswith(
        "/franklinwh_app")
    t, c = next(v for k, v in ids.items() if k.endswith("last_franklinwh_message"))
    assert "time" in c["json_attributes_template"] and "type" in c["json_attributes_template"]


def test_the_ha_payload(st, gw, monkeypatch):
    from franklinwh_direct_connect_bridge import site_time
    monkeypatch.setitem(site_time._last, "h1", 11 * 60)
    gw.cloud_storm_active, gw.cloud_storm_ts = False, 100.0
    assert cm.ha_payload(st, gw, now=110.0) == {
        "storm_active": "OFF", "last_message": None, "time": None, "type": None,
        "category": None, "content": None, "message_count": 0, "new_since_start": 0}
    cm.ingest(st, "gw1", [_msg(1)], now=100.0)
    gw.cloud_storm_active = True
    p = cm.ha_payload(st, gw, now=110.0)
    assert p["storm_active"] == "ON" and p["last_message"] == "Emergency Backup Activated"
    assert p["time"] == "2026-12-05T10:00:00+11:00" and p["type"] == 3   # UTC → site
    gw.cloud_storm_ts = None
    assert cm.ha_payload(st, gw, now=110.0)["storm_active"] is None


# ── the local fallback: grid charging in Self-Consumption ────────────────────────
def _summ(battery_w=-5000, grid_w=5470, workmode=2, vpp=False, ok=True):
    modes = [{"name": "Time-of-Use", "workmode": 1, "active": workmode == 1},
             {"name": "Self-Consumption", "workmode": 2, "active": workmode == 2},
             {"name": "Emergency Backup", "workmode": 3, "active": workmode == 3}]
    return {"ok": ok, "power": {"battery_w": battery_w, "grid_w": grid_w, "vpp": vpp,
                                "mode": "Self-Consumption"},
            "mode": {"current_id": workmode, "modes": modes}}


@pytest.fixture
def fresh_alerts():
    alerts.reset()
    yield
    alerts.reset()


def test_the_2026_12_04_shape_is_unexplained():
    assert gcw.unexplained(_summ()) is True


@pytest.mark.parametrize("kw", [
    {"battery_w": -900}, {"grid_w": 900}, {"battery_w": 2000}, {"workmode": 1},
    {"workmode": 3}, {"vpp": True},
])
def test_it_is_not_raised_when_the_reading_does_not_fit(kw):
    assert gcw.unexplained(_summ(**kw)) is False


@pytest.mark.parametrize("why", ["force", "scheduled", "tou_charge"])
def test_it_is_not_raised_when_the_bridge_can_explain_it(why):
    assert gcw.unexplained(_summ(), **{why: True}) is False


@pytest.mark.parametrize("summ", [
    _summ(ok=False), {"ok": True, "power": {"battery_w": None, "grid_w": 5000}},
    {"ok": True, "power": {"battery_w": -5000, "grid_w": 5000}},   # no mode read
])
def test_no_reading_is_no_verdict(summ):
    assert gcw.unexplained(summ) is None


def test_it_opens_after_ten_minutes_once_and_clears(st, fresh_alerts):
    for t in range(0, 600, 30):
        gcw.check("gw1", _summ(), now=float(t))
        assert alerts.evaluate(st, now=float(t)) == []
    gcw.check("gw1", _summ(), now=600.0)
    ch = alerts.evaluate(st, now=600.0)
    assert [(c["code"], c["change"]) for c in ch] == [(gcw.CODE, "opened")]
    gcw.check("gw1", _summ(), now=630.0)
    assert alerts.evaluate(st, now=630.0) == []                     # once per episode
    gcw.check("gw1", _summ(battery_w=0, grid_w=300), now=700.0)
    assert alerts.evaluate(st, now=700.0) == []
    ch = alerts.evaluate(st, now=820.0)
    assert [(c["code"], c["change"]) for c in ch] == [(gcw.CODE, "resolved")]


def test_a_missing_reading_does_not_reset_the_episode(st, fresh_alerts):
    gcw.check("gw1", _summ(), now=0.0)
    gcw.check("gw1", _summ(ok=False), now=300.0)
    gcw.check("gw1", _summ(), now=600.0)
    assert [c["change"] for c in alerts.evaluate(st, now=600.0)] == ["opened"]


def test_the_message_suggests_but_does_not_assert(st, fresh_alerts):
    gcw.check("gw1", _summ(), now=0.0)
    aid = alerts.evaluate(st, now=600.0)[0]["id"]
    msg = st.alert(aid)["message"]
    assert "5.0 kW" in msg and "5.47 kW" in msg
    assert "possibly Storm Hedge or a remote command" in msg
    assert alerts.CATALOGUE[gcw.CODE]["title"] == ("Battery charging from the grid in "
                                                   "Self-Consumption")
    assert alerts.CATALOGUE[gcw.CODE]["severity"] == alerts.WARNING


def test_an_active_storm_is_said_instead(st, fresh_alerts):
    gcw.check("gw1", _summ(), storm=True, now=0.0)
    aid = alerts.evaluate(st, now=600.0)[0]["id"]
    msg = st.alert(aid)["message"]
    assert "reports an active storm" in msg and "possibly" not in msg


def test_the_push_goes_once_when_the_alert_opens(st, fresh_alerts, fired):
    gcw.check("gw1", _summ(), now=0.0)
    ch = alerts.evaluate(st, now=600.0)
    notify_engine.on_alert_changes(st, ch)
    assert [e for e, _ in fired] == ["grid_charge_self"]
    assert "possibly Storm Hedge" in fired[0][1]["detail"]
    fired.clear()
    gcw.check("gw1", _summ(battery_w=0, grid_w=0), now=700.0)
    notify_engine.on_alert_changes(st, alerts.evaluate(st, now=900.0))
    assert fired == []


def test_the_tou_charge_window_comes_from_the_schedule_copy():
    import datetime as dt
    sched = {"seasons": [{"months": list(range(1, 13)), "days": [
        {"weekdays": list(range(7)), "rates": {}, "blocks": [
            {"start": "00:00", "end": "06:00", "dispatch_id": 8, "dispatch": "x", "wave": ""},
            {"start": "06:00", "end": "24:00", "dispatch_id": 6, "dispatch": "y", "wave": ""},
        ]}]}]}
    tz = dt.timezone(dt.timedelta(hours=11))
    assert gcw.tou_charging({"schedule": sched}, dt.datetime(2026, 12, 4, 3, 0, tzinfo=tz))
    assert not gcw.tou_charging({"schedule": sched}, dt.datetime(2026, 12, 4, 23, 2, tzinfo=tz))
    assert not gcw.tou_charging(None, dt.datetime(2026, 12, 4, 3, 0, tzinfo=tz))


# ── the API and the Logs view ────────────────────────────────────────────────────
def test_the_api_lists_messages_newest_first(gw):
    from fastapi.testclient import TestClient

    from franklinwh_direct_connect_bridge import app as app_module, config, db
    store = db.get_store(config.get_settings())
    cm.ingest(store, "gw1", [_msg(1)], now=100.0)
    cm.ingest(store, "gw1", [_msg(2, title="Second")], now=200.0)
    c = TestClient(app_module.create_app())
    body = c.get("/api/cloud/messages?gateway=gw1").json()
    assert [m["title"] for m in body["messages"]] == ["Second", "Emergency Backup Activated"]
    assert body["storm_active"] is None
    assert c.get("/api/cloud/messages").status_code == 200


def test_the_logs_view_and_the_settings_row():
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
    html = (root / "templates" / "tabs" / "logs.html").read_text()
    assert "FranklinWH app messages" in html and "logsView === 'appmsg'" in html
    js = (root / "static" / "js" / "logs_tab.js").read_text()
    assert "api/cloud/messages' + this.$store.app.gwQuery('?')" in js
    settings = (root / "templates" / "tabs" / "settings.html").read_text()
    assert "!t.cloud || $store.app.cloudAvailable" in settings


def test_the_app_messages_count_sensor(st, cloud, gw, fired):
    by = {e["key"]: e for e in entities.ENTITIES}
    e = by["franklinwh_app_messages"]
    assert e["name"] == "FranklinWH App Messages" and e["source"] == "cloud"
    assert e["topic"] == "franklinwh_app" and e["state_class"] is None   # the log can shrink
    assert "new_since_start" in e["attributes"]
    cloud.messages = [_msg(2), _msg(1)]
    cm.run_pass(st, SETTINGS, gw, now=10.0)                     # seeds: 2 stored, 0 new
    p = cm.ha_payload(st, gw, now=10.0)
    assert (p["message_count"], p["new_since_start"]) == (2, 0)
    cloud.messages = [_msg(3), _msg(2), _msg(1)]
    cm.run_pass(st, SETTINGS, gw, now=310.0)
    p = cm.ha_payload(st, gw, now=310.0)
    assert (p["message_count"], p["new_since_start"]) == (3, 1)
