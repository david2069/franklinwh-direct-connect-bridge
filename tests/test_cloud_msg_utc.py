"""FranklinWH app message times are UTC (owner 2026-12-05, "yes UTC fix").

Evidence (the owner's live ``get_notifications`` and ``get_messages_by_type``, 2026-12-05,
a UTC+11 site; gateway ids masked): a device message has ``creationTime``
'2026-12-05 04:57:12' while the bridge's own off-grid notification for the same event fired
at 15:57 local, and ``listDeviceMessagesByType`` gives the same ``creationTime`` as epoch ms
1796446632000 (= 04:57:12 UTC). ``displayTime`` and ``deviceSendTime`` are on different
clocks from one message kind to the next, so ``creationTime`` is the time used, read as
UTC, and shown on the site's (aGate's) clock everywhere.
"""
import datetime as dt
import os
import time

import pytest

from franklinwh_direct_connect_bridge import (alerts, battery_control, cloud_messages as cm,
                                              cloud_status, site_time, state)
from franklinwh_direct_connect_bridge import scheduler as sch
from franklinwh_direct_connect_bridge.db import MetricsStore

UTC = dt.timezone.utc
AEDT = dt.timezone(dt.timedelta(hours=11))
EST = dt.timezone(dt.timedelta(hours=-5))
DEVICE_TS = dt.datetime(2026, 12, 5, 4, 57, 12, tzinfo=UTC).timestamp()


def _device(i=3):
    return {"id": i, "title": "Grid outage", "type": 1, "subType": 2, "gatewayId": "GW-MASKED",
            "content": "The aGate is off-grid.", "creationTime": "2026-12-05 04:57:12",
            "deviceSendTime": "2026-12-05 15:57:10", "displayTime": "2026-12-05 15:57:10"}


def _promo(i=2):
    return {"id": i, "title": "Promotion", "type": 9, "subType": 0, "gatewayId": None,
            "content": "News.", "creationTime": "2026-12-04 09:58:10",
            "deviceSendTime": "2026-12-04 09:58:07", "displayTime": "2026-12-04 01:58:10"}


@pytest.fixture
def host_tz():
    """The bridge host in a far-away zone, so a host-clock slip shows."""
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
def gw(monkeypatch, host_tz):
    state.reset_gateways(); alerts.reset(); cm.reset(); site_time.reset_cache()
    g = state.register_gateway("g1", "192.0.2.10", "Garage aGate")
    monkeypatch.setattr(cloud_status, "LAST_OK_TS", None)
    monkeypatch.setattr(battery_control, "ha_client_status", lambda: (None, None))
    yield state.get_gateway("g1") or g
    state.reset_gateways(); alerts.reset(); cm.reset(); site_time.reset_cache()


def _site(monkeypatch, minutes):
    monkeypatch.setitem(site_time._last, "192.0.2.10", minutes)


@pytest.fixture
def st(tmp_path):
    return MetricsStore(str(tmp_path / "m.db"))


# ── parsing ──────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("raw", ["2026-12-05 04:57:12", 1796446632000, "1796446632000",
                                 1796446632, "2026-12-05T04:57:12Z"])
def test_creation_time_is_utc(raw):
    m = dict(_device(), creationTime=raw)
    assert cm.normalise(m)["ts"] == DEVICE_TS


def test_display_time_only_when_creation_time_is_missing():
    m = _device()
    del m["creationTime"]
    row = cm.normalise(m)
    assert row["time"] == "2026-12-05 15:57:10"
    assert row["ts"] == dt.datetime(2026, 12, 5, 15, 57, 10, tzinfo=UTC).timestamp()
    assert cm.normalise(dict(_device(), creationTime=None, displayTime=None))["ts"] is None
    assert cm.normalise(dict(_device(), creationTime="soon"))["ts"] is None


# ── Logs → FranklinWH app messages ───────────────────────────────────────────────
def test_logs_show_the_site_clock(st, gw, monkeypatch):
    _site(monkeypatch, 11 * 60)
    st.add_cloud_messages("g1", [cm.normalise(_promo()), cm.normalise(_device())], 100.0)
    rows = cm.for_view(st.cloud_messages("g1"))
    assert [r["time"] for r in rows] == ["2026-12-05 15:57:12", "2026-12-04 20:58:10"]
    assert rows[0]["ts"] == DEVICE_TS


def test_logs_at_a_negative_offset(st, gw, monkeypatch):
    _site(monkeypatch, -5 * 60)
    st.add_cloud_messages("g1", [cm.normalise(_device())], 100.0)
    assert cm.for_view(st.cloud_messages("g1"))[0]["time"] == "2026-12-04 23:57:12"


def test_a_row_stored_before_the_fix_is_converted_on_read(st, gw, monkeypatch):
    _site(monkeypatch, 11 * 60)
    with st._lock:
        st._conn.execute("INSERT INTO cloud_messages(gateway_id, msg_id, title, content, type, "
                         "sub_type, msg_time, seen_ts) VALUES ('g1','7','t','c',1,2,"
                         "'2026-12-05 04:57:12', 1.0)")
        st._conn.commit()
    row = st.cloud_messages("g1")[0]
    assert row["ts"] == DEVICE_TS
    assert cm.for_view([row])[0]["time"] == "2026-12-05 15:57:12"


def test_the_api_gives_site_times(gw, monkeypatch):
    from fastapi.testclient import TestClient

    from franklinwh_direct_connect_bridge import app as app_module, config, db
    _site(monkeypatch, 11 * 60)
    store = db.get_store(config.get_settings())
    cm.ingest(store, "g1", [_device()], now=100.0)
    c = TestClient(app_module.create_app())
    body = c.get("/api/cloud/messages?gateway=g1").json()
    assert body["messages"][0]["time"] == "2026-12-05 15:57:12"


def test_the_logs_intro_says_the_aGate_clock():
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
    html = (root / "templates" / "tabs" / "logs.html").read_text()
    assert "Times as the cloud gives them" not in html
    assert "on the aGate's clock" in html


# ── Home Assistant: Last FranklinWH Message's time ───────────────────────────────
def test_ha_time_is_iso_with_the_site_offset(st, gw, monkeypatch):
    _site(monkeypatch, 11 * 60)
    st.add_cloud_messages("g1", [cm.normalise(_device())], 100.0)
    assert cm.ha_payload(st, gw, now=110.0)["time"] == "2026-12-05T15:57:12+11:00"
    _site(monkeypatch, -5 * 60)
    assert cm.ha_payload(st, gw, now=110.0)["time"] == "2026-12-04T23:57:12-05:00"


# ── scheduler values ─────────────────────────────────────────────────────────────
def _snap(st, now):
    return sch.build_snapshot(None, st, {}, host=None, gateway_id="g1", now=now)


def test_scheduler_time_and_age_at_utc_plus_11(st, gw):
    st.add_cloud_messages("g1", [cm.normalise(_device())], 100.0)
    s = _snap(st, dt.datetime(2026, 12, 5, 16, 5, 0, tzinfo=AEDT))
    assert s["app_message.last_time"] == "15:57"
    assert s["app_message.age_min"] == 7                 # 15:57:12 → 16:05:00, not 11 h off
    s = _snap(st, dt.datetime(2026, 12, 6, 9, 0, 0, tzinfo=AEDT))
    assert s["app_message.last_time"] == "Yesterday 15:57"


def test_scheduler_at_a_negative_offset(st, gw):
    st.add_cloud_messages("g1", [cm.normalise(_device())], 100.0)
    s = _snap(st, dt.datetime(2026, 12, 4, 23, 59, 30, tzinfo=EST))
    assert s["app_message.last_time"] == "23:57"
    assert s["app_message.age_min"] == 2


def test_scheduler_epoch_ms_input(st, gw):
    st.add_cloud_messages("g1", [cm.normalise(dict(_device(), creationTime=1796446632000))],
                          100.0)
    s = _snap(st, dt.datetime(2026, 12, 5, 16, 5, 0, tzinfo=AEDT))
    assert (s["app_message.last_time"], s["app_message.age_min"]) == ("15:57", 7)
