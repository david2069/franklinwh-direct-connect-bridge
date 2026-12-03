"""#981: the FranklinWH cloud (AWS IoT) status comes from 1118 ``awsStatus`` only.

Recorded on the reference aGate (V12R02B65D00, 2026-12-03, and B30D06 in June) while the
cloud worked: 1118 ``awsStatus`` 1, 1114 ``awsStatus`` 0 at the same moment. A 1114 0 must
not turn the cloud link to "not connected"; with no 1118 value it is unknown. The tab also
names the aGate it shows."""
import pathlib
import re

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
HTML = (PKG / "templates/tabs/network.html").read_text()
JS = (PKG / "static/js/network_tab.js").read_text()


def _chain():
    return JS[JS.index("get chain()"):JS.index("get reach()")]


def test_the_cloud_link_reads_1118_only():
    body = _chain()
    cloud = re.search(r"const cloud = (.+?);\n", body).group(1)
    assert "ifAws" in cloud
    assert "g('awsStatus')" not in cloud        # 1114 reads 0 while the cloud works


def test_no_1118_value_is_unknown_not_down():
    cloud = re.search(r"const cloud = (.+?);\n", _chain()).group(1)
    assert "== null ? null" in cloud


def test_the_tab_names_the_agate_it_shows():
    assert 'data-testid="network-gateway"' in HTML
    assert "$store.app.selectedGatewayLabel" in HTML
