"""Owner 2026-12-04: Smart Energy Dispatch, listed in the aGate's mode_list, was missing
from Control → Operating mode while the Dashboard showed it. The library switches only
TOU / Self / Backup (scheduling_type 1/2/3), so Control shows SED read-only: its reserve
and the active tick, no switch.

The Dashboard showed SED but modeAlias() mapped every unknown name to 'self': tapping
SED asked to switch to Self-Consumption, and its reserve Set wrote the Self-Consumption
reserve. modeAlias() now returns null for a mode the bridge cannot set, and the Dashboard
disables both actions for it."""
import json
import pathlib
import re
import shutil
import subprocess

import pytest

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
CTL = (PKG / "templates/tabs/control.html").read_text()
DASH = (PKG / "templates/tabs/dashboard.html").read_text()
APP = (PKG / "static/js/app.js").read_text()
SED = "Smart Energy Dispatch"


def _mode_card():
    return CTL[CTL.index('id="control-mode"'):CTL.index('id="control-reserve"')]


def test_control_shows_sed_when_the_aGate_lists_it():
    card = _mode_card()
    assert f"hasMode('{SED}')" in card
    assert f"isActive('{SED}')" in card
    assert f"reserveFor('{SED}')" in card


def test_control_sed_switches_only_to_sed_and_only_when_the_cloud_can():
    """#1145 (owner 2026-12-09) replaced read-only with a switch through the FranklinWH
    Cloud API. Still never another mode: the only switch on the card is to 'sed', guarded
    by modeSwitchKey(), which is null without the cloud."""
    card = _mode_card()
    sed = card[card.index(f"<!-- {SED}"):]
    assert re.findall(r"setMode\('([a-z]+)'\)", sed) == ["sed"]
    assert "$store.app.modeSwitchKey('Smart Energy Dispatch') && $store.app.setMode('sed')" in sed
    assert "Energy Optimiser in the FranklinWH app" in sed


def test_dashboard_disables_switch_and_reserve_for_a_mode_the_bridge_cannot_set():
    assert "!$store.app.modeAlias(m.name)" in DASH
    assert DASH.count("!$store.app.modeAlias(m.name)") >= 2     # name button + Set


def _mode_alias_fn():
    i = APP.index("    modeAlias(name) {")
    return "const o = {" + APP[i:APP.index("\n    },", i) + 7] + "};"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_mode_alias_maps_only_the_three_settable_modes():
    script = _mode_alias_fn() + """
console.log(JSON.stringify(['Self-Consumption','Time-of-Use','Emergency Backup',
  'Smart Energy Dispatch','', null].map(n => o.modeAlias(n))));"""
    out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True,
                                    check=True).stdout)
    assert out == ["self", "tou", "backup", None, None, None]


def test_mode_alias_has_no_self_fallback():
    fn = _mode_alias_fn()
    assert not re.search(r"\n\s*return 'self';\s*\n\s*}", fn)


def test_reserve_soc_section_shows_the_sed_reserve():
    """Editable when the aGate lists Smart Energy Dispatch (#1111, owner 2026-12-06; it was
    read-only before), and still shown in the no-cloud, read-only view."""
    res = CTL[CTL.index('id="control-reserve"'):CTL.index('id="control-battery"')]
    assert res.count(f"reservePct('{SED}')") >= 3               # editable row + no-cloud view
    assert "alias:'sed'" in res                                  # a Save row for it
