"""A 401 is a session that ended, not a lost bridge (owner 2026-12-06).

Owner screenshot: the UI left open for a long time showed "System Status — Reconnecting",
Bridge API "HTTP 401", Attempt 7, and kept retrying. Under Home Assistant ingress the
401 comes from the Supervisor: its ingress session lapses 15 minutes after the last
request (supervisor/ingress.py, ``timedelta(minutes=15)``), and the bridge pauses its
polls while the tab is hidden. With Security on, the HTTPS port answers 401 once the
sign-in session has ended. Retrying can fix neither, so a second 401 in a row stops the
retries and the overlay says "Session ended" with Reload (ingress) or Sign in (HTTPS).
"""
import json
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1] / "src/franklinwh_direct_connect_bridge"
JS = (ROOT / "static/js/app.js").read_text()
INDEX = (ROOT / "templates/index.html").read_text()

node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

HARNESS = """
var __store = null, __calls = [];
function __inert(over) {
  var f = function () { return p; };
  var p = new Proxy(f, {
    get: function (t, k) {
      if (over && k in over) return over[k];
      if (k === Symbol.toPrimitive) return function () { return ''; };
      if (k === 'then') return undefined;
      return p;
    },
    apply: function () { return p; },
  });
  return p;
}
var __ss = {};
var sessionStorage = {getItem: function (k) { return k in __ss ? __ss[k] : null; },
                      setItem: function (k, v) { __ss[k] = String(v); }};
var localStorage = {getItem: function () { return null; }, setItem: function () {}};
var Alpine = {store: function (n, o) { if (n === 'app') __store = o; }, data: function () {}};
var document = __inert({hidden: false,
  addEventListener: function (ev, fn) { if (ev === 'alpine:init') fn(); }});
var location = {pathname: __CFG.path, search: '', host: 'ha.local:8123', protocol: __CFG.proto,
                href: '', reload: function () { __calls.push('reload'); }};
var __top = __CFG.framed
  ? {location: {host: 'ha.local:8123', reload: function () { __calls.push('top-reload'); }}}
  : null;
var window = __inert(__top ? {top: __top} : {});   // unframed: window.top is window
""" + JS + """
__store.toast = function () {};
__store.selectedGateway = 'gw';
function answer(status) {
  __store.fetchTimeout = async function () {
    return {ok: status === 200, status: status,
            json: async function () { return {ok: true, power: {soc: 50}}; }};
  };
}
function snap() {
  var c = __store.conn;
  return {online: c.online, ended: !!c.sessionEnded, retry: c.nextRetryIn,
          timer: !!__store._retryTimer, attempt: c.attempt, open: c.detailsOpen,
          web: c.checks.web.detail, calls: __calls.slice(), href: location.href};
}
"""


def run(body, *, path="/", proto="http:", framed=False):
    cfg = json.dumps({"path": path, "proto": proto, "framed": framed})
    src = "var __CFG = " + cfg + ";\n" + HARNESS + "\n(async function () {\n" + body + \
          "\n})().then(function (o) { console.log(JSON.stringify(o)); " \
          "for (var t of [__store._retryTimer, __store._interval]) if (t) clearInterval(t); });"
    p = subprocess.run(["node", "-e", src], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


ING = "/api/hassio_ingress/abc123/"


@node
def test_one_401_is_not_yet_session_ended():
    """The HA panel renews the session when the tab is shown again (frontend
    ha-panel-app.ts _handleVisibility); a poll racing it may see one 401."""
    o = run("answer(401); await __store.poll(); return snap();", path=ING)
    assert o["online"] is True and o["ended"] is False


@node
def test_a_second_401_ends_the_session_and_stops_retrying():
    o = run("answer(401); await __store.poll(); await __store.poll(); return snap();",
            path=ING)
    assert o["online"] is False and o["ended"] is True
    assert o["timer"] is False and o["retry"] is None     # no retry loop
    assert o["open"] is True                              # the overlay says why
    assert "401" in o["web"]


@node
def test_a_500_still_retries_as_before():
    o = run("answer(500); await __store.poll(); await __store.poll(); return snap();")
    assert o["ended"] is False and o["timer"] is True and o["attempt"] == 1


@node
def test_a_401_while_already_reconnecting_ends_the_session_at_once():
    o = run("answer(500); await __store.poll(); await __store.poll();"
            "answer(401); await __store.poll(); return snap();")
    assert o["ended"] is True and o["timer"] is False


@node
def test_a_good_answer_clears_session_ended():
    o = run("answer(401); await __store.poll(); await __store.poll();"
            "answer(200); await __store.poll(); return snap();", path=ING)
    assert o["online"] is True and o["ended"] is False


@node
def test_the_button_per_setup():
    body = "return {mode: __store.sessionMode, label: __store.sessionActionLabel," \
           " text: __store.sessionEndedText};"
    ing = run(body, path=ING)
    https = run(body, proto="https:")
    http = run(body)
    assert (ing["mode"], ing["label"]) == ("ingress", "Reload")
    assert (https["mode"], https["label"]) == ("signin", "Sign in")
    assert (http["mode"], http["label"]) == ("reload", "Reload")
    assert "Home Assistant" in ing["text"]
    assert "sign" in https["text"].lower()


@node
def test_sign_in_goes_to_signin_and_comes_back():
    o = run("location.pathname = '/settings'; location.search = '?tab=x';"
            "__store.sessionAction(); return snap();", proto="https:")
    assert o["href"] == "signin?next=" + "%2Fsettings%3Ftab%3Dx"


@node
def test_reload_under_ingress_reloads_the_home_assistant_page():
    framed = run("__store.sessionAction(); return snap();", path=ING, framed=True)
    own_tab = run("__store.sessionAction(); return snap();", path=ING)
    assert framed["calls"] == ["top-reload"]
    assert own_tab["calls"] == ["reload"]


@node
def test_shown_again_under_ingress_reloads_once_then_waits():
    """Back from the background, still 401 after the panel had its chance: reload the
    Home Assistant page once; never again within 60 s (no reload loop)."""
    body = ("__store._shownAt = Date.now(); answer(401);"
            "await __store.poll(); await __store.poll(); var a = snap().calls;"
            "__store.conn.sessionEnded = false; __store.conn.online = true; __store._soft401 = false;"
            "await __store.poll(); await __store.poll(); return {first: a, second: snap().calls};")
    o = run(body, path=ING, framed=True)
    assert o["first"] == ["top-reload"]
    assert o["second"] == ["top-reload"]          # not reloaded a second time


@node
def test_no_automatic_reload_without_a_recent_return_or_outside_ingress():
    stale = run("answer(401); await __store.poll(); await __store.poll(); return snap();",
                path=ING, framed=True)
    https = run("__store._shownAt = Date.now(); answer(401);"
                "await __store.poll(); await __store.poll(); return snap();",
                proto="https:", framed=True)
    assert stale["calls"] == [] and https["calls"] == []


def test_the_overlay_has_a_session_ended_state():
    for s in ("conn.sessionEnded", "Session ended", "sessionEndedText",
              "sessionActionLabel", "sessionAction()"):
        assert s in INDEX, s
    for s in ("sessionEnded", "sessionMode", "sessionAction(", "reloadHost(", "_noteSessionEnded"):
        assert s in JS, s


def test_a_401_is_checked_before_the_generic_failure():
    poll = JS[JS.index("async poll()"):JS.index("// ── Connection tracking")]
    assert poll.index("r.status === 401") < poll.index("if (!r.ok) throw")


def test_the_signin_redirect_stays_on_the_https_port():
    """/signin on the HTTP port only redirects to HTTPS (Security on) and the bridge
    never answers 401 there, so the wrapper keeps its HTTPS-only condition."""
    assert "location.protocol === 'https:'" in INDEX
