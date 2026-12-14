"""#1216: another controller's force, seen in the aGate's registers, shows as FORCE with
its path, not as VPP.

Measured on the reference aGate (V12R02B65D00, 2026-12-14 16:14-16:17, one site): during a
17000 force, Direct Connect reads programme 9 with no name in 1301, 1707 and 1835, so the
bridge read it as VPP. franklinwh-modbus 0.20.0 dispatch_source() says which path is set.
The controller here is a fake; what the aGate returns is that measurement."""
import json
import re
from pathlib import Path

import pytest

from franklinwh_direct_connect_bridge import app as app_module, battery_control as bc, state, vpp_monitor

PKG = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
APP_JS = (PKG / "static" / "js" / "app.js").read_text()
TOP = (PKG / "templates" / "partials" / "topbar.html").read_text()

EXT_CHARGE = {"kind": "17000", "mode": "charge", "w": 5000, "target_soc_pct": 80.0}


class _Ctl:
    def __init__(self, src=None, fail=False):
        self.src, self.fail, self.reads = src, fail, 0

    def dispatch_source(self):
        self.reads += 1
        if self.fail:
            raise ConnectionError("no reply")
        return dict(self.src if self.src is not None else EXT_CHARGE, sunspec=None, errors={})


@pytest.fixture
def wire(monkeypatch):
    box = {"ctl": _Ctl(), "connects": 0, "closed": 0}

    def _connect(h):
        box["connects"] += 1
        return box["ctl"], None
    monkeypatch.setattr(bc, "_SOURCE", {})
    monkeypatch.setattr(bc, "_not_configured", lambda h: "")
    monkeypatch.setattr(bc, "_override_for", lambda h: None)
    monkeypatch.setattr(bc, "_connect", _connect)
    monkeypatch.setattr(bc, "_close", lambda c: box.__setitem__("closed", box["closed"] + 1))
    return box


# ── one read, at most once a minute ─────────────────────────────────────────────────
def test_reads_once_and_reuses_the_answer_for_a_minute(wire):
    a = bc.dispatch_source("192.0.2.1", now=1000.0)
    b = bc.dispatch_source("192.0.2.1", now=1059.0)
    assert a == b == {**EXT_CHARGE, "ts": 1000.0}
    assert wire["connects"] == 1 and wire["closed"] == 1
    bc.dispatch_source("192.0.2.1", now=1060.0)
    assert wire["connects"] == 2


def test_nothing_to_reach_never_connects(wire, monkeypatch):
    monkeypatch.setattr(bc, "_not_configured", lambda h: "the Modbus client (this bridge) is off")
    assert bc.dispatch_source("192.0.2.1", now=1.0) is None and wire["connects"] == 0


def test_a_failed_read_is_none_and_closes(wire):
    wire["ctl"] = _Ctl(fail=True)
    assert bc.dispatch_source("192.0.2.1", now=1.0) is None and wire["closed"] == 1


def test_forget_reads_afresh(wire):
    bc.dispatch_source("192.0.2.1", now=1.0)
    bc.forget_dispatch_source("192.0.2.1")
    bc.dispatch_source("192.0.2.1", now=2.0)
    assert wire["connects"] == 2


@pytest.mark.parametrize("src,want", [
    (EXT_CHARGE, "another controller, through Modbus extensions: Force Charge 5000 W, target 80%"),
    ({"kind": "sunspec", "mode": "discharge", "w": -2000},
     "another controller, through Modbus SunSpec: Force Discharge 2000 W"),
    ({"kind": "both", "mode": None, "w": 0},
     "another controller, through Modbus SunSpec and Modbus extensions"),
    ({"kind": None}, None),
    ({"kind": "unknown"}, None),
    (None, None),
])
def test_source_text(src, want):
    assert bc.source_text(src) == want


# ── the monitor names the source ───────────────────────────────────────────────────
class _Store:
    def __init__(self):
        self.events = []

    def __getattr__(self, name):
        return lambda *a, **k: self.events.append((name, a, k))


@pytest.fixture
def mon(monkeypatch, wire):
    vpp_monitor.reset()
    monkeypatch.setattr(bc, "current", lambda host=None: {"active": None})
    yield wire
    vpp_monitor.reset()


def test_another_controllers_17000_force_is_named_in_the_start_message(mon):
    st = _Store()
    vpp_monitor.check("192.0.2.1", st, notify=False, snapshot={"vpp": False})
    r = vpp_monitor.check("192.0.2.1", st, notify=False, snapshot={"vpp": True}, label="House")
    assert r["event"] == "start" and r["remote_force"]["kind"] == "17000"
    msg = [e for e in st.events if "vpp-start" in e[1]][0][1][-1]
    assert "source: another controller, through Modbus extensions: Force Charge 5000 W, " \
           "target 80%" in msg


@pytest.mark.parametrize("src", [{"kind": None}, {"kind": "unknown"}])
def test_nothing_in_the_registers_keeps_the_old_wording(mon, src):
    mon["ctl"] = _Ctl(src=src)
    st = _Store()
    vpp_monitor.check("192.0.2.1", st, notify=False, snapshot={"vpp": False})
    r = vpp_monitor.check("192.0.2.1", st, notify=False, snapshot={"vpp": True})
    assert r["remote_force"] is None
    msg = [e for e in st.events if "vpp-start" in e[1]][0][1][-1]
    assert "an external controller (Modbus bridge / app / cloud VPP)" in msg


def test_our_own_force_and_no_dispatch_read_nothing(mon, monkeypatch):
    st = _Store()
    vpp_monitor.check("192.0.2.1", st, notify=False, snapshot={"vpp": False})
    assert mon["connects"] == 0                         # nothing dispatching: no read
    monkeypatch.setattr(bc, "current", lambda host=None: {"active": "Force Charge"})
    vpp_monitor.check("192.0.2.1", st, notify=False, snapshot={"vpp": True})
    assert mon["connects"] == 0                         # ours: no read


def test_the_dispatch_ending_forgets_the_answer(mon):
    st = _Store()
    vpp_monitor.check("192.0.2.1", st, notify=False, snapshot={"vpp": True})
    vpp_monitor.check("192.0.2.1", st, notify=False, snapshot={"vpp": False})
    assert bc._SOURCE == {}


# ── the badge ──────────────────────────────────────────────────────────────────────
def _gw(**kw):
    g = state.GatewayState(id="g1", label="Home", configured_host="192.0.2.1",
                           active_host="192.0.2.1")
    for k, v in kw.items():
        setattr(g, k, v)
    return g


def test_kind_order(monkeypatch):
    monkeypatch.setattr(bc, "holds_force", lambda *h: False)
    rf = dict(EXT_CHARGE, ts=1.0)
    assert app_module._dispatch_kind(_gw(vpp_active=True, remote_force=rf)) == ("remote_force", None)
    # the registers win over a cloud VPP label, which nothing has compared them with
    assert app_module._dispatch_kind(_gw(vpp_active=True, remote_force=rf, cloud_vpp=True,
                                         cloud_ts=__import__("time").time()))[0] == "remote_force"
    # no programme 9 now: a stale answer is not a force
    assert app_module._dispatch_kind(_gw(vpp_active=False, remote_force=rf))[0] is None
    assert app_module._dispatch_kind(_gw(vpp_active=True, remote_force=None))[0] == "remote"
    monkeypatch.setattr(bc, "holds_force", lambda *h: True)
    assert app_module._dispatch_kind(_gw(vpp_active=True, remote_force=rf))[0] == "force"


def test_the_roster_carries_the_path(monkeypatch):
    monkeypatch.setattr(bc, "holds_force", lambda *h: False)
    row = app_module._roster_entry(_gw(vpp_active=True, remote_force=dict(EXT_CHARGE, ts=1.0)))
    assert row["vpp_kind"] == "remote_force" and row["vpp"] is True
    assert row["remote_force"] == EXT_CHARGE


def test_the_pills():
    i = TOP.index('data-testid="remote-force-pill"')
    pill = TOP[TOP.rindex("<button", 0, i):TOP.index("</button>", i)]
    assert "$store.app.releaseRemoteForce()" in pill and "$store.app.remoteForceText" in pill
    assert "!$store.app.isRemoteForce" in TOP           # the VPP chip steps aside
    assert "['vpp', 'force', 'remote_force'].includes(g.vpp_kind)" in TOP


sync_api = pytest.importorskip("playwright.sync_api")


def _getter(src, name):
    m = re.search(r"\n    get " + name + r"\(\) \{.*?\n    \},", src, re.S)
    assert m, name
    return m.group(0).strip().rstrip(",")


def _method(src, name):
    m = re.search(r"\n    (?:async )?" + name + r"\([^)]*\) \{.*?\n    \},", src, re.S)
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


def _obj(rf, extra=""):
    return ("{ power: {vpp_kind: 'remote_force', remote_force: " + json.dumps(rf) + "},"
            " gwQuery: (p) => p + 'gateway=g1', "
            + ", ".join(_getter(APP_JS, n) for n in
                        ("isRemoteForce", "remoteForcePill", "remoteForceText"))
            + ", " + _method(APP_JS, "releaseRemoteForce") + extra + " }")


@pytest.mark.parametrize("rf,pill,text", [
    (EXT_CHARGE, "FORCE · Extensions",
     "Force Charge 5000 W, target 80% (Modbus extensions, registers 17022–17027), sent by another controller"),
    ({"kind": "sunspec", "mode": "discharge", "w": -2000, "target_soc_pct": None}, "FORCE · SunSpec",
     "Force Discharge 2000 W (Modbus SunSpec, Model 704 WSet), sent by another controller"),
])
def test_pill_and_text(page, rf, pill, text):
    got = page.evaluate("(() => { const o = " + _obj(rf) + "; return [o.isRemoteForce, o.remoteForcePill, o.remoteForceText]; })()")
    assert got == [True, pill, text]


@pytest.mark.parametrize("rf,backend", [(EXT_CHARGE, "17000"), ({"kind": "sunspec", "mode": "charge", "w": -1000}, "sunspec")])
def test_release_asks_first_and_sends_the_path(page, rf, backend):
    js = ("(async () => { const sent = []; let asked = '';"
          " window.fetch = async (u, o) => { sent.push(JSON.parse(o.body)); return {ok: true, json: async () => ({ok: true})}; };"
          " const o = " + _obj(rf, ", confirmDialog: async (t) => { asked = t; return true; }, toast: () => {}") + ";"
          " await o.releaseRemoteForce(); return [sent, asked]; })()")
    sent, asked = page.evaluate(js)
    assert sent == [{"slug": "battery_command", "value": "Release", "backend": backend}]
    assert "sent by another controller" in asked and "may send it again" in asked


def test_release_declined_sends_nothing(page):
    js = ("(async () => { const sent = [];"
          " window.fetch = async (u, o) => { sent.push(o.body); return {ok: true, json: async () => ({ok: true})}; };"
          " const o = " + _obj(EXT_CHARGE, ", confirmDialog: async () => false, toast: () => {}") + ";"
          " await o.releaseRemoteForce(); return sent.length; })()")
    assert page.evaluate(js) == 0


def test_the_run_status_row_says_force_too():
    block = APP_JS[APP_JS.index("get _runStatus()"):]
    block = block[:block.index("if (this.isForced)")]
    assert "if (this.isRemoteForce)" in block and "'FORCE — ' + this.remoteForceText" in block
