"""Owner, 2026-12-14: the FORCE pill names the path a force runs on (Modbus SunSpec, Model 704
WSet, or Modbus extensions, registers 17022-17027) and releases it; and Battery Control
follows a force that ends without it (the owner's phone kept "Force Charge (Modbus
extensions)" after the notification said it had ended)."""
import json
import re
from pathlib import Path

import pytest

PKG = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
APP_JS = (PKG / "static" / "js" / "app.js").read_text()
BC_JS = (PKG / "static" / "js" / "battery_control.js").read_text()
TOP = (PKG / "templates" / "partials" / "topbar.html").read_text()


def _getter(src: str, name: str) -> str:
    m = re.search(r"\n    get " + name + r"\(\) \{.*?\n    \},", src, re.S)
    assert m, name
    return m.group(0).strip().rstrip(",")


def _method(src: str, name: str) -> str:
    m = re.search(r"\n    (?:async )?" + name + r"\([^)]*\) \{.*?\n    \},", src, re.S)
    assert m, name
    return m.group(0).strip().rstrip(",")


def test_the_pill_is_a_button_that_names_the_path_and_releases():
    i = TOP.index('data-testid="force-pill"')
    pill = TOP[TOP.rindex("<button", 0, i):TOP.index("</button>", i)]
    assert "$store.app.releaseBattery()" in pill
    assert "$store.app.batteryActiveText" in pill and "$store.app.batteryRegsText" in pill
    assert "' · Extensions'" in pill and "' · SunSpec'" in pill


def test_the_release_button_says_which_force_and_registers():
    assert "'Force active: ' + $store.app.batteryActiveText + ', ' + $store.app.batteryRegsText" in TOP


def test_the_card_follows_the_top_bars_poll():
    assert "this.$watch('$store.app.batteryActive', (v) => {" in BC_JS
    block = BC_JS[BC_JS.index("this.$watch('$store.app.batteryActive'"):]
    block = block[:block.index("});")]
    assert "this.active = v;" in block
    assert "this.activeBackend = v === 'Not Active' ? null : this.$store.app.batteryBackend;" in block
    assert "if (v === 'Not Active') this.command = 'Not Active';" in block


sync_api = pytest.importorskip("playwright.sync_api")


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


def _store(extra=""):
    return ("{ selectedGateway: 'g1', batteryActive: 'Not Active', batteryRemaining: null,"
            " batteryBackend: null, batteryHeld: [], gwQuery: (p) => p + 'gateway=g1', "
            + _getter(APP_JS, "batteryActiveText") + ", " + _getter(APP_JS, "batteryRegsText")
            + ", " + _method(APP_JS, "pollBattery") + ", " + _method(APP_JS, "releaseBattery")
            + extra + " }")


@pytest.mark.parametrize("answer,want", [
    ({"active": "Force Charge", "backend": "17000", "remaining_s": 500},
     ["Force Charge", "17000", "Force Charge (Modbus extensions)", "registers 17022–17027"]),
    ({"active": "Force Discharge", "backend": "sunspec"},
     ["Force Discharge", "sunspec", "Force Discharge (Modbus SunSpec)", "Model 704 WSet"]),
    ({"active": "Force Discharge"},                     # an older answer without the path
     ["Force Discharge", "sunspec", "Force Discharge (Modbus SunSpec)", "Model 704 WSet"]),
    ({"active": "Not Active", "backend": None},         # the force ended: no path left behind
     ["Not Active", None, "Not Active", "Model 704 WSet"]),
])
def test_the_poll_keeps_the_path(page, answer, want):
    js = ("(async () => { window.fetch = async () => ({json: async () => (" + json.dumps(answer)
          + ")}); const s = " + _store() + "; s.batteryBackend = '17000'; await s.pollBattery();"
          " return [s.batteryActive, s.batteryBackend, s.batteryActiveText, s.batteryRegsText]; })()")
    assert page.evaluate(js) == want


@pytest.mark.parametrize("backend", ["17000", "sunspec"])
def test_release_sends_the_path_and_names_it(page, backend):
    js = ("(async () => { const sent = []; let asked = '';"
          " window.fetch = async (u, o) => { if (o && o.body) sent.push(JSON.parse(o.body));"
          " return {ok: true, json: async () => ({ok: true, active: 'Not Active'})}; };"
          " const s = " + _store(", confirmDialog: async (t) => { asked = t; return true; },"
                                 " toast: () => {}") + ";"
          " s.batteryActive = 'Force Charge'; s.batteryBackend = " + json.dumps(backend) + ";"
          " await s.releaseBattery(); return [sent[0], asked, s.batteryBackend]; })()")
    sent, asked, after = page.evaluate(js)
    assert sent == {"slug": "battery_command", "value": "Release", "backend": backend}
    assert ("Force Charge (Modbus extensions)" if backend == "17000"
            else "Force Charge (Modbus SunSpec)") in asked
    assert after is None
