"""App message categories and the cloud's aPower model table (owner, 2026-12-05).

The cloud client is mocked entirely (no network, no login). Shapes are franklinwh-cloud
0.6.5's (``docs/franklinwh_openapi.json``) and the owner's pastes, with no serials:

* ``get_notification_settings()`` returns ``result``: ``{classificationList: [{id, name,
  eventsId: "1,2", explain}], ...}``.
* ``get_messages_by_type(event_types, page_num, page_size)`` returns ``result``: a list of
  ``{id, event, title, type, subType, gatewayId, content, creationTime (epoch ms), ...}``;
  ids are the same as ``get_notifications``'.
* ``get_power_cap_config_list()`` returns the whole envelope; ``result`` lists
  ``{id, modelName, peHwVersion, ratedCap (Wh), chargePower (W), dischargePower (W),
  derateFlag}``.
"""
import types

import pytest

from franklinwh_direct_connect_bridge import (cloud_messages as cm, cloud_status,
                                              cloud_tables as ct, state)
from franklinwh_direct_connect_bridge.db import MetricsStore

CLASSES = {"classificationList": [
    {"id": 1, "name": "Grid outage", "eventsId": "1,2", "explain": ""},
    {"id": 2, "name": "SOC alert", "eventsId": "3,17", "explain": ""},
    {"id": 3, "name": "Generator", "eventsId": "24,25,35", "explain": ""},
    {"id": 4, "name": "Storm", "eventsId": "10", "explain": ""},
    {"id": 5, "name": "High load", "eventsId": "16,27,30", "explain": ""}],
    "classificationsId": "1,2,3,4,5", "blockTime": "", "blockTimeFlag": 0, "weekDate": ""}

POWER_CAP = {"code": 200, "message": "Query success!", "success": True, "total": 6, "result": [
    {"id": 1, "modelName": "aPower X", "peHwVersion": 0, "ratedCap": 13600,
     "chargePower": 5000, "dischargePower": 5000, "derateFlag": 0},
    {"id": 2, "modelName": "aPower X", "peHwVersion": 2, "ratedCap": 13600,
     "chargePower": 5000, "dischargePower": 5000, "derateFlag": 0},
    {"id": 3, "modelName": "aPower X", "peHwVersion": 4, "ratedCap": 15000,
     "chargePower": 5000, "dischargePower": 5000, "derateFlag": 0},
    {"id": 4, "modelName": "aPower 2", "peHwVersion": 20, "ratedCap": 15000,
     "chargePower": 8000, "dischargePower": 10000, "derateFlag": 1},
    {"id": 5, "modelName": "aPower S", "peHwVersion": 21, "ratedCap": 15000,
     "chargePower": 8000, "dischargePower": 10000, "derateFlag": 1},
    {"id": 6, "modelName": "aPower 2 (SH)", "peHwVersion": 22, "ratedCap": 15000,
     "chargePower": 8000, "dischargePower": 11500, "derateFlag": 1}]}


def _note(i, *, gw=True, typ=1, t="2026-12-05 04:57:12"):
    """A get_notifications message."""
    return {"id": i, "title": f"Message {i}", "type": typ, "subType": 0,
            "gatewayId": "SERIAL-X" if gw else None, "content": "text",
            "creationTime": t, "displayTime": t}


def _dev(i, event):
    """A get_messages_by_type message."""
    return {"id": i, "event": event, "title": f"Message {i}", "type": 1, "subType": 0,
            "gatewayId": "SERIAL-X", "content": "text", "creationTime": 1796446632000}


class FakeCloud:
    def __init__(self):
        self.messages: list = []
        self.device: list = []            # newest first, as the cloud pages them
        self.classes = CLASSES
        self.power_cap = POWER_CAP
        self.calls: list = []
        self.cap_exc = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get_notifications(self, pageNum=1, pageSize=10):
        self.calls.append(("get_notifications",))
        return list(self.messages)

    async def get_progressing_storm_list(self):
        self.calls.append(("get_progressing_storm_list",))
        return {"code": 200, "result": None, "success": True}

    async def get_notification_settings(self, lang="EN_US"):
        self.calls.append(("get_notification_settings",))
        return self.classes

    async def get_messages_by_type(self, event_types, page_num=1, page_size=10):
        self.calls.append(("get_messages_by_type", event_types, page_num, page_size))
        codes = {int(c) for c in event_types.split(",")}
        hits = [m for m in self.device if m["event"] in codes]
        return hits[(page_num - 1) * page_size:page_num * page_size]

    async def get_power_cap_config_list(self):
        self.calls.append(("get_power_cap_config_list",))
        if self.cap_exc:
            raise self.cap_exc
        return self.power_cap

    def count(self, name):
        return sum(1 for c in self.calls if c[0] == name)


@pytest.fixture
def cloud(monkeypatch):
    fake = FakeCloud()

    async def _client_for(email, password, gateway, source="status"):
        return fake

    monkeypatch.setattr(cloud_status, "_client_for", _client_for)
    monkeypatch.setattr(cloud_status, "LOGINS", 1)
    cm.reset()
    ct.reset()
    yield fake
    cm.reset()
    ct.reset()


@pytest.fixture
def st(tmp_path):
    return MetricsStore(str(tmp_path / "m.db"))


@pytest.fixture
def gw(monkeypatch):
    g = state.GatewayState(id="gw1", label="Home", configured_host="h1", active_host="h1")
    monkeypatch.setitem(state._gateways, "gw1", g)
    return g


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    from franklinwh_direct_connect_bridge import notify_engine
    monkeypatch.setattr(notify_engine, "fire", lambda store, event, **kw: 1)


SETTINGS = types.SimpleNamespace(fwh_cloud_email="a@example.com", fwh_cloud_password="pw",
                                 fwh_cloud_gateway="", ha_notify=True)


# ── categories: the names come from the cloud's list ─────────────────────────────
def test_the_category_list_is_read_as_names_and_event_codes():
    got = ct.parse_classes(CLASSES)
    assert got[0] == {"name": "Grid outage", "events": [1, 2]}
    assert [c["name"] for c in got] == ["Grid outage", "SOC alert", "Generator", "Storm",
                                        "High load"]
    assert ct.parse_classes(None) == [] and ct.parse_classes({"x": 1}) == []


@pytest.mark.parametrize("event, account_wide, want", [
    (17, False, "SOC alert"),
    (10, False, "Storm"),
    (30, False, "High load"),
    (None, True, "FranklinWH announcement"),
    (None, False, "Other"),
    (44, False, "Other"),
])
def test_a_message_category(event, account_wide, want):
    assert ct.category(event, account_wide, ct.parse_classes(CLASSES)) == want


# ── the sweep: at sign-in, then daily; new ids only in between ──────────────────
def test_the_first_pass_reads_the_list_and_sweeps_once(st, cloud, gw):
    cloud.messages = [_note(3), _note(2), _note(1), _note(9, gw=False, typ=2)]
    cloud.device = [_dev(3, 17), _dev(2, 30), _dev(1, 1)]
    cm.run_pass(st, SETTINGS, gw, now=1000.0)
    assert cloud.count("get_notification_settings") == 1
    assert cloud.count("get_messages_by_type") == 1                 # one short page
    sweep = [c for c in cloud.calls if c[0] == "get_messages_by_type"][0]
    assert sweep[1] == ",".join(str(i) for i in range(1, 61)) and sweep[2] == 1
    assert st.cloud_message_events("gw1") == {"3": 17, "2": 30, "1": 1}
    cats = {r["msg_id"]: r["category"] for r in st.cloud_messages("gw1")}
    assert cats == {"3": "SOC alert", "2": "High load", "1": "Grid outage",
                    "9": "FranklinWH announcement"}
    row = next(r for r in st.cloud_messages("gw1") if r["msg_id"] == "9")
    assert row["type"] == 2                                         # kept as an attribute


def test_a_later_pass_asks_only_for_new_ids(st, cloud, gw):
    cloud.messages = [_note(1)]
    cloud.device = [_dev(1, 1)]
    cm.run_pass(st, SETTINGS, gw, now=1000.0)
    cloud.calls.clear()
    cm.run_pass(st, SETTINGS, gw, now=1300.0)                       # nothing new
    assert cloud.count("get_messages_by_type") == 0
    assert cloud.count("get_notification_settings") == 0
    cloud.messages = [_note(2), _note(1)]
    cloud.device = [_dev(2, 10), _dev(1, 1)]
    cm.run_pass(st, SETTINGS, gw, now=1600.0)
    assert cloud.count("get_messages_by_type") == 1
    assert {r["msg_id"]: r["category"] for r in st.cloud_messages("gw1")}["2"] == "Storm"


def test_an_id_the_cloud_cannot_place_is_not_asked_again(st, cloud, gw):
    cloud.messages = [_note(1)]
    cm.run_pass(st, SETTINGS, gw, now=1000.0)
    cloud.messages = [_note(5), _note(1)]                           # not in any event list
    cm.run_pass(st, SETTINGS, gw, now=1300.0)
    cloud.calls.clear()
    cm.run_pass(st, SETTINGS, gw, now=1600.0)
    assert cloud.count("get_messages_by_type") == 0
    assert {r["msg_id"]: r["category"] for r in st.cloud_messages("gw1")}["5"] == "Other"


def test_paging_stops_at_ids_already_known(st, cloud, gw, monkeypatch):
    monkeypatch.setattr(ct, "PAGE_SIZE", 2)
    cloud.device = [_dev(i, 17) for i in range(6, 0, -1)]
    cm.run_pass(st, SETTINGS, gw, now=1000.0)
    assert cloud.count("get_messages_by_type") == 4                 # 3 full pages + empty
    cloud.calls.clear()
    cloud.device = [_dev(7, 3)] + cloud.device
    cm.run_pass(st, SETTINGS, gw, now=1000.0 + ct.REFRESH_S)        # the daily sweep
    pages = [c for c in cloud.calls if c[0] == "get_messages_by_type"]
    assert len(pages) == 2                      # page 1 has 7 (new) and 6; page 2 all known
    assert st.cloud_message_events("gw1")["7"] == 3


def test_the_sweep_runs_again_after_a_new_sign_in(st, cloud, gw, monkeypatch):
    cm.run_pass(st, SETTINGS, gw, now=1000.0)
    cloud.calls.clear()
    monkeypatch.setattr(cloud_status, "LOGINS", 2)                  # a fresh login
    cm.run_pass(st, SETTINGS, gw, now=1300.0)
    assert cloud.count("get_notification_settings") == 1
    assert cloud.count("get_power_cap_config_list") == 1


def test_the_maps_survive_a_restart(st, cloud, gw, tmp_path):
    cloud.messages = [_note(1)]
    cloud.device = [_dev(1, 17)]
    cm.run_pass(st, SETTINGS, gw, now=1000.0)
    st2 = MetricsStore(str(tmp_path / "m.db"))
    assert st2.cloud_message_events("gw1") == {"1": 17}
    assert ct.classes(st2)[1]["name"] == "SOC alert"


def test_a_400_on_the_list_is_not_asked_again(st, cloud, gw):
    async def boom(lang="EN_US"):
        cloud.calls.append(("get_notification_settings",))
        raise RuntimeError("HTTP 400 Bad Request")
    cloud.get_notification_settings = boom
    cm.run_pass(st, SETTINGS, gw, now=1000.0)
    cloud.calls.clear()
    cm.run_pass(st, SETTINGS, gw, now=1000.0 + ct.REFRESH_S)
    assert cloud.count("get_notification_settings") == 0


def test_no_categories_call_without_a_store(cloud, gw):
    cm.run_pass(None, SETTINGS, gw, now=1000.0)
    assert cloud.count("get_messages_by_type") == 0


# ── shown: Logs and Home Assistant ───────────────────────────────────────────────
def test_logs_and_ha_carry_the_category(st, cloud, gw):
    cloud.messages = [_note(1)]
    cloud.device = [_dev(1, 10)]
    cm.run_pass(st, SETTINGS, gw, now=1000.0)
    assert cm.for_view(st.cloud_messages("gw1"))[0]["category"] == "Storm"
    p = cm.ha_payload(st, gw, now=1000.0)
    assert p["category"] == "Storm" and p["type"] == 1


def test_the_ha_sensor_has_a_category_attribute_and_keeps_its_id():
    from franklinwh_direct_connect_bridge.publish import entities
    e = next(x for x in entities.ENTITIES if x["key"] == "last_franklinwh_message")
    assert "'category': value_json.category" in e["attributes"]
    assert "'type': value_json.type" in e["attributes"]
    assert e["name"] == "Last FranklinWH Message"


def test_the_logs_view_shows_a_category():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "src/franklinwh_direct_connect_bridge"
    html = (root / "templates/tabs/logs.html").read_text()
    # #1104: the shared table marks the category chip on app messages; the row carries it
    assert "'app-message-category'" in html
    js = (root / "static/js/logs_tab.js").read_text()
    assert "status: m.category || 'Other'" in js


def test_old_rows_gain_the_column(tmp_path):
    import sqlite3
    p = str(tmp_path / "old.db")
    con = sqlite3.connect(p)
    con.execute("""CREATE TABLE cloud_messages(gateway_id TEXT NOT NULL, msg_id TEXT NOT NULL,
                   title TEXT, content TEXT, type INTEGER, sub_type INTEGER, msg_time TEXT,
                   seen_ts REAL NOT NULL, PRIMARY KEY(gateway_id, msg_id))""")
    con.execute("INSERT INTO cloud_messages VALUES ('gw1','1','t','c',1,0,NULL,5.0)")
    con.commit()
    con.close()
    st = MetricsStore(p)
    row = st.cloud_messages("gw1")[0]
    assert "category" in row and row["category"] is None


# ── the cloud's aPower model table ───────────────────────────────────────────────
def test_the_power_cap_table_by_model_code():
    t = ct.parse_power_cap(POWER_CAP)
    assert t[2] == {"code": 2, "model": "aPower X", "rated_kwh": 13.6, "charge_kw": 5.0,
                    "discharge_kw": 5.0, "derate": False}
    assert t[22]["model"] == "aPower 2 (SH)" and t[22]["discharge_kw"] == 11.5
    assert t[20]["derate"] is True
    assert ct.parse_power_cap(None) == {} and ct.parse_power_cap({"result": None}) == {}


def test_the_table_is_read_once_per_sign_in_and_daily(st, cloud, gw):
    cm.run_pass(st, SETTINGS, gw, now=1000.0)
    cm.run_pass(st, SETTINGS, gw, now=1300.0)
    assert cloud.count("get_power_cap_config_list") == 1
    assert ct.power_cap(st)[21]["model"] == "aPower S"
    cm.run_pass(st, SETTINGS, gw, now=1000.0 + ct.REFRESH_S)
    assert cloud.count("get_power_cap_config_list") == 2


def test_a_failed_table_read_keeps_the_last_one(st, cloud, gw):
    cm.run_pass(st, SETTINGS, gw, now=1000.0)
    cloud.cap_exc = RuntimeError("timeout")
    cm.run_pass(st, SETTINGS, gw, now=1000.0 + ct.REFRESH_S)
    assert ct.power_cap(st)[2]["rated_kwh"] == 13.6


# ── how System Setup resolves the aPower model ───────────────────────────────────
from franklinwh_direct_connect_bridge import system_setup as ss  # noqa: E402


@pytest.fixture
def derived():
    ss._derive_cache.clear()
    ss._derive_cache["h1"] = (float("inf"), {
        "apower_model": "aPower X", "_apower_models": ["aPower X-01-AU", "aPower X-01-AU"],
        "_apower_codes": [2, 2],
        "_sources": {"apower": "Read from the gateway's list of aPowers (model code 2, 2)"}})
    yield
    ss._derive_cache.clear()


def test_with_the_cloud_table_the_model_and_capacity_come_from_it(st, derived):
    ct.store_power_cap(st, POWER_CAP, now=1.0)
    v = ss.values(st, None, "gw1", None) | {}
    r = ss.apower(st, "gw1", "h1")
    assert r["source"] == "cloud" and r["model"] == "aPower X"
    assert r["units"] == ["aPower X", "aPower X"]
    assert ss.cached_capacity_kwh(st, "gw1", "h1") == 27.2          # 2 × 13.6 kWh
    assert ss.cached_apower_model(st, "gw1", "h1") == "aPower X"
    assert r["charge_kw"] == 10.0 and r["discharge_kw"] == 10.0     # per unit × 2
    assert "cloud" in r["note"].lower() and v is not None


def test_without_the_cloud_the_local_value_is_a_prefill_to_confirm(st, derived):
    r = ss.apower(st, "gw1", "h1")
    assert r["source"] == "local" and r["model"] == "aPower X" and r["confirm"] is True
    vals = ss.values(st, types.SimpleNamespace(), "gw1", "h1")
    assert vals["apower_model"] == "aPower X"
    assert vals["_prefill"] == {"apower_model": True}


def test_your_system_setup_answer_wins(st, derived):
    ct.store_power_cap(st, POWER_CAP, now=1.0)
    ss.update(st, "gw1", {"apower_model": "aPower S"})
    r = ss.apower(st, "gw1", "h1")
    assert r["source"] == "user" and r["model"] == "aPower S" and r["confirm"] is False
    assert ss.cached_capacity_kwh(st, "gw1", "h1") == 30.0          # 2 × the spec's 15 kWh


def test_a_code_missing_from_the_cloud_table_falls_back(st):
    ss._derive_cache.clear()
    ss._derive_cache["h1"] = (float("inf"), {"_apower_models": [None], "_apower_codes": [99]})
    ct.store_power_cap(st, POWER_CAP, now=1.0)
    r = ss.apower(st, "gw1", "h1")
    assert r["source"] is None and r["model"] is None
    ss._derive_cache.clear()


def test_the_card_asks_to_confirm_a_local_prefill(st, derived):
    from franklinwh_direct_connect_bridge import install_profile as ip
    vals = ss.values(st, types.SimpleNamespace(), "gw1", "h1")
    card = ip.card("gw1", "Home", {"apower_count": 2}, vals, modes=[], off_grid=False)
    q = next(q for q in card["questions"] if q["key"] == "apower_model")
    assert q["value"] == "aPower X" and q["answered"] is False
    assert "please confirm" in q["help"].lower()


def test_the_card_does_not_ask_when_the_cloud_table_names_it(st, derived):
    from franklinwh_direct_connect_bridge import install_profile as ip
    ct.store_power_cap(st, POWER_CAP, now=1.0)
    vals = ss.values(st, types.SimpleNamespace(), "gw1", "h1")
    card = ip.card("gw1", "Home", {"apower_count": 2}, vals, modes=[], off_grid=False)
    assert "apower_model" not in [q["key"] for q in card["questions"]]
    bat = next(f for f in card["facts"] if f["key"] == "batteries")
    assert bat["value"] == "2 aPower X" and "cloud" in bat["source"].lower()
