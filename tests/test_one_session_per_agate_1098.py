"""#1098: one Direct Connect session per aGate at a time.

Measured 2026-12-06 on the reference aGate with the connection monitor (read-only, web UI
open): up to 7 Direct Connect sessions at once, and replies stamped with other sessions'
numbers. client._client() now returns a client whose `with` takes this aGate's lock.
"""
import threading
import time

import pytest

from franklinwh_direct_connect_bridge import client, config, conn_monitor as cm
from franklinwh_direct_connect_api.transport import TransportError

H = "192.0.2.10"


class FakeDC:
    """Stands in for DirectConnectClient: counts sessions open at once."""
    live = 0
    peak = 0
    lock = threading.Lock()

    def __init__(self, *a, **k):
        self.transport = None

    def __enter__(self):
        with FakeDC.lock:
            FakeDC.live += 1
            FakeDC.peak = max(FakeDC.peak, FakeDC.live)
        return self

    def __exit__(self, *exc):
        with FakeDC.lock:
            FakeDC.live -= 1
        return False

    def read(self, secs):
        time.sleep(secs)
        return "ok"


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    FakeDC.live = FakeDC.peak = 0
    monkeypatch.setattr(client, "DirectConnectClient", FakeDC)
    monkeypatch.setattr(cm, "_ensure_sampler", lambda: None)
    client._session_locks.clear()
    cm.reset()
    yield
    client._session_locks.clear()
    cm.reset()


def _session(host=H, secs=0.15):
    with client._client(config.get_settings(), host) as c:
        return c.read(secs)


def test_sessions_to_one_agate_take_turns():
    ts = [threading.Thread(target=_session) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert FakeDC.peak == 1
    k = cm.snapshot([H])["kinds"]["direct_connect"]
    assert k["waited_1h"] >= 1 and k["longest_wait_s_1h"] >= 0.1 and k["gave_up_1h"] == 0


def test_different_agates_do_not_wait_for_each_other():
    ts = [threading.Thread(target=_session, args=(h,)) for h in ("192.0.2.10", "192.0.2.11")]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert FakeDC.peak == 2


def test_nesting_in_one_thread_does_not_deadlock():
    with client._client(config.get_settings(), H) as a:
        with client._client(config.get_settings(), H) as b:
            assert a.read(0) == b.read(0) == "ok"


def test_a_long_session_makes_others_give_up_not_hang(monkeypatch):
    monkeypatch.setattr(client, "SESSION_WAIT_S", 0.2)
    holder = threading.Thread(target=_session, kwargs={"secs": 0.8})
    holder.start()
    time.sleep(0.05)
    t0 = time.monotonic()
    with pytest.raises(TransportError, match="busy with another request"):
        _session()
    assert time.monotonic() - t0 < 0.6
    holder.join()
    assert cm.snapshot([H])["kinds"]["direct_connect"]["gave_up_1h"] == 1


def test_the_lock_is_released_when_a_session_fails():
    with pytest.raises(RuntimeError):
        with client._client(config.get_settings(), H):
            raise RuntimeError("read failed")
    assert _session(secs=0) == "ok"                       # not stuck


def test_the_card_shows_the_waits():
    from pathlib import Path
    html = (Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
            / "templates" / "tabs" / "health.html").read_text()
    assert "['Waited for its turn, hour','waited_1h']" in html and "longest_wait_s_1h" in html
