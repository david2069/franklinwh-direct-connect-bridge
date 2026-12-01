"""A tab switched off in Customise → Navbar leaves the bottom bar but stays under More,
as the guide says (tour.md). It used to vanish from both, so Billing → Dynamic tariff
could not be reached on a phone."""
import json
import pathlib
import re
import shutil
import subprocess

import pytest

JS = (pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
      / "static" / "js" / "app.js").read_text()
GETTERS = ("navTabs", "hiddenTabs", "barMax", "barTabs", "overflowTabs", "showMore")


def _getter(name):
    m = re.search(r"\n    get " + name + r"\(\) \{(.*?)\},?\n", JS, re.S)
    assert m, name
    return f"get {name}() {{{m.group(1)}}},"


def script(width, prefs):
    tabs = [{"key": k, "title": k} for k in
            ("dashboard", "battery", "analytics", "energy_costs", "smart_dispatch", "solar",
             "scheduler", "settings")]
    return f"""
      const s = {{
        winW: {width}, _prefs: {json.dumps(prefs)},
        navPinned(k) {{ return k === 'dashboard' ? 'both' : k === 'settings' ? 'hide' : false; }},
        get navOrdered() {{ return {json.dumps(tabs)}.map(t => ({{ ...t, on: this._prefs[t.key] !== false }})); }},
        {''.join(_getter(g) for g in GETTERS)}
      }};
      console.log(JSON.stringify({{ bar: s.barTabs.map(t => t.key), more: s.overflowTabs.map(t => t.key),
                                    showMore: s.showMore }}));
    """


def _run(js):
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True,
                                     check=True).stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_a_hidden_tab_is_under_more_on_a_phone():
    out = _run(script(390, {"energy_costs": False}))
    assert "energy_costs" not in out["bar"]
    assert "energy_costs" in out["more"] and out["showMore"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_more_appears_for_a_hidden_tab_even_when_the_rest_fit():
    out = _run(script(1200, {"energy_costs": False}))
    assert out["bar"] == ["dashboard", "battery", "analytics", "smart_dispatch", "solar",
                          "scheduler", "settings"]
    assert out["more"] == ["energy_costs"]
    assert out["showMore"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_nothing_hidden_and_everything_fits_means_no_more():
    out = _run(script(1200, {}))
    assert out["more"] == [] and not out["showMore"]


def test_the_getters_are_found():
    for g in GETTERS:
        _getter(g)
