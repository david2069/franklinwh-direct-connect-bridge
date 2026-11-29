"""#852: a period still in progress is compared with the same elapsed span of the previous
period and of last year, never with whole periods. Owner's screenshot 2026-11-28 11:08:
"Home load down 62% on the previous period" for a Day that had run 11 hours."""
import datetime as dt
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import analytics_insights as ai
from franklinwh_direct_connect_bridge import app as app_module, config, site_time, state
from franklinwh_direct_connect_bridge import db as db_module
from franklinwh_direct_connect_bridge.db import MetricsStore

GW = "gw-852"
H = 3600
PKG = Path(app_module.__file__).parent


@pytest.fixture(autouse=True)
def _gateway(monkeypatch):
    state.register_gateway(GW, "10.0.0.1", "Home")
    monkeypatch.setattr(ai, "mode_and_reserve", lambda gw, host: ("self", 20))
    yield
    state.unregister_gateway(GW)


def _seed(s, start, minutes, grid_w):
    for i in range(minutes):
        s.insert({"soc": 60, "grid_w": grid_w, "solar_w": 1000, "battery_w": 200,
                  "load_w": 1000 + 200 + grid_w, "generator_w": 0, "mode": "Self"},
                 start + i * 60, gateway_id=GW)


@pytest.fixture
def client(monkeypatch, tmp_path):
    store = MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(db_module, "get_store", lambda s: store)
    return TestClient(app_module.create_app()), store


def test_local_in_progress_is_compared_with_the_same_elapsed_span(client):
    c, store = client
    now = int(time.time())
    start = (now // H - 3) * H              # a 6-hour window, 3-4 hours of it gone
    end = start + 6 * H
    elapsed_min = (now - start) // 60
    _seed(store, start, elapsed_min, 500)                      # so far: 0.5 kW from the grid
    _seed(store, start - 6 * H, elapsed_min, 500)              # previous, same span: the same
    _seed(store, start - 6 * H + elapsed_min * 60, 6 * 60 - elapsed_min, 3000)   # its rest: far more
    b = c.get("/api/analytics/insights", params={"source": "local", "start": start, "end": end,
                                                 "gateway": GW}).json()
    imp = next(t for t in b["trends"] if t["id"] == "grid_import")
    assert imp["direction"] == "steady", imp
    assert "so far" in b["compare"].lower()


def _hourly(values):
    return {"unit": "kWh", "labels": [f"{h:02d}:00" for h in range(24)], "series": [
        {"key": k, "values": list(values)} for k in
        ("home", "solar", "grid_import", "grid_export", "battery_discharge", "battery_charge")]}


@pytest.fixture
def cloud(client, monkeypatch):
    from franklinwh_direct_connect_bridge import cloud_status, providers
    monkeypatch.setenv("FWH_CLOUD_EMAIL", "user@example.invalid")
    monkeypatch.setenv("FWH_CLOUD_PASSWORD", "x")
    monkeypatch.setattr(config, "_settings", None)
    monkeypatch.setattr(providers, "cloud_target_refusal", lambda *a, **k: None)
    clock = {"now": dt.datetime(2026, 11, 28, 11, 8)}
    monkeypatch.setattr(site_time, "now_known", lambda host=None: clock["now"])

    def fake(email, password, serial, period, on, today, refresh=False):
        if on == clock["now"].date():          # today: 11 whole hours, the 12th under way
            h = clock["now"].hour
            return _hourly([1.0] * h + [0.3] + [None] * (23 - h))
        return _hourly([1.0] * 11 + [5.0] * 13)  # a whole day: same morning, busier after
    monkeypatch.setattr(cloud_status, "read_energy", fake)
    yield client[0], clock
    monkeypatch.setattr(config, "_settings", None)


def test_cloud_day_in_progress_compares_the_same_hours(cloud):
    c, _ = cloud
    b = c.get("/api/analytics/insights", params={"source": "cloud", "period": "day5",
                                                 "date": "2026-11-28", "gateway": GW}).json()
    home = next(t for t in b["trends"] if t["id"] == "home")
    assert home["direction"] == "steady", home
    assert "to 11:00" in b["compare"]


def test_too_early_in_the_period_gives_no_trend_and_says_why(cloud):
    c, clock = cloud
    clock["now"] = dt.datetime(2026, 11, 28, 0, 20)
    b = c.get("/api/analytics/insights", params={"source": "cloud", "period": "day5",
                                                 "date": "2026-11-28", "gateway": GW}).json()
    assert b["trends"] == []
    assert "too early" in b["compare"].lower()


def test_a_finished_period_is_compared_whole(cloud):
    c, _ = cloud
    b = c.get("/api/analytics/insights", params={"source": "cloud", "period": "day5",
                                                 "date": "2026-11-20", "gateway": GW}).json()
    assert b["compare"] == ""


def test_the_dialog_says_what_is_compared():
    html = (PKG / "templates" / "tabs" / "analytics.html").read_text()
    assert "explainData.compare" in html
