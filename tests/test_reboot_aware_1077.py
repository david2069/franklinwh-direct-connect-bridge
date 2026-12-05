"""#1077 phase 1 (owner, 2026-12-06): a requested reboot is known to the bridge while it
runs: the generic UNREACHABLE / reachable-again pushes are held back and the reboot's own
are sent; the connection pill says Rebooting.
"""
from types import SimpleNamespace

import pytest

from franklinwh_direct_connect_bridge import link_status, notify_engine, reboot_window as rw
from franklinwh_direct_connect_bridge.notify import transitions

T0 = 1_800_000_000.0


@pytest.fixture(autouse=True)
def _clean():
    rw.reset()
    yield
    rw.reset()


# ── the window ───────────────────────────────────────────────────────────────
def test_back_only_after_it_was_seen_down():
    rw.start("g1", by="david", now=T0)
    assert rw.observe("g1", ok=True, now=T0 + 5) is None             # not down yet
    assert rw.observe("g1", ok=False, now=T0 + 40) is None
    assert rw.observe("g1", ok=True, starting=True, now=T0 + 80) is None   # start-up frames
    assert rw.observe("g1", ok=True, now=T0 + 95) == ("back", 95.0)
    assert rw.active("g1") is None


def test_not_back_after_the_limit():
    rw.start("g1", now=T0)
    rw.observe("g1", ok=False, now=T0 + 30)
    assert rw.observe("g1", ok=False, now=T0 + rw.LIMIT_S) == ("not_back", float(rw.LIMIT_S))
    assert rw.active("g1") is None


def test_no_window_no_event():
    assert rw.observe("g1", ok=False, now=T0) is None and rw.active("g1") is None


def test_took_text():
    assert rw.took_text(46) == "46 s" and rw.took_text(95) == "1 min 35 s"


# ── notifications ────────────────────────────────────────────────────────────
CFG = {"master": True, "triggers": {"aGate_offline": {"enabled": True},
                                    "agate_reboot": {"enabled": True}}}


def test_generic_offline_online_held_back_during_a_reboot():
    up, down = {"ok": True}, {"ok": False}
    assert ("aGate_offline", {}) in notify_engine.evaluate(down, up, CFG)       # no window
    rw.start("g1", now=T0)
    assert notify_engine.evaluate(down, up, CFG, gateway_id="g1") == []
    assert notify_engine.evaluate(up, down, CFG, gateway_id="g1") == []


def test_the_older_notifier_holds_them_back_too():
    rw.start("g1", now=T0)
    assert transitions({"ok": True}, {"ok": False}, "aGate 0091", gateway_id="g1") == []
    assert transitions({"ok": True}, {"ok": False}, "aGate 0091")               # no id: as before


def test_reboot_trigger_and_events_exist_and_are_on_by_default():
    t = notify_engine.DEFAULT_TRIGGERS["agate_reboot"]
    assert t["enabled"] is True and t["label"] == "aGate rebooted / back"
    names = {e.key for e in notify_engine.EVENTS}
    assert {"agate_rebooting", "agate_back", "agate_not_back"} <= names
    for ev in ("agate_rebooting", "agate_back", "agate_not_back"):
        assert notify_engine.TRIGGER[ev] == "agate_reboot"


# ── the pill ─────────────────────────────────────────────────────────────────
def _gw(ok):
    return SimpleNamespace(id="g1", last_summary={"ok": ok, "power": {}}, link_state="down",
                           fail_streak=5, state_ts=T0, identity_error=None)


def test_pill_says_rebooting_during_the_window():
    assert link_status.link_state(_gw(False)) == link_status.OFFLINE
    rw.start("g1", now=T0)
    assert link_status.link_state(_gw(False)) == link_status.REBOOTING
    assert link_status.LABELS[link_status.REBOOTING] == "Rebooting"
    assert link_status.LEVELS[link_status.REBOOTING] == "warn"


# ── the endpoint opens the window and sends the push ─────────────────────────
@pytest.fixture
def api(monkeypatch):
    from fastapi.testclient import TestClient
    from franklinwh_direct_connect_bridge import app as app_module, client, state
    state.register_gateway("gw-rb", "192.0.2.10", "Test aGate")
    monkeypatch.setattr(client, "writes_enabled", lambda s: True)
    sent = []
    monkeypatch.setattr(notify_engine, "fire", lambda store, ev, **kw: sent.append((ev, kw)))
    yield TestClient(app_module.create_app()), client, sent
    state.unregister_gateway("gw-rb")


def test_an_accepted_reboot_opens_the_window_and_says_so(api, monkeypatch):
    c, client, sent = api
    calls = []
    monkeypatch.setattr(client, "reboot",
                        lambda s, host=None: calls.append(host) or {"ok": True, "result": 0, "reboot": 1})
    r = c.post("/api/reboot?gateway=gw-rb", json={"confirm": True})
    assert r.status_code == 200 and calls == ["192.0.2.10"]     # the reboot was really sent
    assert r.json() is not None
    assert rw.active("gw-rb") is not None
    assert [e for e, _ in sent] == ["agate_rebooting"]
    assert sent[0][1]["gateway"] == "Test aGate"


def test_a_link_that_drops_as_it_restarts_opens_it_too(api, monkeypatch):
    c, client, sent = api

    def drop(s, host=None):
        raise OSError("connection reset")
    monkeypatch.setattr(client, "reboot", drop)
    r = c.post("/api/reboot?gateway=gw-rb", json={"confirm": True})
    assert r.status_code == 502
    assert rw.active("gw-rb") is not None and [e for e, _ in sent] == ["agate_rebooting"]


def test_a_refused_reboot_opens_nothing(api, monkeypatch):
    c, client, sent = api
    monkeypatch.setattr(client, "reboot", lambda s, host=None: {"ok": False, "result": 1})
    c.post("/api/reboot?gateway=gw-rb", json={"confirm": True})
    assert rw.active("gw-rb") is None and sent == []


def test_the_poll_that_closes_the_window_still_holds_back_reachable_again():
    """Seen on a throwaway bridge: 'back' was sent, then 'reachable again' as well, because
    the window closed before the generic check ran. The poller passes rebooting=True for
    the poll that closed it."""
    up, down = {"ok": True}, {"ok": False}
    assert notify_engine.evaluate(up, down, CFG, gateway_id="g1", rebooting=True) == []
    assert ("aGate_online", {}) in notify_engine.evaluate(up, down, CFG, gateway_id="g1",
                                                         rebooting=False)


def test_the_poller_passes_whether_the_window_was_open_before_this_poll():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
           / "poller.py").read_text()
    i = src.index("_rb_open = reboot_window.active(gw.id)")
    assert i < src.index("_rb = reboot_window.observe(") and "rebooting=_rb_open" in src
