"""#1097 (independent review 2026-12-06, B6 and B7; not measured on the aGate).

B6: the poll's best-effort reads each paid the full connect-and-retry cycle on a session
that had already failed. Now the first connection failure ends the session's reads: later
calls raise at once and send nothing. The aGate answering (an empty reply, an error frame)
does not stop it.

B7: a failed read of the aGate's clock was not remembered, so every caller started its own
connect cycle while the aGate was down. Now a failure is remembered for 60 s.
"""
import contextlib

import pytest
from franklinwh_direct_connect_api.transport import EmptyReply, GatewayRejected, TransportError

from franklinwh_direct_connect_bridge import client, config, site_time

ML = {"current_id": 1, "list": [{"id": 1, "name": "Time-of-Use", "scheduling_type": 1,
                                 "reserved_soc": 20}]}
PF = {"soc": 80, "p_uti": 100, "p_sun": 0, "p_fhp": -500, "p_load": 600, "p_gen": 0,
      "run_status": 1}


class _Agate:
    """Answers login, 1301 and 1726; ``fail`` names the read that fails, with ``exc``.
    Every call is recorded in ``sent``."""

    def __init__(self, fail, exc):
        self.fail, self.exc, self.sent = fail, exc, []

    def _read(self, name, value):
        self.sent.append(name)
        if name == self.fail:
            raise self.exc
        return value

    def login(self):
        return self._read("login", {"IBG_SN": "TEST", "IBG_VER": "V12R02B65D00"})

    def power_flow(self):
        return self._read("power_flow", dict(PF))

    def mode_list(self):
        return self._read("mode_list", ML)

    def __getattr__(self, name):           # every other read answers empty
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *a, **k: self._read(name, {})


@pytest.fixture
def agate(monkeypatch):
    box = {}
    monkeypatch.setattr(client.discover, "ping", lambda *a, **k: True)
    monkeypatch.setattr(client, "_client",
                        lambda s, host=None: contextlib.nullcontext(box["a"]))
    forget = getattr(client, "forget_mode_list", lambda host=None: None)
    forget()
    client._der_cache.clear()
    yield box
    forget()
    client._der_cache.clear()


def _poll(box, fail, exc, extras=True):
    box["a"] = _Agate(fail, exc)
    return client.summary(config.get_settings(), "192.0.2.10", extras=extras), box["a"].sent


@pytest.mark.parametrize("exc", [TimeoutError("timed out"), ConnectionResetError("reset"),
                                 TransportError("no reply")])
def test_a_connection_failure_ends_the_sessions_reads(agate, exc):
    out, sent = _poll(agate, "mode_list", exc)
    assert out["ok"] is True                          # the power read was in; the poll stands
    assert out["power"]["soc"] == 80
    assert sent == ["login", "power_flow", "mode_list"]   # nothing sent after the failure


@pytest.mark.parametrize("exc", [EmptyReply(1726, {"opt": 1, "result": 0, "reason": 0}),
                                 GatewayRejected(1726, {})])
def test_the_agate_answering_does_not_end_the_session(agate, exc):
    _, sent = _poll(agate, "mode_list", exc)
    assert len(sent) > 3 and "offgrid" in sent       # the later reads still went


def test_a_healthy_session_sends_every_read(agate):
    _, sent = _poll(agate, None, None)
    assert {"der_comms", "smart_circuits", "ibg_run_status", "offgrid"} <= set(sent)


def test_a_later_failure_still_keeps_what_was_read(agate):
    out, sent = _poll(agate, "ibg_run_status", TimeoutError("timed out"))
    assert out["ok"] and out["mode"]["current_id"] == 1
    assert sent[-1] == "ibg_run_status"              # offgrid and the rest not sent


def test_the_session_says_why_it_stopped():
    a = _Agate("power_flow", TimeoutError("timed out"))
    c = client._StopAtFirstFailure(a)
    with pytest.raises(TimeoutError):
        c.power_flow()
    with pytest.raises(TransportError, match="offgrid not sent: this session already failed"):
        c.offgrid()
    assert a.sent == ["power_flow"]


# --- B7: the clock read ----------------------------------------------------------------

@pytest.fixture
def clock(monkeypatch):
    calls = []
    site_time.reset_cache()

    def read(settings, what, host=None):
        calls.append(what)
        if calls and clock_box["down"]:
            raise TransportError("aGate unreachable")
        return {"zone": "UTC+10"}
    clock_box = {"down": True}
    monkeypatch.setattr(client, "read", read)
    yield calls, clock_box
    site_time.reset_cache()


def test_a_failed_clock_read_is_remembered(clock, monkeypatch):
    calls, box = clock
    s = config.get_settings()
    t = [1_000_000.0]
    monkeypatch.setattr(site_time.dt, "datetime", _Clock(t))
    assert site_time.offset_minutes(s, "192.0.2.10") is None
    assert site_time.offset_minutes(s, "192.0.2.10") is None
    assert site_time.offset_minutes(s, "192.0.2.10") is None
    assert len(calls) == 1                            # one connect cycle, not three
    t[0] += site_time.FAIL_TTL_SECONDS + 1
    site_time.offset_minutes(s, "192.0.2.10")
    assert len(calls) == 2                            # asked again after the minute


def test_a_failure_on_one_agate_does_not_block_another(clock, monkeypatch):
    calls, _ = clock
    s = config.get_settings()
    monkeypatch.setattr(site_time.dt, "datetime", _Clock([1_000_000.0]))
    site_time.offset_minutes(s, "192.0.2.10")
    site_time.offset_minutes(s, "192.0.2.11")
    assert len(calls) == 2


class _Clock:
    """``dt.datetime`` with a settable ``now``."""

    def __init__(self, t):
        import datetime as _dt
        self._t, self._dt = t, _dt.datetime

    def now(self, tz=None):
        return self._dt.fromtimestamp(self._t[0], tz)

    def __getattr__(self, name):
        return getattr(self._dt, name)
