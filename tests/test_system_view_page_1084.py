"""#1084 (owner, 2026-12-06): System view is a page under Dashboard, not an overlay over the
UI; Full screen gives the overlay look (franklinwh-system-view 0.6.0 inline mode).

Before: the sidebar, top bar, More sheet, the Dashboard nav child and the setup wizard all
called FWHSystemView.open(), an overlay with the nav still live under it. Now every entry
opens the 'systemview' page; the package is mounted inline in #system-view-page and opened
or closed with that page. #system and "Start on System view" open the page.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
APP = (ROOT / "static" / "js" / "app.js").read_text()
INDEX = (ROOT / "templates" / "index.html").read_text()
ENTRY_FILES = {
    "sidebar": ROOT / "templates" / "partials" / "sidebar.html",
    "topbar": ROOT / "templates" / "partials" / "topbar.html",
    "bottom-nav": ROOT / "templates" / "partials" / "bottom-nav.html",
    "setup_wizard.js": ROOT / "static" / "js" / "setup_wizard.js",
    "app.js": ROOT / "static" / "js" / "app.js",
}


def test_no_entry_point_opens_the_overlay_any_more():
    for name, path in ENTRY_FILES.items():
        assert "FWHSystemView.open()" not in path.read_text(), name


def test_every_entry_point_opens_the_page():
    for name in ("sidebar", "topbar", "bottom-nav"):
        assert "setActiveTab('systemview')" in ENTRY_FILES[name].read_text(), name
    assert "setActiveTab('systemview')" in ENTRY_FILES["setup_wizard.js"].read_text()
    m = re.search(r"openNavChild\(group, c\) \{\n(.*?)\n", APP)
    assert m and "setActiveTab('systemview')" in m.group(1)


def test_the_package_is_mounted_inline_in_the_page():
    assert 'id="system-view-page"' in INDEX
    assert 'container: "#system-view-page"' in INDEX
    assert "$store.app.activeTab === 'systemview'" in INDEX


def test_open_and_close_follow_the_page():
    assert re.search(r"activeTab === .systemview. \? FWHSystemView\.open\(\) : FWHSystemView\.close\(\)", INDEX)


def test_hash_system_and_the_start_page_open_it():
    assert "tab === 'system'" in APP and "this.setActiveTab('systemview')" in APP
    assert re.search(r"startPage === 'systemview'\) this\.setActiveTab\('systemview'\)", APP)


def test_the_page_has_its_title_and_is_marked_under_dashboard():
    assert "if (this.activeTab === 'systemview') return 'System view';" in APP
    assert re.search(r"group === 'dashboard'\) return c\.id === 'systemview' && this\.activeTab === 'systemview'", APP)


def test_system_view_is_not_added_as_a_bar_tab():
    """No new bottom-bar tab: it stays under Dashboard (sidebar) and in More, as before."""
    block = APP[APP.index("tabTitles: {"):APP.index("},", APP.index("tabTitles: {"))]
    assert "systemview" not in block
