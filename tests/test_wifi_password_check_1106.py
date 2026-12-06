"""#1106: Choose a Wi-Fi network checks the password before Connect.

Owner, 2026-12-06: a 4-character password was sent and the dialog waited the full 3:00.
The rule is the library's (franklinwh-direct-connect-api 0.10.3 check_wifi_password,
citing IEEE Std 802.11-2020): 8-63 ASCII characters, or a 64-digit hex key. The dialog
disables Connect with the reason; the library refuses the same password before any
write, and that refusal is shown as the result, not as "the stored network changed".
"""
import re
import threading
import time
from pathlib import Path

import pytest

from franklinwh_direct_connect_bridge import troubleshoot

ROOT = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
JS = (ROOT / "static" / "js" / "wifi.js").read_text()
HTML = (ROOT / "templates" / "partials" / "wifi_dialogs.html").read_text()


def _run_job(gid, exc):
    def run():
        raise exc
    done = threading.Event()
    troubleshoot.start(gid, run, on_done=lambda res: done.set(), route="lan")
    done.wait(5)
    for _ in range(50):
        j = troubleshoot.job(gid)
        if j.get("state") == "done":
            return j["result"]
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_the_librarys_password_refusal_is_shown_as_it_is():
    res = _run_job("gw-pw-1", ValueError("a WPA/WPA2 passphrase is 8 to 63 characters; this one has 4"))
    assert res["outcome"] == "refused" and res["ok"] is False
    assert res["message"] == "Not sent: A WPA/WPA2 passphrase is 8 to 63 characters; this one has 4."


def test_a_stored_network_refusal_keeps_its_message():
    res = _run_job("gw-pw-2", ValueError("--use-stored applies only to the SSID the aGate stores (h***)"))
    assert res["outcome"] == "ssid_changed"


def test_the_field_takes_a_64_digit_key_and_shows_the_problem():
    assert 'maxlength="64"' in HTML and 'maxlength="63"' not in HTML
    assert 'x-text="$store.wifi.pwProblem()"' in HTML
    assert "!this.pwProblem()" in JS


def _pw_problem_source() -> str:
    i = JS.index("    pwProblem() {")
    j = JS.index("    get canConnect()", i)
    return JS[i:j].strip().rstrip(",")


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


@pytest.mark.parametrize("pw,ok", [
    ("abcdefg", False), ("abcdefgh", True), ("a" * 63, True), ("a" * 65, False),
    ("0123456789abcdef" * 4, True), ("g" * 64, False), ("abcdéfgh", False),
])
def test_the_dialog_rule(page, pw, ok):
    fn = _pw_problem_source()
    js = "(pw) => { const o = { secured: true, pw, " + fn + " }; return o.pwProblem(); }"
    problem = page.evaluate(js, pw)
    assert (problem == "") is ok, problem
    assert pw not in problem


def test_an_open_network_needs_no_password(page):
    fn = _pw_problem_source()
    assert page.evaluate("() => ({ secured: false, pw: '', " + fn + " }).pwProblem()") == ""
