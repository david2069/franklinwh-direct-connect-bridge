"""#927: while Open-Meteo is failing, every caller used to fetch again straight away and
log a warning (40+ in two minutes). Now a failure is remembered: no new fetch until a
back-off (1 min, doubling to 15) passes, the last good forecast is served marked stale,
one fetch runs at a time per site, and only the first failure and the recovery are logged."""
import logging
import threading
import time

import pytest

from franklinwh_direct_connect_bridge import solar_forecast as sf


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    sf._cache.clear(); sf._fail.clear(); sf._outage.update(since=None, fails=0)
    monkeypatch.setattr(sf, "_compute", lambda raw, kwp, cal: {"days": [1], "hourly": [], "current": {}})
    monkeypatch.setattr(sf, "calibration", lambda store, key: 1.0)
    yield
    sf._cache.clear(); sf._fail.clear(); sf._outage.update(since=None, fails=0)


def _failing(monkeypatch, calls):
    def boom(*a, **k):
        calls.append(1)
        raise OSError("The handshake operation timed out")
    monkeypatch.setattr(sf, "_fetch", boom)


def test_a_failure_is_not_retried_until_the_back_off(monkeypatch):
    calls, now = [], [1000.0]
    monkeypatch.setattr(sf.time, "time", lambda: now[0])
    _failing(monkeypatch, calls)
    for _ in range(5):
        out = sf.forecast(1, 2)
    assert len(calls) == 1 and "error" in out
    now[0] += 59
    sf.forecast(1, 2)
    assert len(calls) == 1
    now[0] += 2                                   # 61 s: the first back-off has passed
    sf.forecast(1, 2)
    assert len(calls) == 2
    now[0] += 61                                  # doubled to 120 s: not yet
    sf.forecast(1, 2)
    assert len(calls) == 2
    now[0] += 60
    sf.forecast(1, 2)
    assert len(calls) == 3


def test_the_back_off_stops_at_30_minutes(monkeypatch):
    """#1121: the cap is 30 minutes (it was 15)."""
    calls, now = [], [0.0]
    monkeypatch.setattr(sf.time, "time", lambda: now[0])
    _failing(monkeypatch, calls)
    for _ in range(12):
        sf.forecast(1, 2)
        now[0] += 1801
    assert len(calls) == 12                       # never more than 30 min apart
    gaps = []
    calls.clear()
    for _ in range(40):                           # once capped, 15 min is not enough
        now[0] += 901; sf.forecast(1, 2); gaps.append(len(calls))
    assert gaps[-1] == 20


def test_the_last_good_forecast_is_served_stale_meanwhile(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(sf.time, "time", lambda: now[0])
    monkeypatch.setattr(sf, "_fetch", lambda *a, **k: {})
    assert sf.forecast(1, 2)["days"] == [1]
    now[0] += sf.CACHE_S + 1
    _failing(monkeypatch, [])
    assert sf.forecast(1, 2) == {"days": [1], "hourly": [], "current": {}, "stale": True}
    assert sf.forecast(1, 2)["stale"] is True


def test_only_the_first_failure_and_the_recovery_are_logged(monkeypatch, caplog):
    now = [0.0]
    monkeypatch.setattr(sf.time, "time", lambda: now[0])
    _failing(monkeypatch, [])
    with caplog.at_level(logging.INFO, logger=sf.log.name):
        for _ in range(4):
            sf.forecast(1, 2); now[0] += 1000
        monkeypatch.setattr(sf, "_fetch", lambda *a, **k: {})
        sf.forecast(1, 2)
    warns = [r for r in caplog.records if r.levelno == logging.WARNING]
    infos = [r for r in caplog.records if r.levelno == logging.INFO and "recovered" in r.getMessage()]
    assert len(warns) == 1 and len(infos) == 1


def test_one_fetch_at_a_time_per_site(monkeypatch):
    calls, gate = [], threading.Event()

    def slow(*a, **k):
        calls.append(1); gate.wait(2); return {}
    monkeypatch.setattr(sf, "_fetch", slow)
    ts = [threading.Thread(target=sf.forecast, args=(1, 2)) for _ in range(4)]
    for t in ts:
        t.start()
    time.sleep(0.2); gate.set()
    for t in ts:
        t.join()
    assert len(calls) == 1


def test_refresh_still_fetches(monkeypatch):
    calls, now = [], [0.0]
    monkeypatch.setattr(sf.time, "time", lambda: now[0])
    _failing(monkeypatch, calls)
    sf.forecast(1, 2)
    sf.forecast(1, 2, force=True)                 # the user asked: try now
    assert len(calls) == 2
