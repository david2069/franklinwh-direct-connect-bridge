"""#1107: the poller reads the 1725 mode list every 5 minutes, not every poll, and a mode
read that fails never fails the poll.

Owner, 2026-12-06: "I don't agree with constant polling of the modes." Read at the first
poll, straight after a change the bridge makes, after a drop-out, and otherwise every
MODE_LIST_EVERY_S. Before this, every poll read it and a timeout failed the poll, which
sent "aGate is UNREACHABLE" (franklinwh-direct-connect-api 0.10.1-0.10.3 timed out 1 in
10 and 1 in 3 mode-list reads on the reference aGate, measured 2026-12-06).
"""
import contextlib
from pathlib import Path

import pytest

from franklinwh_direct_connect_bridge import client, config

TOU = {"current_id": 1, "list": [
    {"id": 1, "name": "Time-of-Use", "scheduling_type": 1, "reserved_soc": 20},
    {"id": 2, "name": "Self-Consumption", "scheduling_type": 2, "reserved_soc": 5}]}
SELF = {**TOU, "current_id": 2}
PF = {"soc": 80, "p_uti": 100, "p_sun": 0, "p_fhp": -500, "p_load": 600, "p_gen": 0,
      "name": "Solar & Battery Plan", "run_status": 1}
HOST = "192.0.2.10"


class FakeAgate:
    #: The library's own resolver over this fake's mode list (#1170 resolves before writing).
    from franklinwh_direct_connect_api.client import DirectConnectClient as _DC
    resolve_mode_id = _DC.resolve_mode_id

    def __init__(self, st):
        self.st = st

    def login(self):
        return {"IBG_SN": "TEST", "IBG_VER": "V12R02B65D00"}

    def power_flow(self):
        return dict(PF)

    def mode_list(self):
        self.st["reads"] += 1
        if self.st["fail"]:
            raise TimeoutError("no frame 1726 within 20s")
        return self.st["ml"]

    def set_mode(self, mode):
        self.st["ml"] = SELF
        return {"result": 0}

    def __getattr__(self, name):
        def _none(*a, **k):
            raise OSError(f"{name} not answered")
        return _none


@pytest.fixture
def agate(monkeypatch):
    st = {"ml": TOU, "reads": 0, "fail": False, "now": 1000.0}
    monkeypatch.setattr(client.discover, "ping", lambda *a, **k: True)
    monkeypatch.setattr(client, "_client", lambda s, host=None: contextlib.nullcontext(FakeAgate(st)))
    monkeypatch.setattr(client, "_mode_now", lambda: st["now"])
    client.forget_mode_list()
    yield st
    client.forget_mode_list()


def _poll():
    return client.summary(config.get_settings(), HOST)


def test_read_once_then_not_again_for_five_minutes(agate):
    p = _poll()
    assert p["ok"] and p["mode"]["current_id"] == 1 and agate["reads"] == 1
    for t in (30, 120, 299):
        agate["now"] = 1000.0 + t
        p = _poll()
        assert p["ok"] and p["mode"]["current_id"] == 1
    assert agate["reads"] == 1
    agate["now"] = 1000.0 + client.MODE_LIST_EVERY_S
    _poll()
    assert agate["reads"] == 2


def test_the_age_of_the_reading_is_reported(agate):
    _poll()
    agate["now"] = 1000.0 + 120
    assert _poll()["mode"]["read_age_s"] == 120


def test_a_failed_mode_read_keeps_the_last_mode_and_the_poll(agate):
    _poll()
    agate["fail"] = True
    agate["now"] = 1000.0 + client.MODE_LIST_EVERY_S
    p = _poll()
    assert p["ok"] is True                                     # the poll isn't failed
    assert p["mode"]["current_id"] == 1 and p["power"]["mode"] == "Time-of-Use"
    assert p["mode"]["read_age_s"] == client.MODE_LIST_EVERY_S
    agate["now"] += 30                                         # not retried every poll
    _poll()
    assert agate["reads"] == 2


def test_a_failed_first_read_still_polls(agate):
    agate["fail"] = True
    p = _poll()
    assert p["ok"] is True and p["mode"]["current_id"] is None


def test_a_mode_change_by_the_bridge_is_read_at_the_next_poll(agate):
    _poll()
    agate["now"] = 1000.0 + 30
    client.set_mode(config.get_settings(), "self", host=HOST)
    reads = agate["reads"]
    agate["now"] = 1000.0 + 60
    p = _poll()
    assert agate["reads"] == reads + 1 and p["mode"]["current_id"] == 2


def test_a_drop_out_recovery_marks_it_due():
    src = (Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
           / "poller.py").read_text()
    i = src.index('log.info("[%s] Link recovered after %s"')
    assert "client.mode_list_due(" in src[i:i + 900]


def test_the_top_bar_shows_an_old_readings_age():
    root = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
    bar = (root / "templates" / "partials" / "topbar.html").read_text()
    assert "$store.app.modeAgeMin()" in bar
    js = (root / "static" / "js" / "app.js").read_text()
    assert "modeAgeMin()" in js and "a > 360" in js
