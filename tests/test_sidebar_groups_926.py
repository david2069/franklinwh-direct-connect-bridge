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
    assert "setActiveTab('systemview')" in body           # a page since #1084 (was the overlay)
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
    assert "setActiveTab('systemview')" in top                 # the top-bar button (a page, #1084)
    assert ">System view</span>" in SIDE                       # the sidebar's own entry
    assert "openTou()" in APP and "fwh-open-tou" in APP


def test_the_tooltip_never_shows_empty_beside_a_group_menu():
    side = (PKG / "templates/partials/sidebar.html").read_text()
    tip = side[side.index("<!-- Hover tooltip"):]
    assert "hoverGroup === ''" in tip and 'x-text="tipText"' in tip


def test_home_assistant_children_are_its_sub_tabs_and_the_dashboard_card():
    """Home Assistant opens into its sub-tabs, labelled as the page labels them, plus the
    Dashboard card (a card on Published by bridge)."""
    kids = _children("ha")
    assert kids == [("instances", "Instances"), ("entities", "Browse entities"),
                    ("published", "Published by bridge"), ("ha-dashboard-card", "Dashboard card")]
    html = (PKG / "templates/tabs/ha.html").read_text()
    tabs = re.findall(r"\['([a-z]+)','([^']+)'\]", html[:html.index("</template>")])
    assert kids[:3] == tabs                                   # same ids, same labels, same order
    assert 'id="ha-dashboard-card"' in html
    card = html[html.index('id="ha-dashboard-card"'):]
    assert card.index(">Dashboard card") < card.index("</div>")
    assert html.index("view === 'published'") < html.index('id="ha-dashboard-card"')


def test_home_assistant_children_open_their_place():
    body = APP[APP.index("openNavChild(group, c) {"):]
    body = body[:body.index("\n    },\n")]
    assert "group === 'ha'" in body and "fwh-open-ha" in body
    js = (PKG / "static/js/ha_tab.js").read_text()
    assert "addEventListener('fwh-open-ha'" in js and "$store.app.haView" in js
    active = APP[APP.index("navChildActive(group, c) {"):]
    assert "this.haView === c.id" in active[:active.index("\n    },\n")]


# ── #1036: Settings → Admin → Security as a sidebar group ─────────────────────────
SETTINGS = (PKG / "templates/tabs/settings.html").read_text()


def _security_children():
    block = APP[APP.index("navSecurity: ["):]
    block = block[:block.index("],")]
    return re.findall(r"id: '([^']+)', label: '([^']+)'", block)


def _card_title(card_id):
    """The heading of the card with this id: its first ``text-sm`` title line."""
    i = SETTINGS.index(f'id="{card_id}"')
    m = re.search(r'<div class="text-sm" style="color:var\(--text-primary\)">([^<]+)</div>', SETTINGS[i:])
    return m.group(1)


def test_security_group_lists_the_sections_cards_by_their_headings():
    kids = _security_children()
    assert kids == [("settings-accounts", "Accounts"), ("settings-roles", "Custom roles"),
                    ("settings-tokens", "API tokens"), ("settings-trusted-networks", "Trusted networks"),
                    ("settings-https", "HTTPS port")]
    admin = SETTINGS[SETTINGS.index('id="settings-security"'):SETTINGS.index("Storage &amp; Admin")]
    for cid, label in kids:
        assert f'id="{cid}"' in admin, cid                 # each card is in Admin's Security section
        assert _card_title(cid) == label, cid              # named as the card names itself
    # in the page's order
    assert [admin.index(f'id="{c}"') for c, _ in kids] == sorted(admin.index(f'id="{c}"') for c, _ in kids)


def test_settings_children_stay_its_sub_tabs():
    """Security nests under Admin; Settings' own list is still exactly its sub-tabs."""
    assert ("admin", "Admin") in _children("settings")
    block = APP[APP.index("navChildren: {"):]
    assert "navSecurity" not in block[:block.index("\n    },\n")]


def test_security_entries_show_as_their_cards_do():
    body = APP[APP.index("navSecurityKids() {"):]
    body = body[:body.index("\n    },\n")]
    assert "settings-roles" in body and "securityRolesOn" in body      # Custom roles only where shown
    assert "this.me.role === 'admin'" in body                          # admin-only cards
    sett = (PKG / "static/js/settings_tab.js").read_text()
    assert "Alpine.store('app').securityRolesOn" in sett


def test_security_entries_open_admin_at_their_card():
    body = APP[APP.index("openSecurityCard(c) {"):]
    body = body[:body.index("\n    },\n")]
    assert "setActiveTab('settings')" in body and "fwh-open-settings" in body
    assert "sub: 'admin'" in body and "card: c.id" in body
    # the Settings tab already scrolls to detail.card
    assert "document.getElementById($event.detail.card)" in SETTINGS[:SETTINGS.index("<!-- Settings sub-tabs")]


def test_sidebar_nests_security_under_admin_expanded_and_collapsed():
    assert 'data-testid="nav-security-toggle"' in SIDE
    assert "toggleNavGroup('settings/security')" in SIDE
    assert SIDE.count("navSecurityKids()") >= 2                       # expanded list and the flyout
    assert "'nav-settings-security-' + s.id" in SIDE
    assert SIDE.count("openSecurityCard(") >= 2
    flyout = SIDE[SIDE.index('data-testid="nav-flyout"'):]
    assert "navSecurityKids()" in flyout[:flyout.index("</div>\n\n")]
