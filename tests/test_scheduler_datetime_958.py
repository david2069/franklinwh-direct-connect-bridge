"""Owner 2026-12-02/03 (#958): date and time values for conditions and messages, in the
site's time zone (one per bridge, the one Billing uses), never the bridge host's."""
import datetime as dt
import pathlib
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from franklinwh_direct_connect_bridge import scheduler

from test_billing_bill_613 import _store

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
SYD = ZoneInfo("Australia/Sydney")
AKL = ZoneInfo("Pacific/Auckland")                    # the bridge host, elsewhere
SOUTH = SimpleNamespace(pv_latitude=-33.9, pv_longitude=151.2)
NORTH = SimpleNamespace(pv_latitude=40.7, pv_longitude=-74.0)


def _snap(st, now, settings=SOUTH):
    return scheduler.datetime_snapshot(settings, st, "gwA", now)


def test_values_are_on_the_site_clock_not_the_hosts(tmp_path):
    st = _store(tmp_path)                                 # site zone Australia/Sydney
    # 2026-12-03 19:30 in Auckland (the host) is 17:30 the same day in Sydney
    now = dt.datetime(2026, 12, 3, 19, 30, tzinfo=AKL)
    s = _snap(st, now)
    assert s["time.hhmm"] == "17:30" and s["time.hour"] == 17
    assert (s["date.weekday"], s["date.weekday_name"]) == (4, "Thu")
    assert (s["date.day"], s["date.month"], s["date.month_name"], s["date.year"]) == (3, 12, "Dec", 2026)
    assert s["date.iso"] == "2026-12-03" and s["date.month_full"] == "December"
    assert s["site.tz"] == "Australia/Sydney" and s["site.utc_offset"] == "+11:00"


def test_the_date_turns_over_at_the_sites_midnight(tmp_path):
    st = _store(tmp_path)
    now = dt.datetime(2026, 12, 3, 23, 30, tzinfo=SYD).astimezone(AKL)   # 01:30 Fri in Auckland
    s = _snap(st, now)
    assert s["date.iso"] == "2026-12-03" and s["date.weekday_name"] == "Thu"


def test_the_offset_follows_dst_in_the_site_zone(tmp_path):
    st = _store(tmp_path)
    # Sydney leaves DST at 03:00 AEDT on Sunday 2026-04-05 (back to 02:00 AEST)
    before = dt.datetime(2026, 4, 5, 1, 30, tzinfo=SYD)
    after = before.astimezone(dt.timezone.utc) + dt.timedelta(hours=2)   # real time
    assert _snap(st, before)["site.utc_offset"] == "+11:00"
    s = _snap(st, after)
    assert s["site.utc_offset"] == "+10:00" and s["time.hhmm"] == "02:30"


def test_season_by_hemisphere(tmp_path):
    st = _store(tmp_path)
    dec = dt.datetime(2026, 12, 3, 12, tzinfo=SYD)
    jul = dt.datetime(2026, 7, 3, 12, tzinfo=SYD)
    apr = dt.datetime(2026, 4, 10, 12, tzinfo=SYD)
    assert [_snap(st, d)["date.season"] for d in (dec, jul, apr)] == ["summer", "winter", "autumn"]
    assert [_snap(st, d, NORTH)["date.season"] for d in (dec, jul, apr)] == ["winter", "summer", "spring"]
    unknown = SimpleNamespace(pv_latitude=None, pv_longitude=None)
    assert _snap(st, dec, unknown)["date.season"] is None    # no latitude: fails closed


def test_no_site_zone_falls_back_to_utc(tmp_path):
    st = _store(tmp_path)
    st.update_site("s1", timezone="")
    s = _snap(st, dt.datetime(2026, 12, 3, 17, 30, tzinfo=SYD))
    assert s["site.tz"] == "UTC" and s["site.utc_offset"] == "+00:00" and s["time.hhmm"] == "06:30"
    assert scheduler.site_zone(st, "gwA") is None


def test_conditions_on_time_and_weekday():
    snap = {"time.hhmm": "17:30", "date.weekday_name": "Thu", "date.weekday": 4}
    assert scheduler.evaluate([{"sensor": "time.hhmm", "op": "between", "value": "17:00", "value2": "21:00"}], snap)
    assert scheduler.evaluate([{"sensor": "time.hhmm", "op": ">=", "value": "17:30"}], snap)
    assert not scheduler.evaluate([{"sensor": "time.hhmm", "op": "<", "value": "17:30"}], snap)
    assert scheduler.evaluate([{"sensor": "date.weekday_name", "op": "in", "value": "Mon, Thu"}], snap)
    assert not scheduler.evaluate([{"sensor": "date.weekday_name", "op": "in", "value": "Sat,Sun"}], snap)
    assert scheduler.evaluate([{"sensor": "date.weekday_name", "op": "not_in", "value": "Sat,Sun"}], snap)
    assert scheduler.evaluate([{"sensor": "date.weekday", "op": "in", "value": "1-5"}], snap)


def test_between_wraps_past_midnight_for_times():
    rows = [{"sensor": "time.hhmm", "op": "between", "value": "22:00", "value2": "06:00"}]
    assert scheduler.evaluate(rows, {"time.hhmm": "23:15"})
    assert scheduler.evaluate(rows, {"time.hhmm": "05:59"})
    assert not scheduler.evaluate(rows, {"time.hhmm": "12:00"})


def test_messages_read_them():
    snap = {"time.hhmm": "17:30", "date.iso": "2026-12-03", "date.season": "summer"}
    assert scheduler.substitute("%date.iso% %time.hhmm% (%date.season%)", snap) == \
        "2026-12-03 17:30 (summer)"


def test_the_pickers_offer_them_where_they_apply():
    ids = scheduler.known_sensor_ids()
    for sid in ("time.hhmm", "time.hour", "date.weekday", "date.weekday_name", "date.day",
                "date.month", "date.month_name", "date.month_full", "date.year", "date.iso", "date.season",
                "site.tz", "site.utc_offset"):
        assert sid in ids
    use = scheduler.DATETIME_USE
    assert use["time.hour"] == "condition" and use["date.month_name"] == "message" == use["date.month_full"]
    assert "time.hhmm" not in use                         # both
    js = (PKG / "static/js/value_picker.js").read_text()
    assert "o.use && r.use && r.use !== o.use" in js
    html = (PKG / "templates/tabs/scheduler.html").read_text()
    assert "valuePicker({ place: 'message' })" in html
    app = (PKG / "app.py").read_text()
    assert "scheduler.DATETIME_SENSORS" in app


def test_build_snapshot_includes_them(tmp_path):
    st = _store(tmp_path)
    snap = scheduler.build_snapshot(SOUTH, st, {}, host=None, gateway_id="gwA",
                                    now=dt.datetime(2026, 12, 3, 17, 30, tzinfo=SYD))
    assert snap["time.hhmm"] == "17:30" and snap["date.season"] == "summer"
