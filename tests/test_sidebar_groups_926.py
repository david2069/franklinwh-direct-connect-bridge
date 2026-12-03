"""#926 (owner 2026-12-02): the sidebar's Settings, Scheduler and Control open into their
parts, so each is one click away; Dashboard holds System view, and Settings → General
chooses the start page (Dashboard or System view)."""
import pathlib
import re

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
APP = (PKG / "static/js/app.js").read_text()
SIDE = (PKG / "templates/partials/sidebar.html").read_text()


def _children(group):
    block = APP[APP.index("navChildren: {"):]
    block = block[:block.index("\n    },\n")]
    row = re.search(rf"\b{group}: \[(.*?)\],?\s*(?:\n|$)", block, re.S)
    assert row, group
    return re.findall(r"id: '([^']+)', label: '([^']+)'", row.group(1))


def test_settings_children_are_its_sub_tabs_in_order():
    js = (PKG / "static/js/settings_tab.js").read_text()
    subs = re.findall(r"\{ key: '([^']+)', label: '([^']+)' \}", js[js.index("subTabs: ["):js.index("],", js.index("subTabs: ["))])
    assert _children("settings") == subs


def test_scheduler_and_control_and_dashboard_children():
    assert _children("scheduler") == [("schedules", "Schedules"), ("timeline", "Timeline"),
                                      ("history", "History"), ("tou", "FranklinWH TOU")]
    assert _children("control") == [("control-mode", "Operating mode"), ("control-reserve", "Reserve SoC"),
                                    ("control-battery", "Battery Control"), ("control-gateway", "Gateway"),
                                    ("control-offgrid", "Off-grid")]      # #928's order
    assert _children("dashboard") == [("systemview", "System view")]
    ctl = (PKG / "templates/tabs/control.html").read_text()
    for sid in ("control-mode", "control-reserve", "control-battery", "control-gateway", "control-offgrid"):
        assert f'id="{sid}"' in ctl, sid


def test_groups_open_close_and_are_remembered():
    assert "toggleNavGroup(" in SIDE and 'data-testid="nav-group-toggle"' in SIDE
    assert "fwh-nav-open" in APP and "localStorage.setItem('fwh-nav-open'" in APP
    body = APP[APP.index("    setActiveTab(name) {"):]
    body = body[:body.index("\n    },\n")]
    assert "_openNavGroup(name)" in body                     # the current group opens itself


def test_each_child_opens_its_place():
    body = APP[APP.index("openNavChild(group, c) {"):]
    body = body[:body.index("\n    },\n")]
    assert "FWHSystemView.open()" in body
    assert "fwh-open-settings" in body and "fwh-open-scheduler" in body and "scrollIntoView" in body
    sched = (PKG / "static/js/scheduler_tab.js").read_text()
    assert "fwh-open-scheduler" in sched
    sett = (PKG / "static/js/settings_tab.js").read_text()
    assert "settingsSub" in sett


def test_a_collapsed_sidebar_shows_the_children_on_hover():
    assert 'data-testid="nav-flyout"' in SIDE and "hoverGroup" in SIDE


def test_start_page_is_one_preference_with_the_overlays_own():
    """System view's overlay already has "Start on System view"; Settings sets the same key."""
    html = (PKG / "templates/tabs/settings.html").read_text()
    assert 'data-testid="start-page"' in html and "setStartPage(" in html
    assert "fwh-system-view:start" in APP


def test_nothing_was_removed():
    top = (PKG / "templates/partials/topbar.html").read_text()
    assert "FWHSystemView.open()" in top                       # the top-bar button
    assert ">System view</span>" in SIDE                       # the sidebar's own entry
    assert "openTou()" in APP and "fwh-open-tou" in APP


def test_the_tooltip_never_shows_empty_beside_a_group_menu():
    side = (PKG / "templates/partials/sidebar.html").read_text()
    tip = side[side.index("<!-- Hover tooltip"):]
    assert "hoverGroup === ''" in tip and 'x-text="tipText"' in tip
