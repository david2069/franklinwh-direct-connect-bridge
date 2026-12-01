"""#912 (owner 2026-12-02): dynamic prices shouldn't show by default when the shown meter's plan
isn't dynamic. Billing → Summary has one "Your plan" card: collapsed, the plan in force and
its rate type; expanded, that type's details only (Dynamic: prices now and the forecast;
Time-of-use: today's bands with the current one; Flat / Tiered: the rate). Smart Dispatch shows
the Prices card only for a Dynamic (live) plan."""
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
    i = EC.index('data-testid="plan-card"')
    assert EC.rfind("sub === 'summary'", 0, i) > EC.rfind("sub === 'detail'", 0, i)
    assert "planOpen" in EC                                       # collapsed / expanded
    j = EC.index("prices_card(")
    assert "page.plan.kind === 'dynamic'" in EC[EC.rfind("<template", 0, j):j]
    k = SD.index("prices_card(")
    assert "v.facts.dynamic" in SD[SD.rfind("<template", 0, k):k]


def test_prices_card_labels():
    assert "' · buy'" not in CARD and "' · sell'" not in CARD       # no "BUY · BUY"
    assert "$store.app.sentence(String(d.now[side + '_descriptor'] || '').replace(/_/g, ' '))" in CARD
    js = (PKG / "static/js/prices_card.js").read_text()             # "Very low", not very_low
    assert "sideLabel(side)" in js


def test_a_band_without_a_fixed_name_is_sentence_case():
    js = (PKG / "static/js/energy_costs_tab.js").read_text()      # "shoulder" → "Shoulder"
    line = next(x for x in js.splitlines() if "bandName(b) {" in x)
    assert "sentence(" in line
