"""#1039 phase 1 (owner approved 2026-12-05): Smart Dispatch → Next 48 h. The next 48 hours
modelled from now by ``hems.model`` (hems 0.4.0): solar (the forecast, with pvlib's weather
adjustment when the ``pv`` extra is installed), home load, battery and SoC, grid import and
export, cost and credit, under the gateway's mode, reserve and TOU schedule, or the Smart
Dispatch plan when Auto is On. Read-only: no device or cloud write, nothing scheduled."""
import datetime as dt
import json
import pathlib
import re

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import (app as app_module, battery_control, cloud_tou, db,
                                              forecast_model, site_location, smart_dispatch,
                                              solar_forecast, state, tab_access)

from test_cloud_tou_rates_656 import detail
from test_smart_dispatch_p1 import NOW, seed_load, st, tariff  # noqa: F401  (fixture)

ROOT = pathlib.Path(__file__).resolve().parents[1]
PKG = ROOT / "src" / "franklinwh_direct_connect_bridge"
SYD = dt.timezone(dt.timedelta(hours=11))


def _solar(monkeypatch, kw=3.0):
    """Three days of a made-up forecast (location-local times), 3 kW from 09:00 to 15:00."""
    got = []
    start = dt.datetime.fromtimestamp(NOW, SYD).replace(hour=0, minute=0, second=0)
    hourly = []
    for i in range(72):
        t = start + dt.timedelta(hours=i)
        hourly.append({"time": t.strftime("%Y-%m-%dT%H:%M"),
                       "kw": kw if 9 <= t.hour < 15 else 0.0, "temp_c": 24.0, "cloud_pct": 30})

    def fc(lat, lon, **k):
        got.append(k)
        return {"hourly": hourly, "utc_offset_seconds": 11 * 3600, "days": [],
                "current": {}, "timezone": "Australia/Sydney"}
    monkeypatch.setattr(solar_forecast, "forecast", fc)
    monkeypatch.setattr(site_location, "for_gateway", lambda *a, **k: {
        "latitude": -33.0, "longitude": 151.0, "kwp": 6.0, "pv_tilt": 20.0, "pv_azimuth": 180.0})
    return got


def _live(soc=50, solar_w=0, load_w=800, mode="Self-Consumption", reserve=20):
    gw = state.get_gateway("gw1")
    gw.last_summary = {"power": {"soc": soc, "solar_w": solar_w, "load_w": load_w,
                                 "mode": mode, "off_grid": False},
                       "mode": {"modes": [{"name": mode, "reserved_soc": reserve,
                                           "active": True}]}}


def test_48_hours_from_now_under_self_consumption(st, monkeypatch):
    tariff(st)
    seed_load(st)
    got = _solar(monkeypatch)
    _live(soc=60, solar_w=0, load_w=2000)
    r = forecast_model.view(st, None, "gw1", NOW)
    assert not r["missing"]
    assert got and got[0]["days"] == 3                    # 48 h needs the third day
    hs = r["hours"]
    assert len(hs) == 48 and hs[0]["start"] == int(NOW) // 3600 * 3600
    assert hs[0]["load_kw"] == pytest.approx(2.0)          # start from now: the live load
    assert hs[0]["battery_kw"] < 0                         # covering it from the battery
    assert r["mode"] == "self_consumption" and r["reserve_pct"] == 20
    assert min(h["soc_pct"] for h in hs) >= 20 - 1e-6
    assert any(h["solar_kw"] > 0 for h in hs)
    assert all(h["import_price"] is not None for h in hs)  # the billing plan prices them
    t = r["totals"]
    assert t["hours"] == 48 and t["net_cost"] == pytest.approx(t["cost"] - t["credit"])
    text = " ".join(r["assumptions"])
    assert "Self-Consumption" in text and "pvlib" in text and "billing plan" in text.lower()
    assert "Live" in text or "live" in text


def test_pvlib_status_is_reported(st, monkeypatch):
    from hems import solar_pv
    tariff(st)
    _solar(monkeypatch)
    _live()
    monkeypatch.setattr(solar_pv, "available", lambda: False)
    r = forecast_model.view(st, None, "gw1", NOW)
    assert r["pvlib"] is False
    assert any("pvlib not installed" in a for a in r["assumptions"])


def test_no_capacity_is_missing_and_models_nothing(st, monkeypatch):
    from franklinwh_direct_connect_bridge import system_setup
    monkeypatch.setattr(system_setup, "cached_capacity_kwh", lambda *a, **k: None)
    _solar(monkeypatch)
    _live()
    r = forecast_model.view(st, None, "gw1", NOW)
    assert [m["key"] for m in r["missing"]] == ["capacity"]
    assert r["hours"] == []


def test_without_prices_or_solar_it_still_models_and_says_so(st, monkeypatch):
    monkeypatch.setattr(site_location, "for_gateway", lambda *a, **k: {"latitude": None,
                                                                        "longitude": None})
    _live()
    r = forecast_model.view(st, None, "gw1", NOW)
    assert len(r["hours"]) == 48
    text = " ".join(r["assumptions"])
    assert "No solar forecast" in text and "No buy price" in text


def test_time_of_use_follows_the_franklinwh_schedule(st, monkeypatch):
    tariff(st)
    _solar(monkeypatch, kw=0.0)
    _live(soc=30, mode="Time-of-Use", reserve=20)
    sched = cloud_tou.schedule(detail())
    st.save_cloud_tou("gw1", NOW, sched["cloud_updated"], "d", "test", json.dumps(sched))
    r = forecast_model.view(st, None, "gw1", NOW)
    assert r["mode"] == "tou"
    # NOW is Tue 00:20 in Sydney: 02:00–05:00 is "aPower charges from solar/grid".
    by_hour = {dt.datetime.fromtimestamp(h["start"], SYD).hour: h for h in r["hours"][:24]}
    assert by_hour[2]["action"] == "charge_grid" and by_hour[2]["battery_kw"] > 0
    assert by_hour[16]["action"] == "discharge_home"
    assert any("FranklinWH TOU" in a for a in r["assumptions"])


def test_time_of_use_without_a_schedule_copy_says_so(st, monkeypatch):
    _solar(monkeypatch)
    _live(mode="Time-of-Use")
    r = forecast_model.view(st, None, "gw1", NOW)
    assert r["mode"] == "tou"
    assert any("no copy" in a.lower() for a in r["assumptions"])


def test_emergency_backup_holds_the_reserve(st, monkeypatch):
    _solar(monkeypatch, kw=0.0)
    _live(soc=80, mode="Emergency Backup", reserve=100)
    r = forecast_model.view(st, None, "gw1", NOW)
    assert r["mode"] == "backup"
    assert all(h["battery_kw"] >= 0 for h in r["hours"])
    assert r["hours"][-1]["soc_pct"] == pytest.approx(100.0)


def test_auto_on_follows_the_smart_dispatch_plan(st, monkeypatch):
    _solar(monkeypatch, kw=0.0)
    _live(soc=50)
    start = int(NOW) // 1800 * 1800
    plan = {"steps": [{"start": start + i * 1800, "duration_s": 1800, "battery_kw": 2.0}
                      for i in range(4)]}
    monkeypatch.setattr(smart_dispatch, "auto", lambda store, gw: {"mode": "on"})
    monkeypatch.setattr(smart_dispatch, "view", lambda *a, **k: {"result": plan})
    r = forecast_model.view(st, None, "gw1", NOW)
    assert r["mode"] == "plan"
    assert r["hours"][0]["action"] == "plan" and r["hours"][0]["battery_kw"] > 0
    assert any("Smart Dispatch plan" in a for a in r["assumptions"])


def test_it_never_writes_to_the_gateway(st, monkeypatch):
    tariff(st)
    _solar(monkeypatch)
    _live()

    def boom(*a, **k):
        raise AssertionError("the model must not write")
    monkeypatch.setattr(battery_control, "execute", boom)
    assert forecast_model.view(st, None, "gw1", NOW)["hours"]


def test_the_api_is_read_only(st, monkeypatch):
    tariff(st)
    _solar(monkeypatch)
    _live()
    monkeypatch.setattr(db, "get_store", lambda *a, **k: st)
    c = TestClient(app_module.create_app())
    r = c.get("/api/smart-dispatch/model", params={"gateway": "gw1"})
    assert r.status_code == 200 and len(r.json()["hours"]) == 48
    assert c.post("/api/smart-dispatch/model", params={"gateway": "gw1"}).status_code == 405
    assert c.get("/api/smart-dispatch/model", params={"gateway": "nope"}).status_code == 404
    assert tab_access.read_allowed(["smart_dispatch"], "/api/smart-dispatch/model")


# ── The view ────────────────────────────────────────────────────────────────────────────

def test_smart_dispatch_has_a_next_48_h_sub_tab():
    html = (PKG / "templates/tabs/smart_dispatch.html").read_text()
    for tid in ("sd-sub-plan", "sd-sub-model", "model-chart", "model-totals",
                "model-assumptions", "model-legend"):
        assert f'data-testid="{tid}"' in html, tid
    assert ">Next 48 h<" in html
    app_js = (PKG / "static/js/app.js").read_text()
    block = app_js[app_js.index("navChildren: {"):]
    block = block[:block.index("\n    },\n")]
    row = re.search(r"smart_dispatch: \[(.*?)\],", block, re.S)
    assert row and re.findall(r"id: '([^']+)', label: '([^']+)'", row.group(1)) == [
        ("plan", "Plan"), ("model", "Next 48 h")]
    assert "fwh-open-smart-dispatch" in app_js
    js = (PKG / "static/js/smart_dispatch_tab.js").read_text()
    assert "fwh-open-smart-dispatch" in js and "smartDispatchView" in js
    assert "api/smart-dispatch/model" in (PKG / "static/js/smart_dispatch_model.js").read_text()
    idx = (PKG / "templates/index.html").read_text()
    assert "smart_dispatch_model.js" in idx


def test_prices_and_solar_link_to_the_model():
    for page in ("templates/tabs/prices.html", "templates/tabs/solar.html"):
        html = (PKG / page).read_text()
        assert "Model the next 48 h" in html, page
        assert "openModel()" in html or "fwh-open-smart-dispatch" in html, page


def test_the_model_view_never_toasts():
    js = (PKG / "static/js/smart_dispatch_model.js").read_text()
    assert "toast" not in js.lower()


def test_pv_extra_exists_and_the_image_stays_lean():
    pp = (ROOT / "pyproject.toml").read_text()
    assert '"hems==0.4.0"' in pp
    assert re.search(r'^pv = \["hems\[pv\]==0\.4\.0"\]', pp, re.M)
    docker = (ROOT / "Dockerfile").read_text()
    assert '.[cloud,pv]' not in docker and '-e ".[cloud]"' in docker
