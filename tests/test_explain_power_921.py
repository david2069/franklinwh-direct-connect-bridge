"""#921: Explain must word a schedule's power in the unit it was saved in. A Smart Dispatch
schedule ({unit: 'kw', power: 4.9}) was explained as "0.004900000000000001 kW"."""
import pathlib
import re

JS = (pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
      / "static" / "js" / "scheduler_tab.js").read_text()


def _phrase():
    return JS[JS.index("_actionPhrase(s) {"):JS.index("_actionPhrase(s) {") + 1500]


def test_each_unit_has_its_own_wording():
    body = JS[JS.index("_powerPhrase(a) {"):JS.index("_powerPhrase(a) {") + 600]
    assert "a.unit === 'kw'" in body and "a.unit === 'pct'" in body
    assert "/ 1000" in body                     # watts are converted …
    assert "toFixed" in body or "Math.round" in body   # … and rounded, never a raw float


def test_explain_uses_it():
    p = _phrase()
    assert "this._powerPhrase(a)" in p
    assert not re.search(r"Number\(a\.power\) / 1000\)\} kW", p)
