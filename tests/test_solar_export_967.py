"""Owner 2026-12-03 (#967): the Solar tab gets sub-tabs and a sidebar group, like Network
and Scheduler, and shows what the solar sent to the grid is worth: a card, and the value
in the forecast chart's hover text per hour. Only when exporting is allowed and an export
price is known, from the same sources in the same order as the Prices tab (#916)."""
import datetime as dt
import pathlib
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import app as app_module, config, db, environment, state
from franklinwh_direct_connect_bridge import client as client_module, solar_export
from franklinwh_direct_connect_bridge.db import MetricsStore

from test_billing_bill_613 import _store

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
TZ = ZoneInfo("Australia/Sydney")
MIDNIGHT = int(dt.datetime(2026, 12, 2, tzinfo=TZ).timestamp())
TOU = {"seasons": [{"id": "all", "months": list(range(1, 13)),
                    "time_periods": {"off_peak": {"buy": 0.20, "sell": 0.05},
                                     "on_peak": {"buy": 0.50, "sell": 0.10}},
                    "blocks": [{"start": "00:00", "end": "15:00", "time_period": "off_peak"},
                               {"start": "15:00", "end": "21:00", "time_period": "on_peak"},
                               {"start": "21:00", "end": "24:00", "time_period": "off_peak"}]}]}


def _rows(start, minutes, solar_w, grid_w, home_w=0, step=60):
    """Samples every ``step`` s: solar exporting what the house doesn't use; the last one
    idle, so nothing is held past the block."""
    rows = [{"ts": start + i, "solar_w": solar_w, "grid_w": grid_w, "home_w": home_w,
             "battery_w": 0} for i in range(0, minutes * 60, step)]
    return rows + [{"ts": start + minutes * 60, "solar_w": 0, "grid_w": 0, "home_w": 0, "battery_w": 0}]


def _sell(ts):
    return 10.0 if 15 <= dt.datetime.fromtimestamp(ts, TZ).hour < 21 else 5.0


def test_each_hour_is_its_export_at_that_hours_price():
    # 11:00-13:00 exporting 1 kW at 5c, 15:00-16:00 exporting 1 kW at 10c
    rows = (_rows(MIDNIGHT + 11 * 3600, 120, 1500, -1000, 500)
            + _rows(MIDNIGHT + 15 * 3600, 60, 1000, -1000))
    out = solar_export.hours(rows, TZ, MIDNIGHT, _sell, now=MIDNIGHT + 17 * 3600)
    by = {h["hm"]: h for h in out["hours"] if h["date"] == "2026-12-02"}
    assert by["11:00"]["export_kwh"] == 1.0 and by["11:00"]["value_c"] == 5.0
    assert by["11:00"]["sell_c_kwh"] == 5.0
    assert by["15:00"]["value_c"] == 10.0 and by["15:00"]["sell_c_kwh"] == 10.0
    assert by["10:00"]["export_kwh"] == 0.0
    assert by["18:00"]["export_kwh"] is None            # not happened yet: no value
    assert out["today"]["export_kwh"] == 3.0 and out["today"]["value_c"] == 20.0
    tomorrow = [h for h in out["hours"] if h["date"] == "2026-12-03"]
    assert len(tomorrow) == 24 and tomorrow[15]["sell_c_kwh"] == 10.0    # price only
    assert all(h["export_kwh"] is None for h in tomorrow)


def test_battery_export_is_not_solar():
    # the battery pushing 1 kW to the grid at night is not solar's
    rows = [{"ts": MIDNIGHT + 2 * 3600 + i, "solar_w": 0, "grid_w": -1000, "home_w": 0,
             "battery_w": 1000} for i in range(0, 3601, 60)]
    out = solar_export.hours(rows, TZ, MIDNIGHT, _sell, now=MIDNIGHT + 5 * 3600)
    assert out["today"]["export_kwh"] == 0.0 and out["today"]["value_c"] == 0.0


def test_no_price_no_value():
    rows = _rows(MIDNIGHT + 11 * 3600, 60, 1000, -1000)
    out = solar_export.hours(rows, TZ, MIDNIGHT, lambda ts: None, now=MIDNIGHT + 13 * 3600)
    assert out["priced"] is False and out["today"]["value_c"] is None
    assert out["today"]["export_kwh"] == 1.0


def _client(tmp_path, monkeypatch, st):
    monkeypatch.setattr(environment, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "_settings", None)
    monkeypatch.setattr(db, "get_store", lambda s: st)
    monkeypatch.setattr(client_module, "writes_enabled", lambda s: True)
    c = TestClient(app_module.create_app())
    state.register_gateway("gwA", "10.0.0.9", "gwA")
    return c


def test_the_api_prices_today_from_the_billing_plan(tmp_path, monkeypatch):
    st = _store(tmp_path)
    st.update_tariff("t1", pricing=TOU)
    time_now = MIDNIGHT + 17 * 3600
    monkeypatch.setattr(app_module.time, "time", lambda: time_now)
    for r in _rows(MIDNIGHT + 15 * 3600, 60, 1000, -1000):
        st.insert({"solar_w": r["solar_w"], "grid_w": r["grid_w"], "load_w": 0, "battery_w": 0},
                  r["ts"], gateway_id="gwA")
    c = _client(tmp_path, monkeypatch, st)
    out = c.get("/api/solar/export-value?gateway=gwA").json()
    assert out["basis"] == "billing" and out["priced"] is True
    assert 0.9 < out["today"]["export_kwh"] <= 1.0 and 9.0 < out["today"]["value_c"] <= 10.0
    h15 = next(h for h in out["hours"] if h["start"] == MIDNIGHT + 15 * 3600)
    assert h15["sell_c_kwh"] == 10.0


def test_the_api_without_any_price(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch, MetricsStore(str(tmp_path / "m.db")))
    out = c.get("/api/solar/export-value").json()
    assert out["basis"] is None and out["priced"] is False


def test_the_tab_has_sub_tabs_and_a_sidebar_group():
    html = (PKG / "templates/tabs/solar.html").read_text()
    js = (PKG / "static/js/solar_tab.js").read_text()
    app = (PKG / "static/js/app.js").read_text()
    for v in ("overview", "inputs", "relays"):
        assert f'data-testid="solar-view-{v}"' in html, v
    assert "fwh-open-solar" in js and "fwh-open-solar" in app
    assert "solar: [{ id: 'overview', label: 'Overview' }" in app
    assert "if (group === 'solar') return this.solarView === c.id;" in app
    # nothing removed: every card is still there
    for title in ("Generating now", "Built-in AC PV", "Remote solar · aPbox", "System relays",
                  "Export &amp; protection", "solar_forecast_card('solar'"):
        assert title in html, title


def test_the_export_value_card_and_hover_only_when_allowed_and_priced():
    html = (PKG / "templates/tabs/solar.html").read_text()
    js = (PKG / "static/js/solar_tab.js").read_text()
    card = (PKG / "templates/partials/solar_forecast_card.html").read_text()
    fjs = (PKG / "static/js/solar_forecast_card.js").read_text()
    assert 'data-testid="solar-export-value"' in html
    assert "api/solar/export-value" in js
    assert "exportPermitted" in js and "x-show=\"exportShown\"" in html
    assert 'data-testid="solar-tip-export"' in card and "solarExport" in fjs
