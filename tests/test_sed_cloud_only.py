"""Owner, 2026-12-10: "You ll need to mark that switch mode as cloud only . Do we disable
Cloud or Modbus functions when they're not configured ?"

Smart Energy Dispatch is switched only through the FranklinWH Cloud API (#1145). So it has
the Cloud marker wherever it is offered, as Reserve SoC has, and Home Assistant's Operating Mode select
offers it only when the Cloud API can act for the gateway, as cloud entities are published
only then (#711). While it is the active mode it stays an option, so the select's state is
one of its options."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from franklinwh_direct_connect_bridge import client, config, poller, sed_switch
from franklinwh_direct_connect_bridge.publish import entities

PKG = Path(poller.__file__).parent
SED = "Smart Energy Dispatch"


def _gw(current_id: int):
    ml = {"current_id": current_id, "list": [
        {"id": 1, "name": "Time-of-Use", "scheduling_type": 1, "reserved_soc": 20},
        {"id": 2, "name": "Self-Consumption", "scheduling_type": 2, "reserved_soc": 20},
        {"id": 3, "name": "Emergency Backup", "scheduling_type": 3, "reserved_soc": 100},
        {"id": 4, "name": SED, "scheduling_type": 7, "reserved_soc": 20},
    ]}
    summ = {"ok": True, "mode": {"current_id": current_id, "modes": client.modes_from_list(ml)}}
    return SimpleNamespace(id="gw-co", last_summary=summ, serial="TESTAGATE0004",
                           serial_locked=True, is_mock=False)


@pytest.fixture
def no_cloud(monkeypatch):
    monkeypatch.setattr(sed_switch, "refusal", lambda s, gw: sed_switch.NO_CLOUD)


@pytest.fixture
def cloud(monkeypatch):
    monkeypatch.setattr(sed_switch, "refusal", lambda s, gw: None)


def _opts(gw):
    return poller.ha_facts(config.get_settings(), gw)["mode_options"]


def test_without_the_cloud_api_the_select_does_not_offer_it(no_cloud):
    assert SED in entities.mode_options(_gw(2).last_summary)          # the aGate lists it
    assert _opts(_gw(2)) == ["Time-of-Use", "Self-Consumption", "Emergency Backup"]


def test_with_the_cloud_api_it_is_offered(cloud):
    assert SED in _opts(_gw(2))


def test_while_it_is_active_it_stays_an_option(no_cloud):
    # switched in the FranklinWH app: the select shows it, and picking it is a no-op
    assert entities.active_mode_name(_gw(4).last_summary) == SED
    assert SED in _opts(_gw(4))


def test_an_unreadable_cloud_check_does_not_offer_it(monkeypatch):
    def boom(s, gw):
        raise RuntimeError("store unavailable")
    monkeypatch.setattr(sed_switch, "refusal", boom)
    assert SED not in _opts(_gw(2))


def test_before_the_mode_list_is_read_nothing_changes(no_cloud):
    gw = SimpleNamespace(id="gw-co", last_summary=None)
    assert _opts(gw) is None


def test_it_is_marked_cloud_only_wherever_it_is_offered():
    js = (PKG / "static/js/app.js").read_text()
    assert "modeCloudOnly(name) {\n      return name === 'Smart Energy Dispatch';" in js
    assert "cloudOnly: this.modeCloudOnly(m.name)," in js
    for path, testid in (("templates/partials/topbar.html", "topbar-mode-cloud-only"),
                         ("templates/tabs/control.html", "control-mode-sed-cloud-only"),
                         ("templates/tabs/dashboard.html", "dash-mode-cloud-only")):
        html = (PKG / path).read_text()
        # the Cloud marker Reserve SoC already has: "Cloud", or "needs Cloud" without it
        assert (f'data-testid="{testid}">{{% with kind=\'cloud\', label=\'Cloud\' %}}'
                "{% include 'partials/cap-marker.html' %}") in html, path
