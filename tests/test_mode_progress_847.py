"""#847 (mode first, #258): switching the operating mode from the top bar, Control or
the Dashboard keeps the dialog open until the aGate reports the new mode, refuses it or
the time limit passes. The dialog shows the elapsed time against the maximum, and after a
refusal or a timeout offers Try again, which the user presses (no automatic re-send).
"""
from pathlib import Path

PKG = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
APP = (PKG / "static" / "js" / "app.js").read_text()
HTML = (PKG / "templates" / "index.html").read_text()


def _body(sig, end="\n    },\n"):
    i = APP.index(sig)
    return APP[i:APP.index(end, i)]


def test_mode_switch_is_tracked_to_a_read_back():
    body = _body("async setMode(alias) {")
    assert "this.trackCommand({" in body
    assert "confirmed: () => this.activeMode === label" in body


def test_mode_switch_result_is_in_the_dialog_not_a_toast():
    assert "this.toast(" not in _body("async setMode(alias) {")


def test_the_dialog_shows_elapsed_of_the_maximum():
    assert "cmdProgress.limit" in HTML
    assert "' s of max '" in HTML


def test_try_again_after_a_failure_resends_only_on_the_users_press():
    track = _body("async trackCommand(", "closeCmdProgress()")
    assert "retry:" in track                       # kept for the button, never called here
    assert "p.retry()" not in track and "this.cmdProgress.retry()" not in track
    assert 'data-role="try-again"' in HTML
    assert "$store.app.retryCommand()" in HTML
    retry = _body("retryCommand() {")
    assert "trackCommand(" in retry
