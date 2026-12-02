"""#770 step 5 (owner 2026-12-01: "Yes go ahead"): the Home Assistant states of Battery State
(battery_status) and the network entities (net_*) are Sentence case, like the other
Title/Sentence-case states beside them. Breaking for automations matching the old words, so
the release notes say so. The scheduler's own battery.status sensor is unchanged."""
from franklinwh_direct_connect_bridge import scheduler
from franklinwh_direct_connect_bridge.publish import entities
from franklinwh_direct_connect_bridge.publish.network import network_state


def test_battery_status_is_sentence_case():
    for w, want in ((-500, "Charging"), (500, "Discharging"), (0, "Standby")):
        assert entities.build_state({"p_fhp": w}, {})["battery_status"] == want


def test_network_states_are_sentence_case():
    off = network_state({}, {"awsStatus": 0}, {}, None)
    assert off["net_if_eth0"] == "Off" and off["net_in_use"] == "None"
    assert off["net_available"] == "None" and off["net_fallback"] == "None"
    assert off["net_write_safety"] == "Single path" and off["net_cloud"] == "Not connected"
    on = network_state({"EthConnectRouterStatus": 1}, {"awsStatus": 1, "eth0": {"ip": "192.0.2.5"},
                                                        "wifi": {"ip": "192.0.2.6"}},
                       {"ethernet0NetSwitch": 1, "wifiNetSwitch": 1}, None)
    assert on["net_if_eth0"] == "Active" and on["net_if_wifi"] in ("Available", "Active")
    assert on["net_write_safety"] == "Redundant" and on["net_cloud"] == "Connected"


def test_the_schedulers_battery_status_sensor_is_unchanged():
    src = open(scheduler.__file__).read()
    assert 'out["battery.status"] = "charging" if pw < 0 else "discharging" if pw > 0 else "standby"' in src
