"""#853 (owner 2026-11-28): the range — highest, median, lowest — of each measure for the
period shown. One "Show range" switch adds it under every card; Explain has a collapsible
Range section. Both choices are remembered per browser. Ratio cards show no range."""
import json
import pathlib
import re
import shutil
import subprocess

import pytest

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
JS = (PKG / "static" / "js" / "analytics_tab.js").read_text()
HTML = (PKG / "templates" / "tabs" / "analytics.html").read_text()


def _fn(name):
    m = re.search(r"\nfunction " + name + r"\(.*?\n\}\n", JS, re.S)
    assert m, name
    return m.group(0)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_highest_median_lowest_with_their_labels():
    script = _fn("analyticsRange") + """
      const r = analyticsRange([{v: 6.8, t: '1 Nov'}, {v: 14.1, t: '12 Nov'}, {v: 2.3, t: '3 Nov'},
                                {v: 7.0, t: '4 Nov'}]);
      console.log(JSON.stringify([r, analyticsRange([{v: 1, t: 'a'}]), analyticsRange([])]));"""
    r, one, none = json.loads(subprocess.run(["node", "-e", script], capture_output=True,
                                             text=True, check=True).stdout)
    assert r["high"] == {"v": 14.1, "t": "12 Nov"} and r["low"] == {"v": 2.3, "t": "3 Nov"}
    assert r["median"] == pytest.approx(6.9) and r["avg"] == pytest.approx(7.55)
    assert one is None and none is None


def test_one_switch_for_the_cards_remembered_per_browser():
    assert 'data-testid="range-switch"' in HTML and "setShowRange(" in HTML
    assert "showRange && rangeFor(s.label)" in HTML
    for key in ("fwh-analytics-range", "fwh-analytics-range-open"):
        assert JS.count(f"'{key}'") >= 2, key           # read and written
    for fn in ("setShowRange", "setRangeOpen"):
        body = JS[JS.index(f"    {fn}("):]
        assert "try {" in body[:300], fn


def test_explain_has_a_collapsible_range_closed_by_default():
    assert 'data-testid="explain-range"' in HTML
    sec = HTML[HTML.index('data-testid="explain-range"') - 200:]
    assert "<details" in sec[:400] and ":open=\"rangeOpen\"" in sec[:600]
    assert "rangeOpen: " in JS and "=== '1'" in JS[JS.index("rangeOpen: "):][:200]


def test_ratio_cards_have_no_range():
    body = JS[JS.index("    rangeFor(label) {"):]
    body = body[:body.index("\n    },\n")]
    assert "Self-sufficiency" not in body and "Solar used on site" not in body
    assert "get ranges()" in JS
