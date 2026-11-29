"""#848: the Generator tab follows the accessory rules (owner 2026-11-27).

1. The bridge never installs or uninstalls an accessory: no Enable/Disable generator,
   no ``PUT /api/generator/enable`` (genEn stays in the library, not exposed; PR #54).
2. Installed / not installed / not reported, from genEn; fields whose meaning is not
   established are labelled raw; mode 1/2 named as in the app (Auto Schedule / Manual).
3. Edits only while the generator is installed (``editable`` = genEn 1; unchanged).
4. V2L installed is said to be why the generator is unavailable.
Guidance: contact FranklinWH Support or your authorised installer.
"""
from pathlib import Path

from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import client, generator, state
from franklinwh_direct_connect_bridge.app import create_app

PKG = Path(generator.__file__).parent
HTML = (PKG / "templates" / "tabs" / "generator.html").read_text()
JS = (PKG / "static" / "js" / "generator_tab.js").read_text()


def test_no_install_or_uninstall_route_or_client_call():
    state.reset_gateways()
    state.register_gateway("gw1", "10.0.0.9", "A")
    r = TestClient(create_app()).put("/api/generator/enable?gateway=gw1", json={"enabled": True})
    assert r.status_code in (404, 405)
    assert not hasattr(client, "set_generator_enabled")
    state.reset_gateways()


def test_the_tab_has_no_enable_or_disable_buttons():
    assert "setEnabled" not in HTML and "setEnabled" not in JS
    assert "Enable generator" not in HTML and "Disable generator" not in HTML
    assert "api/generator/enable" not in JS


def test_installed_not_installed_not_reported():
    assert generator.build({"genEn": 1})["install_state"] == "installed"
    assert generator.build({"genEn": 0})["install_state"] == "not_installed"
    assert generator.build({})["install_state"] == "not_reported"


def test_v2l_from_the_same_block():
    assert generator.build({"genEn": 0, "v2LModeEnable": 1})["v2l_installed"] is True
    assert generator.build({"genEn": 0, "v2LModeEnable": 0})["v2l_installed"] is False
    assert generator.build({"genEn": 0})["v2l_installed"] is None


def test_mode_named_as_in_the_app_with_the_raw_value():
    assert generator.build({"mode": 1})["mode_label"] == "Auto Schedule"
    assert generator.build({"mode": 2})["mode_label"] == "Manual"
    assert generator.build({"mode": 7})["mode_label"] is None


def test_the_tab_labels_raw_fields_and_gives_the_guidance():
    assert "FranklinWH Support or your authorised installer" in HTML
    assert "V2L is installed, so the generator is unavailable" in HTML
    for label in ("State (raw)", "Output (raw)", "Rated (raw)"):
        assert label in HTML, label
    assert "data.mode_label" in HTML
