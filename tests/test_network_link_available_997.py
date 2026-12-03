"""#997: the diagram's link pills use the interface rule. "available" means switched on
AND link up or an address (4G: switched on), not the switch alone."""
import json
import pathlib
import shutil
import subprocess

import pytest

JS = (pathlib.Path(__file__).resolve().parents[1]
      / "src/franklinwh_direct_connect_bridge/static/js/network_tab.js").read_text()


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_ethernet_switched_on_without_link_or_address_is_not_available():
    # B65D00 read, 2026-12-04 01:42 AEDT: on WiFi, Ethernet switches on, no link, 0.0.0.0.
    script = JS + """
const t = networkTab();
t.net = {connectivity: {wifiConnectRouterStatus: 1, EthConnectRouterStatus: 0, '4GConnectBSStatus': 0},
         interfaces: {eth0: {ip: '0.0.0.0'}, eth1: {ip: '0.0.0.0'}, wifi: {ip: '10.0.0.7'}},
         switches: {wifiNetSwitch: 1, ethernet0NetSwitch: 1, ethernet1NetSwitch: 1, '4GNetSwitch': 1}};
console.log(JSON.stringify({links: t.links.map(l => l.state), available: t.diag.available}));
"""
    out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True,
                                    check=True).stdout)
    assert out["links"] == ["active", "down", "available"]
    assert out["available"] == ["WiFi", "4G"]


def test_legend_and_rows_name_the_down_state():
    html = (pathlib.Path(__file__).resolve().parents[1]
            / "src/franklinwh_direct_connect_bridge/templates/tabs/network.html").read_text()
    assert "down = switched on, no link" in html
    assert "(r.enabled ? 'down' : 'off')" in html
    assert "const rows = this.diag.rows;" in JS
