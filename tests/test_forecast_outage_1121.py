"""#1121 (owner's Bridge log, 2026-12-06): with the host's DNS failing, the solar forecast
logged a warning every 5-20 s. The back-off was per cache key (each site, and the 48-hour
model), and a brief success reset it, so every key and every flap logged again. Now the
outage is one state: one warning when it starts, saying since when and why, one line when
it ends, and back-off from 1 minute doubling to 30."""
import logging
import socket
import urllib.error

import pytest

from franklinwh_direct_connect_bridge import solar_forecast as sf


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    sf._cache.clear(); sf._fail.clear(); sf._outage.update(since=None, fails=0)
    monkeypatch.setattr(sf, "_compute", lambda raw, kwp, cal: {"days": [1], "hourly": [], "current": {}})
    monkeypatch.setattr(sf, "calibration", lambda store, key: 1.0)
    yield
    sf._cache.clear(); sf._fail.clear(); sf._outage.update(since=None, fails=0)


def _dns_down(*a, **k):
    raise urllib.error.URLError(socket.gaierror(-3, "Try again"))


def _warnings(caplog):
    return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]


def test_every_site_and_the_48_hour_model_share_one_warning(monkeypatch, caplog):
    now = [0.0]
    monkeypatch.setattr(sf.time, "time", lambda: now[0])
    monkeypatch.setattr(sf, "_fetch", _dns_down)
    with caplog.at_level(logging.DEBUG, logger=sf.log.name):
        for _ in range(30):                       # three sites + the 48-hour model, for 10 min
            for kwp in (5.0, 6.6, 9.9):
                sf.forecast(1, 2, kwp=kwp)
            sf.forecast(1, 2, days=3)
            now[0] += 20
    assert len(_warnings(caplog)) == 1


def test_it_says_since_when_and_that_dns_failed(monkeypatch, caplog):
    monkeypatch.setattr(sf.time, "time", lambda: 0.0)
    monkeypatch.setattr(sf, "_fetch", _dns_down)
    with caplog.at_level(logging.WARNING, logger=sf.log.name):
        sf.forecast(1, 2)
    (w,) = _warnings(caplog)
    assert w.startswith("Solar forecast unavailable since ") and "(DNS lookup failed)" in w


def test_another_failure_keeps_its_own_text(monkeypatch, caplog):
    monkeypatch.setattr(sf.time, "time", lambda: 0.0)
    def boom(*a, **k):
        raise OSError("The handshake operation timed out")
    monkeypatch.setattr(sf, "_fetch", boom)
    with caplog.at_level(logging.WARNING, logger=sf.log.name):
        sf.forecast(1, 2)
    assert "(The handshake operation timed out)" in _warnings(caplog)[0]


def test_the_recovery_is_one_line_with_how_long_it_lasted(monkeypatch, caplog):
    now = [0.0]
    monkeypatch.setattr(sf.time, "time", lambda: now[0])
    monkeypatch.setattr(sf, "_fetch", _dns_down)
    with caplog.at_level(logging.INFO, logger=sf.log.name):
        sf.forecast(1, 2); sf.forecast(1, 2, days=3)
        now[0] += 3725
        monkeypatch.setattr(sf, "_fetch", lambda *a, **k: {})
        sf.forecast(1, 2); sf.forecast(1, 2, days=3)
    rec = [r.getMessage() for r in caplog.records if "recovered" in r.getMessage()]
    assert rec == ["Solar forecast recovered after 1h 2m 5s (2 failed fetches)"]


def test_the_gaps_grow_to_30_minutes_and_a_success_resets_them(monkeypatch):
    now, calls = [0.0], []
    monkeypatch.setattr(sf.time, "time", lambda: now[0])
    def boom(*a, **k):
        calls.append(now[0]); _dns_down()
    monkeypatch.setattr(sf, "_fetch", boom)
    while now[0] < 4 * 3600:
        sf.forecast(1, 2); now[0] += 10
    gaps = [round(b - a) for a, b in zip(calls, calls[1:])]
    assert gaps[:5] == [60, 120, 240, 480, 960] and max(gaps) <= 1810 and gaps[-1] >= 1800
    monkeypatch.setattr(sf, "_fetch", lambda *a, **k: {})
    now[0] += 1810; sf.forecast(1, 2)
    assert sf._fail == {}
