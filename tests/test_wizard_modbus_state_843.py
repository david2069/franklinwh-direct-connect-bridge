"""#843 (owner 2026-11-26): the wizard's Modbus step showed the client's state as an On/Off
button, so reading it changed it. The state is now words, with a separate Turn on / Turn
off, and the aGate's Modbus TCP Server state is shown from its own SunSpec Modbus setting
(1205 sunsMdEn, a Direct Connect read that never opens :502), or "Unknown until Test"."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src/franklinwh_direct_connect_bridge"
HTML = (ROOT / "templates/partials/setup_wizard.html").read_text()
JS = (ROOT / "static/js/setup_wizard.js").read_text()


def _step():
    i = HTML.index("step === 'modbus'")
    return HTML[i:HTML.index("</template>", i)]


def test_the_state_is_words_and_the_switch_is_its_own_button():
    s = _step()
    for button in re.findall(r"<button.*?</button>", s, re.S):
        assert "'On' : 'Off'" not in button          # no button that is also the state
    assert 'data-testid="wizard-modbus-client-state"' in s
    assert "mb.enabled ? 'Turn off' : 'Turn on'" in s


def test_the_agate_server_state_comes_from_der_comms_never_from_502():
    s = _step()
    assert 'data-testid="wizard-modbus-server-state"' in s and "Unknown until Test" in s
    load = JS[JS.index("async loadModbus()"):JS.index("async saveModbus(")]
    assert "api/der-comms" in load and "sunsMdEn" in load
    assert "api/modbus/test" not in load
