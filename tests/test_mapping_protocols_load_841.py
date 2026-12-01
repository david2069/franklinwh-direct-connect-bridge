"""#841: Settings → Integrations → Mapping → Protocols was an empty box. The Mapping tool
loaded only when a top-level "integrations" tab opened, which no longer exists since it
moved into Settings; it now loads when Settings shows its Integrations sub-tab."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src/franklinwh_direct_connect_bridge"


def test_mapping_loads_when_the_integrations_sub_tab_shows():
    html = (ROOT / "templates/tabs/settings.html").read_text()
    i = html.index('x-data="integrationsTab()"')
    tag = html[i:html.index(">", i)]
    assert "x-effect" in tag and "sub === 'integrations'" in tag and "load()" in tag
    js = (ROOT / "static/js/integrations_tab.js").read_text()
    assert "activeTab === 'integrations'" not in js and "t === 'integrations'" not in js
