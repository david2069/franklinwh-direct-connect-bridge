"""#919: with several alerts, OK stays grey until every "I understand" is ticked, including
ones scrolled out of view. Say how many are left next to OK, and take you to the first."""
import pathlib

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
JS = (PKG / "static/js/alerts.js").read_text()
HTML = (PKG / "templates/partials/alerts.html").read_text()


def test_the_count_left_is_worked_out():
    body = JS[JS.index("get leftToTick()"):JS.index("get leftToTick()") + 200]
    assert "this.pending.filter(a => !this.understood[a.id]).length" in body


def test_the_hint_shows_by_ok_and_goes_to_the_first():
    assert 'data-testid="alerts-left-to-tick"' in HTML
    assert "$store.alerts.showFirstUnticked()" in HTML
    assert "'alert-' + a.id" in HTML                       # each alert can be found
    body = JS[JS.index("showFirstUnticked()"):JS.index("showFirstUnticked()") + 400]
    assert "scrollIntoView" in body


def test_ok_still_needs_every_tick():
    assert ':disabled="!$store.alerts.allUnderstood' in HTML
