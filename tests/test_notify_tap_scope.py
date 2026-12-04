"""Per-instance bridge links, and the Scheduler's "On tap, open" (owner, 2026-12-04).

The bridge's page, ``/app/<slug>``, exists only on the Home Assistant that hosts the add-on
("This Home Assistant", reached through the Supervisor). Its tap target and **Open bridge**
button go only to Companion targets there; a phone on another instance gets the payload
without them. A Scheduler Notify or Ask can open a bridge tab (this instance only), a Home
Assistant page (every instance) or nothing, with or without an Open button. A notification
with answer buttons (an Ask) has no tap target (owner, 2026-12-04).
"""
import asyncio
import pathlib

import pytest
from franklinwh_ha_notify import Button, Target

from franklinwh_direct_connect_bridge import (actionable, notify_buttons, notify_links,
                                              scheduler, state, vpp_monitor)
from franklinwh_direct_connect_bridge.db import MetricsStore

SLUG = "a1b2c3d4_franklinwh_local_bridge"
HERE = "ha1::mobile_app_phone"
THERE = "cabin::mobile_app_tablet"


@pytest.fixture
def st(tmp_path, monkeypatch):
    from franklinwh_direct_connect_bridge import db
    s = MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(db, "get_store", lambda _s: s)
    s.create_ha_instance(ha_id="ha1", name="Home", base_url="http://supervisor/core", token="t")
    s.create_ha_instance(ha_id="cabin", name="Cabin", base_url="http://cabin.test:8123",
                         token="t")
    s.create_notify_device(dev_id="d1", alias="Phone", instance_id="ha1",
                           service="notify.mobile_app_phone")
    s.create_notify_device(dev_id="d2", alias="Tablet", instance_id="cabin",
                           service="notify.mobile_app_tablet")
    gw = state.GatewayState(id="gw-shed", label="Shed", configured_host="h1", active_host="h1")
    monkeypatch.setitem(state._gateways, "gw-shed", gw)
    monkeypatch.setattr(state, "_default_id", "gw-shed")
    monkeypatch.setattr(notify_links, "_slug", SLUG)
    vpp_monitor.reset()
    yield s
    vpp_monitor.reset()


def _data(sends, key, i=-1):
    return sends[i]["payloads"][key].get("data") or {}


PAGE = f"/app/{SLUG}"


def _links(d):
    return [(a["title"], a["uri"]) for a in d.get("actions") or [] if a["action"] == "URI"]


# ── per-instance bridge links ────────────────────────────────────────────────────
def test_a_plain_notification_taps_open_the_bridge_only_on_this_ha(st, fake_notifier):
    sends = fake_notifier(st)
    actionable.send(st, "soc_low", gateway="Shed", soc=10, threshold=20)
    assert _data(sends, HERE) == {"url": PAGE, "clickAction": PAGE}
    assert "data" not in sends[-1]["payloads"][THERE]


def test_an_ask_keeps_its_answers_but_not_the_link_elsewhere(st, fake_notifier):
    sends = fake_notifier(st)
    assert notify_buttons.ask_wifi_auto(st, "gw-shed", "Home-2G", 30)
    here = _data(sends, HERE)
    assert _links(here) == [("Open bridge", PAGE)]
    assert "url" not in here and "clickAction" not in here
    there = _data(sends, THERE)
    assert [a["title"] for a in there["actions"]] == ["Reconnect now", "Not today"]
    assert "url" not in there and "clickAction" not in there


def test_without_this_ha_no_instance_gets_the_bridge_link(st, fake_notifier):
    st.delete_ha_instance("ha1")
    sends = fake_notifier(st)
    actionable.send(st, "soc_low", gateway="Shed", soc=10, threshold=20)
    assert "data" not in sends[-1]["payloads"][THERE]


# ── Scheduler Notify: On tap, open ────────────────────────────────────────────────
def _notify(st, on_tap=None, device="d1"):
    row = {"kind": "notify", "device_id": device, "title": "T", "message": "M"}
    if on_tap is not None:
        row["on_tap"] = on_tap
    return scheduler.run_action(row, settings=None, client=None, store=st, snapshot={},
                                gateway_id="gw-shed")


def test_notify_default_is_unchanged(st, fake_notifier):
    sends = fake_notifier(st)
    _notify(st)
    assert _data(sends, HERE) == {"url": PAGE, "clickAction": PAGE}


def test_notify_default_with_an_open_button(st, fake_notifier):
    sends = fake_notifier(st)
    _notify(st, {"open": "default", "button": True})
    assert _links(_data(sends, HERE)) == [("Open bridge", PAGE)]


def test_notify_opens_a_bridge_tab_only_on_this_ha(st, fake_notifier):
    sends = fake_notifier(st)
    _notify(st, {"open": "tab", "tab": "battery", "button": True})
    d = _data(sends, HERE)
    assert d["url"] == PAGE                   # the tab can't be passed on under HA
    assert _links(d) == [("Open bridge", PAGE)]
    _notify(st, {"open": "tab", "tab": "battery", "button": True}, device="d2")
    assert "data" not in sends[-1]["payloads"][THERE]


@pytest.mark.parametrize("device,key", [("d1", HERE), ("d2", THERE)])
def test_notify_opens_a_home_assistant_page_on_every_instance(st, fake_notifier, device, key):
    sends = fake_notifier(st)
    _notify(st, {"open": "ha", "path": "/energy", "button": True}, device=device)
    d = _data(sends, key)
    assert d["url"] == d["clickAction"] == "/energy"
    assert _links(d) == [("Open in Home Assistant", "/energy")]


def test_a_home_assistant_page_works_off_the_addon(st, fake_notifier, monkeypatch):
    monkeypatch.setattr(notify_links, "_slug", None)
    sends = fake_notifier(st)
    _notify(st, {"open": "ha", "path": "/lovelace/0"})
    assert _data(sends, HERE) == {"url": "/lovelace/0", "clickAction": "/lovelace/0"}


def test_notify_none_opens_nothing(st, fake_notifier):
    sends = fake_notifier(st)
    _notify(st, {"open": "none", "button": True})
    assert "data" not in sends[-1]["payloads"][HERE]


# ── Scheduler Ask: On tap, open ───────────────────────────────────────────────────
def _ask(st, sends, on_tap=None):
    t = [Target("ha1", "mobile_app_phone", "Phone"), Target("cabin", "mobile_app_tablet", "Tab")]
    fut = asyncio.run_coroutine_threadsafe(
        scheduler._ask(t, [Button("YES", "Yes"), Button("NO", "No")], 1, "Shed",
                       on_tap=on_tap, schedule="Peak", question="Charge?"), actionable._loop)
    ans, delivered = fut.result(10)
    assert delivered


def test_ask_default_keeps_open_bridge_on_this_ha_only(st, fake_notifier):
    sends = fake_notifier(st)
    _ask(st, sends)
    assert _links(_data(sends, HERE)) == [("Open bridge", PAGE)]
    assert "url" not in _data(sends, HERE)
    assert _links(_data(sends, THERE)) == [] and "url" not in _data(sends, THERE)


def test_ask_default_without_the_button(st, fake_notifier):
    sends = fake_notifier(st)
    _ask(st, sends, {"open": "default", "button": False})
    d = _data(sends, HERE)
    assert "url" not in d and _links(d) == []


def test_ask_home_assistant_page(st, fake_notifier):
    sends = fake_notifier(st)
    _ask(st, sends, {"open": "ha", "path": "/energy", "button": True})
    for key in (HERE, THERE):
        d = _data(sends, key)
        assert "url" not in d and "clickAction" not in d
        assert [a["title"] for a in d["actions"]] == ["Yes", "No", "Open in Home Assistant"]


def test_ask_none(st, fake_notifier):
    sends = fake_notifier(st)
    _ask(st, sends, {"open": "none"})
    d = _data(sends, HERE)
    assert "url" not in d and [a["title"] for a in d["actions"]] == ["Yes", "No"]


def test_the_ask_step_passes_its_on_tap(st):
    entry = {"ha_actions": [{"ha_kind": "notify", "actionable": True, "message": "Q?",
                             "timeout_min": 5, "if_no_reply": "skip",
                             "on_tap": {"open": "none"}}]}
    assert scheduler.entry_ask(entry)["on_tap"] == {"open": "none"}
    old = scheduler.normalize_spec({"ask": {"question": "Q?", "timeout_min": 5,
                                            "if_no_reply": "skip",
                                            "on_tap": {"open": "tab", "tab": "battery"}}})
    assert old["ha_actions"][0]["on_tap"] == {"open": "tab", "tab": "battery"}


# ── validation, and Export/Import ────────────────────────────────────────────────
def _errors(on_tap, actionable_row=False):
    row = {"ha_kind": "notify", "device_id": "d1", "on_tap": on_tap}
    if actionable_row:
        row = {"ha_kind": "notify", "actionable": True, "on_tap": on_tap}
    return scheduler._ha_action_errors(row)


@pytest.mark.parametrize("on_tap", [
    {"open": "default"}, {"open": "default", "button": True}, {"open": "none"},
    {"open": "tab", "tab": "battery"}, {"open": "ha", "path": "/energy"},
    {"open": "ha", "path": "/lovelace/0", "button": True},
    {"open": "ha", "path": "/config/devices/dashboard?domain=mqtt"},
])
def test_valid_choices_save(on_tap):
    assert _errors(on_tap) == [] and _errors(on_tap, True) == []


@pytest.mark.parametrize("on_tap,says", [
    ({"open": "somewhere"}, "is not default, tab, ha or none"),
    ({"open": "tab", "tab": "nope"}, "is not a bridge tab"),
    ({"open": "tab"}, "is not a bridge tab"),
    ({"open": "ha", "path": ""}, "must start with /"),
    ({"open": "ha", "path": "energy"}, "must start with /"),
    ({"open": "ha", "path": "https://evil.test/x"}, "must start with /"),
    ({"open": "ha", "path": "//evil.test/x"}, "no host"),
    ({"open": "ha", "path": "javascript:alert(1)"}, "must start with /"),
    ({"open": "ha", "path": "/x?javascript:alert(1)"}, "javascript:"),
    ({"open": "ha", "path": "/a b"}, "spaces"),
    ({"open": "ha", "path": "/" + "a" * 300}, "200 characters"),
    ({"open": "ha", "path": "/energy", "button": "yes"}, "true or false"),
    ("energy", "must be an object"),
])
def test_bad_choices_are_refused_with_a_clear_message(on_tap, says):
    errs = _errors(on_tap)
    assert len(errs) == 1 and errs[0].startswith("on tap, open: ") and says in errs[0], errs


def test_a_save_reports_it_in_the_editor(st):
    entry = {"name": "n", "fire_at": "18:00", "duration_min": 30, "action": {},
             "ha_actions": [{"ha_kind": "notify", "device_id": "d1", "when": "fire",
                             "title": "", "message": "m",
                             "on_tap": {"open": "ha", "path": "https://x.test"}}]}
    errs = scheduler.validate_spec(entry)
    assert any(e.startswith("HA action 1: on tap, open:") for e in errs), errs


def test_export_and_import_carry_it():
    row = {"ha_kind": "notify", "device_id": "d1", "when": "fire", "title": "", "message": "m",
           "on_tap": {"open": "ha", "path": "/energy", "button": True}}
    out = scheduler.portable({"name": "n", "ha_actions": [row]})
    assert out["ha_actions"][0]["on_tap"] == row["on_tap"]
    v = scheduler.validate_import({**out, "fire_at": "18:00", "duration_min": 30,
                                   "action": {}},
                                  gateway_ids=set(), device_ids={"d1"})
    assert v["ok"], v


# ── the editor ──────────────────────────────────────────────────────────────────
_PKG = pathlib.Path(scheduler.__file__).resolve().parent


def test_the_editor_names_the_open_button_as_sent():
    js = (_PKG / "static" / "js" / "scheduler_tab.js").read_text()
    fn = js[js.index("    onTapButtonTitle(h) {"):]
    fn = fn[:fn.index("\n    },\n")]
    assert "'Open in Home Assistant'" in fn and "'Open bridge'" in fn
    assert "tabTitles" not in fn and notify_links.LINK_LABEL == "Open bridge"
    assert notify_links.HA_PAGE_LABEL == "Open in Home Assistant"


def test_the_editor_says_the_tab_is_not_passed_on():
    html = (_PKG / "templates" / "tabs" / "scheduler.html").read_text()
    block = html[html.index('data-testid="notify-on-tap"'):]
    block = block[:block.index('data-testid="ask-own-buttons"')]
    assert ("Home Assistant opens the bridge on its start page; the tab is not passed on."
            in block)
    assert 'data-testid="notify-on-tap-tab-note"' in block


def test_the_notifications_check_recommends_show_actions_when_tapped():
    html = (_PKG / "templates" / "tabs" / "settings.html").read_text()
    block = html[html.index('data-testid="notify-checks"'):]
    block = block[:block.index("Auto-notify triggers")]
    assert ("On iPhone, turn on Show actions when tapped (Companion app → Settings → "
            "Notifications): a tap then shows a notification's buttons.") in block


def test_the_editor_hint_says_a_question_tap_shows_the_buttons():
    html = (_PKG / "templates" / "tabs" / "scheduler.html").read_text()
    block = html[html.index('data-testid="notify-on-tap"'):]
    block = block[:block.index('data-testid="ask-own-buttons"')]
    assert "ha.actionable" in block
    assert ("A tap opens nothing; it shows the buttons instead (on iPhone, turn on Show "
            "actions when tapped in the Companion app).") in block
    # the plain notify wording stays
    assert ("'Opens the bridge, on This Home Assistant only (the add-on). Phones on other "
            "instances get the notification without it.'") in block
