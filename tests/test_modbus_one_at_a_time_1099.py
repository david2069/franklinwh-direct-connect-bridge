"""#1099 (independent review 2026-12-06, B4 and B5; counts from reading the code, not measured).

B4: a force command opened 13-16 connections to the Modbus TCP Server (aGate :502). The
library (franklinwh-modbus 0.17.0+) now uses one connection per call; the bridge's force
now confirms the path on the same connection as the command instead of connecting and
scanning twice.

B5: nothing stopped the watchdog's release, the poller's ratings read, the web UI's status
and the scheduler's commands from each opening a connection at the same time. Now one
Modbus client (this bridge) connection per aGate at a time, with a bounded wait.

The controller below is a fake standing in for the library: these tests are about how
many connections the bridge opens and when, not about the device.
"""
import threading
import time

import pytest

from franklinwh_direct_connect_bridge import battery_control as bc

HOST = "192.0.2.10"


class _Ctl:
    """Counts connections; ``hold`` keeps each one open that long."""
    opened = 0
    open_now = 0
    most = 0
    calls: list = []
    hold = 0.0
    connect_ok = True
    sunspec_ok = True
    guard = threading.Lock()

    def __init__(self, host, port=502, unit_id=1, persistent=True):
        self.host = host

    def connect(self):
        with _Ctl.guard:
            _Ctl.opened += 1
            _Ctl.open_now += 1
            _Ctl.most = max(_Ctl.most, _Ctl.open_now)
        _Ctl.calls.append(("connect", self.host))
        if not _Ctl.connect_ok:
            with _Ctl.guard:
                _Ctl.open_now -= 1
            return False
        time.sleep(_Ctl.hold)
        return True

    def disconnect(self):
        with _Ctl.guard:
            _Ctl.open_now -= 1
        _Ctl.calls.append(("disconnect", self.host))

    def read_control_status(self):
        _Ctl.calls.append(("read_control_status", id(self)))
        if not _Ctl.sunspec_ok:
            raise ConnectionError("SunSpec did not answer")
        return {"wset_enabled": 0}

    def discover_ratings(self):
        _Ctl.calls.append(("discover_ratings", id(self)))
        self.RATED_MAX_CHARGE_W = self.RATED_MAX_DISCHARGE_W = 5000

    def send_command(self, cmd, dry_run=False):
        _Ctl.calls.append(("send_command", id(self)))
        return True, "sent"

    def reset_control_state(self):
        _Ctl.calls.append(("reset_control_state", id(self)))
        return True


class _Cmd:
    def __init__(self, power_watts):
        self.power_watts = power_watts


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    _Ctl.opened = _Ctl.open_now = _Ctl.most = 0
    _Ctl.calls = []
    _Ctl.hold, _Ctl.connect_ok, _Ctl.sunspec_ok = 0.0, True, True
    monkeypatch.setattr(bc, "_lib", lambda: (_Ctl, _Cmd))
    monkeypatch.setattr(bc, "_gate", lambda host: (True, ""))
    monkeypatch.setattr(bc, "_arm_watchdog", lambda *a, **k: None)
    getattr(bc, "_modbus_locks", {}).clear()
    bc._RATINGS_CACHE.clear()
    bc._clear_active()
    yield
    getattr(bc, "_modbus_locks", {}).clear()
    bc._RATINGS_CACHE.clear()
    bc._clear_active()


def _parallel(fns):
    ts = [threading.Thread(target=f) for f in fns]
    for t in ts:
        t.start()
    for t in ts:
        t.join(10)


def _use(host=HOST):
    c, _ = bc._connect(host)
    try:
        time.sleep(0.05)
    finally:
        bc._close(c)


# --- B5: one at a time -------------------------------------------------------------------

def test_one_connection_per_agate_at_a_time():
    _parallel([_use] * 4)
    assert _Ctl.opened == 4 and _Ctl.most == 1


def test_two_agates_do_not_wait_for_each_other():
    _Ctl.hold = 0.2
    _parallel([lambda: _use("192.0.2.10"), lambda: _use("192.0.2.11")])
    assert _Ctl.most == 2


def test_the_wait_is_bounded(monkeypatch):
    monkeypatch.setattr(bc, "MODBUS_WAIT_S", 0.1)
    c, _ = bc._connect(HOST)
    err = {}

    def other():
        try:
            bc._connect(HOST)
        except ConnectionError as e:
            err["e"] = str(e)
    try:
        _parallel([other])
    finally:
        bc._close(c)
    assert "busy with another request" in err["e"]
    assert _Ctl.opened == 1                            # the second never connected


def test_a_failed_connect_gives_the_turn_back():
    _Ctl.connect_ok = False
    with pytest.raises(ConnectionError):
        bc._connect(HOST)
    _Ctl.connect_ok = True
    _parallel([_use])                                  # another thread gets in at once
    assert _Ctl.opened == 2


def test_close_gives_the_turn_back_once():
    c, _ = bc._connect(HOST)
    bc._close(c)
    bc._close(c)                                       # a second close releases nothing
    lk = bc._modbus_lock(HOST)
    assert lk.acquire(timeout=0.1)
    lk.release()


# --- B4: a force connects once -----------------------------------------------------------

def test_a_force_confirms_and_commands_on_one_connection():
    out = bc.execute("Force Charge", host=HOST, power_w=1000, power_mode="w")
    assert out["ok"], out
    assert _Ctl.opened == 1
    ids = {i for name, i in _Ctl.calls if name in ("read_control_status", "send_command")}
    assert len(ids) == 1                               # the same controller did both
    names = [n for n, _ in _Ctl.calls]
    assert names.index("read_control_status") < names.index("send_command")


def test_a_force_without_sunspec_is_refused_and_sends_nothing():
    _Ctl.sunspec_ok = False
    out = bc.execute("Force Discharge", host=HOST, power_w=1000, power_mode="w")
    assert not out["ok"] and out["state"] == "no_sunspec"
    assert "send_command" not in [n for n, _ in _Ctl.calls]
    assert _Ctl.opened == 1 and _Ctl.open_now == 0     # and the connection was closed


def test_a_force_that_cannot_connect_says_unreachable():
    _Ctl.connect_ok = False
    out = bc.execute("Force Charge", host=HOST, power_w=1000, power_mode="w")
    assert not out["ok"] and out["state"] == "unreachable"


def test_a_force_with_nothing_to_reach_does_not_connect(monkeypatch):
    monkeypatch.setattr(bc, "_gate", lambda host: (False, "the Modbus client is off"))
    out = bc.execute("Force Charge", host=HOST, power_w=1000, power_mode="w")
    assert out["state"] == "not_configured" and _Ctl.opened == 0


def test_release_still_connects_once():
    out = bc.execute("Release", host=HOST)
    assert out["ok"] and _Ctl.opened == 1


def test_capability_still_confirms_on_its_own():
    assert bc.capability(HOST)["state"] == "ready"
    _Ctl.sunspec_ok = False
    assert bc.capability(HOST)["state"] == "no_sunspec"
    assert _Ctl.open_now == 0


# --- B5: callers that arrive together share one ratings read --------------------------

def test_ratings_asked_together_connect_once():
    _Ctl.hold = 0.1
    got = []
    _parallel([lambda: got.append(bc.cached_ratings(HOST))] * 4)
    assert got == [(5000, 5000)] * 4
    assert _Ctl.opened == 1
