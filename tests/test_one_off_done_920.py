"""#920: a one-off whose date has passed shows Done, not On, in every view; its enable
state is left alone."""
import pathlib

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
JS = (PKG / "static/js/scheduler_tab.js").read_text()
HTML = (PKG / "templates/tabs/scheduler.html").read_text()


def test_done_is_worked_out_from_the_schedule():
    body = JS[JS.index("isDone(s) {"):JS.index("isDone(s) {") + 500]
    for part in ("s.enabled", "s.next_fire", "s.active_now", "s.end_date"):
        assert part in body, part


def test_the_badge_and_next_say_done():
    assert "isDone(s) ? 'Done' : (s.enabled ? 'On' : 'Off')" in HTML
    nf = JS[JS.index("nextFireLabel(s) {"):JS.index("nextFireLabel(s) {") + 200]
    assert "if (this.isDone(s)) return 'done';" in nf


def test_enabling_is_not_touched():
    body = JS[JS.index("isDone(s) {"):JS.index("isDone(s) {") + 500]
    assert "enabled =" not in body and "toggle(" not in body
