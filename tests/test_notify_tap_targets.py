"""franklinwh-ha-notify#15: a tap on a bridge notification opens the bridge on its tab, and
a notification with answer buttons also gets an **Open <tab>** link button.

On the Home Assistant add-on the page is ``/app/<slug>`` (the slug from the Supervisor)
with the tab as its fragment. Off the add-on there is no setting for the bridge's own
address, so the payload is exactly as before. Home Assistant is faked at the package's
``send()``; the payloads asserted are the ones the package builds for each target.
"""
import asyncio
import json
import pathlib
import re
import time

import pytest
from franklinwh_ha_notify import Button, Target

from franklinwh_direct_connect_bridge import (actionable, alerts, battery_control, ha_supervisor,
                                              notify_buttons, notify_engine, notify_links,
                                              scheduler, state, vpp_monitor)
from franklinwh_direct_connect_bridge.db import MetricsStore

STATIC = (pathlib.Path(__file__).resolve().parents[1]
          / "src" / "franklinwh_direct_connect_bridge" / "static" / "js")
SLUG = "a1b2c3d4_franklinwh_local_bridge"
PHONE = "ha1::mobile_app_phone"


@pytest.fixture
def st(tmp_path, monkeypatch):
    from franklinwh_direct_connect_bridge import db
    s = MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(db, "get_store", lambda _s: s)
    # "This Home Assistant": the add-on's own, through the Supervisor (the bridge's
    # page is only on it).
    s.create_ha_instance(ha_id="ha1", name="Home", base_url="http://supervisor/core", token="t")
    s.create_notify_device(dev_id="d1", alias="Phone", instance_id="ha1",
                           service="notify.mobile_app_phone")
    gw = state.GatewayState(id="gw-shed", label="Shed", configured_host="h1", active_host="h1")
    monkeypatch.setitem(state._gateways, "gw-shed", gw)
    monkeypatch.setattr(state, "_default_id", "gw-shed")
    vpp_monitor.reset()
    yield s
    vpp_monitor.reset()


@pytest.fixture
def addon(monkeypatch):
    """The add-on, its slug already read from the Supervisor."""
    monkeypatch.setattr(notify_links, "_slug", SLUG)


@pytest.fixture
def standalone(monkeypatch):
    monkeypatch.setattr(notify_links, "_slug", None)
    monkeypatch.setattr(ha_supervisor, "IS_HA_ADDON", False)


def _data(sends, i=-1):
    return sends[i]["payloads"][PHONE].get("data") or {}


def _tap(tab):
    return {"url": f"/app/{SLUG}#{tab}", "clickAction": f"/app/{SLUG}#{tab}"}


# ── the mapping is the UI's own ───────────────────────────────────────────────────
def _js_help():
    src = (STATIC / "alerts.js").read_text()
    body = src[src.index("HELP: {") + len("HELP: {"):src.index("help(a) {")]
    out = {}
    for code, entry in re.findall(r"\b([A-Z][A-Z0-9_]+): \{(.*?)\},", body, re.S):
        tab = re.search(r"tab: '([^']+)'", entry).group(1)
        view = re.search(r"view: '([^']+)'", entry)
        link = re.search(r"link: '([^']+)'", entry).group(1)
        out[code] = (tab, view.group(1) if view else None, link)
    return out


def test_alert_links_are_alerts_js_help():
    js = _js_help()
    assert len(js) == 18
    assert notify_links.ALERT_LINKS == js


def test_the_fallback_is_alerts_js_help_fallback():
    src = (STATIC / "alerts.js").read_text()
    m = re.search(r"help\(a\) \{ return this\.HELP\[a\.code\] \|\| \{[^}]*tab: '([^']+)', "
                  r"link: '([^']+)' \}", src)
    assert (m.group(1), None, m.group(2)) == notify_links.ALERT_DEFAULT


def test_tab_titles_are_app_js_tab_titles():
    src = (STATIC / "app.js").read_text()
    body = src[src.index("tabTitles: {"):]
    body = body[:body.index("},")]
    js = dict(re.findall(r"(\w+): '([^']+)'", body))
    assert notify_links.TAB_TITLES == js


def test_every_notification_event_opens_a_known_tab():
    # The bridge's own events: another test may register one of its own in the registry.
    src = "".join(f.read_text() for f in (STATIC.parents[1]).glob("*.py"))
    events = {e for e in actionable.templates().events if f'"{e}"' in src}
    assert {"alert", "force_running", "schedule_ask", "wifi_auto_started"} <= events
    missing = events - set(notify_links.EVENT_LINKS) - {"alert"}
    assert not missing, missing
    for ev, to in notify_links.EVENT_LINKS.items():
        if to.startswith("alert:"):
            assert to.removeprefix("alert:") in notify_links.ALERT_LINKS, ev
        else:
            assert to in notify_links.TAB_TITLES, ev


def test_the_page_reads_the_fragment_on_load():
    """The tab in the fragment is opened as the alert bar's go() opens it."""
    src = (STATIC / "app.js").read_text()
    assert "setTimeout(() => this.openFromHash(), 0);" in src[src.index("    init() {"):]
    assert "window.addEventListener('hashchange', () => this.openFromHash())" in src
    fn = src[src.index("    openFromHash() {"):]
    fn = fn[:fn.index("\n    },\n")]
    assert "Alpine.store('troubleshoot').open(" in fn
    assert "this.logsView = view" in fn
    assert "this.tabTitles[tab]" in fn and "this.setActiveTab(tab)" in fn


# ── the slug, from the Supervisor, once ──────────────────────────────────────────
class _Resp:
    def __init__(self, payload):
        self._b = json.dumps(payload).encode()

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_the_slug_is_read_once_from_the_supervisor(monkeypatch):
    monkeypatch.setattr(ha_supervisor, "IS_HA_ADDON", True)
    monkeypatch.setenv("SUPERVISOR_TOKEN", "t0ken")
    monkeypatch.setattr(notify_links, "_slug", None)
    seen = []

    def _urlopen(req, timeout=0):
        seen.append((req.full_url, req.headers.get("Authorization")))
        return _Resp({"result": "ok", "data": {"slug": SLUG, "name": "FWH"}})
    monkeypatch.setattr(ha_supervisor.urllib.request, "urlopen", _urlopen)
    assert notify_links.load() == SLUG
    assert notify_links.load() == SLUG
    assert seen == [("http://supervisor/addons/self/info", "Bearer t0ken")]
    assert notify_links.base() == f"/app/{SLUG}"


def test_a_supervisor_failure_leaves_no_tap_target_and_is_asked_again(monkeypatch):
    monkeypatch.setattr(ha_supervisor, "IS_HA_ADDON", True)
    monkeypatch.setenv("SUPERVISOR_TOKEN", "t0ken")
    monkeypatch.setattr(notify_links, "_slug", None)
    calls = []

    def _urlopen(req, timeout=0):
        calls.append(1)
        raise OSError("forbidden")
    monkeypatch.setattr(ha_supervisor.urllib.request, "urlopen", _urlopen)
    assert notify_links.load() is None and notify_links.load() is None
    assert len(calls) == 2
    assert notify_links.base() is None and notify_links.target("off_grid") is None


def test_off_the_addon_there_is_no_page(standalone, monkeypatch):
    monkeypatch.setattr(ha_supervisor.urllib.request, "urlopen",
                        lambda *a, **k: pytest.fail("the Supervisor was asked off the add-on"))
    assert notify_links.load() is None and notify_links.base() is None
    assert notify_links.url_kw("off_grid") == {}
    b = [Button("ACK", "Acknowledge")]
    assert notify_links.with_link(b, "alert", code="MQTT_DOWN") == b


def test_start_reads_the_slug_off_the_event_loop(st, monkeypatch):
    import threading
    where = []
    monkeypatch.setattr(ha_supervisor, "addon_slug",
                        lambda: where.append(threading.current_thread()) or SLUG)
    monkeypatch.setattr(notify_links, "_slug", None)
    monkeypatch.setattr(actionable.Notifier, "listen", lambda self, ids=None: None)

    async def go():
        n = await actionable.start(st, type("S", (), {"ha_notify": True})())
        await actionable.stop()
        return n
    assert asyncio.run(go()) is not None
    assert notify_links.base() == f"/app/{SLUG}"
    assert where and where[0] is not threading.main_thread()


# ── tap targets on plain notifications ───────────────────────────────────────────
@pytest.mark.parametrize("event,values,tab", [
    ("off_grid", {"metrics": "", "reason": ""}, "dashboard"),
    ("soc_low", {"soc": 10, "threshold": 20}, "battery"),
    ("bridge_started", {"version": "0"}, "health"),
    ("smart_dispatch_started", {"task": "t", "why": "w"}, "smart_dispatch"),
    ("aGate_offline", {}, "troubleshoot"),
    ("wifi_auto_paused", {"reason": "r"}, "network"),
])
def test_a_plain_notification_opens_its_tab(st, fake_notifier, addon, event, values, tab):
    sends = fake_notifier(st)
    actionable.send(st, event, gateway="Shed", **values)
    assert _data(sends) == _tap(tab)          # no buttons: only the tap target


def test_the_schedule_notify_action_opens_the_scheduler(st, fake_notifier, addon):
    sends = fake_notifier(st)
    scheduler.run_action({"kind": "notify", "device_id": "d1", "title": "T", "message": "M"},
                         settings=None, client=None, store=st, snapshot={},
                         gateway_id="gw-shed")
    assert _data(sends) == _tap("scheduler")


def test_off_the_addon_a_plain_payload_is_unchanged(st, fake_notifier, standalone):
    sends = fake_notifier(st)
    actionable.send(st, "off_grid", gateway="Shed", metrics="", reason="")
    assert "data" not in sends[-1]["payloads"][PHONE]


def test_a_target_without_buttons_gets_no_tap_target(st, fake_notifier, addon):
    """A speaker or another notify service: the package leaves url out (text only)."""
    st.create_notify_device(dev_id="s1", alias="Kitchen", instance_id="ha1",
                            service="notify.alexa_media_kitchen")
    sends = fake_notifier(st)
    actionable.send(st, "off_grid", gateway="Shed", metrics="", reason="")
    assert "data" not in sends[-1]["payloads"]["ha1::alexa_media_kitchen"]
    assert _data(sends) == _tap("dashboard")


# ── link buttons on notifications that already have answer buttons ───────────────
def _actions(sends):
    return [{k: v for k, v in a.items() if k != "action" or v == "URI"}
            for a in _data(sends)["actions"]]


def test_wifi_reconnect_now_not_today_gets_open_network(st, fake_notifier, addon, monkeypatch):
    sends = fake_notifier(st)
    assert notify_buttons.ask_wifi_auto(st, "gw-shed", "Home-2G", 30)
    d = _data(sends)
    assert d["url"] == d["clickAction"] == f"/app/{SLUG}#network"
    assert _actions(sends) == [
        {"title": "Reconnect now"}, {"title": "Not today"},
        {"action": "URI", "title": "Open Network", "uri": f"/app/{SLUG}#network"}]


def test_release_keep_gets_open_control(st, fake_notifier, addon, monkeypatch):
    monkeypatch.setattr(battery_control, "force_id", lambda host: None)
    sends = fake_notifier(st)
    assert notify_buttons.ask_release(st, "h1", "Force running", "Release it?")
    assert _data(sends)["url"] == f"/app/{SLUG}#control"
    assert _actions(sends)[-1] == {"action": "URI", "title": "Open Control",
                                   "uri": f"/app/{SLUG}#control"}
    assert [a["title"] for a in _actions(sends)] == ["Release", "Keep", "Open Control"]


@pytest.mark.parametrize("code,frag,label", [
    ("GATEWAY_UNREACHABLE", "troubleshoot/gw-shed", "Troubleshoot"),
    ("AGATE_STILL_ON_4G", "network", "Open Network"),
    ("COMMAND_REFUSED", "logs/audit", "Open Audit trail"),
    ("MQTT_DOWN", "mqtt", "Open MQTT"),
    ("NOT_IN_HELP", "logs", "Open Logs"),
])
def test_an_alert_opens_what_the_alert_bar_opens(st, fake_notifier, addon, code, frag, label):
    sends = fake_notifier(st)
    assert notify_buttons.ask_alert(st, {"id": 7, "code": code, "gateway_id": "gw-shed",
                                         "title": "T", "message": "M"})
    url = f"/app/{SLUG}#{frag}"
    assert _data(sends)["url"] == _data(sends)["clickAction"] == url
    assert _actions(sends)[-1] == {"action": "URI", "title": label, "uri": url}
    titles = [a["title"] for a in _actions(sends)]
    assert titles[0] == "Acknowledge" and titles[-1] == label


def test_a_trigger_with_a_button_gets_its_link(st, fake_notifier, addon):
    sends = fake_notifier(st)
    assert notify_buttons.ask_trigger(st, "mode_change", "mode_change", None, gateway="Shed",
                                      gateway_id="gw-shed", old="A", new="B")
    assert [a["title"] for a in _actions(sends)] == ["Turn off", "Open Control"]
    assert _data(sends)["url"] == f"/app/{SLUG}#control"


def test_off_the_addon_the_buttons_are_unchanged(st, fake_notifier, standalone):
    sends = fake_notifier(st)
    assert notify_buttons.ask_wifi_auto(st, "gw-shed", "Home-2G", 30)
    d = _data(sends)
    assert "url" not in d and "clickAction" not in d
    assert [a["title"] for a in d["actions"]] == ["Reconnect now", "Not today"]
    assert all(a["action"] != "URI" for a in d["actions"])


def test_a_link_tap_is_not_an_answer(st, fake_notifier, addon):
    """The link opens a page; the request still takes only its own verbs."""
    fake_notifier(st)
    assert notify_buttons.ask_wifi_auto(st, "gw-shed", "Home-2G", 30)
    req = actionable.notifier().pending()[-1]
    assert req.verbs == {notify_buttons.RECONNECT_NOW, notify_buttons.NOT_TODAY}


def test_a_schedule_question_gets_open_scheduler(st, fake_notifier, addon):
    sends = fake_notifier(st)
    t = Target("ha1", "mobile_app_phone", "Phone")
    fut = asyncio.run_coroutine_threadsafe(
        scheduler._ask([t], [Button("YES", "Yes"), Button("NO", "No")], 1, "Shed",
                       schedule="Peak", question="Charge?"), actionable._loop)
    ans, delivered = fut.result(10)
    assert delivered and ans.timed_out
    assert _data(sends)["url"] == f"/app/{SLUG}#scheduler"
    assert [a["title"] for a in _actions(sends)] == ["Yes", "No", "Open Scheduler"]


@pytest.fixture
def client(st, fake_notifier, monkeypatch):
    from fastapi.testclient import TestClient

    from franklinwh_direct_connect_bridge import app as app_module, config
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    s = config.get_settings()
    monkeypatch.setattr(s, "ha_notify", True)
    monkeypatch.setattr(s, "ha_url", "")
    monkeypatch.setattr(s, "ha_token", "")
    sends = fake_notifier(st)
    c = TestClient(app_module.create_app())
    c.sends = sends
    return c


def test_the_test_with_buttons_gets_open_settings(client, addon):
    r = client.post("/api/ha/notify-devices/test-buttons", json={"device_id": "d1"}).json()
    assert r["ok"], r
    assert _data(client.sends)["url"] == f"/app/{SLUG}#settings"
    assert [a["title"] for a in _actions(client.sends)] == ["Yes", "No", "Open Settings"]


def test_the_test_critical_alert_gets_open_settings(client, addon, monkeypatch):
    from franklinwh_direct_connect_bridge import notify
    monkeypatch.setattr(notify.Notifier, "call_service", lambda self, *a: "")
    d = client.post("/api/notify/test-alert").json()
    assert d["request_id"], d
    assert _data(client.sends)["url"] == f"/app/{SLUG}#settings"
    assert [a["title"] for a in _actions(client.sends)] == ["Acknowledge", "Open Settings"]
