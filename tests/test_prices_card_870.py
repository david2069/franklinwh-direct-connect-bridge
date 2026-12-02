"""#870 part 3 (owner 2026-11-30): "The Summary sub-tab should summarise the pricing for now and
forecast in Smart Dispatch like should have forecast pricing (if available)". One Prices card,
on Billing & Utilities → Summary and on Smart Dispatch: the buy and sell price now under the
retailer's names, the descriptor and renewables when the source has them, and the forecast's
low and high; "No forecast from this source" otherwise."""
import datetime as dt
import pathlib
from types import SimpleNamespace

from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import aemo_nem, app as app_module, config, db
from franklinwh_direct_connect_bridge import client as client_module
from franklinwh_direct_connect_bridge import dynamic_price, environment
from franklinwh_direct_connect_bridge.db import MetricsStore

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
T = PKG / "templates"
CARD = (T / "partials" / "prices_card.html").read_text()
JS = (PKG / "static" / "js" / "prices_card.js").read_text()
EC = (T / "tabs" / "energy_costs.html").read_text()
SD = (T / "tabs" / "smart_dispatch.html").read_text()
INDEX = (T / "index.html").read_text()

NOW = dt.datetime(2026, 11, 30, 10, 0, tzinfo=dt.timezone.utc).timestamp()
AUD = {"unit_of_measurement": "AUD/kWh"}


def _iso(h):
    return dt.datetime.fromtimestamp(NOW + h * 3600, dt.timezone.utc).isoformat()


def _fc(prices, start_h=-0.5):
    """An Amber forecast sensor: 30-minute intervals in $/kWh from ``start_h`` hours."""
    return {"state": str(prices[0]), "attributes": {**AUD, "forecasts": [
        {"start_time": _iso(start_h + i / 2), "end_time": _iso(start_h + (i + 1) / 2),
         "per_kwh": p, "descriptor": "low"} for i, p in enumerate(prices)]}}


def test_a_forecast_attribute_becomes_intervals_in_cents():
    iv = dynamic_price.forecast_intervals(_fc([0.30, 0.10, 0.45, 0.20]), NOW)
    # the interval that ended before now is dropped; $/kWh -> c/kWh
    assert [round(i["c_kwh"], 2) for i in iv] == [10.0, 45.0, 20.0]
    assert iv[0]["start"] == int(NOW) - 0 and iv[0]["end"] == int(NOW) + 1800
    assert dynamic_price.forecast_intervals({"state": "0.2", "attributes": AUD}, NOW) == []
    far = dynamic_price.forecast_intervals(_fc([0.1] * 60), NOW, hours=24)
    assert max(i["start"] for i in far) < NOW + 24 * 3600


def test_the_low_and_high_say_when():
    iv = dynamic_price.forecast_intervals(_fc([0.30, 0.10, 0.45, 0.20]), NOW)
    s = dynamic_price.forecast_stats(iv)
    assert s["low"] == {"c_kwh": 10.0, "start": int(NOW)}
    assert s["high"] == {"c_kwh": 45.0, "start": int(NOW) + 1800}
    assert dynamic_price.forecast_stats([]) is None


S_HA = SimpleNamespace(
    nem_region="", tariff_price_entity="ha:i1:sensor.r_general_price",
    tariff_feedin_entity="ha:i1:sensor.r_feed_in_price",
    tariff_price_forecast_entity="ha:i1:sensor.r_general_forecast",
    tariff_feedin_forecast_entity="ha:i1:sensor.r_feed_in_forecast",
    tariff_price_descriptor_entity="ha:i1:sensor.r_general_price_descriptor",
    tariff_feedin_descriptor_entity="", tariff_renewables_entity="ha:i1:sensor.r_renewables",
    price_spike_entity="", demand_window_entity="",
    price_buy_name="General", price_sell_name="Feed-in")


def test_summary_from_home_assistant(monkeypatch):
    states = {
        "ha:i1:sensor.r_general_price": {"state": "0.2117", "attributes": AUD},
        "ha:i1:sensor.r_feed_in_price": {"state": "0.1347", "attributes": AUD},
        "ha:i1:sensor.r_general_forecast": _fc([0.30, 0.10, 0.45]),
        "ha:i1:sensor.r_feed_in_forecast": _fc([0.05, 0.02, 0.12]),
        "ha:i1:sensor.r_general_price_descriptor": {"state": "low", "attributes": {}},
        "ha:i1:sensor.r_renewables": {"state": "34.4", "attributes": {}},
    }
    monkeypatch.setattr(dynamic_price, "_states", lambda store, ids: {i: states[i] for i in ids if i in states})
    out = dynamic_price.summary(S_HA, None, NOW)
    assert out["source"] == "ha" and out["names"] == {"buy": "General", "sell": "Feed-in"}
    assert out["now"]["buy_c_kwh"] == 21.17 and out["now"]["sell_c_kwh"] == 13.47
    assert out["now"]["buy_descriptor"] == "low" and out["now"]["renewables_pct"] == 34.4
    assert out["now"]["sell_descriptor"] is None
    assert out["has_forecast"] is True
    assert out["stats"]["buy"]["high"]["c_kwh"] == 45.0
    assert out["stats"]["sell"]["low"]["c_kwh"] == 2.0
    assert len(out["forecast"]["buy"]) == 2


def test_summary_from_ausnem_has_no_forecast(monkeypatch):
    monkeypatch.setattr(aemo_nem, "spot_price", lambda r: {"price_c_kwh": 8.5, "settlement": "10:00"})
    s = SimpleNamespace(**{**vars(S_HA), "tariff_price_entity": "", "tariff_feedin_entity": "",
                           "nem_region": "NSW1", "price_buy_name": "", "price_sell_name": ""})
    out = dynamic_price.summary(s, None, NOW)
    assert out["source"] == "nem" and out["names"] == {"buy": "Buy", "sell": "Sell"}
    assert out["now"]["buy_c_kwh"] == 8.5 and out["now"]["sell_c_kwh"] is None
    assert out["has_forecast"] is False and out["stats"] == {"buy": None, "sell": None}


def test_summary_without_a_source():
    s = SimpleNamespace(**{**vars(S_HA), "tariff_price_entity": "", "nem_region": ""})
    out = dynamic_price.summary(s, None, NOW)
    assert out["source"] is None and out["now"]["buy_c_kwh"] is None


def test_the_api(tmp_path, monkeypatch):
    st = MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(environment, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "_settings", None)
    monkeypatch.setattr(db, "get_store", lambda s: st)
    monkeypatch.setattr(client_module, "writes_enabled", lambda s: True)
    r = TestClient(app_module.create_app()).get("/api/prices/summary")
    assert r.status_code == 200, r.text
    assert {"source", "names", "now", "forecast", "stats", "has_forecast"} <= set(r.json())


def test_one_card_on_summary_and_smart_dispatch():
    assert "{% macro prices_card(" in CARD and 'x-data="pricesCard(' in CARD
    assert "function pricesCard(" in JS and "api/prices/summary" in JS
    assert "static/js/prices_card.js" in INDEX
    i = EC.index("plan_card(")                             # Prices sit inside Your plan (#912)
    assert EC.rfind("sub === 'summary'", 0, i) > EC.rfind("sub === 'detail'", 0, i)
    assert "plan_card('smart_dispatch'" in SD                 # inside Your plan (#912)
    assert "No forecast from this source" in CARD
    assert "sideLabel(side)" in CARD and "this.d.names[side]" in JS   # the retailer's names (#912)
    assert "fwh-open-billing" in CARD                          # change it on Dynamic tariff
