"""Importing another bridge's schedules: its HA instance id (the Modbus Bridge says ``local``)
need not exist here. With one HA instance on this bridge the import uses it, for HA actions
and ``ha:<instance>:<entity>`` conditions alike; with none or several it warns, because the
action would be skipped and the condition read as missing."""
from franklinwh_direct_connect_bridge import scheduler as s

T = s.IMPORT_TYPE_AUTOMATIONS
E = {"name": "EV", "action": "none", "trigger_kind": "interval", "trigger_spec": {"every_seconds": 1800},
     "when_spec": {}, "entry_conditions": {"match": "ALL", "conditions": [
         {"sensor": "ha:local:binary_sensor.gun", "op": "==", "value": 0}]},
     "ha_actions": [{"kind": "entity", "instance_id": "local", "entity_id": "select.mode",
                     "service": "select_option", "data": {}, "when": "fire"}]}


def test_one_ha_instance_here_is_used():
    m = s.import_entries(T, [E], instances=["ha1"])[0]
    assert m["ha_actions"][0]["instance_id"] == "ha1"
    assert m["conditions"][0]["sensor"] == "ha:ha1:binary_sensor.gun"


def test_a_known_instance_is_kept():
    m = s.import_entries(T, [E], instances=["local", "ha2"])[0]
    assert m["ha_actions"][0]["instance_id"] == "local"


def test_an_unknown_instance_with_several_here_is_a_warning():
    m = s.normalize_spec(s.import_entries(T, [E], instances=["ha1", "ha2"])[0])
    rep = s.validate_import(m, gateway_ids=set(), device_ids=set(), exposed_ha=set(),
                            instance_ids={"ha1", "ha2"})
    assert any("HA instance 'local'" in w for w in rep["warnings"])
