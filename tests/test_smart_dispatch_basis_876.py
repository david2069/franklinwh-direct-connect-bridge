"""Smart Dispatch tasks check their basis (#876, owner 2026-11-30).

A Hold 07:00–15:00 (force standby) kept the battery from charging from the day's solar in
Self-Consumption, and nothing said why it was there. Each task now keeps the plan's reason,
ends early when what the plan relied on no longer holds (exit conditions), and a
notification says when it starts and why, and when it ends early and why."""
import datetime as dt
import pathlib

import pytest

from franklinwh_direct_connect_bridge import notify_engine, resilience, scheduler as sch
from franklinwh_direct_connect_bridge import smart_dispatch
from franklinwh_direct_connect_bridge.db import MetricsStore

from test_smart_dispatch_p2_drafts import SYD, T0

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
KEEP = "Hold the battery: its energy is worth up to 0.48/kWh later"
EXPORT = "Let solar export now at 0.30/kWh; store it later"


def row(i, action, kw, soc, reason, imp=0.20, exp=0.05):
    return {"start": T0 + i * 1800, "duration_s": 1800, "action": action, "battery_kw": kw,
            "soc_pct": soc, "reason": reason, "import_price": imp, "export_price": exp}


def tasks(steps):
    return smart_dispatch.drafts({"steps": steps}, "gw1", SYD)["tasks"]


def leaves(spec):
    return [(c["sensor"], c["op"], c.get("value_sensor") or c.get("value"))
            for c in spec["exit_conditions"]]


def test_a_hold_ends_when_solar_covers_the_home_or_the_import_price_rises():
    t = tasks([row(1, "hold", 0.0, 10, KEEP), row(2, "hold", 0.1, 10, KEEP, imp=0.22)])[0]
    s = t["spec"]
    assert s["action"]["direction"] == "standby"
    assert s["exit_match"] == "any"
    assert leaves(s) == [("solar.power_w", ">", "load.power_w"),
                         ("tariff.buy_rate", ">", 0.225)]
    assert s["origin_reason"] == KEEP
    assert all(c["why"] for c in s["exit_conditions"])
    assert sch.validate_spec(s) == []


def test_a_hold_that_lets_solar_export_is_its_own_task_and_ends_when_feed_in_falls():
    out = tasks([row(1, "hold", 0.0, 10, KEEP), row(2, "hold", 0.0, 10, EXPORT, exp=0.30),
                 row(3, "hold", 0.0, 10, EXPORT, exp=0.32)])
    assert [t["spec"]["duration_min"] for t in out] == [30, 60]
    assert leaves(out[1]["spec"]) == [("tariff.sell_rate", "<", 0.295)]
    assert out[1]["spec"]["origin_reason"] == EXPORT


def test_charge_and_export_end_when_the_price_they_rely_on_moves():
    c, d = tasks([row(1, "charge", 5.0, 40, "Charge from the grid at 0.20/kWh", imp=0.18),
                  row(2, "charge", 5.0, 60, "Charge from the grid at 0.20/kWh", imp=0.20),
                  row(3, "discharge", -5.0, 40, "Export from the battery at 0.40/kWh", exp=0.40)])
    assert leaves(c["spec"]) == [("tariff.buy_rate", ">", 0.205)]
    assert leaves(d["spec"]) == [("tariff.sell_rate", "<", 0.395)]


def test_without_prices_only_the_solar_check_is_kept():
    steps = [{**row(1, "hold", 0.0, 10, KEEP), "import_price": None},
             {**row(2, "charge", 5.0, 30, "c"), "import_price": None}]
    h, c = tasks(steps)
    assert leaves(h["spec"]) == [("solar.power_w", ">", "load.power_w")]
    assert "exit_conditions" not in c["spec"] or c["spec"]["exit_conditions"] == []


# ── the run: started and ended-early notifications ──────────────────────────────────────
NOW = dt.datetime(2026, 11, 30, 7, 10, tzinfo=dt.timezone(dt.timedelta(hours=11)))


@pytest.fixture
def run(tmp_path, monkeypatch):
    st = MetricsStore(str(tmp_path / "t.db"))
    pushes = []
    monkeypatch.setattr(notify_engine.actionable, "send", lambda store, event, gateway=None,
                        device_ids=None, **v: pushes.append({"event": event, **v}))
    monkeypatch.setattr(sch, "ha_snapshot", lambda store: {})
    monkeypatch.setattr(sch, "run_action_outcome", lambda *a, **k: resilience.Outcome(
        resilience.Verdict.OK, "force", detail="force standby: Command Sent: 0W (WSet=0)"))
    monkeypatch.setattr(sch, "holds_dispatch", lambda *a, **k: False)
    for d in (sch._asks, sch._window_inside, sch._window_key, sch._gated_day, sch._dwell_since):
        d.clear()
    t = tasks([row(0, "hold", 0.0, 10, KEEP)])[0]
    spec = sch.normalize_spec({"conditions": [], **t["spec"], "origin": smart_dispatch.ORIGIN,
                               "start_date": "2026-11-30", "end_date": "2026-11-30",
                               "fire_at": "07:00", "duration_min": 480, "gateway_id": "gw"})
    st.create_schedule(sid="sd1", name="Smart Dispatch: Hold 07:00–15:00", spec=spec, enabled=True)

    def tick(solar, load, minutes=0):
        return sch.tick(settings=None, client=None, store=st, gateway_id="gw",
                        state={"solar_w": solar, "load_w": load, "soc": 10},
                        now=NOW + dt.timedelta(minutes=minutes))
    yield st, pushes, tick
    for d in (sch._window_inside, sch._window_key):
        d.clear()


def test_starting_says_why_and_ending_early_says_what_no_longer_holds(run):
    st, pushes, tick = run
    tick(0, 600)                                          # 07:10, no solar yet: it runs
    assert [p["event"] for p in pushes] == ["smart_dispatch_started"]
    assert pushes[0]["schedule"] == "Smart Dispatch: Hold 07:00–15:00"
    assert pushes[0]["detail"] == KEEP
    tick(400, 600, minutes=30)                            # still less than the home uses
    assert len(pushes) == 1
    tick(2500, 600, minutes=60)                           # solar covers the home: it ends
    assert [p["event"] for p in pushes] == ["smart_dispatch_started", "smart_dispatch_ended"]
    assert "solar" in pushes[1]["detail"] and "home" in pushes[1]["detail"]
    log = [(r["status"], r["result"]) for r in st.schedule_log(schedule_id="sd1")]
    assert any(s == "exit" and "solar" in r for s, r in log)
    assert any(s == "fired" and KEEP in r for s, r in log), "the log keeps the reason"


def test_the_trigger_is_on_by_default_in_the_scheduler_group():
    t = notify_engine.config(None)["triggers"]["smart_dispatch"]
    assert (t["enabled"], t["group"]) == (True, "Scheduler")
    assert notify_engine.TRIGGER["smart_dispatch_started"] == "smart_dispatch"
    assert notify_engine.TRIGGER["smart_dispatch_ended"] == "smart_dispatch"


def test_explain_shows_the_plans_reason():
    js = (PKG / "static" / "js" / "scheduler_tab.js").read_text()
    assert "s.origin_reason" in js and "Why:" in js
