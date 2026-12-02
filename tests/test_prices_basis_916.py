"""Owner 2026-12-03 (#916): the Prices tab always has prices when any are known, from the
first source that has them: the bridge's own billing plan (Billing & Utilities), else the
FranklinWH TOU schedule's rates (the cloud copy), else the Dynamic tariff source as before.
The tab says which one it shows."""
import datetime as dt
import json
import pathlib
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from franklinwh_direct_connect_bridge import cloud_tou, dynamic_price

from test_billing_bill_613 import _store
from test_cloud_tou_rates_656 import detail

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
TZ = ZoneInfo("Australia/Sydney")
NOW = dt.datetime(2026, 12, 2, 16, 10, tzinfo=TZ).timestamp()      # a Wednesday, 16:10
MIDNIGHT = int(dt.datetime(2026, 12, 2, tzinfo=TZ).timestamp())
NO_SOURCE = SimpleNamespace()                                      # no Dynamic tariff source

TOU = {"seasons": [{"id": "all", "months": list(range(1, 13)),
                    "time_periods": {"off_peak": {"buy": 0.20, "sell": 0.05},
                                     "on_peak": {"buy": 0.50, "sell": 0.10}},
                    "blocks": [{"start": "00:00", "end": "15:00", "time_period": "off_peak"},
                               {"start": "15:00", "end": "21:00", "time_period": "on_peak"},
                               {"start": "21:00", "end": "24:00", "time_period": "off_peak"}]}]}


def _no_tariff(st):
    st.update_meter("m1", tariff_id=None)
    for t in st.tariffs():
        st.delete_tariff(t["id"])


def _tou_copy(st):
    s = cloud_tou.schedule(detail())
    st.save_cloud_tou("gwA", NOW - 3600, s["cloud_updated"], cloud_tou._digest(s), "start",
                      json.dumps(s))


def _days(st, settings=NO_SOURCE):
    basis = dynamic_price.basis(settings, st, st.meter("m1"), "gwA", NOW, TZ)
    return dynamic_price.days(settings, st, NOW, TZ, meter_id="m1", basis=basis)


def test_a_billing_tou_plan_prices_today_and_tomorrow(tmp_path):
    st = _store(tmp_path)
    st.update_tariff("t1", pricing=TOU)
    d = _days(st)
    assert d["basis"] == "billing"
    assert d["now"]["buy_c_kwh"] == 50.0 and d["now"]["sell_c_kwh"] == 10.0   # on-peak
    first = d["intervals"][0]
    assert (first["start"], first["buy"], first["sell"]) == (MIDNIGHT, 20.0, 5.0)
    peak = next(i for i in d["intervals"] if i["buy"] == 50.0)
    assert peak["start"] == MIDNIGHT + 15 * 3600 and peak["end"] == MIDNIGHT + 21 * 3600
    today, tomorrow = d["days"]
    assert today["buy"]["avg"] == round((18 * 20 + 6 * 50) / 24, 2)
    assert today["complete"] and tomorrow["complete"]
    assert tomorrow["buy"]["high"]["c_kwh"] == 50.0


def test_a_flat_billing_plan_is_one_price_all_day(tmp_path):
    d = _days(_store(tmp_path))                     # the fixture's flat 30c / 5c
    assert d["basis"] == "billing"
    assert {(i["buy"], i["sell"]) for i in d["intervals"]} == {(30.0, 5.0)}
    assert d["days"][0]["buy"]["avg"] == 30.0


def test_without_a_plan_the_franklinwh_tou_rates_are_used(tmp_path):
    st = _store(tmp_path)
    _no_tariff(st)
    _tou_copy(st)
    d = _days(st)
    assert d["basis"] == "fwh_tou"
    assert d["now"]["buy_c_kwh"] == 50.0 and d["now"]["sell_c_kwh"] == 12.0   # 15:00-21:00
    assert d["intervals"][0]["buy"] == 20.0                                     # 00:00-02:00
    assert d["days"][1]["complete"]


def test_the_billing_plan_wins_over_the_franklinwh_tou_rates(tmp_path):
    st = _store(tmp_path)
    _tou_copy(st)
    assert _days(st)["basis"] == "billing"


def test_a_dynamic_billing_plan_uses_the_dynamic_source(tmp_path):
    st = _store(tmp_path)
    st.update_tariff("t1", pricing={"kind": "dynamic"})
    _tou_copy(st)
    assert dynamic_price.basis(NO_SOURCE, st, st.meter("m1"), "gwA", NOW, TZ) == ("dynamic", None)


def test_nothing_set_up_is_the_dynamic_source_as_before(tmp_path):
    st = _store(tmp_path)
    _no_tariff(st)
    assert dynamic_price.basis(NO_SOURCE, st, st.meter("m1"), "gwA", NOW, TZ) == (None, None)
    d = dynamic_price.days(NO_SOURCE, st, NOW, TZ, meter_id="m1")
    assert d["basis"] is None and d["intervals"] == []


def test_the_tab_names_where_its_prices_come_from():
    html = (PKG / "templates/tabs/prices.html").read_text()
    js = (PKG / "static/js/prices_tab.js").read_text()
    assert 'data-testid="prices-basis"' in html
    for label in ("Your billing plan", "FranklinWH TOU schedule"):
        assert label in js or label in html
    app = (PKG / "static/js/app.js").read_text()
    assert "(k === 'prices' && !this.priceSource)" in app     # still hidden with no prices at all
