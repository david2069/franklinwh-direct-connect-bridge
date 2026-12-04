"""hems 0.3.2 → 0.3.4 (#870 part 2, hems#7). A Dynamic (live) plan used to become an OUTUS plan
with no tariffs, so Smart Dispatch could not price it from a forecast. hems 0.3.3 prices it
from the price series; 0.3.4 words the kWh with no price. Bill detail has no record of past
live prices, so its Energy and Feed-in credit lines say how many kWh had no price."""
import datetime as dt

from hems import dispatch as hdispatch

from franklinwh_direct_connect_bridge import billing_page

from test_billing_bill_613 import NOW, _feed, _store

DYN = {"kind": "dynamic", "dynamic": {"source": "ha"}, "seasons": [],
       "default_rate": {"buy": None, "sell": None}}


def _dynamic(tmp_path):
    st = _store(tmp_path)
    st.update_tariff("t1", pricing=DYN)
    return st


def test_a_dynamic_plan_is_priced_from_the_series(tmp_path):
    st = _dynamic(tmp_path)
    plan = billing_page.outus_plan(st, "t1")
    assert [t["applies_to"] for t in plan["tariffs"]] == ["general", "export"]
    assert {t["price_source"]["kind"] for t in plan["tariffs"]} == {"series"}
    assert hdispatch.plan_facts(plan)["dynamic"] is True


def test_bill_detail_says_the_kwh_with_no_price(tmp_path):
    st = _dynamic(tmp_path)
    _feed(st, "gwA", 1000, NOW - dt.timedelta(hours=3), 120)
    b = billing_page.bill(st, "m1", NOW)
    energy = next(x for x in b["line_items"] if x["charge_id"] == "energy")
    assert energy["amount"] == 0.0 and energy["formula"].endswith("kWh with no price")
    supply = next(x for x in b["line_items"] if "day" in (x.get("unit") or ""))
    assert supply["amount"] > 0                                   # fixed charges still apply
    assert all(r["rate"] is None for r in b["x-now-rates"])       # Now: no rate, none shown


def test_the_pin():
    import pathlib
    txt = (pathlib.Path(__file__).resolve().parents[1] / "pyproject.toml").read_text()
    assert '"hems==0.4.0"' in txt          # moved on by #1039
