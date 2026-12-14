"""#1209: Control → Registers. The registers one dispatch path uses, read on request.

The controller is a fake that serves the raw registers read on the reference aGate
(V12R02B65D00) during the #1167 hardware test, 2026-12-14, and decodes them with the
library's own decoder. It proves what the bridge shows for given registers; it is not
evidence of what the registers mean."""
import json
import re
from pathlib import Path

import pytest

from franklinwh_direct_connect_bridge import battery_control as bc

PKG = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
CTL = (PKG / "templates" / "tabs" / "control.html").read_text()
BC_JS = (PKG / "static" / "js" / "battery_control.js").read_text()

# 13:18:44 AEDT, a 17000 Force Discharge 2000 W with a 120 s device timeout.
DISCHARGING = {17010: [1999, 2379, 529, 557, 2], 17022: [1, 2, 2000, 0, 120, 100], 15016: [6],
               15502: [874, 874, 0, 0]}
AT_REST = {17010: [65024, 2374, 532, 554, 1], 17022: [0, 0, 0, 65535, 65535, 200], 15016: [2],
           15502: [0, 0, 0, 0]}


class _Pt:
    def __init__(self, v):
        self.value = v


class _M704:
    def __init__(self, vals):
        for k, v in vals.items():
            setattr(self, k, _Pt(v))

    def read(self):
        pass


class _Ctl:
    from franklinwh_modbus.controller import FranklinWHController as _L
    DISP_MODES = _L.DISP_MODES
    DISP_BATTERY_STATES = _L.DISP_BATTERY_STATES

    def __init__(self, regs=None, m704=None, fail=None):
        self.regs = regs or AT_REST
        self.m704 = m704 or {"WSetEna": 0, "WSetMod": 0, "WSet": 0, "WSetPct": 0,
                             "WSetRvrtRem": None}
        self.fail, self.reads, self.writes = fail, [], []

    def read_registers(self, addr, count, table="holding"):
        if self.fail:
            raise self.fail
        self.reads.append((addr, count))
        return list(self.regs[addr][:count])

    def read_battery_dispatch_status(self):
        from franklinwh_modbus.controller import FranklinWHController
        r = {17010 + i: v for i, v in enumerate(self.regs[17010])}
        r.update({17022 + i: v for i, v in enumerate(self.regs[17022])})
        return FranklinWHController._dispatch_from_regs(self, r)

    def read_control_status(self):
        m = self.m704
        return {"wset_enabled": m["WSetEna"], "wset_mode": m["WSetMod"],
                "wset_watts": m["WSet"], "wset_pct": m["WSetPct"],
                "wset_revert_remain_s": m["WSetRvrtRem"]}

    def get_model(self, mid):
        assert mid == 704
        return _M704(self.m704)

    def __getattr__(self, name):            # any write the bridge might try is recorded
        if name.startswith(("write", "send", "set_", "reset", "cancel")):
            return lambda *a, **k: self.writes.append(name)
        raise AttributeError(name)


@pytest.fixture
def wire(monkeypatch):
    box = {"ctl": _Ctl(), "closed": 0, "connects": 0}

    def _connect(h):
        box["connects"] += 1
        return box["ctl"], None

    def _close(c):
        box["closed"] += 1
    monkeypatch.setattr(bc, "_not_configured", lambda h: "")
    monkeypatch.setattr(bc, "_connect", _connect)
    monkeypatch.setattr(bc, "_close", _close)
    return box


def _rows(out):
    return {r["addr"]: (r["name"], r["raw"], r["value"]) for r in out["rows"]}


def test_extensions_during_a_dispatch(wire):
    wire["ctl"] = _Ctl(regs=DISCHARGING)
    out = bc.register_view("h", "17000")
    assert out["ok"] and out["backend"] == "17000" and out["read_at"]
    assert _rows(out) == {
        "17022": ("Dispatch enable", 1, "On"),
        "17023": ("Dispatch mode", 2, "Discharge"),
        "17024": ("Dispatch power", 2000, "2000 W"),
        "17025-17026": ("Device timeout", [0, 120], "120 s"),
        "17027": ("Target SoC", 100, "10%"),
        "17010": ("Battery power", 1999, "1999 W"),
        "17013": ("Battery SoC", 557, "55.7%"),
        "17014": ("Battery state", 2, "Discharging"),
        "15016": ("Operating status", 6, "Dispatch (inferred)"),
        "15502": ("Solar power (total)", 874, "874 W"),
        "15503": ("Solar power (proximal)", 874, "874 W"),
    }
    assert wire["closed"] == 1 and wire["ctl"].writes == []


def test_extensions_at_rest(wire):
    rows = _rows(bc.register_view("h", "17000"))
    assert rows["17022"][2] == "Off"
    assert rows["17025-17026"] == ("Device timeout", [65535, 65535], "At rest")
    assert rows["17027"][2] == "20%"
    assert rows["17010"][2] == "-512 W"
    assert rows["17014"][2] == "Charging"
    assert rows["15016"][2] == "Normal"


def test_an_unknown_status_is_shown_as_unknown(wire):
    wire["ctl"] = _Ctl(regs={**AT_REST, 15016: [9]})
    assert _rows(bc.register_view("h", "17000"))["15016"][2] == "Unknown (9)"


def test_sunspec_reads_model_704(wire):
    wire["ctl"] = _Ctl(m704={"WSetEna": 1, "WSetMod": 1, "WSet": -2000, "WSetPct": 0,
                             "WSetRvrtRem": 95})
    out = bc.register_view("h", "sunspec")
    assert out["ok"] and out["backend"] == "sunspec"
    assert _rows(out) == {
        "M704 WSetEna": ("Setpoint enable", 1, "On"),
        "M704 WSetMod": ("Setpoint mode", 1, "Watts"),
        "M704 WSet": ("Power setpoint", -2000, "-2000 W"),
        "M704 WSetPct": ("Power setpoint %", 0, "0%"),
        "M704 WSetRvrtRem": ("Revert time left", 95, "95 s"),
        "15502": ("Solar power (total)", 0, "0 W"),
    }
    assert wire["ctl"].reads == [(15502, 4)]   # no 17000 reads on the SunSpec path


@pytest.mark.parametrize("pv,want", [
    ([0, 0, 0, 0], {"15502": "0 W"}),                       # total always shown
    ([3100, 1200, 1900, 0], {"15502": "3100 W", "15503": "1200 W", "15504": "1900 W"}),
    ([500, 0, 0, 500], {"15502": "500 W", "15505": "500 W"}),
])
def test_solar_shows_the_total_and_any_input_that_is_not_zero(wire, pv, want):
    wire["ctl"] = _Ctl(regs={**AT_REST, 15502: pv})
    rows = _rows(bc.register_view("h", "17000"))
    assert {a: v for a, (n, r, v) in rows.items() if a.startswith("155")} == want


def test_an_unread_solar_block_does_not_hide_the_rest(wire, monkeypatch):
    c = _Ctl()
    orig = c.read_registers

    def _rr(addr, count, table="holding"):
        if addr == 15502:
            raise ConnectionError("illegal address")
        return orig(addr, count)
    c.read_registers = _rr
    wire["ctl"] = c
    out = bc.register_view("h", "sunspec")
    assert out["ok"] and _rows(out)["15502"] == ("Solar power (total)", None, "Not read")


def test_sunspec_at_rest(wire):
    rows = _rows(bc.register_view("h", "sunspec"))
    assert rows["M704 WSetEna"][2] == "Off" and rows["M704 WSetMod"][2] == "% of WMax"
    assert rows["M704 WSetRvrtRem"][2] == "Not set"


def test_nothing_to_reach_never_connects(wire, monkeypatch):
    monkeypatch.setattr(bc, "_not_configured", lambda h: "the Modbus client (this bridge) is off")
    out = bc.register_view("h", "17000")
    assert out == {"ok": False, "backend": "17000",
                   "reason": "the Modbus client (this bridge) is off"}
    assert wire["connects"] == 0


def test_a_paused_or_unreachable_client_says_why(wire, monkeypatch):
    def _boom(h):
        raise bc.PausedError("Modbus client (this bridge) paused until 14:00")
    monkeypatch.setattr(bc, "_connect", _boom)
    out = bc.register_view("h", "sunspec")
    assert out["ok"] is False and "paused until 14:00" in out["reason"]


def test_a_failed_read_still_closes_the_connection(wire):
    wire["ctl"] = _Ctl(fail=ConnectionError("no reply"))
    out = bc.register_view("h", "17000")
    assert out["ok"] is False and wire["closed"] == 1


def test_an_unknown_backend_is_refused(wire):
    with pytest.raises(ValueError):
        bc.register_view("h", "m999")
    assert wire["connects"] == 0


# ── API ────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def api(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from franklinwh_direct_connect_bridge import app as app_module, config, environment, db, state
    from franklinwh_direct_connect_bridge.db import MetricsStore
    store = MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(environment, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "_settings", None)
    monkeypatch.setattr(db, "get_store", lambda s: store)
    seen = []

    def _view(host, backend="sunspec"):
        seen.append((host, backend))
        return {"ok": True, "backend": backend, "read_at": 1.0, "rows": []}
    monkeypatch.setattr(bc, "register_view", _view)
    gw = state.GatewayState(id="gw-x", label="Home", configured_host="testhost",
                            active_host="testhost")
    monkeypatch.setitem(state._gateways, "gw-x", gw)
    yield TestClient(app_module.create_app()), seen
    config._settings = None


def test_the_api_reads_the_asked_path_of_the_gateway_on_screen(api):
    client, seen = api
    r = client.get("/api/battery/registers?backend=17000&gateway=gw-x")
    assert r.status_code == 200 and r.json()["backend"] == "17000"
    assert seen == [("testhost", "17000")]
    assert client.get("/api/battery/registers?gateway=gw-x").json()["backend"] == "sunspec"


def test_the_api_rejects_an_unknown_backend(api):
    client, seen = api
    assert client.get("/api/battery/registers?backend=x&gateway=gw-x").status_code == 422
    assert seen == []


# ── Page ───────────────────────────────────────────────────────────────────────────
def test_values_never_wrap_and_names_may():
    # a phone cut "Discharging" to "Dischargir" when the name could not wrap (owner, 2026-12-14)
    assert '<td class="whitespace-nowrap" x-text="row.value"></td>' in CTL
    assert '<td class="pr-3" style="font-family:inherit" x-text="row.name"></td>' in CTL


def test_the_card_has_a_registers_section_that_reads_on_open_and_refresh_only():
    assert 'data-testid="ctl-registers"' in CTL
    assert '@toggle="toggleRegisters($event.target.open)"' in CTL
    assert 'data-testid="ctl-registers-refresh"' in CTL and '@click="loadRegisters()"' in CTL
    # never polled: no timer anywhere in the card's script
    assert "setInterval" not in BC_JS and "setTimeout" not in BC_JS
    # a read that waits its turn on the aGate gives up with a reason (owner saw "Reading…")
    assert "fetchTimeout(\n          'api/battery/registers?backend='" in BC_JS and "45000" in BC_JS


sync_api = pytest.importorskip("playwright.sync_api")


def _method(src: str, name: str) -> str:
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


@pytest.mark.parametrize("sub,backend", [("sunspec", "sunspec"), ("ext", "17000")])
def test_the_section_reads_the_path_of_its_sub_tab(page, sub, backend):
    js = ("(async () => { const urls = [];"
          " window.fetch = async (u) => { urls.push(u); return {ok: true, json: async () =>"
          " ({ok: true, backend: '" + backend + "', read_at: 1, rows: [{addr: '17022'}]})}; };"
          " const o = {" + _method(BC_JS, "loadRegisters") + ", regsKey() { return 'k'; },"
          " get ext() { return this.$store.app.controlSub === 'ext'; },"
          " get backend() { return this.ext ? '17000' : 'sunspec'; },"
          " regs: null, regsError: '', regsLoading: false,"
          " $store: {app: {selectedGateway: 'g1', controlSub: " + json.dumps(sub) + ","
          " gwQuery: (p) => p + 'gateway=g1',"
          " fetchTimeout: (u, ms) => { window.__ms = ms; return window.fetch(u); }}}};"
          " await o.loadRegisters(); return {urls, rows: o.regs.rows.length, err: o.regsError,"
          " loading: o.regsLoading}; })()")
    got = page.evaluate(js)
    assert got == {"urls": [f"api/battery/registers?backend={backend}&gateway=g1"],
                   "rows": 1, "err": "", "loading": False}


def test_a_refused_read_shows_its_reason(page):
    js = ("(async () => {"
          " window.fetch = async () => ({ok: true, json: async () =>"
          " ({ok: false, reason: 'the Modbus client (this bridge) is off'})});"
          " const o = {" + _method(BC_JS, "loadRegisters") + ", regsKey() { return 'k'; }, backend: 'sunspec',"
          " regs: {rows: []}, regsError: '', regsLoading: false,"
          " $store: {app: {selectedGateway: 'g1', gwQuery: (p) => p + 'gateway=g1',"
          " fetchTimeout: (u, ms) => { window.__ms = ms; return window.fetch(u); }}}};"
          " await o.loadRegisters(); return [o.regs, o.regsError]; })()")
    assert page.evaluate(js) == [None, "the Modbus client (this bridge) is off"]


def test_the_poll_replacing_the_gateway_list_does_not_re_read(page):
    """0.5.90 re-read the registers about three times every 10 s while the section was open:
    controlSub is a getter over the gateway list, the poll replaces that list, and Alpine
    re-ran the sub-tab watcher each time. Real Alpine, the real card script."""
    alpine = (PKG / "static" / "js" / "alpinejs-3.14.1.min.js").read_text()
    html = ("<!doctype html><html><body><div id='c' x-data='batteryControl()'></div>"
            "<script>window.__reads = []; window.fetch = async (u) => { window.__reads.push(String(u));"
            " return {ok: true, json: async () => (String(u).includes('registers')"
            " ? {ok: true, backend: 'x', read_at: 1, rows: []} : {active: 'Not Active'})}; };"
            "</script><script>" + BC_JS + "</script><script>"
            "document.addEventListener('alpine:init', () => { Alpine.store('app', {"
            " selectedGateway: 'g1', gateways: [{id: 'g1', ext_dispatch: true}], controlView: 'ext',"
            " batteryActive: 'Not Active', batteryBackend: null, summary: {writes_enabled: true},"
            " get controlSub() { return this.gateways.some(g => g.ext_dispatch) ? this.controlView : 'mode'; },"
            " gwQuery: (p) => p + 'gateway=' + 'g1',"
            " fetchTimeout: (u) => window.fetch(u), toast: () => {}, capState: () => ({ok: true}) }); });"
            "</script><script>" + alpine + "</script></body></html>")
    page.set_content(html)
    page.wait_for_timeout(300)
    page.evaluate("Alpine.$data(document.getElementById('c')).toggleRegisters(true)")
    page.wait_for_timeout(200)
    for _ in range(3):                      # three 10 s polls: a new list, same gateway
        page.evaluate("Alpine.store('app').gateways = [{id: 'g1', ext_dispatch: true}]")
        page.wait_for_timeout(100)
    reads = [u for u in page.evaluate("window.__reads") if "registers" in u]
    assert reads == ["api/battery/registers?backend=17000&gateway=g1"]
    # a real change of path still re-reads
    page.evaluate("Alpine.store('app').controlView = 'sunspec'")
    page.wait_for_timeout(200)
    reads = [u for u in page.evaluate("window.__reads") if "registers" in u]
    assert reads[-1] == "api/battery/registers?backend=sunspec&gateway=g1" and len(reads) == 2
