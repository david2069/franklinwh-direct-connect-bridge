"""#934 (owner 2026-12-02): Settings → Integrations is one tab per card: Modbus client, MQTT,
Notifications, FranklinWH Cloud API and Mapping. Mapping (Protocols + Field mappings) is its
own tab, no longer inside the Cloud API card. Every tab can be opened directly."""
import pathlib
import re

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
SET = (PKG / "templates/tabs/settings.html").read_text()
JS = (PKG / "static/js/settings_tab.js").read_text()
TABS = ("modbus", "mqtt", "notifications", "cloud", "mapping")


def _enclosing(marker):
    """The x-show of every div open at ``marker``."""
    stack = []
    for m in re.finditer(r"<div\b[^>]*>|</div>", SET[:SET.index(marker)]):
        stack.pop() if m.group(0) == "</div>" else stack.append(m.group(0))
    return " ".join(t for t in stack if "x-show" in t)


def test_one_tab_per_card():
    bar = SET[SET.index('data-testid="int-tabs"'):]
    bar = bar[:bar.index("</div>")]
    for k in TABS:
        assert f"'{k}'" in JS, k
    assert "intTabs" in bar and "setIntTab(" in bar
    for marker, tab in (('id="settings-modbus-client"', "modbus"), ("<!-- ══ MQTT ══ -->", "mqtt"),
                        ("<!-- ══ Notifications ══ -->", "notifications"),
                        ('id="settings-cloud-api"', "cloud"), ('x-data="integrationsTab()"', "mapping")):
        shows = _enclosing(marker) + " " + SET[SET.index(marker):SET.index(marker) + 300]
        assert f"intTab==='{tab}'" in shows.replace(" ", "").replace('"', "'"), marker


def test_mapping_is_not_inside_the_cloud_card():
    assert "settings-cloud-api" not in _enclosing('x-data="integrationsTab()"').replace("x-show", "")
    stack_ids = [t for t in re.findall(r'<div\b[^>]*id="settings-cloud-api"', SET)]
    assert stack_ids
    cloud = SET.index('id="settings-cloud-api"')
    opened = 0
    for m in re.finditer(r"<div\b[^>]*>|</div>", SET[cloud - 60:SET.index('x-data="integrationsTab()"')]):
        opened += -1 if m.group(0) == "</div>" else 1
    assert opened <= 0, "the Cloud API card is still open where Mapping starts"


def test_links_name_their_tab_and_the_sidebar_opens_the_first():
    ctl = (PKG / "templates/tabs/control.html").read_text()
    assert "tab: 'modbus'" in ctl
    ana = (PKG / "static/js/analytics_tab.js").read_text()
    assert "tab: 'cloud'" in ana
    head = SET[:SET.index("<!-- Settings sub-tabs -->")]
    assert "$event.detail.tab" in head
    assert re.search(r"intTabs\s*:\s*\[\s*\{\s*key:\s*'modbus'", JS)
