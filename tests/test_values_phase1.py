"""New {x} values and message formats, Phase 1 (owner 2026-12-04).

Identity (gateway label and serial, site, bridge, aGate firmware, aPower count), settings
now (reserve, VPP programme, cloud connection) and the schedule itself (name, start, end,
reason) as values; ``%id|fmt%`` formats in messages. Every value comes from data the
bridge already has: the gateway state, its last summary, the store or the schedule entry.
"""
import datetime as dt
import logging
import pathlib
import re

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import __version__, db, providers, state
from franklinwh_direct_connect_bridge import app as app_module
from franklinwh_direct_connect_bridge import scheduler as sch

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
HTML = (PKG / "templates" / "tabs" / "scheduler.html").read_text()
JS = (PKG / "static" / "js" / "scheduler_tab.js").read_text()
NOW = dt.datetime(2026, 12, 4, 17, 5, tzinfo=dt.timezone(dt.timedelta(hours=11)))
SERIAL = "10050099EMU04321"
SUMMARY = {
    "firmware": {"IBG_VER": "V10R01B04D00", "FHP_SN": ["A1", "A2"]},
    "battery": {"count": 2},
    "mode": {"current_id": 7, "modes": [
        {"name": "Time-of-Use", "reserved_soc": 20, "active": False},
        {"name": "Self-Consumption", "reserved_soc": 35, "active": True}]},
}


@pytest.fixture
def env(tmp_path):
    state.reset_gateways()
    g = state.register_gateway("g1", "192.0.2.10", "Garage aGate")
    g.serial = SERIAL
    g.last_summary = dict(SUMMARY)
    g.cloud_programme = "Origin Loop"
    store = db.MetricsStore(str(tmp_path / "m.db"))
    yield g, store
    state.reset_gateways()


def _snap(store):
    return sch.build_snapshot(None, store, {}, host=None, gateway_id="g1", now=NOW)


# ── identity and settings now ────────────────────────────────────────────────
def test_identity_values_resolve_on_a_stub_gateway(env):
    g, store = env
    s = _snap(store)
    assert s["gateway.label"] == "Garage aGate"
    assert s["gateway.serial"] == SERIAL and s["gateway.serial_short"] == "4321"
    assert s["bridge.name"] == "FWH Direct Bridge"
    assert s["bridge.version"] == __version__
    assert s["agate.firmware"] == "V10R01B04D00"
    assert s["apower.count"] == 2


def test_gateway_label_falls_back_as_the_gateway_picker_does(env):
    g, store = env
    g.label = ""
    assert _snap(store)["gateway.label"] == "192.0.2.10"


def test_site_name_is_the_gateways_site(env):
    g, store = env
    assert _snap(store)["site.name"] is None            # no sites yet: no value
    store.create_site(sid="s1", name="Beach house", is_default=True)
    assert _snap(store)["site.name"] == "Beach house"


def test_settings_now_values(env, monkeypatch):
    g, store = env
    monkeypatch.setattr(providers, "cloud_auth_status", lambda: {"state": "valid"})
    s = _snap(store)
    assert s["reserve.soc_pct"] == 35                    # the active mode's reserve
    assert s["vpp.programme"] == "Origin Loop"
    assert s["cloud.connected"] == 1
    monkeypatch.setattr(providers, "cloud_auth_status", lambda: {"state": "invalid"})
    assert _snap(store)["cloud.connected"] == 0
    monkeypatch.setattr(providers, "cloud_auth_status", lambda: {"state": "unknown"})
    assert _snap(store)["cloud.connected"] is None       # not checked yet: no value


def test_a_value_with_no_source_is_no_value(env):
    g, store = env
    g.serial, g.last_summary, g.cloud_programme, g.firmware = None, {}, None, None
    s = _snap(store)
    for k in ("gateway.serial", "gateway.serial_short", "agate.firmware", "apower.count",
              "reserve.soc_pct", "vpp.programme"):
        assert s[k] is None, k


def test_firmware_falls_back_to_the_gateways_own(env):
    g, store = env
    g.last_summary = {}
    g.firmware = "V10R01B03D00"
    assert _snap(store)["agate.firmware"] == "V10R01B03D00"


# ── the schedule itself ──────────────────────────────────────────────────────
def _entry(**kw):
    return {"id": "s1", "name": "Evening top-up", "fire_at": "17:00", "duration_min": 90,
            "_wkey": "2026-12-04", "_wend": NOW.replace(hour=18, minute=30).timestamp(),
            "conditions": [{"sensor": "battery.soc_pct", "op": "<", "value": 50}], **kw}


def test_schedule_values_resolve_on_a_stub_schedule():
    snap = {"battery.soc_pct": 41.6}
    c = sch.run_context(_entry(), gateway_id="g1", now=NOW, phase="fire", snapshot=snap)
    assert c["schedule.name"] == "Evening top-up"
    assert c["schedule.started_at"] == "17:00"
    assert c["schedule.ends_at"] == "18:30"
    assert c["schedule.reason"] == "battery.soc_pct < 50 (live=41.6)"


def test_schedule_reason_is_the_smart_dispatch_why_when_it_has_one():
    e = _entry(origin="smart_dispatch", origin_reason="price 42 c/kWh in the evening peak")
    c = sch.run_context(e, gateway_id="g1", now=NOW, phase="fire", snapshot={})
    assert c["schedule.reason"] == "price 42 c/kWh in the evening peak"


def test_an_always_schedule_has_no_end_and_starts_when_it_activated():
    started = NOW.replace(hour=16, minute=48).timestamp()
    e = _entry(trigger_type="always", _wkey=f"always:{int(started)}", _wend=None)
    c = sch.run_context(e, gateway_id="g1", now=NOW, phase="exit", snapshot={})
    assert c["schedule.started_at"] == "16:48"
    assert c["schedule.ends_at"] is None


def test_schedule_answer_is_not_duplicated():
    """ask.answer already is the reply to an Ask (#374 P4)."""
    assert "schedule.answer" not in sch.known_sensor_ids()
    assert "ask.answer" in sch.known_sensor_ids()


# ── formats ──────────────────────────────────────────────────────────────────
SNAP = {"battery.soc_pct": 63.368416, "grid.power_w": 2345.6, "battery.stored_kwh": 7.2468,
        "load.power_w": -0.3, "mode.name": "Self-Consumption", "ha:i1:sensor.price": 31.456}


@pytest.mark.parametrize("text,want", [
    ("%battery.soc_pct|0%", "63"),
    ("%battery.soc_pct|1%", "63.4"),
    ("%battery.soc_pct|2%", "63.37"),
    ("%grid.power_w|kw%", "2.3 kW"),
    ("%battery.stored_kwh|kwh%", "7.2 kWh"),
    ("%battery.soc_pct|pct%", "63%"),
    ("%ha:i1:sensor.price|1%c", "31.5c"),
])
def test_formats(text, want):
    assert sch.substitute(text, SNAP) == want


def test_without_a_format_a_number_uses_its_units_usual_decimals():
    assert sch.substitute("%battery.soc_pct%%", SNAP) == "63%"
    assert sch.substitute("%grid.power_w% W", SNAP) == "2346 W"
    assert sch.substitute("%battery.stored_kwh%", SNAP) == "7.2"
    assert sch.substitute("%load.power_w%", SNAP) == "0"           # never "-0"
    assert sch.substitute("%ha:i1:sensor.price%", SNAP) == "31.456"  # no unit known: raw


def test_an_unknown_format_leaves_the_value_raw():
    assert sch.substitute("%battery.soc_pct|xyz%", SNAP) == "63.368416"
    assert sch.substitute("%mode.name|kw%", SNAP) == "Self-Consumption"
    assert sch.substitute("%nope.sensor|0%", SNAP) == "?"


def test_conditions_use_the_raw_value():
    assert sch.evaluate([{"sensor": "battery.soc_pct", "op": ">", "value": 63.3}], SNAP)


def test_picker_inserts_a_plain_id_and_the_help_shows_a_format():
    assert "const tok = '%' + id + '%';" in JS
    help_ = HTML[HTML.index("Insert live values with"):][:600]
    assert "|0%" in help_


def test_condition_row_shows_the_live_value_rounded():
    verdict = JS[JS.index("condVerdict(c) {"):][:500]
    assert "fmtLive(" in verdict
    assert re.search(r"fmtLive\(id, v\) \{", JS)


# ── text values ──────────────────────────────────────────────────────────────
@pytest.fixture
def c(env):
    yield TestClient(app_module.create_app())


def test_text_values_are_not_offered_numeric_operators(c):
    d = c.get("/api/schedules").json()
    rows = {r["id"]: r for r in d["sensors"]}
    for k in ("gateway.label", "gateway.serial", "gateway.serial_short", "site.name",
              "bridge.name", "bridge.version", "agate.firmware", "vpp.programme",
              "schedule.name", "schedule.started_at", "schedule.ends_at", "schedule.reason"):
        assert rows[k].get("text") is True, k
    for k in ("apower.count", "reserve.soc_pct", "cloud.connected"):
        assert not rows[k].get("text"), k
    assert set(d["numeric_ops"]) == {"<", "<=", ">", ">=", "between"}
    # every operator select takes its list from opsFor(), which drops numeric ones
    assert 'x-for="o in ops"' not in HTML
    assert HTML.count("x-for=\"o in opsFor(") == 3
    body = JS[JS.index("opsFor(sid) {"):][:400]
    assert "numeric_ops" in body and ".text" in body


def test_schedule_values_are_for_messages_only(c):
    rows = {r["id"]: r for r in c.get("/api/schedules").json()["sensors"]}
    for k in ("schedule.name", "schedule.started_at", "schedule.ends_at", "schedule.reason"):
        assert rows[k]["use"] == "message" and rows[k]["group"] == "This schedule", k
    for k in ("gateway.label", "gateway.serial", "site.name", "bridge.version"):
        assert rows[k]["group"] == "Identity", k


def test_new_ids_are_known():
    ids = sch.known_sensor_ids()
    for k in ("gateway.label", "gateway.serial", "gateway.serial_short", "site.name",
              "bridge.name", "bridge.version", "agate.firmware", "apower.count",
              "reserve.soc_pct", "vpp.programme", "cloud.connected", "schedule.name",
              "schedule.started_at", "schedule.ends_at", "schedule.reason"):
        assert k in ids, k


# ── privacy ──────────────────────────────────────────────────────────────────
def test_the_serial_is_never_logged_at_info(env, caplog):
    g, store = env
    caplog.set_level(logging.DEBUG)
    snap = _snap(store)
    out = sch.substitute("%gateway.serial% %gateway.serial_short%", snap)
    sch.tick(settings=None, client=None, store=store, state={}, gateway_id="g1", now=NOW)
    assert SERIAL in out
    for rec in caplog.records:
        if rec.levelno >= logging.INFO:
            assert SERIAL not in rec.getMessage(), rec.getMessage()
