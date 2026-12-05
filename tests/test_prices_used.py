"""Prices used (owner approved 2026-12-05): one strip on Smart Dispatch → Next 48 h, Plan and the
Prices tab that says which prices the view uses: the source (Dynamic tariff from AEMO NEM or a
Home Assistant entity, the FranklinWH TOU rates, or the billing plan), the meter, the retailer
and plan, the tariff type, when the price was last updated and how many hours it covers. A
missing meter or plan is shown as "not set", never hidden."""
import datetime as dt
import json
import pathlib
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import (aemo_nem, app as app_module, client as client_module,
                                              cloud_tou, config, db, dynamic_price, environment,
                                              price_series)
from franklinwh_direct_connect_bridge.db import MetricsStore

from test_billing_bill_613 import _store
from test_cloud_tou_rates_656 import detail
from test_smart_dispatch_p1 import st  # noqa: F401  (fixture)

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
TZ = ZoneInfo("Australia/Sydney")
NOW = dt.datetime(2026, 12, 2, 16, 10, tzinfo=TZ).timestamp()      # a Wednesday, 16:10
NO_SOURCE = SimpleNamespace()
NEM = SimpleNamespace(nem_region="NSW1")
AUD = {"unit_of_measurement": "AUD/kWh"}


def _ha_settings(feedin=True):
    return SimpleNamespace(
        nem_region="", tariff_price_entity="ha:i1:sensor.r_general_price",
        tariff_feedin_entity="ha:i1:sensor.r_feed_in_price" if feedin else "",
        tariff_price_forecast_entity="ha:i1:sensor.r_general_forecast",
        tariff_feedin_forecast_entity="ha:i1:sensor.r_feed_in_forecast" if feedin else "",
        tariff_price_descriptor_entity="", tariff_feedin_descriptor_entity="",
        tariff_renewables_entity="", price_spike_entity="", demand_window_entity="",
        price_buy_name="General", price_sell_name="Feed-in")


def _iso(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).isoformat()


def _fc(hours, price=0.25):
    """An Amber forecast: half hours from the start of this hour for ``hours`` hours."""
    t0 = int(NOW) // 3600 * 3600
    return {"state": str(price), "attributes": {**AUD, "forecasts": [
        {"start_time": _iso(t0 + i * 1800), "end_time": _iso(t0 + (i + 1) * 1800),
         "per_kwh": price} for i in range(hours * 2)]}}


def _ha_states(monkeypatch, hours=25, feedin=True):
    states = {
        "ha:i1:sensor.r_general_price": {"state": "0.25", "attributes": {
            **AUD, "friendly_name": "Amber General Price"},
            "last_changed": _iso(NOW - 180)},
        "ha:i1:sensor.r_general_forecast": _fc(hours),
    }
    if feedin:
        states["ha:i1:sensor.r_feed_in_price"] = {"state": "0.05", "attributes": AUD}
        states["ha:i1:sensor.r_feed_in_forecast"] = _fc(hours, 0.05)
    monkeypatch.setattr(dynamic_price, "_states",
                        lambda store, ids: {i: states[i] for i in ids if i in states})


def _no_tariff(st):
    st.update_meter("m1", tariff_id=None)
    for t in st.tariffs():
        st.delete_tariff(t["id"])


def _text(pu):
    return " · ".join(p["text"] for p in pu["parts"])


def test_billing_plan(tmp_path):
    st = _store(tmp_path)
    pu = dynamic_price.prices_used(NO_SOURCE, st, "gwA", NOW, 48)
    assert pu["kind"] == "billing" and pu["label"] == "Billing plan"
    assert pu["meter"] == "Meter 1" and pu["retailer"] == "Example Energy"
    assert pu["plan"] == "Flat 30c" and pu["tariff_type"] == "Flat"
    assert pu["coverage"] == {"hours": 48, "buy": 48, "sell": 48}
    assert pu["timezone"] == "Australia/Sydney"
    assert _text(pu).startswith("Billing plan · Meter Meter 1 · Example Energy Flat 30c · Flat")
    assert _text(pu).endswith("priced 48 of 48 h")
    assert pu["link"] == {"tab": "energy_costs", "sub": "plans", "meter": "m1"}
    assert pu["notes"] == []


def test_franklinwh_tou_copy(tmp_path):
    st = _store(tmp_path)
    _no_tariff(st)
    s = cloud_tou.schedule(detail())
    st.save_cloud_tou("gwA", NOW - 3600, s["cloud_updated"], cloud_tou._digest(s), "start",
                      json.dumps(s))
    pu = dynamic_price.prices_used(NO_SOURCE, st, "gwA", NOW, 48)
    assert pu["kind"] == "fwh_tou" and pu["label"] == "FranklinWH TOU rates"
    assert pu["detail"] == "copy dated 2 Dec 2026"
    assert pu["tariff_type"] == "TOU" and pu["plan"] is None
    assert pu["updated_at"] == int(NOW - 3600)
    t = _text(pu)
    assert "FranklinWH TOU rates · copy dated 2 Dec 2026 · Meter Meter 1 · Plan not set · TOU" in t
    assert "updated 15:10" in t and "priced 48 of 48 h" in t


def test_nem_without_a_sell_price(tmp_path, monkeypatch):
    st = _store(tmp_path)
    st.update_tariff("t1", pricing={"kind": "dynamic"})
    monkeypatch.setattr(aemo_nem, "spot_price", lambda r: {"price_c_kwh": 8.5, "region": r})
    price_series.record(st, "gwA", {"buy": 0.085}, NOW - 120, "nem")
    pu = dynamic_price.prices_used(NEM, st, "gwA", NOW, 48)
    assert pu["kind"] == "dynamic" and pu["source"] == "nem" and pu["region"] == "NSW1"
    assert pu["label"] == "Dynamic tariff" and pu["detail"] == "NEM NSW1 spot"
    assert pu["tariff_type"] == "Dynamic"
    assert pu["coverage"] == {"hours": 48, "buy": 1, "sell": 0}     # the price now only
    assert pu["updated_at"] == int(NOW - 120)                      # the bridge last saw it
    assert pu["notes"] == ["export uses the buy price"]
    t = _text(pu)
    assert t.startswith("Dynamic tariff · NEM NSW1 spot · Meter Meter 1 · Example Energy Flat 30c"
                        " · Dynamic · updated 16:08")
    assert "priced 1 of 48 h" in t and t.endswith("export uses the buy price")
    assert pu["link"] == {"tab": "energy_costs", "sub": "dynamic", "meter": "m1"}


def test_home_assistant_entity_and_coverage(tmp_path, monkeypatch):
    st = _store(tmp_path)
    st.update_tariff("t1", pricing={"kind": "dynamic"})
    _ha_states(monkeypatch, hours=25)
    pu = dynamic_price.prices_used(_ha_settings(), st, "gwA", NOW, 48)
    assert pu["source"] == "ha" and pu["entity"] == "sensor.r_general_price"
    assert pu["detail"] == "HA entity Amber General Price"
    assert pu["coverage"] == {"hours": 48, "buy": 25, "sell": 25}
    assert pu["updated_at"] == int(NOW - 180)          # nothing recorded: the entity's change
    assert pu["notes"] == []
    assert "priced 25 of 48 h" in _text(pu)


def test_home_assistant_without_a_feed_in_entity(tmp_path, monkeypatch):
    st = _store(tmp_path)
    st.update_tariff("t1", pricing={"kind": "dynamic"})
    _ha_states(monkeypatch, hours=10, feedin=False)
    pu = dynamic_price.prices_used(_ha_settings(feedin=False), st, "gwA", NOW, 24)
    assert pu["coverage"] == {"hours": 24, "buy": 10, "sell": 0}
    assert pu["notes"] == ["export uses the buy price"]


def test_home_assistant_without_a_friendly_name_shows_the_id(tmp_path, monkeypatch):
    st = _store(tmp_path)
    st.update_tariff("t1", pricing={"kind": "dynamic"})
    monkeypatch.setattr(dynamic_price, "_states", lambda store, ids: {})
    pu = dynamic_price.prices_used(_ha_settings(), st, "gwA", NOW, 48)
    assert pu["detail"] == "HA entity sensor.r_general_price"
    assert pu["coverage"]["buy"] == 0


def test_a_given_summary_is_used_without_reading_again(tmp_path, monkeypatch):
    st = _store(tmp_path)
    st.update_tariff("t1", pricing={"kind": "dynamic"})
    _ha_states(monkeypatch, hours=5)
    s = dynamic_price.summary(_ha_settings(), st, NOW, hours=48)

    def boom(*a, **k):
        raise AssertionError("read again")
    monkeypatch.setattr(dynamic_price, "_states", boom)
    pu = dynamic_price.prices_used(_ha_settings(), st, "gwA", NOW, 48, dyn=s)
    assert pu["coverage"]["buy"] == 5 and pu["detail"] == "HA entity Amber General Price"


def test_missing_meter_and_plan_are_shown_as_not_set(tmp_path, monkeypatch):
    st = MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(aemo_nem, "spot_price", lambda r: {"price_c_kwh": 8.5})
    pu = dynamic_price.prices_used(NEM, st, "gwX", NOW, 48)
    assert pu["meter"] is None and pu["plan"] is None
    t = _text(pu)
    assert "Meter not set" in t and "Plan not set" in t
    assert pu["link"]["sub"] == "dynamic" and pu["link"]["meter"] is None


def test_no_prices_at_all(tmp_path):
    st = _store(tmp_path)
    _no_tariff(st)
    pu = dynamic_price.prices_used(NO_SOURCE, st, "gwA", NOW, 48)
    assert pu["kind"] is None and pu["label"] == "No prices set up"
    assert pu["coverage"] == {"hours": 48, "buy": 0, "sell": 0}
    assert "Plan not set" in _text(pu) and "Tariff type not set" in _text(pu)


def test_never_raises(monkeypatch):
    pu = dynamic_price.prices_used(NO_SOURCE, None, None, NOW, 48)
    assert pu["kind"] is None and "Meter not set" in _text(pu)


# ── the endpoints ───────────────────────────────────────────────────────────────────────

def _client(tmp_path, monkeypatch, st):
    monkeypatch.setattr(environment, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "_settings", None)
    monkeypatch.setattr(db, "get_store", lambda s: st)
    monkeypatch.setattr(client_module, "writes_enabled", lambda s: True)
    return TestClient(app_module.create_app())


def test_the_prices_endpoint_has_it(tmp_path, monkeypatch):
    st = _store(tmp_path)
    r = _client(tmp_path, monkeypatch, st).get("/api/prices/days")
    assert r.status_code == 200
    pu = r.json()["prices_used"]
    assert pu["kind"] == "billing" and pu["plan"] == "Flat 30c" and pu["coverage"]["hours"] == 48


def test_model_and_plan_have_it(st, monkeypatch):
    from franklinwh_direct_connect_bridge import forecast_model, smart_dispatch
    from test_smart_dispatch_p1 import NOW as SD_NOW, tariff
    tariff(st)
    m = forecast_model.view(st, None, "gw1", SD_NOW)
    assert m["prices_used"]["kind"] == "billing" and m["prices_used"]["coverage"]["hours"] == 48
    assert any("Prices from" in a for a in m["assumptions"])        # the bullet stays
    v = smart_dispatch.view(st, None, "gw1", SD_NOW)
    assert v["prices_used"]["kind"] == "billing" and v["prices_used"]["coverage"]["hours"] == 24


def test_model_reads_the_dynamic_source_once(st, monkeypatch):
    from franklinwh_direct_connect_bridge import forecast_model
    from test_smart_dispatch_p1 import NOW as SD_NOW, tariff
    tariff(st)
    for t in st.tariffs():
        st.update_tariff(t["id"], pricing={"kind": "dynamic"})
    calls = []
    monkeypatch.setattr(aemo_nem, "spot_price",
                        lambda r: calls.append(r) or {"price_c_kwh": 8.5})
    m = forecast_model.view(st, NEM, "gw1", SD_NOW)
    assert m["prices_used"]["detail"] == "NEM NSW1 spot"
    assert len(calls) == 1



# ── the UI ──────────────────────────────────────────────────────────────────────────────

def test_the_strip_is_on_next_48h_plan_and_prices():
    part = (PKG / "templates/partials/prices_used.html").read_text()
    js = (PKG / "static/js/prices_used.js").read_text()
    sd = (PKG / "templates/tabs/smart_dispatch.html").read_text()
    pr = (PKG / "templates/tabs/prices.html").read_text()
    idx = (PKG / "templates/index.html").read_text()
    assert "Prices used:" in part and "Change" in part and "flex-wrap" in part
    assert "prices_used_strip('m && m.prices_used', 'prices-used-model')" in sd
    assert "prices_used_strip('v && v.prices_used', 'prices-used-plan')" in sd
    assert "prices_used_strip('d && d.prices_used', 'prices-used-prices')" in pr
    assert "static/js/prices_used.js" in idx
    assert "agoText" in js and "fwh-open-billing" in js
    # the Assumptions bullet is kept
    assert "(the Prices tab's source)" in (PKG / "forecast_model.py").read_text()
    ec = (PKG / "templates/tabs/energy_costs.html").read_text()
    assert "$event.detail.meter" in ec
