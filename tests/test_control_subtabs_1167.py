"""#1167: Control sub-tabs (Operating mode, Modbus SunSpec, Modbus extensions) and battery
dispatch through the FranklinWH extension registers 17022-17027 (backend '17000').

The controller here is a fake that records calls. It proves what the bridge asks the
library for; what the aGate does with it is the hardware test (G2) on the reference aGate."""
import re
import time
from pathlib import Path

import pytest

from franklinwh_direct_connect_bridge import battery_control as bc
from franklinwh_direct_connect_bridge import dispatch_ext

PKG = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
CTL = (PKG / "templates" / "tabs" / "control.html").read_text()
APP_JS = (PKG / "static" / "js" / "app.js").read_text()
BC_JS = (PKG / "static" / "js" / "battery_control.js").read_text()


# ── Which firmware gets Modbus extensions (owner 2026-12-11: the cited ones and newer) ──
@pytest.mark.parametrize("fw,want", [
    ("V12R02B60D00", True),                 # the floor: the lowest the library measured
    ("V12R02B65D00", True),
    ("V12R02B65D00_261113", True),          # IBG_VER as the aGate reports it, build suffix
    ("V12R03B00D00", True),
    ("V13R00B00D00", True),
    ("V12R02B59D99", False),
    ("V10R01B04D00", False),
    (None, False),                          # not read yet
    ("", False),
    ("garbage", False),
])
def test_support_follows_the_library_floor(fw, want):
    assert dispatch_ext.supported(fw) is want


def test_support_says_why_not():
    assert dispatch_ext.support(None)["reason"] == "aGate firmware not read yet"
    old = dispatch_ext.support("V10R01B04D00")
    assert old["floor"] == "V12R02B60D00" and "older than V12R02B60D00" in old["reason"]
    assert dispatch_ext.support("V12R02B60D00") == {
        "supported": True, "firmware": "V12R02B60D00", "floor": "V12R02B60D00", "reason": ""}


def test_the_roster_carries_the_flag():
    from franklinwh_direct_connect_bridge import app as app_module
    from franklinwh_direct_connect_bridge.state import GatewayState
    gw = GatewayState(id="g1", label="Home", configured_host="h", active_host="h")
    gw.last_summary = {"ok": True, "firmware": {"IBG_VER": "V12R02B65D00_261113"}}
    assert app_module._roster_entry(gw)["ext_dispatch"] is True
    gw.last_summary = {"ok": True, "firmware": {"IBG_VER": "V10R01B04D00"}}
    assert app_module._roster_entry(gw)["ext_dispatch"] is False
    gw.last_summary = {}
    assert app_module._roster_entry(gw)["ext_dispatch"] is False


# ── execute(backend='17000') ────────────────────────────────────────────────────────
class _Ctl:
    DISP_DEFAULT_TIMEOUT_S = 600
    DISP_MAX_TIMEOUT_S = 86400

    def __init__(self, *, wset=0, disp=False, ok=True):
        self.sent, self.cancelled, self.resets = [], 0, 0
        self._wset, self._disp, self._ok = wset, disp, ok

    def send_command(self, cmd, dry_run=False, **kw):
        self.sent.append((cmd, kw))
        return self._ok, "Command Sent (17000): test" if kw.get("backend") == "17000" else "sent"

    def cancel_command_timer(self):
        self.cancelled += 1

    def reset_control_state(self):
        self.resets += 1

    def read_control_status(self):
        return {"wset_enabled": self._wset}

    def read_battery_dispatch_status(self):
        return {"enabled": self._disp}

    def disconnect(self):
        pass


@pytest.fixture
def ctl(monkeypatch):
    c = _Ctl()
    monkeypatch.setattr(bc, "_not_configured", lambda h: "")
    monkeypatch.setattr(bc, "_gate", lambda h: (True, ""))
    monkeypatch.setattr(bc, "is_mock_target", lambda h: False)
    monkeypatch.setattr(bc, "_confirm", lambda c_, h: {"ready": True, "state": "ready",
                                                        "reason": "", "hint": ""})
    monkeypatch.setattr(bc, "_connect", lambda h: (c, lambda power_watts: power_watts))
    monkeypatch.setattr(bc, "_ratings", lambda c_: (5000, 5000))
    monkeypatch.setattr(bc, "_watchdog_loop", lambda *a, **k: None)   # no thread work
    bc._clear_active()
    yield c
    bc._clear_active()


def test_a_17000_force_reaches_the_library_with_its_path_target_and_timeout(ctl):
    ev = []
    out = bc.execute("Force Charge", host="10.0.0.9", power_w=3000, power_mode="w",
                     duration_s=1800, target_soc=90, backend="17000",
                     on_event=lambda s, d: ev.append((s, d)))
    assert out["ok"], out
    (watts, kw), = ctl.sent
    assert watts == 3000
    assert kw == {"backend": "17000", "duration_s": 1800, "target_soc": 90}
    assert ctl.cancelled == 1                     # the bridge's watchdog ends it, not the library
    cur = bc.current("10.0.0.9")
    assert cur["backend"] == "17000" and cur["duration_s"] == 1800
    assert ev and ev[0][0] == "dispatch-start" and "(Modbus extensions)" in ev[0][1]


def test_no_duration_gets_the_device_default_and_no_target_is_the_librarys(ctl):
    bc.execute("Force Discharge", host="10.0.0.9", power_w=2000, power_mode="w",
               backend="17000")
    (watts, kw), = ctl.sent
    assert watts == -2000
    assert kw == {"backend": "17000", "duration_s": 600, "target_soc": None}
    assert bc.current("10.0.0.9")["duration_s"] == 600   # the watchdog ends it with the aGate


def test_the_device_timeout_is_capped(ctl):
    bc.execute("Force Charge", host="10.0.0.9", power_w=1000, power_mode="w",
               duration_s=200000, backend="17000")
    assert ctl.sent[0][1]["duration_s"] == 86400


def test_percent_is_sent_as_watts_of_the_rating(ctl):
    bc.execute("Force Charge", host="10.0.0.9", power_pct=50, power_mode="pct",
               backend="17000")
    assert ctl.sent[0][0] == 2500


def test_sunspec_is_unchanged(ctl):
    bc.execute("Force Charge", host="10.0.0.9", power_w=1000, power_mode="w")
    (watts, kw), = ctl.sent
    assert kw == {} and ctl.cancelled == 0
    assert bc.current("10.0.0.9")["backend"] == "sunspec"


@pytest.mark.parametrize("cmd,mode,want", [
    ("Force Standby", None, "Force Standby is not available through Modbus extensions"),
    ("Force Charge", "Smart Energy Dispatch", "switch Smart Energy Dispatch off first"),
])
def test_refused_before_anything_is_sent(ctl, cmd, mode, want):
    out = bc.execute(cmd, host="10.0.0.9", power_w=1000, power_mode="w", backend="17000",
                     active_mode=mode)
    assert not out["ok"] and want in out["result"]
    assert ctl.sent == []


def test_smart_energy_dispatch_does_not_block_sunspec(ctl):
    out = bc.execute("Force Charge", host="10.0.0.9", power_w=1000, power_mode="w",
                     active_mode="Smart Energy Dispatch")
    assert out["ok"]


def test_an_unknown_backend_is_refused(ctl):
    out = bc.execute("Force Charge", host="10.0.0.9", power_w=1000, backend="m705")
    assert not out["ok"] and "unknown backend" in out["result"] and ctl.sent == []


def test_a_release_after_a_17000_force_checks_17022_too(ctl):
    bc.execute("Force Charge", host="10.0.0.9", power_w=1000, power_mode="w", backend="17000")
    ctl._disp = True                                # WSet off, the dispatch block still on
    out = bc.execute("Release", host="10.0.0.9")
    assert not out["ok"] and "17022" in out["result"]
    assert bc.current("10.0.0.9")["active"] == "Force Charge"       # still held
    ctl._disp = False
    out = bc.execute("Release", host="10.0.0.9")
    assert out["ok"] and out["confirmed"] and bc.current("10.0.0.9")["active"] == "Not Active"


def test_a_sunspec_release_does_not_read_17000(ctl, monkeypatch):
    bc.execute("Force Charge", host="10.0.0.9", power_w=1000, power_mode="w")
    monkeypatch.setattr(ctl, "read_battery_dispatch_status",
                        lambda: pytest.fail("read 17000 after a SunSpec force"))
    assert bc.execute("Release", host="10.0.0.9")["ok"]


# ── Boot reconcile: a 17000 force is released or re-armed, never re-forced ───────────
class _Store:
    def __init__(self, rows):
        self._rows, self.ended, self.recorded = rows, [], []

    def active_dispatches(self, *, host=None):
        return list(self._rows)

    def end_dispatch(self, did, *, status="ended", now=None):
        self.ended.append((did, status))

    def record_dispatch(self, **kw):
        self.recorded.append(kw)

    def log_schedule_event(self, *a, **k):
        pass


def _ext_row(**over):
    row = dict(id=7, schedule_id="_widget", name=bc.EXT_SOURCE_NAME, gateway_id="", host="h",
               direction="charge", watts=3000, power_mode="w", target_soc=90,
               window_start_ts=time.time() - 60, window_end_ts=time.time() + 900)
    row.update(over)
    return row


@pytest.fixture
def recon(monkeypatch):
    calls = {"execute": [], "arm": []}
    monkeypatch.setattr(bc, "status", lambda h: {"available": True, "vpp_active": False})
    monkeypatch.setattr(bc, "execute", lambda cmd, **kw: calls["execute"].append((cmd, kw))
                        or {"ok": True, "result": "ok"})
    monkeypatch.setattr(bc, "_arm_watchdog", lambda *a, **k: calls["arm"].append((a, k)))
    monkeypatch.setattr(bc, "current", lambda host=None: {"active": "Not Active"})
    # #1222: an ended extensions force reads 17022 for its wording; never the network here.
    monkeypatch.setattr(bc, "dispatch_source", lambda h, **k: {"kind": "17000"})
    return calls


def test_resume_rearms_a_17000_force_instead_of_reforcing_it(recon):
    st = _Store([_ext_row()])
    out = bc.reconcile_interrupted(st, "h", "resume")
    assert out[0]["action"] == "re-armed"
    assert recon["execute"] == []                                    # never re-forced
    assert recon["arm"][0][1]["backend"] == "17000"


def test_release_releases_an_ended_17000_force(recon):
    st = _Store([_ext_row(window_end_ts=time.time() - 5)])
    out = bc.reconcile_interrupted(st, "h", "release")
    assert out[0]["action"] == "released" and recon["execute"][0][0] == "Release"


def test_a_sunspec_row_still_resumes_as_before(recon):
    st = _Store([_ext_row(name="Battery Control (widget)")])
    out = bc.reconcile_interrupted(st, "h", "resume")
    assert out[0]["action"] == "resumed" and recon["execute"][0][0] == "Force Charge"


# ── The API ──────────────────────────────────────────────────────────────────────────
@pytest.fixture
def api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from franklinwh_direct_connect_bridge import app as app_module, config, environment, db, state
    from franklinwh_direct_connect_bridge.db import MetricsStore
    store = MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(environment, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "_settings", None)
    monkeypatch.setattr(db, "get_store", lambda s: store)
    config.save_override("allow_writes", True)
    seen = []

    def _run(value, **kw):
        seen.append((value, kw))
        return {"ok": True, "result": "ok", "active": value}
    monkeypatch.setattr(bc, "run_command", _run)
    client = TestClient(app_module.create_app())
    gw = state.GatewayState(id="gw-x", label="Home", configured_host="testhost",
                            active_host="testhost")
    monkeypatch.setitem(state._gateways, "gw-x", gw)
    yield client, gw, seen
    config._settings = None


def _cmd(client, value, backend=None):
    body = {"slug": "battery_command", "value": value}
    if backend is not None:
        body["backend"] = backend
    return client.post("/api/battery/command?gateway=gw-x", json=body)


def test_the_api_passes_the_backend_and_the_mode(api):
    client, gw, seen = api
    gw.last_summary = {"firmware": {"IBG_VER": "V12R02B65D00_261113"},
                       "mode": {"modes": [{"name": "Time-of-Use", "active": True}]}}
    assert _cmd(client, "Force Charge", "17000").json()["ok"]
    assert seen[-1][1]["backend"] == "17000" and seen[-1][1]["active_mode"] == "Time-of-Use"
    assert _cmd(client, "Force Charge").json()["ok"]
    assert seen[-1][1]["backend"] == "sunspec"


@pytest.mark.parametrize("fw,why", [("V10R01B04D00", "older than V12R02B60D00"),
                                    (None, "aGate firmware not read yet")])
def test_the_api_refuses_17000_below_the_floor(api, fw, why):
    client, gw, seen = api
    gw.last_summary = {"firmware": {"IBG_VER": fw}} if fw else {}
    out = _cmd(client, "Force Charge", "17000").json()
    assert not out["ok"] and why in out["result"] and seen == []


def test_a_17000_release_is_never_refused_for_firmware(api):
    client, gw, seen = api
    gw.last_summary = {}
    assert _cmd(client, "Release", "17000").json()["ok"] and seen[-1][1]["backend"] == "17000"


def test_the_api_rejects_an_unknown_backend(api):
    client, gw, seen = api
    assert _cmd(client, "Force Charge", "m705").status_code == 422 and seen == []


# ── The page ─────────────────────────────────────────────────────────────────────────
def test_control_has_sub_tabs_and_each_card_names_its_own():
    assert 'data-testid="control-subtabs"' in CTL and "$store.app.controlTabs" in CTL
    for cid, sub in (("control-mode", "$store.app.controlSub === 'mode'"),
                     ("control-offgrid", "$store.app.controlSub === 'mode'"),
                     ("control-gateway", "$store.app.controlSub === 'mode'"),
                     ("control-battery", "['sunspec', 'ext'].includes($store.app.controlSub)")):
        tag = re.search(r'<div id="' + cid + r'"[^>]*>', CTL, re.S).group(0)
        assert sub in tag, cid
    assert 'data-testid="ctl-ext-note"' in CTL and "17022–17027" in CTL


def test_the_card_sends_its_backend_and_drops_force_standby_on_extensions():
    assert "backend: this.backend" in BC_JS
    assert "get commandOptions()" in BC_JS and 'x-for="opt in commandOptions"' in CTL


sync_api = pytest.importorskip("playwright.sync_api")


def _getter(src: str, name: str) -> str:
    m = re.search(r"\n    get " + name + r"\(\) \{.*?\n    \},", src, re.S)
    assert m, name
    return m.group(0).strip().rstrip(",")


def _method(src: str, name: str) -> str:
    m = re.search(r"\n    " + name + r"\([^)]*\) \{.*?\n    \},", src, re.S)
    assert m, name
    return m.group(0).strip().rstrip(",")


@pytest.fixture(scope="module")
def page():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="chrome", headless=True)
        except Exception:  # noqa: BLE001
            try:
                b = p.chromium.launch(headless=True)
            except Exception as e:  # noqa: BLE001
                pytest.skip(f"no browser: {e}")
        yield b.new_page()
        b.close()


@pytest.mark.parametrize("modbus,ext,view,want_tabs,want_sub", [
    (False, True, "sunspec", ["mode"], "mode"),                # no Modbus client: no Modbus tabs
    (True, False, "ext", ["mode", "sunspec"], "mode"),         # firmware below the floor
    (True, True, "ext", ["mode", "sunspec", "ext"], "ext"),
    (True, True, "sunspec", ["mode", "sunspec", "ext"], "sunspec"),
    (True, True, "nonsense", ["mode", "sunspec", "ext"], "mode"),
])
def test_sub_tabs_follow_the_modbus_client_and_the_firmware(page, modbus, ext, view,
                                                            want_tabs, want_sub):
    obj = ("({ " + ", ".join([_getter(APP_JS, "controlExtOn"), _getter(APP_JS, "controlTabs"),
                              _getter(APP_JS, "controlSub")])
           + f", modbusEnabled: {str(modbus).lower()}, controlView: '{view}', selectedGateway: 'g1',"
           + f" gateways: [{{ id: 'g1', ext_dispatch: {str(ext).lower()} }}] }})")
    got = page.evaluate(f"(() => {{ const s = {obj}; return [s.controlTabs.map(t => t.key), s.controlSub]; }})()")
    assert got == [want_tabs, want_sub]


@pytest.mark.parametrize("sub,want", [
    ("ext", ["Not Active", "Force Charge", "Force Discharge", "Release"]),
    ("sunspec", ["Not Active", "Force Charge", "Force Discharge", "Force Standby", "Release"]),
])
def test_the_command_list_per_sub_tab(page, sub, want):
    obj = ("({ " + ", ".join([_getter(BC_JS, "ext"), _getter(BC_JS, "backend"),
                              _getter(BC_JS, "commandOptions")])
           + f", $store: {{ app: {{ controlSub: '{sub}' }} }} }})")
    got = page.evaluate(f"(() => {{ const s = {obj}; return [s.commandOptions, s.backend]; }})()")
    assert got == [want, "17000" if sub == "ext" else "sunspec"]


def test_the_sidebar_and_status_links_open_the_cards_sub_tab(page):
    obj = "({ " + _method(APP_JS, "controlViewFor") + " })"
    got = page.evaluate(f"(() => {{ const s = {obj}; return ['control-battery', 'control-mode', 'control-offgrid'].map(i => s.controlViewFor(i)); }})()")
    assert got == ["sunspec", "mode", "mode"]
    assert "this.setControlView(this.controlViewFor(c.id))" in APP_JS
    assert "(c.id !== 'control-battery' || this.modbusEnabled)" in APP_JS
