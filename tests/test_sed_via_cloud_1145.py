"""#1145 (owner, 2026-12-09): "You should use cloud API to switch to SED modes / if enabled
otherwise UI or api switch has no local DC api equivalent".

Smart Energy Dispatch is switched through franklinwh-cloud's ``set_mode(7)`` when the Cloud
API is signed in for the gateway, and read back locally; without it, it is refused and says
why. No Direct Connect write is ever sent for it. Every other mode is unchanged.

Fakes only: no real aGate, cloud account or Home Assistant. Serials are made up.
"""
import asyncio
import re
import sys
import types
from pathlib import Path

import pytest

from franklinwh_direct_connect_bridge import client, config, providers, sed_switch, state

SN = "10060006A02F00000001"
ROOT = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"


def _settings(cloud=True):
    kw = {"fwh_cloud_email": "owner@example.invalid", "fwh_cloud_password": "x"} if cloud else {}
    return config.Settings(**kw)


def _gw(**kw):
    return state.GatewayState(id="g1", serial=kw.pop("serial", SN),
                              serial_locked=kw.pop("serial_locked", True), **kw)


@pytest.fixture(autouse=True)
def _clean_breaker(monkeypatch):
    monkeypatch.setitem(providers._cloud_auth, "state", "ok")
    monkeypatch.setattr(providers, "guard_login", lambda *a, **k: None)
    monkeypatch.setattr(providers, "_save_breaker", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(sed_switch, "_sleep", lambda s: None)


# ── what it means, and when it is refused ────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["sed", "SED", "Smart Energy Dispatch", "smart_energy_dispatch",
                                  "Energy Optimiser", " smart-energy-dispatch "])
def test_every_spelling_of_it_is_recognised(name):
    assert sed_switch.is_sed(name)


@pytest.mark.parametrize("name", ["self", "tou", "backup", "Time-of-Use", "", None, 7])
def test_other_modes_are_not_it(name):
    assert not sed_switch.is_sed(name)


def test_without_the_cloud_api_it_is_refused_and_says_why():
    why = sed_switch.refusal(_settings(cloud=False), _gw())
    assert why == sed_switch.NO_CLOUD
    assert "Cloud API" in why and "Direct Connect has no way" in why


def test_a_mock_or_an_unread_serial_is_refused_even_with_the_cloud():
    assert "mock" in sed_switch.refusal(_settings(), _gw(is_mock=True)).lower()
    assert "serial" in sed_switch.refusal(_settings(), _gw(serial_locked=False)).lower()


def test_with_the_cloud_for_this_gateway_it_is_allowed():
    assert sed_switch.refusal(_settings(), _gw()) is None


def test_the_local_switch_never_sends_it(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("no Direct Connect session may be opened for it")
    monkeypatch.setattr(client, "_client", boom)
    for name in ("sed", "Smart Energy Dispatch"):
        with pytest.raises(ValueError, match="Cloud API"):
            client.set_mode(_settings(), name, host="192.0.2.10")


# ── the cloud call (franklinwh-cloud 0.7.0, faked) ───────────────────────────────────────

class _Cloud:
    """A stand-in for franklinwh_cloud.wrapper.FranklinWHCloud."""
    status = {"enrolled": True, "can_enable": True, "disable_reason": None}
    accepted, reply, raises = True, {"code": 200, "message": "ok"}, None
    calls: list = []

    def __init__(self, email, password, gateway):
        self.gateway = gateway
        _Cloud.calls.append(("init", gateway))

    async def login(self):
        pass

    async def select_gateway(self, gw):
        pass

    async def get_smart_energy_dispatch_status(self):
        return dict(_Cloud.status)

    async def set_mode(self, mode):
        _Cloud.calls.append(("set_mode", mode))
        if _Cloud.raises:
            raise _Cloud.raises
        self.last_set_mode_response = _Cloud.reply
        return _Cloud.accepted


@pytest.fixture
def cloud(monkeypatch):
    import franklinwh_cloud.wrapper as w
    _Cloud.status = {"enrolled": True, "can_enable": True, "disable_reason": None}
    _Cloud.accepted, _Cloud.reply, _Cloud.raises, _Cloud.calls = True, {"code": 200}, None, []
    monkeypatch.setattr(w, "FranklinWHCloud", _Cloud)
    return _Cloud


def _sent(c):
    return [x for x in c.calls if x[0] == "set_mode"]


def test_it_sends_set_mode_7_to_the_upper_case_serial(cloud):
    out = providers.switch_to_sed(_settings(), serial=SN.lower())
    assert out["ok"] is True and out["queued"] is False
    assert _sent(cloud) == [("set_mode", 7)]
    assert ("init", SN) in cloud.calls                 # the cloud is case-sensitive (code 181)


def test_not_enrolled_sends_nothing(cloud):
    cloud.status = {"enrolled": False, "can_enable": None}
    out = providers.switch_to_sed(_settings(), serial=SN)
    assert out["ok"] is False and "isn't enrolled" in out["detail"]
    assert _sent(cloud) == []


def test_cannot_be_enabled_sends_nothing_and_gives_the_cloud_reason(cloud):
    cloud.status = {"enrolled": True, "can_enable": False, "disable_reason": "learning"}
    out = providers.switch_to_sed(_settings(), serial=SN)
    assert out["ok"] is False and out["detail"].endswith("learning")
    assert _sent(cloud) == []


def test_the_librarys_own_refusal_is_a_refusal_not_a_crash(cloud):
    from franklinwh_cloud.exceptions import InvalidOperatingModeOption
    cloud.raises = InvalidOperatingModeOption("not on this gateway")
    out = providers.switch_to_sed(_settings(), serial=SN)
    assert out == {"ok": False, "queued": False, "code": None, "detail": "not on this gateway"}


def test_a_refused_reply_carries_the_cloud_code_and_message(cloud):
    cloud.accepted, cloud.reply = False, {"code": 181, "message": "Operation without permission"}
    out = providers.switch_to_sed(_settings(), serial=SN)
    assert out["ok"] is False and out["code"] == 181
    assert "code 181: Operation without permission" in out["detail"]


def test_code_176_is_accepted_but_queued(cloud):
    cloud.reply = {"code": 176, "message": "queued for offline sync"}
    out = providers.switch_to_sed(_settings(), serial=SN)
    assert out["ok"] is True and out["queued"] is True and "offline" in out["detail"]


def test_a_sign_in_failure_feeds_the_breaker_and_raises(cloud, monkeypatch):
    seen = []
    monkeypatch.setattr(providers, "_note_auth_failure", lambda e, **k: seen.append(e))

    async def bad(self):
        raise RuntimeError("login failed")
    monkeypatch.setattr(cloud, "login", bad)
    with pytest.raises(RuntimeError):
        providers.switch_to_sed(_settings(), serial=SN)
    assert seen == ["login failed"]


def test_a_locked_breaker_sends_nothing(cloud, monkeypatch):
    monkeypatch.setitem(providers._cloud_auth, "state", "locked")
    with pytest.raises(providers.ReserveLocked):
        providers.switch_to_sed(_settings(), serial=SN)
    assert cloud.calls == []


# ── the switch: cloud, then a local read-back ────────────────────────────────────────────

def _run(monkeypatch, cloud_out, reads):
    monkeypatch.setattr(providers, "switch_to_sed", lambda s, serial: dict(cloud_out))
    seq = iter(reads)
    monkeypatch.setattr(client, "mode_now", lambda s, host=None: next(seq))
    due = []
    monkeypatch.setattr(client, "mode_list_due", lambda host=None: due.append(host))
    return sed_switch.switch(_settings(), _gw(), "192.0.2.10"), due


OK = {"ok": True, "queued": False, "code": 200, "detail": "The FranklinWH cloud accepted it."}


def test_confirmed_when_the_agate_reports_it(monkeypatch):
    res, due = _run(monkeypatch, OK, [(85232, "Self-Consumption"), (85232, "Self-Consumption"),
                                      (1088, "Smart Energy Dispatch")])
    assert res["ok"] and res["confirmed"] and res["via"] == "cloud"
    assert (res["current_id_before"], res["current_id_after"]) == (85232, 1088)
    assert due == ["192.0.2.10"]


def test_accepted_but_not_reported_says_so(monkeypatch):
    reads = [(85232, "Self-Consumption")] * (1 + sed_switch.READBACK_TRIES)
    res, _ = _run(monkeypatch, OK, reads)
    assert res["ok"] is True and res["confirmed"] is False
    assert "hasn't reported" in res["detail"]


def test_a_failed_read_back_is_not_confirmed_not_a_crash(monkeypatch):
    monkeypatch.setattr(providers, "switch_to_sed", lambda s, serial: dict(OK))

    def down(s, host=None):
        raise OSError("timed out")
    monkeypatch.setattr(client, "mode_now", down)
    monkeypatch.setattr(client, "mode_list_due", lambda host=None: None)
    res = sed_switch.switch(_settings(), _gw(), "192.0.2.10")
    assert res["ok"] is True and res["confirmed"] is False and res["current_id_before"] is None


def test_queued_or_refused_is_not_read_back(monkeypatch):
    for out in ({"ok": True, "queued": True, "code": 176, "detail": "queued"},
                {"ok": False, "queued": False, "code": 181, "detail": "refused"}):
        res, _ = _run(monkeypatch, out, [(85232, "Self-Consumption")])   # one read: before
        assert res["confirmed"] is False and res["detail"] == out["detail"]


def test_refused_without_the_cloud_sends_nothing(monkeypatch):
    monkeypatch.setattr(providers, "switch_to_sed",
                        lambda *a, **k: pytest.fail("no cloud call without a sign-in"))
    res = sed_switch.switch(_settings(cloud=False), _gw(), "192.0.2.10")
    assert res["ok"] is False and res["refused"] is True and res["detail"] == sed_switch.NO_CLOUD


# ── every caller goes through it ─────────────────────────────────────────────────────────

class _Client:
    def __init__(self):
        self.calls = []

    def set_mode(self, s, alias, host=None):
        self.calls.append(alias)
        return {"ok": True}


class _Store:
    def __init__(self):
        self.rows = []

    def log_control_event(self, action, **kw):
        self.rows.append((action, kw))


def _ha(settings, monkeypatch, switched):
    from franklinwh_direct_connect_bridge.publish import handle_command
    monkeypatch.setattr(sed_switch, "switch", lambda s, gw, host: switched.append(gw.id) or
                        {"ok": True, "confirmed": True, "detail": "Done"})
    gw = _gw()
    gw.last_summary = {"mode": {"modes": [{"name": n, "active": n == "Self-Consumption"}
                                          for n in ("Self-Consumption", "Smart Energy Dispatch")]}}
    c, st = _Client(), _Store()
    res = handle_command("operating_mode", "Smart Energy Dispatch", settings=settings, client=c,
                         store=st, gateway=gw)
    return res, c, st


def test_home_assistant_switches_it_through_the_cloud(monkeypatch):
    switched = []
    res, c, st = _ha(_settings(), monkeypatch, switched)
    assert switched == ["g1"] and c.calls == []
    assert res == "mode -> Smart Energy Dispatch (cloud): ok, confirmed"
    assert st.rows[0][1]["ok"] is True


def test_home_assistant_without_the_cloud_is_refused_and_audited(monkeypatch):
    switched = []
    res, c, st = _ha(_settings(cloud=False), monkeypatch, switched)
    assert switched == [] and c.calls == []
    assert ": refused: " in res and "Cloud API" in res
    assert st.rows[0][1]["ok"] is False


def test_a_schedule_step_without_the_cloud_is_skipped_with_the_reason(monkeypatch):
    from franklinwh_direct_connect_bridge import scheduler
    monkeypatch.setattr(scheduler._state, "get_gateway", lambda gid: _gw())
    c = _Client()
    out = scheduler._run_action_body({"kind": "set_mode", "mode": "sed"},
                                     settings=_settings(cloud=False), client=c, store=None,
                                     snapshot={}, host="192.0.2.10", gateway_id="g1")
    assert out.startswith("set_mode skipped: ") and "Cloud API" in out and c.calls == []


def test_a_schedule_step_with_the_cloud_goes_through_it(monkeypatch):
    from franklinwh_direct_connect_bridge import scheduler
    monkeypatch.setattr(scheduler._state, "get_gateway", lambda gid: _gw())
    monkeypatch.setattr(sed_switch, "switch",
                        lambda s, gw, host: {"ok": True, "confirmed": False, "detail": "queued"})
    c = _Client()
    out = scheduler._run_action_body({"kind": "set_mode", "mode": "sed"}, settings=_settings(),
                                     client=c, store=None, snapshot={}, host="192.0.2.10",
                                     gateway_id="g1")
    assert out == "mode -> sed (cloud): ok: queued" and c.calls == []


def test_the_mode_api_routes_it_and_other_modes_stay_local():
    src = (ROOT / "app.py").read_text()
    body = src[src.index('    @app.post("/api/mode")'):src.index('    @app.get("/api/offgrid/status")')]
    i, j = body.index("sed_switch.is_sed(req.mode)"), body.index("client.set_mode(get_settings()")
    assert i < j                                          # checked before any local write
    assert "status_code=409" in body and "sed_switch.switch(" in body
    assert 'summ["sed_switch_refusal"] = sed_switch.refusal(get_settings(), gw)' in src


def _api(tmp_path, monkeypatch, settings):
    from fastapi.testclient import TestClient
    from franklinwh_direct_connect_bridge import app as app_module, db, environment
    from franklinwh_direct_connect_bridge.db import MetricsStore
    store = MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(environment, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(db, "get_store", lambda s: store)
    monkeypatch.setattr(config, "get_settings", lambda: settings)
    api = app_module.create_app()
    monkeypatch.setattr(app_module, "get_settings", lambda: settings, raising=False)
    monkeypatch.setattr(client, "set_mode",
                        lambda *a, **k: pytest.fail("no local write for Smart Energy Dispatch"))
    return TestClient(api), store


def test_the_mode_api_refuses_it_without_the_cloud(tmp_path, monkeypatch):
    c, store = _api(tmp_path, monkeypatch, _settings(cloud=False))
    state.register_gateway("gw-sed", "192.0.2.10", "Home")
    try:
        r = c.post("/api/mode?gateway=gw-sed", json={"mode": "sed", "confirm": True})
    finally:
        state.unregister_gateway("gw-sed")
    assert r.status_code == 409 and "Cloud API" in r.json()["detail"]


def test_the_mode_api_switches_it_through_the_cloud(tmp_path, monkeypatch):
    c, store = _api(tmp_path, monkeypatch, _settings())
    seen = []
    monkeypatch.setattr(sed_switch, "refusal", lambda s, gw: None)
    monkeypatch.setattr(sed_switch, "switch", lambda s, gw, host: seen.append(host) or
                        {"ok": True, "confirmed": True, "via": "cloud",
                         "detail": "Done: the aGate reports Smart Energy Dispatch."})
    state.register_gateway("gw-sed", "192.0.2.10", "Home")
    try:
        r = c.post("/api/mode?gateway=gw-sed", json={"mode": "Smart Energy Dispatch",
                                                      "confirm": True})
    finally:
        state.unregister_gateway("gw-sed")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["confirmed"] is True and body["via"] == "cloud"
    assert seen == ["192.0.2.10"]


# ── the UI ───────────────────────────────────────────────────────────────────────────────

APP_JS = (ROOT / "static/js/app.js").read_text()


@pytest.fixture(scope="module")
def page():
    pw = pytest.importorskip("playwright.sync_api")
    try:
        p = pw.sync_playwright().start()
        b = p.chromium.launch(channel="chrome", headless=True)
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no Chrome for Playwright here: {e}")
    pg = b.new_page()
    yield pg
    b.close()
    p.stop()


def _helpers():
    i = APP_JS.index("    modeAlias(name) {")
    return APP_JS[i:APP_JS.index("    get battery() {", i)].strip().rstrip(",")


@pytest.mark.parametrize("why,key", [(None, "sed"), ("no cloud", None)])
def test_the_menus_offer_it_only_when_the_cloud_can(page, why, key):
    js = ("(why) => { const o = { summary: { sed_switch_refusal: why }, " + _helpers()
          + " }; return [o.modeSwitchKey('Smart Energy Dispatch'), o.modeSwitchKey('Self-Consumption'),"
          " o.modeWhyNot('Smart Energy Dispatch')]; }")
    got = page.evaluate(js, why)
    assert got[0] == key and got[1] == "self"
    assert "Cloud API" in got[2]


def test_the_control_card_switches_it_and_says_how():
    ctl = (ROOT / "templates/tabs/control.html").read_text()
    assert 'data-testid="control-mode-sed"' in ctl and "$store.app.setMode('sed')" in ctl
    assert "Switched through the FranklinWH Cloud API." in ctl
    assert re.search(r"sed: 'Smart Energy Dispatch'", APP_JS)
