"""#912 (owner 2026-12-02): dynamic prices shouldn't show by default when the shown meter's plan
isn't dynamic. Billing → Summary has one "Your plan" card: collapsed, the plan in force and
its rate type; expanded, that type's details only (Dynamic: prices now and the forecast;
Time-of-use: today's bands with the current one; Flat / Tiered: the rate). Owner 2026-12-02:
Smart Dispatch shows the same Your plan card, for its gateway's meter, so its prices are the
plan's (dynamic prices only inside it, for a Dynamic (live) plan)."""
import datetime as dt
import pathlib

from franklinwh_direct_connect_bridge import billing_page

from test_billing_bill_613 import NOW, _store

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
EC = (PKG / "templates/tabs/energy_costs.html").read_text()
SD = (PKG / "templates/tabs/smart_dispatch.html").read_text()
CARD = (PKG / "templates/partials/prices_card.html").read_text()
TOU = {"seasons": [{"id": "all", "months": list(range(1, 13)),
                    "time_periods": {"off_peak": {"buy": 0.20, "sell": 0.05},
                                     "on_peak": {"buy": 0.50, "sell": 0.05}},
                    "blocks": [{"start": "00:00", "end": "15:00", "time_period": "off_peak"},
                               {"start": "15:00", "end": "21:00", "time_period": "on_peak"},
                               {"start": "21:00", "end": "24:00", "time_period": "off_peak"}]}]}


def test_a_flat_plan(tmp_path):
    p = billing_page.plan_summary(_store(tmp_path), "m1", NOW)
    assert (p["name"], p["retailer"], p["kind"]) == ("Flat 30c", "Example Energy", "flat")
    assert p["now"]["rate"] == 0.30


def test_a_time_of_use_plan_has_todays_bands(tmp_path):
    st = _store(tmp_path)
    st.update_tariff("t1", pricing=TOU)
    p = billing_page.plan_summary(st, "m1", NOW)                     # 12:00 Sydney
    assert p["kind"] == "tou"
    assert [(b["band"], b["rate"]) for b in p["bands"]] == [
        ("off_peak", 0.20), ("on_peak", 0.50), ("off_peak", 0.20)]
    assert p["now"] == {"rate": 0.20, "band": "off_peak"}


def test_a_dynamic_plan(tmp_path):
    st = _store(tmp_path)
    st.update_tariff("t1", pricing={"kind": "dynamic", "dynamic": {"source": "ha"}})
    p = billing_page.plan_summary(st, "m1", NOW)
    assert (p["kind"], p["source"]) == ("dynamic", "ha")


def test_no_plan_in_force(tmp_path):
    st = _store(tmp_path)
    st.update_tariff("t1", effective_start="2027-01-01")
    assert billing_page.plan_summary(st, "m1", NOW) is None


def test_the_page_carries_it(tmp_path):
    p = billing_page.page(_store(tmp_path), "m1", NOW.date(), now=NOW)
    assert p["plan"]["kind"] == "flat"


def test_summary_has_the_plan_card_and_prices_only_for_dynamic():
    i = EC.index("plan_card('energy_costs', 'page.plan')")
    assert EC.rfind("sub === 'summary'", 0, i) > EC.rfind("sub === 'detail'", 0, i)
    plan = (PKG / "templates/partials/plan_card.html").read_text()
    assert "planOpen" in plan                                     # collapsed / expanded
    j = plan.index("prices_card(")
    assert "p.kind === 'dynamic'" in plan[plan.rfind("<template", 0, j):j]
    assert "{% from \"partials/plan_card.html\" import plan_card %}" in EC


PLAN = (PKG / "templates/partials/plan_card.html").read_text()


def test_one_plan_card_on_summary_and_smart_dispatch():
    assert "{% macro plan_card(" in PLAN and 'x-data="planCard(' in PLAN
    assert "plan_card('energy_costs'" in EC and "plan_card('smart_dispatch'" in SD
    assert "prices_card(" not in SD                     # inside the plan card, not on its own
    assert "page.plan.kind === 'dynamic'" not in PLAN and "p.kind === 'dynamic'" in PLAN
    assert "prices_card(tab, nested=True)" in PLAN
    js = (PKG / "static/js/plan_card.js").read_text()
    assert "function planCard(" in js and "planLine(p)" in js
    idx = (PKG / "templates/index.html").read_text()
    assert "static/js/plan_card.js" in idx
    assert "No plan for this meter" in PLAN             # Smart Dispatch, with no plan


def test_smart_dispatch_carries_its_meters_plan(tmp_path, monkeypatch):
    from franklinwh_direct_connect_bridge import scheduler, smart_dispatch
    st = _store(tmp_path)
    monkeypatch.setattr(scheduler, "_meter_for_gateway", lambda store, gid: {"id": "m1"})
    v = smart_dispatch.view(st, None, "gw", now=NOW.timestamp())
    assert v["plan_card"] == billing_page.plan_summary(st, "m1", NOW)


def test_prices_card_labels():
    assert "' · buy'" not in CARD and "' · sell'" not in CARD       # no "BUY · BUY"
    assert "$store.app.sentence(String(d.now[side + '_descriptor'] || '').replace(/_/g, ' '))" in CARD
    js = (PKG / "static/js/prices_card.js").read_text()             # "Very low", not very_low
    assert "sideLabel(side)" in js


def test_a_band_without_a_fixed_name_is_sentence_case():
    js = (PKG / "static/js/energy_costs_tab.js").read_text()      # "shoulder" → "Shoulder"
    line = next(x for x in js.splitlines() if "bandName(b) {" in x)
    assert "sentence(" in line
