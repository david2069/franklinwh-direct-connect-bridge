"""#893 phase 1 (owner 2026-12-01, layout 2026-12-02): a Prices tab, shown when a price source is
set (like Solar with solar). It follows the Solar Forecast layout: Today and Tomorrow cards
(the average buy and feed-in price, the cheapest and dearest times, how long the price is
negative; today's actual so far from the recorded prices), and a 48-hour chart of buy and
feed-in steps with a Now line, renewables on a % axis, the past from the recorded prices
(#910) and the solar forecast underneath. Tomorrow before its forecast is out says so and
shows no guessed price."""
import datetime as dt
import pathlib
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import app as app_module, config, db, dynamic_price
from franklinwh_direct_connect_bridge import client as client_module
from franklinwh_direct_connect_bridge import environment, price_series, tab_access
from franklinwh_direct_connect_bridge.db import MetricsStore

from test_billing_bill_613 import _store
from test_prices_card_870 import AUD, S_HA

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
T = PKG / "templates"
INDEX = (T / "index.html").read_text()
APP = (PKG / "static" / "js" / "app.js").read_text()
TZ = ZoneInfo("Australia/Sydney")
NOW = dt.datetime(2026, 12, 2, 13, 10, tzinfo=TZ).timestamp()     # 13:10 local
MIDNIGHT = dt.datetime(2026, 12, 2, tzinfo=TZ).timestamp()
TOMORROW = dt.datetime(2026, 12, 3, tzinfo=TZ).timestamp()


def _iso(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).isoformat()


def _fc(prices, start, extra=None):
    """An Amber forecast sensor: 30-minute intervals in $/kWh from ``start``."""
    return {"state": str(prices[0]), "attributes": {**AUD, "forecasts": [
        {"start_time": _iso(start + i * 1800), "end_time": _iso(start + (i + 1) * 1800),
         "per_kwh": p, **((extra or {}) if i == 0 else {})} for i, p in enumerate(prices)]}}


def _ha(monkeypatch, buy_fc, sell_fc, spike="off"):
    states = {
        "ha:i1:sensor.r_general_price": {"state": "0.2117", "attributes": AUD},
        "ha:i1:sensor.r_feed_in_price": {"state": "0.05", "attributes": AUD},
        "ha:i1:sensor.r_general_forecast": buy_fc,
        "ha:i1:sensor.r_feed_in_forecast": sell_fc,
        "ha:i1:sensor.r_renewables": {"state": "61", "attributes": {}},
        "ha:i1:binary_sensor.r_price_spike": {"state": spike, "attributes": {}},
    }
    monkeypatch.setattr(dynamic_price, "_states",
                        lambda store, ids: {i: states[i] for i in ids if i in states})


S = SimpleNamespace(**{**vars(S_HA), "price_spike_entity": "ha:i1:binary_sensor.r_price_spike"})
START = int(NOW) // 1800 * 1800                                    # 13:00


def test_a_forecast_interval_keeps_renewables_and_the_predicted_range():
    iv = dynamic_price.forecast_intervals(
        _fc([0.30, 0.10], START, {"renewables": 61, "range_min": 0.2, "range_max": 0.4}), NOW)
    assert iv[0]["renewables"] == 61 and (iv[0]["lo"], iv[0]["hi"]) == (20.0, 40.0)
    assert "lo" not in iv[1] and "renewables" not in iv[1]          # only what the source gives


def test_today_and_tomorrow_from_the_forecast(monkeypatch):
    # 13:00 to 24:00 today, then tomorrow to 02:00: tomorrow's forecast isn't complete
    n = int((TOMORROW + 2 * 3600 - START) // 1800)
    buy = [0.30] * n
    buy[2] = -0.04                                                   # 14:00-14:30 negative
    buy[10] = 0.90                                                   # 18:00-18:30 dearest
    _ha(monkeypatch, _fc(buy, START), _fc([0.05] * n, START))
    out = dynamic_price.days(S, None, NOW, TZ)
    today, tomorrow = out["days"]
    assert (today["start"], today["end"], tomorrow["end"]) == (
        int(MIDNIGHT), int(TOMORROW), int(TOMORROW + 86400))
    assert today["buy"]["low"] == {"c_kwh": -4.0, "start": START + 3600}
    assert today["buy"]["high"] == {"c_kwh": 90.0, "start": START + 5 * 3600}
    assert today["buy"]["negative_s"] == 1800
    assert today["sell"]["avg"] == 5.0
    assert tomorrow["forecast_to"] == int(TOMORROW + 2 * 3600) and tomorrow["complete"] is False
    assert tomorrow["buy"]["avg"] == 30.0
    assert out["now"]["renewables_pct"] == 61 and out["now"]["price_spike"] is False
    assert out["has_forecast_source"] is True
    assert out["intervals"][0]["start"] == int(NOW)                  # from now, not 13:00


def test_tomorrow_not_published_yet(monkeypatch):
    _ha(monkeypatch, _fc([0.30] * 4, START), _fc([0.05] * 4, START))
    out = dynamic_price.days(S, None, NOW, TZ)
    tomorrow = out["days"][1]
    assert tomorrow["buy"] is None and tomorrow["sell"] is None      # no guessed prices
    assert tomorrow["forecast_to"] is None and out["has_forecast_source"] is True


def test_ausnem_has_no_forecast(monkeypatch):
    from franklinwh_direct_connect_bridge import aemo_nem
    monkeypatch.setattr(aemo_nem, "spot_price", lambda r: {"price_c_kwh": 8.5})
    s = SimpleNamespace(**{**vars(S), "tariff_price_entity": "", "nem_region": "NSW1"})
    out = dynamic_price.days(s, None, NOW, TZ)
    assert out["source"] == "nem" and out["has_forecast_source"] is False
    assert out["now"]["buy_c_kwh"] == 8.5 and out["intervals"] == []


def test_today_so_far_from_the_recorded_prices(tmp_path, monkeypatch):
    st = _store(tmp_path)
    st.update_tariff("t1", pricing={"kind": "dynamic", "dynamic": {"source": "ha"}})
    t = int(MIDNIGHT) + 9 * 3600                                     # 09:00 to 13:10
    for i in range(0, 250 * 60, 60):
        price_series.record(st, "gwA", {"buy": 0.20 if i < 7200 else 0.40, "sell": 0.05},
                            t + i, source="ha")
    _ha(monkeypatch, _fc([0.30] * 4, START), _fc([0.05] * 4, START))
    out = dynamic_price.days(S, st, NOW, TZ, meter_id="m1")
    assert out["actual"][0] == {"start": t, "end": t + 7200, "buy": 20.0, "sell": 5.0}
    so_far = out["days"][0]["actual"]
    assert so_far["from"] == t and 29.0 < so_far["buy_avg"] < 31.0  # 2 h at 20c, ~2 h at 40c
    assert out["days"][1]["actual"] is None


def _client(tmp_path, monkeypatch, st):
    monkeypatch.setattr(environment, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "_settings", None)
    monkeypatch.setattr(db, "get_store", lambda s: st)
    monkeypatch.setattr(client_module, "writes_enabled", lambda s: True)
    return TestClient(app_module.create_app())


def test_the_api(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch, MetricsStore(str(tmp_path / "m.db")))
    assert c.get("/api/prices/source").json() == {"source": None, "basis": None}  # none: no tab
    r = c.get("/api/prices/days")
    assert r.status_code == 200, r.text
    assert {"source", "names", "now", "days", "intervals", "actual", "timezone"} <= set(r.json())


def test_the_tab_shows_only_with_a_source():
    assert "{ key: 'prices', title: 'Prices'" in APP and "prices: 'Prices'" in APP
    avail = APP[APP.index("get navAvailable()"):APP.index("get navPermitted()")]
    assert "priceSource" in avail and "'prices'" in avail
    assert "api/prices/source" in APP
    assert '{% include "tabs/prices.html" %}' in INDEX and "static/js/prices_tab.js" in INDEX
    assert tab_access.TABS["prices"] == "Prices"
    assert "/api/prices/source" in tab_access.SHARED_READS


def test_the_tab_follows_the_solar_layout():
    html = (T / "tabs" / "prices.html").read_text()
    js = (PKG / "static" / "js" / "prices_tab.js").read_text()
    assert ":data-testid=\"di === 0 ? 'prices-today' : 'prices-tomorrow'\"" in html
    for tid in ("prices-chart", "prices-now-line",
                "prices-axis-renewables", "prices-legend", "prices-now", "prices-entities"):
        assert f'data-testid="{tid}"' in html, tid
    assert "Not published yet" in html and "No forecast from this source" in html
    assert "api/prices/days" in js and "api/solar/forecast" in js
    assert "openDynamic()" in html and "fwh-open-billing" in js     # Change → Dynamic tariff
