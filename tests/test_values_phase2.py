"""The value picker, Phase 2 (owner 2026-12-04): one picker for the {x} dialog, the
condition sensor fields and the Home Assistant entity action, made for a long list.

A Filter drop-down (Show, Source, Kind, Group; tests/test_picker_filter.py), Recent and
Favourites first (per browser), search on label, id and current value, only the rows near the screen drawn, and a
link to the Home Assistant tab when no HA values are exposed. The one API addition: an
exposed HA value's row names its instance and domain.
"""
import json
import pathlib
import re
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import app as app_module
from franklinwh_direct_connect_bridge import db
from franklinwh_direct_connect_bridge import scheduler as sch
from franklinwh_direct_connect_bridge.config import get_settings

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
HTML = (PKG / "templates" / "tabs" / "scheduler.html").read_text()
MACRO = (PKG / "templates" / "partials" / "value_picker.html").read_text()
INDEX = (PKG / "templates" / "index.html").read_text()
PICK_JS = (PKG / "static" / "js" / "value_picker.js").read_text()
JS = (PKG / "static" / "js" / "scheduler_tab.js").read_text()
CSS = (PKG / "static" / "css" / "design-system.css").read_text()


# ── API: an exposed HA value names its instance and domain ───────────────────
def _exposed(st):
    st.create_ha_instance(ha_id="i1", name="House", base_url="http://x", token="t")
    st.create_ha_instance(ha_id="i2", name="Shed", base_url="http://y", token="t")
    st.set_ha_exposed("i1", "sensor.amber_price", True)
    st.set_ha_exposed("i2", "binary_sensor.door", True)


def test_ha_value_rows_name_their_instance_and_domain(tmp_path):
    st = db.MetricsStore(str(tmp_path / "t.db"))
    _exposed(st)
    rows = {r["id"]: r for r in sch.ha_sensor_options(st)}
    assert rows["ha:i1:sensor.amber_price"]["instance_id"] == "i1"
    assert rows["ha:i1:sensor.amber_price"]["domain"] == "sensor"
    assert rows["ha:i2:binary_sensor.door"] == {
        "id": "ha:i2:binary_sensor.door", "label": "Shed: binary_sensor.door", "group": "Shed",
        "instance_id": "i2", "domain": "binary_sensor"}


def test_api_schedules_carries_them():
    c = TestClient(app_module.create_app())
    st = db.get_store(get_settings())
    if st is None:
        pytest.skip("metrics store disabled in this environment")
    _exposed(st)
    rows = {r["id"]: r for r in c.get("/api/schedules").json()["sensors"]}
    assert rows["ha:i2:binary_sensor.door"]["instance_id"] == "i2"
    assert rows["ha:i2:binary_sensor.door"]["domain"] == "binary_sensor"
    assert "instance_id" not in rows["battery.soc_pct"]          # bridge values: unchanged


# ── one picker for the three places ──────────────────────────────────────────
def test_one_component_serves_all_three_places():
    assert '{% from "partials/value_picker.html" import value_picker %}' in HTML
    # entry sensor + Lookup, exit sensor + Lookup, guard sensor + Lookup; {x}; the action
    assert HTML.count("{{ value_picker(") == 8
    assert HTML.count("valuePicker({ place: 'condition'") == 6
    assert HTML.count("valuePicker({ place: 'message' })") == 1
    assert HTML.count("valuePicker({ place: 'action', ha: ha })") == 1
    assert "pickerItems(" not in HTML and "haEntityGroups" not in HTML
    # loaded before the tab that uses it
    assert INDEX.index("static/js/value_picker.js") < INDEX.index("static/js/scheduler_tab.js")
    assert "Alpine.data('valuePicker'" in PICK_JS


def test_existing_test_ids_and_labels_stay():
    for tid in ('data-testid="var-picker"', 'data-testid="var-picker-btn"',
                'data-testid="sensor-list"', 'data-testid="list-grip"', 'data-testid="cond-grip"'):
        assert tid in HTML, tid
    assert HTML.count("data-testid=\"sensor-list-scroll\" :style=\"condListScrollStyle()\"") == 4
    assert 'aria-label="Insert a value"' in HTML and ">Insert a value</h4>" in HTML
    assert "row_attrs='data-testid=\"var-row\"'" in HTML
    assert "search_attrs='aria-label=\"Search values\" data-testid=\"var-picker-q\"'" in HTML
    assert HTML.count("'Filter sensors&#8230;'") == 6
    assert "&#8212; choose an entity &#8212;" in HTML


def test_filters_per_place():
    assert "> Used in this schedule</label>" in MACRO and "> Favourites</label>" in MACRO
    assert "pkChips.sources" in MACRO and "pkChips.kinds" in MACRO and "pkChips.groups" in MACRO
    assert "Expose entities in the Home Assistant tab" in MACRO and "pkOpenHa()" in MACRO
    assert "setActiveTab('ha')" in PICK_JS                 # the existing tab navigation
    # the action list's faint text links there too
    i = HTML.index("No controllable HA entities exposed yet")
    assert "$store.app.setActiveTab('ha')" in HTML[i:i + 400]


def test_rows_keep_the_highlight_the_disabled_reason_and_the_object_style():
    assert "fontWeight: '600'" in MACRO and "color: 'var(--accent)'" in MACRO
    assert ':disabled="!!it.inactive"' in MACRO and "'(' + it.inactive + ')'" in MACRO
    # Alpine 3.14.1: a string :style beside x-show undoes the hide (#459)
    for tag in re.findall(r"<(?:div|button|span)\b[^>]*>", MACRO):
        if "x-show=" in tag:
            style = re.search(r':style="([^"]*)"', tag)
            assert style is None or "{" in style.group(1), tag


def test_only_rows_near_the_screen_are_drawn():
    assert 'x-for="it in pkSlice.rows"' in MACRO
    assert "pkSlice.top + 'px'" in MACRO and "pkSlice.bottom + 'px'" in MACRO
    assert '@scroll="pkOnScroll($el)"' in MACRO
    # the dropdowns build their list only while open
    assert HTML.count('<template x-if="open"><div>') == 7


def test_phone_layout():
    i = CSS.index("\n.pick-panel {")
    rule = CSS[i:CSS.index("}", i)]
    assert "max-width: calc(100% - 16px)" in rule and "overflow-y: auto" in rule   # inside the dialog
    i = CSS.index("\n.pick-opt {")
    assert "min-height: 32px" in CSS[i:CSS.index("}", i)]
    assert "rowH: this.place === 'message' ? 52 : 44" in PICK_JS     # rows big enough to tap
    assert HTML.count("max-width:calc(100vw - 24px)") == 7


def test_recent_and_favourites_are_kept_with_try_catch():
    for fn in ("function readList(", "function writeList("):
        body = PICK_JS[PICK_JS.index(fn):][:300]
        assert "try" in body and "catch" in body


# ── the picker's logic, run on its own ───────────────────────────────────────
SCRIPT = """
var __mem = {}, __broken = false;
var localStorage = {
  getItem: function (k) { if (__broken) throw new Error('blocked'); return k in __mem ? __mem[k] : null; },
  setItem: function (k, v) { if (__broken) throw new Error('blocked'); __mem[k] = String(v); }};
Object.defineProperty(globalThis, 'localStorage', {value: localStorage, configurable: true, writable: true});
""" + PICK_JS + """
var P = globalThis.FwhPicker;
var rows = [
  {id: 'battery.soc_pct', label: 'Battery SoC (%)', group: 'Gateway', source: 'bridge'},
  {id: 'grid.connected', label: 'Grid connected', group: 'Gateway', source: 'bridge'},
  {id: 'gateway.label', label: 'Gateway label', group: 'Identity', source: 'bridge', text: true},
  {id: 'schedule.name', label: 'Schedule: name', group: 'This schedule', source: 'bridge', text: true, use: 'message'},
  {id: 'time.hour', label: 'Hour', group: 'Date & time', source: 'bridge', use: 'condition'},
  {id: 'ha:i1:sensor.price', label: 'Price', group: 'House', source: 'ha', instance_id: 'i1', instance: 'House', domain: 'sensor', state: '0.31'},
  {id: 'ha:i1:sensor.forecast', label: 'Forecast', group: 'House', source: 'ha', instance_id: 'i1', instance: 'House', domain: 'sensor', state: 'sunny'},
  {id: 'ha:i2:binary_sensor.door', label: 'Door', group: 'Shed', source: 'ha', instance_id: 'i2', instance: 'Shed', domain: 'binary_sensor', state: 'off'},
];
var live = {'battery.soc_pct': 63.368416, 'grid.connected': true};
var fmt = function (id, v) { return typeof v === 'number' ? v.toFixed(0) : String(v); };
function ids(o) {
  return P.build(rows, Object.assign({place: 'condition', use: 'condition', live: live, fmt: fmt}, o))
    .filter(function (x) { return x.kind === 'sensor'; }).map(function (x) { return x.key; });
}
var out = {};
out.kinds = rows.map(function (r) { return P.kindOf(r, 'condition', live[r.id]); });
out.actionKinds = [P.kindOf({source: 'ha', domain: 'input_number'}, 'action'),
                   P.kindOf({source: 'ha', domain: 'input_number'}, 'condition'),
                   P.kindOf({source: 'ha', domain: 'switch'}, 'action'),
                   P.kindOf({source: 'ha', domain: 'camera'}, 'action')];
out.all = ids({});
out.message = ids({use: 'message', place: 'message'});
out.bridge = ids({source: 'bridge'});
out.shed = ids({source: 'ha:i2'});
out.number = ids({kind: 'number'});
out.onoff = ids({kind: 'onoff'});
out.text = ids({kind: 'text'});
out.group = ids({group: 'Identity'});
out.used = ids({usedOnly: true, used: P.usedIds({
  conditions: [{match: 'all', conditions: [{sensor: 'grid.connected', value_kind: 'sensor', value_sensor: 'battery.soc_pct'}]}],
  ha_actions: [{ha_kind: 'notify', message: 'Price %ha:i1:sensor.price|2% now', guard: {sensor: 'gateway.label'}},
               {ha_kind: 'service', instance_id: 'i2', entity_id: 'switch.pump'}]})});
out.usedEntity = P.usedIds({ha_actions: [{instance_id: 'i2', entity_id: 'switch.pump'}],
                            conditions: [{sensor: 'ha:i1:light.porch'}]}).has('i1::light.porch');
out.searchLabel = ids({q: 'door'});
out.searchId = ids({q: 'SOC_PCT'});
out.searchValue = ids({q: '63'});
out.searchState = ids({q: 'sunny'});
var row = P.build(rows, {place: 'condition', live: live, fmt: fmt}).filter(function (x) { return x.id === 'battery.soc_pct'; })[0];
out.value = row.value;
// Recent first (the last 10, newest first, no repeats), then Favourites, then groups
for (var i = 0; i < 12; i++) P.pushRecent('condition', 'x' + i);
P.pushRecent('condition', 'x5');
out.recent = P.recent('condition');
P.pushRecent('condition', 'grid.connected');
P.toggleFavourite('condition', 'ha:i2:binary_sensor.door');
P.toggleFavourite('condition', 'gateway.label');
P.toggleFavourite('condition', 'gateway.label');
out.favs = P.favourites('condition');
out.actionRecent = P.recent('action');
var items = P.build(rows, {place: 'condition', use: 'condition', live: live, fmt: fmt,
                           recent: P.recent('condition'), favs: P.favourites('condition')});
out.order = items.slice(0, 6).map(function (x) { return x.key; });
out.starred = items.filter(function (x) { return x.id === 'ha:i2:binary_sensor.door'; }).map(function (x) { return x.fav; });
// Storage blocked: empty lists, nothing throws, the list still draws
__broken = true;
out.blocked = [P.recent('condition').length, P.favourites('condition').length,
               P.pushRecent('condition', 'a').length,
               P.build(rows, {place: 'condition', recent: P.recent('condition')}).length > 0];
// 3,000 rows: only those near the view are drawn
var big = [];
for (var n = 0; n < 3000; n++) big.push({id: 'ha:i1:sensor.s' + n, label: 'Sensor ' + n, group: 'House',
  source: 'ha', instance_id: 'i1', instance: 'House', domain: 'sensor', state: String(n)});
var t0 = Date.now();
var bi = P.build(big, {place: 'condition', rowH: 44, headH: 24});
var s0 = P.slice(bi, 0, 240), s1 = P.slice(bi, 60000, 240);
out.big = {items: bi.length, total: bi.total, first: s0.rows.length, top0: s0.top,
           mid: s1.rows.length, midSum: s1.top + s1.rows.reduce(function (a, x) { return a + x.h; }, 0) + s1.bottom,
           ms: Date.now() - t0};
"""


def _check(out):
    assert out["kinds"] == ["number", "onoff", "text", "text", "", "number", "", "onoff"]
    assert out["actionKinds"] == ["control", "number", "onoff", ""]
    s = lambda *ids: ["s:" + i for i in ids]                                    # noqa: E731
    assert out["all"] == s("battery.soc_pct", "grid.connected", "gateway.label", "time.hour",
                           "ha:i1:sensor.price", "ha:i1:sensor.forecast", "ha:i2:binary_sensor.door")
    assert "s:schedule.name" in out["message"] and "s:time.hour" not in out["message"]
    assert out["bridge"] == s("battery.soc_pct", "grid.connected", "gateway.label", "time.hour")
    assert out["shed"] == s("ha:i2:binary_sensor.door")
    assert out["number"] == s("battery.soc_pct", "ha:i1:sensor.price")
    assert out["onoff"] == s("grid.connected", "ha:i2:binary_sensor.door")
    assert out["text"] == s("gateway.label")
    # unknown kind (time.hour with no live value, a text sensor): under All only
    for k in ("number", "onoff", "text"):
        assert "s:time.hour" not in out[k] and "s:ha:i1:sensor.forecast" not in out[k]
    assert out["group"] == s("gateway.label")
    assert out["used"] == s("battery.soc_pct", "grid.connected", "gateway.label", "ha:i1:sensor.price")
    assert out["usedEntity"] is True
    assert out["searchLabel"] == s("ha:i2:binary_sensor.door")
    assert out["searchId"] == s("battery.soc_pct")
    assert out["searchValue"] == s("battery.soc_pct")                   # the shown, rounded value
    assert out["searchState"] == s("ha:i1:sensor.forecast")
    assert out["value"] == "63"
    assert out["recent"] == ["x5", "x11", "x10", "x9", "x8", "x7", "x6", "x4", "x3", "x2"]
    assert out["favs"] == ["ha:i2:binary_sensor.door"]
    assert out["actionRecent"] == []                                    # its own list
    assert out["order"] == ["h:recent", "r:grid.connected", "h:fav", "f:ha:i2:binary_sensor.door",
                            "g:Gateway", "s:battery.soc_pct"]
    assert out["starred"] == [True, True]
    assert out["blocked"] == [0, 0, 1, True]
    b = out["big"]
    assert b["items"] == 3001 and b["total"] == 24 + 3000 * 44
    assert b["first"] < 20 and b["top0"] == 0 and b["mid"] < 30
    assert b["midSum"] == b["total"]
    assert b["ms"] < 500


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_picker_logic():
    out = json.loads(subprocess.run(
        ["node", "-e", SCRIPT + "console.log(JSON.stringify(out));"],
        capture_output=True, text=True, check=True).stdout)
    _check(out)
