"""#1078 phase 1: the owner's names for Network's sub-tabs and Cloud info's cards (approved
2026-12-06: *"WiFi sub-tab should be Gateway to Cloud (Ethernet/WiFi/4G) and Cloud should
be Cloud Info - top card is Gateway IOT Service (telemetry) and bottom is FranklinWH Cloud
API"*), in Sentence case. Machine values (view ids 'wifi' / 'cloud', data-testids, the
saved sub-tab) stay as they are.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
NET = (ROOT / "templates" / "tabs" / "network.html").read_text()
APP = (ROOT / "static" / "js" / "app.js").read_text()


def test_sub_tabs_are_renamed():
    assert "@click=\"setView('wifi')\">Gateway to cloud</button>" in NET
    assert "@click=\"setView('cloud')\">Cloud info</button>" in NET
    assert ">Wi-Fi</button>" not in NET


def test_sidebar_children_use_the_same_names_and_keep_their_ids():
    assert "{ id: 'wifi', label: 'Gateway to cloud' }" in APP
    assert "{ id: 'cloud', label: 'Cloud info' }" in APP


def test_cloud_info_cards_are_renamed():
    assert '<div class="card-label">Gateway IoT service' in NET
    assert "telemetry" in NET[NET.index("Gateway IoT service"):NET.index("Gateway IoT service") + 200]
    assert 'style="margin-bottom:0">FranklinWH Cloud API' in NET
    assert '<div class="card-label">AWS IoT' not in NET and ">CloudFront edge <span" not in NET


def test_machine_values_unchanged():
    assert 'data-testid="network-view-wifi"' in NET and 'data-testid="network-view-cloud"' in NET
    assert "setView('wifi')" in NET and "setView('cloud')" in NET
