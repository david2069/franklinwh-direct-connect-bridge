"""#1076 (owner, 2026-12-06): Reboot gateway closed on OK and showed only a toast; the
dialog should stay open until the aGate is back (*"The reboot dialog should stay online
and wait for the aGate to be ping'ble"*).

Now rebootGateway() uses trackCommand() like Off-grid (#288): the dialog stays, shows the
aGate going offline and coming back, and finishes only when both were seen. A link that
drops as the restart begins (HTTP 502 from /api/reboot) counts as sent, not as refused.
Try again never re-sends a reboot; the limit is 10 min and says "Not back".
"""
import re
from pathlib import Path

APP = (Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
       / "static" / "js" / "app.js").read_text()


def _reboot_fn() -> str:
    i = APP.index("    async rebootGateway() {")
    return APP[i:APP.index("\n    },\n", i)]


def test_reboot_uses_the_tracked_dialog_not_a_toast():
    fn = _reboot_fn()
    assert "this.trackCommand(" in fn
    assert "this.toast(" not in fn


def test_done_only_after_offline_then_back():
    fn = _reboot_fn()
    assert re.search(r"summary\.ok === false\) wentDown = true", fn)
    assert "wentDown && this.summary.ok === true" in fn


def test_a_dropped_link_counts_as_sent():
    fn = _reboot_fn()
    assert "r.status === 502" in fn and "new Response(" in fn


def test_try_again_never_resends_a_reboot_and_the_limit_is_10_min():
    fn = _reboot_fn()
    assert "retry: false" in fn
    assert "limitS: 600" in fn
    assert "timeoutText:" in fn and "Not back after 10 min" in fn
    # trackCommand honours both options
    tc = APP[APP.index("    async trackCommand("):APP.index("    closeCmdProgress()")]
    assert "retry === false ? null : args" in tc
    assert "timeoutText ||" in tc


def test_no_try_again_button_when_there_is_nothing_to_retry():
    html = (Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
            / "templates" / "index.html").read_text()
    i = html.index('data-role="try-again"')
    assert "$store.app.cmdProgress.retry" in html[html.rfind("<button", 0, i):i]
