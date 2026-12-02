"""#939 (owner 2026-12-02, Safari): the Raw command console's cmdType list cut every name
but the shortest ("1103 —"), because it was a <datalist> on a narrow input. It is now the
bridge's own searchable list, as wide as the console row, and each line says read / write."""
import pathlib

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
HTML = (PKG / "templates/tabs/device.html").read_text()
JS = (PKG / "static/js/device_tab.js").read_text()


def test_no_datalist_any_more():
    assert "<datalist" not in HTML and 'list="cmdlist"' not in HTML


def test_the_list_shows_code_name_and_read_write():
    for tid in ("con-cmd-input", "con-cmd-list", "con-cmd-option", "con-cmd-kind", "con-cmd-desc"):
        assert f'data-testid="{tid}"' in HTML, tid
    assert "conKinds(" in JS and "dangerous" in JS
    assert "conWrites" in JS                               # from /api/raw/catalog's writes


def test_typing_filters_and_the_keyboard_works():
    assert "get conFiltered()" in JS
    for key in ("@keydown.arrow-down", "@keydown.arrow-up", "@keydown.enter", "@keydown.escape"):
        assert key in HTML, key
    assert "conPick(" in JS and "this.conSync()" in JS[JS.index("conPick("):]


def test_the_name_chip_stays():
    assert "conInfo ? conInfo.name" in HTML
