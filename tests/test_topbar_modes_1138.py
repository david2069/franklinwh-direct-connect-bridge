"""#1138 (owner, 2026-12-07): "Why does SED show in HA and on the Control page but not in
the top bar's mode drop-down?" The top bar's menu was a fixed three modes. It now lists
the aGate's own mode list in the app's order. Smart Energy Dispatch is listed but not
clickable (the bridge does not switch to it, #1015), with the Control page's words, and it
is marked when active. Before the first mode list it says so instead of inventing modes."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
APP = (ROOT / "static" / "js" / "app.js").read_text()
TOP = (ROOT / "templates" / "partials" / "topbar.html").read_text()
CONTROL = (ROOT / "templates" / "tabs" / "control.html").read_text()


def _src(start, end):
    i = APP.index(start)
    return APP[i:APP.index(end, i)].strip().rstrip(",")


@pytest.fixture(scope="module")
def page():
    pw = pytest.importorskip("playwright.sync_api")
    try:
        p = pw.sync_playwright().start()
        b = p.chromium.launch(channel="chrome", headless=True)
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no Chrome for Playwright here: {e}")
    pg = b.new_page()
    yield pg
    b.close()
    p.stop()


def _choices(page, modes, sed_refusal="no cloud"):
    """``sed_refusal``: the summary's ``sed_switch_refusal`` (#1145); None = the cloud can."""
    getter = _src("    get modeChoices() {", "    async setMode(alias) {")
    alias = _src("    modeAlias(name) {", "    get battery() {")
    js = ("([modes, why]) => { const o = { get modes() { return modes; }, "
          "summary: { sed_switch_refusal: why }, " + alias + ", " + getter
          + " }; return o.modeChoices; }")
    return page.evaluate(js, [modes, sed_refusal])


def _m(name, active=False):
    return {"name": name, "active": active, "reserved_soc": 10}


def test_an_emergency_backup_only_agate_offers_only_that(page):
    c = _choices(page, [_m("Emergency Backup", True)])
    assert [x["label"] for x in c] == ["Emergency Backup"]


def test_smart_energy_dispatch_is_listed_but_not_clickable(page):
    c = _choices(page, [_m("Time-of-Use"), _m("Self-Consumption", True), _m("Emergency Backup"),
                        _m("Smart Energy Dispatch")])
    assert [x["label"] for x in c] == ["Time-of-Use", "Self-Consumption", "Emergency Backup",
                                       "Smart Energy Dispatch"]
    sed = c[-1]
    assert sed["settable"] is False and sed["alias"] is None
    assert all(x["settable"] for x in c[:3])
    assert [x["alias"] for x in c[:3]] == ["tou", "self", "backup"]


def test_smart_energy_dispatch_is_marked_when_active(page):
    c = _choices(page, [_m("Self-Consumption"), _m("Smart Energy Dispatch", True)])
    assert [x["active"] for x in c] == [False, True]


def test_no_mode_list_yet_gives_no_invented_modes(page):
    assert _choices(page, []) == []


def test_the_menu_shows_the_app_only_note_and_the_empty_state():
    assert ':disabled="m.active || !m.settable"' in TOP
    assert "if (!m.active && m.settable) $store.app.setMode(m.alias)" in TOP
    assert 'data-testid="topbar-mode-app-only" x-text="m.whyNot"' in TOP
    assert "Waiting for the aGate's mode list." in TOP
    # the Control page says the same thing, from the same helper (#1145)
    assert "$store.app.modeWhyNot('Smart Energy Dispatch')" in CONTROL
