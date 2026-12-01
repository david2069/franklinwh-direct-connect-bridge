"""#910 (owner 2026-12-02): "Are we storing dynamic actual prices … how do we get the billing
estimate correct? … 5, 15, 30, 60 minutes or daily or other interval … track changes only".

The live price of a Dynamic (live) plan is recorded per meter, a row only when the price
changes (whatever the source's interval), with when it was last seen. Bill detail, closed
bills and Recalculate price each 5-minute interval from the record; a time the bridge didn't
see a price (stopped, source unreachable) stays "with no price" instead of borrowing one."""
import datetime as dt

from franklinwh_direct_connect_bridge import billing_page, price_series, scheduler

from test_billing_bill_613 import NOW, _feed, _store

DYN = {"kind": "dynamic", "dynamic": {"source": "ha"}, "seasons": [],
       "default_rate": {"buy": None, "sell": None}}
T0 = int((NOW - dt.timedelta(hours=3)).timestamp())


def _dynamic(tmp_path):
    st = _store(tmp_path)
    st.update_tariff("t1", pricing=DYN)
    return st


def _seen(st, prices, start=T0, every=60):
    """The scheduler's ticks: one (buy, sell) $/kWh per minute from ``start``."""
    for i, (b, s) in enumerate(prices):
        price_series.record(st, "gwA", {"buy": b, "sell": s, "source": "ha"}, start + i * every)


def test_a_row_only_when_the_price_changes(tmp_path):
    st = _dynamic(tmp_path)
    _seen(st, [(0.30, 0.05)] * 30 + [(0.12, -0.02)] * 30)          # a change after 30 min
    rows = st.price_rows("m1", T0, T0 + 3600)
    assert [(r["start"], r["import"], r["export"]) for r in rows] == [
        (T0, 0.30, 0.05), (T0 + 1800, 0.12, -0.02)]
    assert rows[0]["until"] >= T0 + 1500 and rows[0]["source"] == "ha"


def test_a_change_starts_on_its_five_minutes(tmp_path):
    st = _dynamic(tmp_path)
    _seen(st, [(0.30, 0.05)] * 30 + [(0.12, -0.02)] * 5, start=T0 + 20)   # seen at :30:20
    assert [r["start"] for r in st.price_rows("m1", T0, T0 + 3600)] == [T0, T0 + 1800]


def test_any_interval_length(tmp_path):
    """15, 60 min, daily: the record follows the changes, not a fixed interval."""
    st = _dynamic(tmp_path)
    _seen(st, [(0.20, 0.0)] * 15 + [(0.40, 0.0)] * 60 + [(0.25, 0.0)] * 5)
    assert [r["start"] - T0 for r in st.price_rows("m1", T0, T0 + 6000)] == [0, 900, 4500]


def test_the_book_leaves_a_gap_unpriced(tmp_path):
    st = _dynamic(tmp_path)
    _seen(st, [(0.30, 0.05)] * 10)                                 # 10 min, then the bridge stops
    _seen(st, [(0.30, 0.05)] * 10, start=T0 + 3600)                # back an hour later, same price
    book = price_series.book(st, "m1", T0, T0 + 7200)
    assert book.at(T0 + 300)["import"] == 0.30
    assert book.at(T0 + 1800).get("import") is None                # not seen: no price
    assert book.at(T0 + 3600 + 300)["import"] == 0.30


def test_bill_detail_prices_from_the_record(tmp_path):
    st = _dynamic(tmp_path)
    _feed(st, "gwA", 1000, NOW - dt.timedelta(hours=3), 120)       # 2 kWh over 2 hours
    _seen(st, [(0.30, 0.05)] * 60 + [(0.10, 0.02)] * 60)
    b = billing_page.bill(st, "m1", NOW)
    energy = next(x for x in b["line_items"] if x["charge_id"] == "energy")
    assert abs(energy["amount"] - (1.0 * 0.30 + 1.0 * 0.10)) < 0.02
    assert "with no price" not in energy["formula"]


def test_a_static_plan_is_not_recorded(tmp_path):
    st = _store(tmp_path)                                            # flat 30c
    snap = {}
    assert scheduler.apply_dynamic_pricing(snap, None, st, "gwA") is None
    assert st.price_rows("m1", 0, 2 ** 31) == []


def test_the_scheduler_tick_records_it():
    src = (billing_page.__file__.rsplit("/", 1)[0]) + "/scheduler.py"
    txt = open(src).read()
    assert "price_series.record(store, gateway_id, _dyn" in txt
