"""Scheduler last-update values with a date, and their ages in minutes (follow-up to #1052,
owner 2026-12-05).

``cloud.last_update``, ``modbus.last_update`` and ``app_message.last_time`` print HH:MM
when the event is today on the gateway's clock, "Yesterday HH:MM" when yesterday, else
"D Mon HH:MM". ``cloud.age_min``, ``modbus.age_min`` and ``app_message.age_min`` are whole
minutes since the event, None when it never happened or its time is unknown. The day is the
gateway's (the tick's ``now``), never the bridge host's, and DST-safe.
"""
import datetime as dt
import os
import time
from zoneinfo import ZoneInfo

import pytest

from franklinwh_direct_connect_bridge import (alerts, battery_control, cloud_messages,
                                              cloud_status, db, state)
from franklinwh_direct_connect_bridge import scheduler as sch

SYD = ZoneInfo("Australia/Sydney")
AGES = ("cloud.age_min", "modbus.age_min", "app_message.age_min")


@pytest.fixture
def host_tz():
    """The bridge host on a far-away zone, so a host-clock slip shows."""
    old = os.environ.get("TZ")
    os.environ["TZ"] = "America/Los_Angeles"
    time.tzset()
    yield
    if old is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = old
    time.tzset()


@pytest.fixture
def env(tmp_path, monkeypatch, host_tz):
    state.reset_gateways(); alerts.reset(); cloud_messages.reset()
    state.register_gateway("g1", "192.0.2.10", "Garage aGate")
    store = db.MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(cloud_status, "LAST_OK_TS", None)
    monkeypatch.setattr(battery_control, "ha_client_status", lambda: (None, None))
    yield store, monkeypatch
    state.reset_gateways(); alerts.reset(); cloud_messages.reset()


def _snap(store, now):
    return sch.build_snapshot(None, store, {}, host=None, gateway_id="g1", now=now)


def _msg(store, when: str, now, seen: int = 0):
    store.add_cloud_messages("g1", [{"msg_id": str(seen + 1), "title": "t", "content": "c",
                                     "type": 3, "sub_type": 17, "time": when}],
                             now.timestamp() - 3600 + seen)


def test_age_values_are_offered_as_numbers():
    ids = sch.known_sensor_ids()
    for k in AGES:
        assert k in ids, k
        assert k not in sch.TEXT_VALUES, k
    health, cloud = dict(sch.HEALTH_SENSORS), dict(sch.CLOUD_SENSORS)
    assert "Modbus client (this bridge)" in health["modbus.age_min"]
    assert "minutes" in health["modbus.age_min"]
    assert "minutes" in health["cloud.age_min"]
    assert "from the FranklinWH cloud" in cloud["app_message.age_min"]
    assert "minutes" in cloud["app_message.age_min"]
    for k in ("cloud.last_update", "modbus.last_update", "app_message.last_time"):
        d = health.get(k) or cloud[k]
        assert "Yesterday" in d, k


def test_never_happened_is_no_value(env):
    store, _ = env
    s = _snap(store, dt.datetime(2026, 12, 5, 17, 5, tzinfo=SYD))
    for k in AGES:
        assert s[k] is None, k
    assert sch.format_value("cloud.age_min", s["cloud.age_min"]) == "?"


def test_ages_in_whole_minutes(env):
    store, mp = env
    now = dt.datetime(2026, 12, 5, 17, 5, 30, tzinfo=SYD)
    ts = now.timestamp()
    mp.setattr(battery_control, "ha_client_status", lambda: ("Paused", ts - 16 * 60 - 59))
    mp.setattr(cloud_status, "LAST_OK_TS", ts - 119)
    _msg(store, "2026-12-04 19:42:10", now)   # UTC; 06:42:10 AEDT
    s = _snap(store, now)
    assert s["modbus.age_min"] == 16
    assert s["cloud.age_min"] == 1
    assert s["app_message.age_min"] == 623            # 06:42:10 → 17:05:30
    assert sch.evaluate([{"sensor": "modbus.age_min", "op": ">", "value": 15}], s)
    assert sch.format_value("modbus.age_min", s["modbus.age_min"]) == "16"


def test_unparseable_message_time_has_no_age(env):
    store, _ = env
    now = dt.datetime(2026, 12, 5, 17, 5, tzinfo=SYD)
    _msg(store, "soon", now)
    s = _snap(store, now)
    assert s["app_message.last_time"] == "soon"
    assert s["app_message.age_min"] is None


def test_a_time_ahead_of_now_is_age_zero(env):
    store, mp = env
    now = dt.datetime(2026, 12, 5, 17, 5, tzinfo=SYD)
    mp.setattr(cloud_status, "LAST_OK_TS", now.timestamp() + 30)
    assert _snap(store, now)["cloud.age_min"] == 0


def test_today_yesterday_older_on_the_gateway_clock(env):
    store, mp = env
    # 00:30 on the gateway is still the previous day in UTC and on the host (Los Angeles).
    now = dt.datetime(2026, 12, 5, 0, 30, tzinfo=SYD)
    cases = [(dt.datetime(2026, 12, 5, 0, 5, tzinfo=SYD), "00:05"),
             (dt.datetime(2026, 12, 4, 23, 50, tzinfo=SYD), "Yesterday 23:50"),
             (dt.datetime(2026, 12, 4, 0, 0, tzinfo=SYD), "Yesterday 00:00"),
             (dt.datetime(2026, 12, 3, 14, 5, tzinfo=SYD), "3 Dec 14:05"),
             (dt.datetime(2025, 11, 28, 9, 0, tzinfo=SYD), "28 Nov 09:00")]
    for when, want in cases:
        mp.setattr(cloud_status, "LAST_OK_TS", when.timestamp())
        mp.setattr(battery_control, "ha_client_status",
                   lambda w=when: ("Connected", w.timestamp()))
        s = _snap(store, now)
        assert s["cloud.last_update"] == want, when
        assert s["modbus.last_update"] == want, when


def test_app_message_time_is_on_the_gateway_clock(env):
    store, _ = env
    now = dt.datetime(2026, 12, 5, 0, 30, tzinfo=SYD)
    for i, (when, want) in enumerate([("2026-12-04 13:10:00", "00:10"),   # UTC, as the cloud gives it
                                      ("2026-12-04 12:00:00", "Yesterday 23:00"),
                                      ("2026-12-03 03:05:09", "3 Dec 14:05")]):
        _msg(store, when, now, seen=i)
        s = _snap(store, now)
        assert s["app_message.last_time"] == want, when
    assert s["app_message.age_min"] == 34 * 60 + 24   # 3 Dec 14:05:09 → 5 Dec 00:30


def test_dst_start_counts_real_minutes(env):
    store, mp = env
    # Sydney DST starts 2026-10-04 02:00 → 03:00: 23:30 AEST to 10:00 AEDT is 9 h 30 min.
    now = dt.datetime(2026, 10, 4, 10, 0, tzinfo=SYD)
    ev = dt.datetime(2026, 10, 3, 23, 30, tzinfo=SYD)
    mp.setattr(cloud_status, "LAST_OK_TS", ev.timestamp())
    _msg(store, "2026-10-03 13:30:00", now)   # UTC; 23:30 AEST
    s = _snap(store, now)
    assert s["cloud.last_update"] == "Yesterday 23:30"
    assert s["cloud.age_min"] == 570
    assert s["app_message.last_time"] == "Yesterday 23:30"
    assert s["app_message.age_min"] == 570


def test_fixed_offset_clock_still_works(env):
    store, mp = env
    now = dt.datetime(2026, 12, 5, 17, 5, tzinfo=dt.timezone(dt.timedelta(hours=11)))
    mp.setattr(cloud_status, "LAST_OK_TS", now.timestamp() - 120)
    s = _snap(store, now)
    assert s["cloud.last_update"] == "17:03"
    assert s["cloud.age_min"] == 2
