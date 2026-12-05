"""Home Assistant device hierarchy: Bridge → aGate → aPower (owner 2026-12-05).

Each aGate device names the bridge's own device as its ``via_device``; each aPower gets a
device of its own (``via_device`` the aGate) carrying its #1030 entities. Nothing that
existing installs rely on changes: the aGate device's identifiers and name, and every
entity's unique_id and object_id, are byte-identical to before. Serials are made up.
"""
import json

import pytest

from franklinwh_direct_connect_bridge import (client, config, ha_dashboard as hd, poller,
                                              state)
from franklinwh_direct_connect_bridge.publish import entities, identity, mqtt_scan
from franklinwh_direct_connect_bridge.publish.mqtt_publisher import MqttPublisher

NODE = "testagate0001"
SN = "TESTAGATE0001"
AP1, AP2 = "TESTAPOWER00000A11", "TESTAPOWER00000B22"
APS = {1: {"serial": AP1, "model": "aPower 2"}, 2: {"serial": AP2, "model": "aPower 2"}}


@pytest.fixture(autouse=True)
def _ids():
    identity.set_mode("fwh_dc")
    yield
    identity.set_mode(None)


def _cfgs(apowers=APS, device=None, **k):
    dev = device or entities.device_info(NODE, SN, "V1", model="aGate X-01-AU")
    return dict(entities.discovery_configs(NODE, dev, "fwh_dc", "homeassistant",
                                           list(entities.GROUPS), apowers=apowers, **k)[0])


# ── aGate → bridge ───────────────────────────────────────────────────────────────────
def test_agate_device_is_via_the_bridge_device():
    d = entities.device_info(NODE, SN)
    assert d["via_device"] == entities.bridge_device_info()["identifiers"][0]
    assert d["via_device"] == "franklinwh_fwh_dc_bridge"


def test_agate_identifiers_and_name_unchanged():
    d = entities.device_info(NODE, SN)
    assert d["identifiers"] == [f"fwh_dc_{NODE}"]
    assert d["name"] == "FranklinWH Direct GATE0001"
    assert entities.device_info(NODE, SN, moving=True)["identifiers"] == [
        f"fwh_dc_{NODE}", f"franklinwh_{NODE}"]
    identity.set_mode("legacy")
    assert entities.device_info(NODE, SN)["identifiers"] == [f"franklinwh_{NODE}"]


def test_every_unique_id_and_object_id_unchanged():
    """Same ids, topics and count with and without the aPower devices."""
    plain = dict(entities.discovery_configs(NODE, entities.device_info(NODE, SN), "fwh_dc",
                                            "homeassistant", list(entities.GROUPS))[0])
    with_aps = _cfgs()
    assert plain.keys() == with_aps.keys()
    for t, c in with_aps.items():
        key = t.split("/")[3]
        assert c["unique_id"] == f"fwh_dc_{NODE}_{key}" == plain[t]["unique_id"]
        assert c["object_id"] == f"franklinwh_{NODE}_{key}" == plain[t]["object_id"]


# ── the aPower devices ───────────────────────────────────────────────────────────────
def test_apower_entities_sit_on_their_own_device():
    c = _cfgs()
    d1 = c[f"homeassistant/sensor/fwh_dc_{NODE}/apower_1_soh_pct/config"]["device"]
    d2 = c[f"homeassistant/sensor/fwh_dc_{NODE}/apower_2_current_a/config"]["device"]
    assert d1["identifiers"] == [f"fwh_dc_{NODE}_apower_{AP1.lower()}"]
    assert d2["identifiers"] == [f"fwh_dc_{NODE}_apower_{AP2.lower()}"]
    assert d1["name"] == "aPower 0A11" and d2["name"] == "aPower 0B22"
    assert d1["model"] == "aPower 2"
    assert d1["manufacturer"] == entities.MANUFACTURER
    assert d1["serial_number"] == AP1
    assert d1["via_device"] == f"fwh_dc_{NODE}"
    # never the bridge's version as the aPower's firmware (2026-12-05); ownership is via_device
    assert "sw_version" not in d1
    # the gateway's own entities stay on the aGate device
    soc = c[f"homeassistant/sensor/fwh_dc_{NODE}/soc/config"]["device"]
    assert soc["identifiers"] == [f"fwh_dc_{NODE}"]
    assert c[f"homeassistant/sensor/fwh_dc_{NODE}/apower_count/config"]["device"] == soc


def test_apower_entity_names_drop_the_apower_prefix():
    c = _cfgs()
    assert c[f"homeassistant/sensor/fwh_dc_{NODE}/apower_1_soh_pct/config"]["name"] == "SoH"
    assert c[f"homeassistant/sensor/fwh_dc_{NODE}/apower_2_temp_max_c/config"]["name"] == \
        "Max Cell Temperature"
    # the definitions keep the full name: the Entities tab and the dashboard card use it
    assert next(e for e in entities.ENTITIES if e["key"] == "apower_1_soh_pct")["name"] == \
        "aPower 1 SoH"


def test_apower_serial_unknown_falls_back_to_its_id():
    c = _cfgs(apowers={1: {"serial": None, "model": None}})
    d = c[f"homeassistant/sensor/fwh_dc_{NODE}/apower_1_soh_pct/config"]["device"]
    assert d["identifiers"] == [f"fwh_dc_{NODE}_apower_1"]
    assert d["name"] == "aPower 1"
    assert "model" not in d and "serial_number" not in d
    # nothing known about it at all (purge / topic lists): the same fallback
    d = _cfgs(apowers=None)[f"homeassistant/sensor/fwh_dc_{NODE}/apower_3_soh_pct/config"]["device"]
    assert d["identifiers"] == [f"fwh_dc_{NODE}_apower_3"] and d["name"] == "aPower 3"


def test_apower_device_follows_the_agate_identity():
    moving = entities.device_info(NODE, SN, moving=True)
    d = _cfgs(device=moving)[f"homeassistant/sensor/fwh_dc_{NODE}/apower_1_soh_pct/config"]["device"]
    assert d["identifiers"] == [f"fwh_dc_{NODE}_apower_{AP1.lower()}",
                                f"franklinwh_{NODE}_apower_{AP1.lower()}"]
    identity.set_mode("legacy")
    c = dict(entities.discovery_configs(NODE, entities.device_info(NODE, SN), "p", "homeassistant",
                                        list(entities.GROUPS), apowers=APS)[0])
    d = c[f"homeassistant/sensor/{NODE}/apower_1_soh_pct/config"]["device"]
    assert d["identifiers"] == [f"franklinwh_{NODE}_apower_{AP1.lower()}"]
    assert d["via_device"] == f"franklinwh_{NODE}"


def test_poller_hands_the_listed_apowers_with_serial_and_model(monkeypatch):
    gw = state.GatewayState(id="gh", serial=SN, serial_locked=True)
    s = config.Settings()
    assert poller.ha_apowers(s, gw) == {}
    gw.apower_ids = [1, 2]
    gw.apower_serials = {1: AP1}
    monkeypatch.setattr(poller, "_apower_model", lambda st, g: "aPower 2")
    assert poller.ha_apowers(s, gw) == {1: {"serial": AP1, "model": "aPower 2", "firmware": None},
                                     2: {"serial": None, "model": "aPower 2", "firmware": None}}


class _Cells:
    def device_check(self):
        return {"devNum": 2, "devMap": [{"id": 1, "devSN": AP1, "checkResult": 1},
                                        {"id": 2, "devSN": AP2, "checkResult": 1}]}

    def device_ids(self):
        return [1, 2]

    def battery_cells(self, dev_id):
        return {"batSoh": 99.0}

    def device_states(self, dev_id):
        return {"bmsState": 5}


def test_device_read_keeps_each_apower_serial():
    units = client._apower_reads(_Cells())
    assert [u["serial"] for u in units] == [AP1, AP2]


# ── mocks ────────────────────────────────────────────────────────────────────────────
def test_mock_gateway_gets_the_same_hierarchy():
    mock = entities.device_info(NODE, SN, is_mock=True)
    c = _cfgs(device=mock, skip=entities.MOCK_ABSENT_KEYS)
    assert c[f"homeassistant/sensor/fwh_dc_{NODE}/soc/config"]["device"]["via_device"] == \
        "franklinwh_fwh_dc_bridge"
    d = c[f"homeassistant/sensor/fwh_dc_{NODE}/apower_1_soh_pct/config"]["device"]
    assert d["via_device"] == f"fwh_dc_{NODE}" and d["name"] == "aPower 0A11"


# ── cleanup ──────────────────────────────────────────────────────────────────────────
class _Client:
    def __init__(self):
        self.sent = []

    def publish(self, t, payload, qos=0, retain=False):
        self.sent.append((t, payload))


def _pub(ids, apowers):
    s = config.Settings()
    p = MqttPublisher(s, NODE, entities.device_info(NODE, SN),
                      groups=list(entities.GROUPS), skip=entities.apower_skip(ids),
                      apowers=apowers)
    p.client = _Client()
    return p


def test_an_apower_that_leaves_1105_is_cleared():
    p = _pub([1, 2], APS)
    p.set_skip(entities.apower_skip([1]), apowers={1: APS[1]})
    cleared = {t for t, pl in p.client.sent if pl == ""}
    assert cleared == {t for t in _cfgs() if "/apower_2_" in t}
    assert not any("/apower_1_" in t for t, _ in p.client.sent)   # unchanged: not re-sent


def test_apower_details_arriving_later_republish_its_configs():
    p = _pub([1], {1: {"serial": None, "model": None}})
    p.set_skip(entities.apower_skip([1]), apowers={1: APS[1]})
    sent = {t: pl for t, pl in p.client.sent}
    assert sent and all("/apower_1_" in t for t in sent)
    assert json.loads(next(iter(sent.values())))["device"]["name"] == "aPower 0A11"
    p.client.sent.clear()
    p.set_skip(entities.apower_skip([1]), apowers={1: APS[1]})
    assert p.client.sent == []                                     # nothing changed


def test_apower_devices_are_ours_and_live_for_the_scans():
    msgs = {t: json.dumps(c).encode() for t, c in _cfgs().items()}
    out = mqtt_scan.find_orphans(msgs, [NODE], "homeassistant")
    assert out["orphan_topics"] == [] and out["foreign"] == []
    r = mqtt_scan.analyze(msgs, identity.device_ident(NODE), "homeassistant", NODE)
    assert r["foreign_count"] == 0 and not r["collision"]
    assert identity.node_of(f"fwh_dc_{NODE}_apower_{AP1.lower()}") == NODE
    assert identity.node_of(f"franklinwh_{NODE}_apower_1") == NODE


def test_legacy_nodes_ignore_apower_devices():
    identity.set_mode("legacy")
    msgs = {t: json.dumps(c).encode() for t, c in _cfgs().items()}
    identity.set_mode("fwh_dc")
    got = identity.legacy_nodes(config.Settings(), collect=lambda *a, **k: (msgs, None))
    assert got == {NODE}


# ── the dashboard card (#1028) ───────────────────────────────────────────────────────
def test_dashboard_card_finds_apower_entities_by_unique_id():
    rows = [r for r in hd.rows_for_node(NODE, list(entities.GROUPS))
            if r["key"] in ("apower_1_soh_pct", "apower_2_voltage_v")]
    ids = {"apower_1_soh_pct": "sensor.apower_0a11_soh",
           "apower_2_voltage_v": "sensor.apower_0b22_voltage"}
    registry = {f"fwh_dc_{NODE}_{k}": v for k, v in ids.items()}
    agate_ids = {"sensor.franklinwh_direct_gate0001_state_of_charge"}
    found, missing = hd.resolve_ids(rows, set(ids.values()) | agate_ids, agate_ids,
                                    registry=registry)
    assert {f["key"]: f["entity_id"] for f in found} == ids and missing == []


def test_dashboard_card_lists_only_the_apowers_the_gateway_reports():
    """VM check: a one-aPower site had aPower 2–15 rows "published but not found" (70)."""
    rows = hd.rows_for_node(NODE, list(entities.GROUPS), apowers={1: {"serial": AP1}})
    keys = {r["key"] for r in rows}
    assert "apower_1_soh_pct" in keys
    assert not any(k.startswith(f"apower_{n}_") for n in range(2, 16) for k in keys)
    assert "apower_count" in keys                                   # the gateway's own
    # before the first device read: none, as publishing
    assert not any(r.get("apower") for r in hd.rows_for_node(NODE, apowers={}))


def test_dashboard_card_finds_apower_rows_on_the_apower_device():
    """Without the registry: by the aPower device's name and the published entity name."""
    rows = hd.rows_for_node(NODE, list(entities.GROUPS), apowers={1: {"serial": AP1}})
    ids = {"sensor.franklinwh_direct_gate0001_state_of_charge", "sensor.apower_0a11_soh",
           "sensor.apower_0a11_voltage"}
    found, missing = hd.resolve_ids(rows, ids, {"sensor.franklinwh_direct_gate0001_state_of_charge"})
    got = {f["key"]: f["entity_id"] for f in found}
    assert got["apower_1_soh_pct"] == "sensor.apower_0a11_soh"
    assert got["apower_1_voltage_v"] == "sensor.apower_0a11_voltage"
    assert not any(m["key"].startswith("apower_2_") for m in missing)


def test_dashboard_card_on_a_one_apower_site_has_no_missing_apower_2_to_15(
        tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from franklinwh_direct_connect_bridge import app as app_module, db, environment, ha_instances
    from franklinwh_direct_connect_bridge.db import MetricsStore
    st = MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(environment, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "_settings", None)
    monkeypatch.setattr(db, "get_store", lambda s: st)
    state.reset_gateways()
    try:
        st.create_ha_instance(ha_id="self", name="HA", base_url="http://supervisor/core",
                              token="t", is_default=True)
        gw = state.register_gateway("g1", "192.0.2.110", "aGate")
        gw.serial = SN
        gw.apower_ids, gw.apower_serials = [1], {1: AP1}
        have = ["sensor.franklinwh_direct_gate0001_state_of_charge", "sensor.apower_0a11_soh"]
        monkeypatch.setattr(ha_instances, "states", lambda u, t: [{"entity_id": e} for e in have])
        monkeypatch.setattr(ha_instances, "device_entity_ids", lambda u, t, i: have[:1])
        monkeypatch.setattr(ha_instances, "entity_registry_ids", lambda u, t: {})
        r = TestClient(app_module.create_app()).get(
            "/api/ha/dashboard-yaml?gateway=g1&diagnostics=true").json()
        names = [m["name"] for m in r["missing"]]
        assert not any(n.startswith(f"aPower {k} ") for k in range(2, 16) for n in names)
        assert "sensor.apower_0a11_soh" in r["yaml"]
    finally:
        state.reset_gateways()
