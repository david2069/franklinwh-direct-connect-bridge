"""#1144 part 1 (seen on the reference aGate, 2026-12-09): an operating mode change made
across an aGate drop-out was never notified. The mode change compared this poll with the
last poll, and after a drop-out the last poll had failed. It now compares with the last good
reading that named a mode.

Part 2 (a stale cached mode list after a drop-out) is a hypothesis still to be confirmed on
hardware, and is not covered here."""
import pytest

from franklinwh_direct_connect_bridge import client, notify_engine as ne

GW = "gw-1144"
LIST = {"current_id": 1, "list": [
    {"id": 1, "name": "Self-Consumption", "scheduling_type": 2, "reserved_soc": 20},
    {"id": 2, "name": "Smart Energy Dispatch", "scheduling_type": 7, "reserved_soc": 20},
]}
FAILED = {"ok": False, "error": "unreachable"}


def _snap(current_id: int, label: str) -> dict:
    ml = {**LIST, "current_id": current_id}
    return {"ok": True, "power": {"mode": label},
            "mode": {"current_id": current_id, "modes": client.modes_from_list(ml)}}


SELF, SED = _snap(1, "Self-Consumption"), _snap(2, "Smart Energy Dispatch")


@pytest.fixture(autouse=True)
def _clean():
    getattr(ne, "_last_mode", {}).clear()
    yield
    getattr(ne, "_last_mode", {}).clear()


@pytest.fixture
def cfg():
    c = ne.config(None)
    c["triggers"]["mode_change"]["enabled"] = True
    return c


def _changes(cur, prev, cfg, gw=GW):
    return [v for e, v in ne.evaluate(cur, prev, cfg, gateway_id=gw) if e == "mode_change"]


def test_a_change_made_during_a_drop_out_is_notified_when_it_is_back(cfg):
    assert _changes(SELF, SELF, cfg) == []
    assert _changes(FAILED, SELF, cfg) == []          # the drop-out
    assert _changes(FAILED, FAILED, cfg) == []
    assert _changes(SED, FAILED, cfg) == [{"from": "Self-Consumption",
                                           "to": "Smart Energy Dispatch"}]
    assert _changes(SED, SED, cfg) == []               # once, not again


def test_no_change_across_a_drop_out_is_not_notified(cfg):
    _changes(SELF, SELF, cfg)
    _changes(FAILED, SELF, cfg)
    assert _changes(SELF, FAILED, cfg) == []


def test_a_change_back_and_forth_meanwhile_is_not_a_change(cfg):
    # Self -> (SED -> Self, unseen during the drop-out) -> Self: nothing to tell from readings
    _changes(SELF, SELF, cfg)
    assert _changes(SELF, FAILED, cfg) == []


def test_the_first_reading_after_a_start_is_remembered(cfg):
    assert ne.evaluate(SELF, None, cfg, gateway_id=GW) == []   # first pass: no events
    _changes(FAILED, SELF, cfg)
    assert _changes(SED, FAILED, cfg) == [{"from": "Self-Consumption",
                                           "to": "Smart Energy Dispatch"}]


def test_a_reading_that_names_no_mode_is_not_remembered(cfg):
    # start-up frames: ok, but no mode named; the next real reading compares with Self
    blank = {"ok": True, "power": {}, "mode": {"current_id": None, "modes": []}}
    _changes(SELF, SELF, cfg)
    _changes(blank, SELF, cfg)
    assert _changes(SED, blank, cfg) == [{"from": "Self-Consumption",
                                          "to": "Smart Energy Dispatch"}]


def test_gateways_are_kept_apart(cfg):
    _changes(SELF, SELF, cfg, gw="a")
    _changes(SED, SED, cfg, gw="b")
    assert _changes(SED, FAILED, cfg, gw="b") == []
    assert _changes(SED, FAILED, cfg, gw="a") == [{"from": "Self-Consumption",
                                                   "to": "Smart Energy Dispatch"}]
