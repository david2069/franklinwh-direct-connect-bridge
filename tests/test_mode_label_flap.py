"""Owner 2026-12-06: false "Operating mode changed" notifications on a real aGate
(V12R02B65D00) while the mode stayed TOU (1726 current_id 29287, scheduling_type 1):
Time-of-Use → Solar & Battery Plan → Time-of-Use → … in the minutes after a restart.

"Time-of-Use" is the 1726 mode_list label; "Solar & Battery Plan" is the 1301 power-flow
``name``, which for TOU is the site's plan, not a mode. A poll whose 1726 read did not
name the active mode fell back to that 1301 name, and the notification compared names.
Modes come from mode_list; one mode has one label."""
import contextlib

import pytest

from franklinwh_direct_connect_bridge import client, config, notify_engine as ne

TOU_LIST = {"current_id": 29287, "list": [
    {"id": 29287, "name": "Solar & Battery Plan", "scheduling_type": 1, "reserved_soc": 20},
    {"id": 29288, "name": "Self-Consumption", "scheduling_type": 2, "reserved_soc": 20},
    {"id": 29289, "name": "Emergency Backup", "scheduling_type": 3, "reserved_soc": 100},
]}
SELF_LIST = {**TOU_LIST, "current_id": 29288}
PF = {"soc": 80, "p_uti": 100, "p_sun": 0, "p_fhp": -500, "p_load": 600, "p_gen": 0,
      "name": "Solar & Battery Plan", "run_status": 1}


def _snap(mode_list: dict, label: str) -> dict:
    return {"ok": True, "power": {"mode": label},
            "mode": {"current_id": mode_list.get("current_id"),
                     "modes": client.modes_from_list(mode_list)}}


@pytest.fixture
def cfg():
    c = ne.config(None)
    c["triggers"]["mode_change"]["enabled"] = True
    return c


def _changes(cur, prev, cfg):
    return [e for e in ne.evaluate(cur, prev, cfg) if e[0] == "mode_change"]


def test_same_mode_two_labels_is_not_a_mode_change(cfg):
    a = _snap(TOU_LIST, "Time-of-Use")
    b = _snap(TOU_LIST, "Solar & Battery Plan")
    assert not _changes(b, a, cfg)
    assert not _changes(a, b, cfg)


def test_a_real_change_still_notifies_with_the_bridge_names(cfg):
    tou = _snap(TOU_LIST, "Time-of-Use")
    self_ = _snap(SELF_LIST, "Self-Consumption")
    assert _changes(self_, tou, cfg) == [
        ("mode_change", {"from": "Time-of-Use", "to": "Self-Consumption"})]


class _FakeAgate:
    """One aGate session: 1301 names the plan; 1726 answers from ``replies`` in turn."""

    def __init__(self, ml):
        self._ml = ml

    def login(self):
        return {"IBG_SN": "TEST", "IBG_VER": "V12R02B65D00"}

    def power_flow(self):
        return dict(PF)

    def mode_list(self):
        return self._ml

    def __getattr__(self, name):          # every other read: unanswered this cycle
        def _none(*a, **k):
            raise OSError(f"{name} not answered")
        return _none


@pytest.fixture
def agate(monkeypatch):
    replies = []
    monkeypatch.setattr(client.discover, "ping", lambda *a, **k: True)
    monkeypatch.setattr(client, "_client",
                        lambda s, host=None: contextlib.nullcontext(_FakeAgate(replies.pop(0))))
    forget = getattr(client, "forget_mode_list", lambda host=None: None)
    forget()
    yield replies
    forget()


@pytest.mark.parametrize("unresolved", [{}, {"result": 1, "reason": 2},
                                        {"current_id": 29287, "list": []}])
def test_a_poll_whose_mode_list_names_no_mode_keeps_the_mode_list_label(agate, unresolved):
    s = config.get_settings()
    agate += [TOU_LIST, unresolved, TOU_LIST]
    polls = [client.summary(s, "10.9.9.9") for _ in range(3)]
    assert [p["ok"] for p in polls] == [True] * 3
    assert [p["power"]["mode"] for p in polls] == ["Time-of-Use"] * 3
    assert [p["mode"]["current_id"] for p in polls] == [29287] * 3
    c = ne.config(None)
    c["triggers"]["mode_change"]["enabled"] = True
    assert not _changes(polls[1], polls[0], c) and not _changes(polls[2], polls[1], c)


def test_never_the_1301_name_as_a_mode_before_mode_list_has_answered(agate):
    agate += [{}]
    p = client.summary(config.get_settings(), "10.9.9.9")
    assert p["ok"] and p["power"]["mode"] is None
