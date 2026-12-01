"""#870 part 2 (owner 2026-11-30): "The HEMS / Smart Dispatch should use the Forecast Buy
(Import or General) or Sell (Export aka Feed-in)". A Dynamic (live) plan is priced from the
Dynamic tariff source: the price now, then the forecast's intervals; past the forecast the last
price is carried forward (estimate). Each step says where its price came from (hems 0.3.3)."""
import datetime as dt
import pathlib
from types import SimpleNamespace

from franklinwh_direct_connect_bridge import aemo_nem, dynamic_price, smart_dispatch

from test_smart_dispatch_p1 import NOW, st, tariff  # noqa: F401  (fixture)

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
AUD = {"unit_of_measurement": "AUD/kWh"}
DYN = {"kind": "dynamic", "dynamic": {"source": "ha"}, "seasons": [],
       "default_rate": {"buy": None, "sell": None}}
HA = SimpleNamespace(tariff_price_entity="ha:i1:sensor.r_general_price",
                     tariff_feedin_entity="ha:i1:sensor.r_feed_in_price",
                     tariff_price_forecast_entity="ha:i1:sensor.r_general_forecast",
                     tariff_feedin_forecast_entity="ha:i1:sensor.r_feed_in_forecast",
                     tariff_price_descriptor_entity="", tariff_feedin_descriptor_entity="",
                     tariff_renewables_entity="", price_spike_entity="", demand_window_entity="",
                     nem_region="", price_buy_name="General", price_sell_name="Feed-in",
                     latitude=None, longitude=None, solar_kwp=None)


def _iso(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).isoformat()


def _fc(prices, start):
    """An Amber forecast sensor: 30-minute intervals in $/kWh from ``start``."""
    return {"state": str(prices[0]), "attributes": {**AUD, "forecasts": [
        {"start_time": _iso(start + i * 1800), "end_time": _iso(start + (i + 1) * 1800),
         "per_kwh": p} for i, p in enumerate(prices)]}}


def _ha(monkeypatch, buy=(0.40, 0.10, 0.55), sell=(0.06, -0.02, 0.15)):
    nxt = int(NOW) // 1800 * 1800 + 1800
    states = {"ha:i1:sensor.r_general_price": {"state": "0.30", "attributes": AUD},
              "ha:i1:sensor.r_feed_in_price": {"state": "0.05", "attributes": AUD},
              "ha:i1:sensor.r_general_forecast": _fc(list(buy), nxt),
              "ha:i1:sensor.r_feed_in_forecast": _fc(list(sell), nxt)}
    monkeypatch.setattr(dynamic_price, "_states",
                        lambda store, ids: {i: states[i] for i in ids if i in states})
    return nxt


def test_the_price_book_is_now_then_the_forecast(monkeypatch):
    nxt = _ha(monkeypatch)
    book = dynamic_price.price_book(HA, None, NOW)
    now = book.at(NOW)
    assert (now["import"], now["export"], now["kind"]) == (0.30, 0.05, "actual")
    f = book.at(nxt + 1800)
    assert (f["import"], f["export"], f["kind"]) == (0.10, -0.02, "forecast")
    later = book.at(nxt + 5 * 3600)
    assert (later["import"], later["kind"]) == (0.55, "estimate")


def test_ausnem_is_the_spot_price_carried_forward(monkeypatch):
    monkeypatch.setattr(aemo_nem, "spot_price", lambda r: {"price_c_kwh": 8.5})
    s = SimpleNamespace(**{**vars(HA), "tariff_price_entity": "", "nem_region": "NSW1"})
    book = dynamic_price.price_book(s, None, NOW)
    now = book.at(NOW)
    assert (now["import"], now["export"]) == (0.085, 0.085)       # sell = buy, as billing
    assert book.at(NOW + 6 * 3600)["kind"] == "estimate"


def test_without_a_source_there_is_no_book():
    s = SimpleNamespace(**{**vars(HA), "tariff_price_entity": "", "nem_region": ""})
    assert dynamic_price.price_book(s, None, NOW) is None


def test_a_dynamic_plan_is_planned_on_the_forecast(st, monkeypatch):  # noqa: F811
    nxt = _ha(monkeypatch)
    tariff(st, DYN)
    smart_dispatch.save(st, "gw1", {"objective": "lowest_cost", "grid_charge": "allowed"})
    v = smart_dispatch.view(st, HA, "gw1", NOW)
    assert v["facts"]["dynamic"] is True
    steps = {s["start"]: s for s in v["result"]["steps"]}
    first = v["result"]["steps"][0]
    assert (first["import_price"], first["price_kind"]) == (0.30, "actual")
    assert (steps[nxt + 1800]["import_price"], steps[nxt + 1800]["export_price"]) == (0.10, -0.02)
    assert steps[nxt + 1800]["price_kind"] == "forecast"
    assert steps[nxt + 6 * 3600]["price_kind"] == "estimate"
    assert any(a.startswith("Prices: General and Feed-in from the forecast for 3 of 48 steps")
               for a in v["result"]["assumptions"])


def test_a_dynamic_plan_without_a_source_asks_for_one(st):  # noqa: F811
    tariff(st, DYN)
    s = SimpleNamespace(**{**vars(HA), "tariff_price_entity": "", "nem_region": ""})
    v = smart_dispatch.view(st, s, "gw1", NOW)
    assert [m["key"] for m in v["missing"]] == ["prices"]
    assert (v["missing"][0]["tab"], v["missing"][0]["sub"]) == ("energy_costs", "dynamic")
    assert v["result"] is None


def test_a_static_plan_is_unchanged(st):  # noqa: F811
    tariff(st)
    v = smart_dispatch.view(st, HA, "gw1", NOW)
    assert {s["price_kind"] for s in v["result"]["steps"]} == {"static"}
    assert not any(a.startswith("Prices:") for a in v["result"]["assumptions"])


def test_the_steps_table_says_where_a_dynamic_price_came_from():
    html = (PKG / "templates/tabs/smart_dispatch.html").read_text()
    assert "priceKindLabel(s.price_kind)" in html
    assert "detail: { sub: m.sub }" in html                    # Open: the Dynamic tariff sub-tab
    js = (PKG / "static/js/smart_dispatch_tab.js").read_text()
    assert "priceKindLabel(" in js
