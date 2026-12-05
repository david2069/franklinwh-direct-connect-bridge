"""The value picker's filters as one multi-select drop-down, with Favourites (owner 2026-12-05).

The sideways-scrolling chip row is replaced by one **Filter** button that shows a short summary
("All", "Favourites", "Bridge · Number", "3 filters") and opens a panel of checkboxes: Show
(Favourites, Used in this schedule), Source, Kind and Group, and **Clear**. OR within a
section, AND across sections. Favourites shows only starred rows (no Recent / Favourites
sections then); with no filter the list is as before.

And the list that stopped drawing: only the rows within the view height (+300 px) are drawn,
and that height was read at opening and on scroll events only. On a wide screen the {x}
dialog is as tall as its list, so a filter with few rows (Used in this schedule, say) shrank
it, and the scroll back to the top that a filter change makes read that small height. Back on
All the dialog grew again but kept the small height: Favourites, the Gateway heading, a row,
then blank until a scroll. The picker now follows the list's real height (ResizeObserver).
"""
import json
import pathlib
import re
import shutil
import subprocess

import pytest

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
MACRO = (PKG / "templates" / "partials" / "value_picker.html").read_text()
PICK_JS = (PKG / "static" / "js" / "value_picker.js").read_text()
CSS = (PKG / "static" / "css" / "design-system.css").read_text()

node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def _node(script):
    return json.loads(subprocess.run(["node", "-e", script + "\nconsole.log(JSON.stringify(out));"],
                                     capture_output=True, text=True, check=True).stdout)


# ── the drop-down ────────────────────────────────────────────────────────────
def test_one_filter_button_replaces_the_chip_row():
    assert "pick-chips" not in MACRO and 'data-testid="pick-chip"' not in MACRO
    assert "\n.pick-chips {" not in CSS
    btn = re.search(r'<button[^>]*data-testid="pick-filter"[^>]*>', MACRO)
    assert btn, "no Filter button"
    assert 'aria-haspopup="true"' in btn.group(0) and ':aria-expanded=' in btn.group(0)
    assert 'x-text="pkSummary"' in MACRO


def test_the_panel_has_the_sections_as_checkboxes():
    i = MACRO.index('data-testid="pick-filter-panel"')
    panel = MACRO[MACRO.rindex("<div", 0, i):]
    for head in (">Show<", ">Source<", ">Kind<", ">Group<"):
        assert head in panel, head
    # labels as before; Favourites is new
    for label in ("Favourites", "Used in this schedule", "Expose entities in the Home Assistant tab"):
        assert label in panel, label
    assert panel.count('type="checkbox"') >= 5
    assert "pkChips.sources" in panel and "pkChips.kinds" in panel and "pkChips.groups" in panel
    assert re.search(r'<button[^>]*data-testid="pick-filter-clear"[^>]*>Clear</button>', panel)
    # each checkbox sits in its label, so the text toggles it and a screen reader reads it
    for m in re.finditer(r'<input type="checkbox"', panel):
        assert panel.rfind("<label", 0, m.start()) > panel.rfind("</label>", 0, m.start())


def test_the_panel_closes_on_outside_click_and_escape_and_fits_the_dialog():
    i = MACRO.index('data-testid="pick-filter-panel"')
    tag = MACRO[MACRO.rindex("<div", 0, i):MACRO.index(">", i)]
    assert 'x-show="pkFOpen"' in tag and "@click.outside=" in tag
    assert "@keydown.escape" in MACRO and "stopPropagation()" in MACRO   # not the editor too
    assert "pkFilter($refs.pkPanel)" in MACRO and "this.pkFit(panel)" in PICK_JS


SETUP = """
var __mem = {};
Object.defineProperty(globalThis, 'localStorage', {configurable: true, writable: true, value: {
  getItem: function (k) { return k in __mem ? __mem[k] : null; },
  setItem: function (k, v) { __mem[k] = String(v); }}});
""" + PICK_JS + """
var P = globalThis.FwhPicker;
var rows = [
  {id: 'battery.soc_pct', label: 'Battery SoC (%)', group: 'Gateway', source: 'bridge'},
  {id: 'grid.connected', label: 'Grid connected', group: 'Gateway', source: 'bridge'},
  {id: 'gateway.label', label: 'Gateway label', group: 'Identity', source: 'bridge', text: true},
  {id: 'ha:i1:sensor.price', label: 'Price', group: 'House', source: 'ha', instance_id: 'i1', instance: 'House', domain: 'sensor', state: '0.31'},
  {id: 'ha:i2:binary_sensor.door', label: 'Door', group: 'Shed', source: 'ha', instance_id: 'i2', instance: 'Shed', domain: 'binary_sensor', state: 'off'},
];
var live = {'battery.soc_pct': 63, 'grid.connected': true};
function keys(o) {
  return P.build(rows, Object.assign({place: 'condition', live: live}, o)).map(function (x) { return x.key; });
}
var out = {};
"""


@node
def test_build_or_within_a_section_and_across_sections():
    out = _node(SETUP + """
out.twoSources = keys({sources: ['bridge', 'ha:i2']});
out.twoKinds = keys({kinds: ['number', 'onoff']});
out.across = keys({sources: ['ha:i1', 'ha:i2'], kinds: ['onoff']});
out.groups = keys({groups: ['Identity', 'House']});
out.single = keys({source: 'ha:i2'});                    // the old single filter still works
out.none = keys({sources: [], kinds: [], groups: []});
""")
    s = lambda *ids: ["s:" + i for i in ids]                                    # noqa: E731
    assert [k for k in out["twoSources"] if k.startswith("s:")] == s(
        "battery.soc_pct", "grid.connected", "gateway.label", "ha:i2:binary_sensor.door")
    assert [k for k in out["twoKinds"] if k.startswith("s:")] == s(
        "battery.soc_pct", "grid.connected", "ha:i1:sensor.price", "ha:i2:binary_sensor.door")
    assert out["across"] == ["g:Shed", "s:ha:i2:binary_sensor.door"]
    assert [k for k in out["groups"] if k.startswith("s:")] == s("gateway.label", "ha:i1:sensor.price")
    assert out["single"] == ["g:Shed", "s:ha:i2:binary_sensor.door"]
    assert len([k for k in out["none"] if k.startswith("s:")]) == 5


@node
def test_favourites_shows_only_starred_rows_without_the_recent_and_favourites_sections():
    out = _node(SETUP + """
var favs = ['ha:i2:binary_sensor.door', 'gateway.label'], recent = ['battery.soc_pct', 'gateway.label'];
out.fav = keys({favOnly: true, favs: favs, recent: recent});
out.favStars = P.build(rows, {place: 'condition', favOnly: true, favs: favs}).filter(function (x) {
  return x.kind === 'sensor'; }).map(function (x) { return x.fav; });
// Show is one section: Favourites OR Used in this schedule
out.favOrUsed = keys({favOnly: true, favs: favs, usedOnly: true, used: new Set(['grid.connected'])});
// AND with another section
out.favAndBridge = keys({favOnly: true, favs: favs, sources: ['bridge']});
// no filter: Recent, Favourites, then every group, as before
out.all = keys({favs: favs, recent: recent}).slice(0, 7);
""")
    assert out["fav"] == ["g:Identity", "s:gateway.label", "g:Shed", "s:ha:i2:binary_sensor.door"]
    assert out["favStars"] == [True, True]
    assert out["favOrUsed"] == ["g:Gateway", "s:grid.connected", "g:Identity", "s:gateway.label",
                                "g:Shed", "s:ha:i2:binary_sensor.door"]
    assert out["favAndBridge"] == ["g:Identity", "s:gateway.label"]
    assert out["all"] == ["h:recent", "r:battery.soc_pct", "r:gateway.label", "h:fav",
                          "f:ha:i2:binary_sensor.door", "f:gateway.label", "g:Gateway"]


@node
def test_the_button_summary():
    out = _node(SETUP + """
var ch = P.chips(rows, 'condition');
function sum(o) { return P.summary(Object.assign({fav: false, used: false, sources: [], kinds: [], groups: []}, o), ch); }
out.s = [sum({}), sum({fav: true}), sum({sources: ['bridge'], kinds: ['number']}),
         sum({sources: ['ha:i1']}), sum({fav: true, kinds: ['number', 'text']}), sum({groups: ['Identity']})];
""")
    assert out["s"] == ["All", "Favourites", "Bridge · Number", "House", "3 filters", "Identity"]


# ── the list that stopped drawing ────────────────────────────────────────────
HARNESS = SETUP.replace("var out = {};", "") + """
var _init = null, _factory = null, _ros = [];
globalThis.document = {addEventListener: function (ev, fn) { if (ev === 'alpine:init') _init = fn; }};
globalThis.Alpine = {data: function (n, f) { _factory = f; }};
globalThis.ResizeObserver = function (cb) { this.cb = cb; this.els = []; _ros.push(this); };
ResizeObserver.prototype.observe = function (el) { this.els.push(el); };
ResizeObserver.prototype.unobserve = function (el) { this.els = this.els.filter(function (e) { return e !== el; }); };
ResizeObserver.prototype.disconnect = function () { this.els = []; };
// re-run the file now that there is a document, so the component registers
""" + PICK_JS + """
_init();
var many = [];
for (var n = 0; n < 200; n++) many.push({id: 'v' + n, label: 'Value ' + n, group: 'Gateway', source: 'bridge'});
function make(cfg, box) {
  var comp = _factory(cfg), c = {}, watch = {};
  Object.defineProperties(c, Object.getOwnPropertyDescriptors(comp));
  c.$refs = {pkScroll: box}; c.$nextTick = function (f) { f(); };
  c.$watch = function (k, f) { watch[k] = f; };
  c.valuePickRows = many; c.varPick = {liveOk: false, live: {}}; c.form = null;
  c.fmtLive = function (id, v) { return String(v); }; c.sensorInactive = function () { return ''; };
  c.loadPickLive = function () {};
  c._watch = watch;
  return c;
}
function grow(box, h) {
  box.clientHeight = h;
  _ros.forEach(function (r) { if (r.els.indexOf(box) >= 0) r.cb([{target: box}]); });
}
function drawnTo(c) { var s = c.pkSlice; var last = s.rows[s.rows.length - 1]; return last.top + last.h; }
var out = {};
// {x} dialog: measured while the list was still 8 px of padding, then it took its height
var box = {clientHeight: 8, scrollTop: 0};
var m = make({place: 'message'}, box);
m.init();
grow(box, 700);
out.msgView = m.pkView; out.msgDrawn = drawnTo(m);
// a condition list made taller with its resize grip
var box2 = {clientHeight: 240, scrollTop: 0};
var c = make({place: 'condition', obj: {}, key: 'sensor'}, box2);
c.init(); c.open = true; c._watch.open(true);
grow(box2, 800);
out.condView = c.pkView; out.condDrawn = drawnTo(c);
"""


@node
def test_the_list_draws_to_the_bottom_when_it_gets_its_height_after_opening():
    out = _node(HARNESS)
    assert out["msgView"] == 700 and out["msgDrawn"] >= 700
    assert out["condView"] == 800 and out["condDrawn"] >= 800
