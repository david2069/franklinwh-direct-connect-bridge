"""#928 (owner 2026-12-02): Control re-organised. Operating mode first with Reserve SoC
inside it, then Battery control (compact: one row each for power, duration and target
SoC), the Gateway card only with Advanced tools, and Off-grid last. The Modbus client
(this bridge) settings move to Settings → Integrations; Battery control links there."""
import pathlib
import re

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
CTL = (PKG / "templates/tabs/control.html").read_text()
SET = (PKG / "templates/tabs/settings.html").read_text()
APP = (PKG / "static/js/app.js").read_text()


def _card(cid):
    i = CTL.index(f'id="{cid}"')
    return CTL[CTL.rindex("<div", 0, i):]


def test_the_order_is_mode_battery_gateway_offgrid():
    pos = [CTL.index(f'id="{c}"') for c in ("control-mode", "control-reserve", "control-battery",
                                             "control-gateway", "control-offgrid")]
    assert pos == sorted(pos)


def test_reserve_soc_sits_inside_the_operating_mode_card():
    mode = CTL[CTL.index('id="control-mode"'):CTL.index('id="control-battery"')]
    assert 'id="control-reserve"' in mode and "Reserve SoC" in mode
    assert mode.count('class="card"') == 1          # the mode card only; Reserve is a section of it


def test_battery_control_is_compact():
    batt = CTL[CTL.index('id="control-battery"'):CTL.index('id="control-gateway"')]
    for row in ("ctl-row-power", "ctl-row-duration", "ctl-row-soc"):
        assert f'data-testid="{row}"' in batt, row


def test_the_modbus_client_card_moved_to_integrations():
    assert "Modbus client (this bridge)" not in CTL
    card = SET.index('id="settings-modbus-client"')
    stack = []                                        # the divs open at the card
    for m in re.finditer(r"<div\b[^>]*>|</div>", SET[:card]):
        stack.pop() if m.group(0) == "</div>" else stack.append(m.group(0))
    subs = [t for t in stack if "x-show=\"sub==='" in t]
    assert subs and "sub==='integrations'" in subs[-1], subs[-1:]
    assert "loadModbus()" in SET
    batt = CTL[CTL.index('id="control-battery"'):CTL.index('id="control-gateway"')]
    assert 'data-testid="ctl-modbus-setup"' in batt and "integrations" in batt


def test_the_gateway_card_needs_advanced_tools():
    head = CTL[CTL.rindex("<div", 0, CTL.index('id="control-gateway"')):CTL.index('id="control-gateway"') + 200]
    assert "$store.app.advancedTools" in head


def test_the_sidebar_children_follow_the_cards():
    block = APP[APP.index("navChildren: {"):]
    row = re.search(r"\bcontrol: \[(.*?)\],\s*\n", block, re.S).group(1)
    assert re.findall(r"id: '([^']+)'", row) == ["control-mode", "control-reserve", "control-battery",
                                                 "control-gateway", "control-offgrid"]
    kids = APP[APP.index("navGroupKids(key) {"):APP.index("navGroupOpen(key)")]
    assert "control-gateway" in kids and "advancedTools" in kids
