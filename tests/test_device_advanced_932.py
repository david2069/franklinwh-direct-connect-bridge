"""#932 (owner 2026-12-02): the Device tab is an advanced tool, shown only with Advanced
tools on (off by default); its Readings open expanded; the Advanced tools and Show raw
keys / cmdTypes switches live in Settings → Admin (same settings, same storage)."""
import pathlib
import re

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
APP = (PKG / "static/js/app.js").read_text()
DEV = (PKG / "static/js/device_tab.js").read_text()
SET = (PKG / "templates/tabs/settings.html").read_text()


def _sub(name):
    """Every block of settings.html shown on one sub-tab, joined."""
    out, i = [], 0
    tag = f"x-show=\"sub==='{name}'\""
    while (i := SET.find(tag, i)) != -1:
        j = SET.find("x-show=\"sub==='", i + len(tag))
        out.append(SET[i:j if j != -1 else len(SET)]); i += len(tag)
    return "\n".join(out)


def test_device_is_only_in_the_nav_with_advanced_tools():
    nav = APP[APP.index("get navAvailable()"):APP.index("get navPermitted()")]
    assert "'device'" in nav and "this.advancedTools" in nav


def test_a_remembered_device_tab_falls_back_when_advanced_tools_is_off():
    body = APP[APP.index("    setAdvancedTools(on) {"):APP.index("    _loadAdvancedTools() {")]
    assert "activeTab === 'device'" in body and "setActiveTab('dashboard')" in body
    load = APP[APP.index("    _loadAdvancedTools() {"):APP.index("\n    },", APP.index("    _loadAdvancedTools() {"))]
    assert "activeTab === 'device'" in load


def test_readings_open_expanded():
    init = DEV[DEV.index("navCollapsed:"):DEV.index("\n", DEV.index("navCollapsed:"))]
    assert "{}" in init
    assert re.search(r"expandAllNav\(\)", DEV)
    assert "this.expandAllNav()" in DEV                    # set on every entry to the tab


def test_the_two_switches_are_in_admin_not_general():
    admin, general = _sub("admin"), _sub("general")
    for marker in ("$store.app.toggleRawKeys()", "$store.app.setAdvancedTools("):
        assert marker in admin, marker
        assert marker not in general, marker
