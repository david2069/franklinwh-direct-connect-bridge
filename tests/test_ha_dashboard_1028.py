"""#1028: the Dashboard card missed entities whose ids don't follow ``<device prefix>_<slug
of name>`` and mixed up "Command Power %" with "Command Power".

``resolve_ids`` matched by the friendly-name slug. Now each row is matched by its
**unique_id**, read from Home Assistant's entity registry; the slug / object_id match is
the fallback when the registry can't be read. Serials below are made up.
"""
import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import (app as app_module, config, db, environment,
                                              ha_dashboard as hd, ha_instances, state)
from franklinwh_direct_connect_bridge.db import MetricsStore
from franklinwh_direct_connect_bridge.publish import entities as ents, identity

SERIAL = "10060006A0000000ABCD1234"
NODE = SERIAL.lower()
TAIL = "abcd1234"
PFX = f"franklinwh_direct_{TAIL}"

#: As the owner's HA had them: most under the device prefix, some re-id'd to
#: ``agate_<serial>_…``, and Command Power % with HA's collision suffix.
IDS = {
    "mode": f"sensor.{PFX}_operating_mode",
    "operating_mode": f"select.agate_{NODE}_operating_mode_control",
    "ambient_temp_c": f"sensor.agate_{NODE}_ambient_temperature",
    "device_firmware": f"sensor.agate_{NODE}_firmware_version",
    "soc": f"sensor.{PFX}_state_of_charge",
    "battery_command_power": f"number.{PFX}_command_power",
    "battery_command_power_pct": f"number.{PFX}_command_power_2",
    "bridge_problem": f"binary_sensor.{PFX}_bridge_problem",
}


def _registry(ns="fwh_dc"):
    """unique_id -> entity_id, as :func:`ha_instances.entity_registry_ids` returns it."""
    return {f"{ns}_{NODE}_{k}": v for k, v in IDS.items()}


def _rows():
    return [r for r in hd.rows_for_node(NODE) if r["key"] in IDS]


@pytest.fixture(autouse=True)
def _identity():
    identity.set_mode("fwh_dc")
    yield
    identity.set_mode(None)


def test_rows_carry_their_unique_ids():
    r = next(r for r in hd.rows_for_node(NODE) if r["key"] == "soc")
    assert r["unique_ids"][0] == identity.unique_id(NODE, "soc") == f"fwh_dc_{NODE}_soc"
    assert f"franklinwh_{NODE}_soc" in r["unique_ids"]       # the pre-#252 spelling


def test_renamed_ids_are_found_by_unique_id():
    states = set(IDS.values())
    found, missing = hd.resolve_ids(_rows(), states, set(states), registry=_registry())
    got = {f["key"]: f["entity_id"] for f in found}
    assert missing == []
    assert got["operating_mode"] == f"select.agate_{NODE}_operating_mode_control"
    assert got["ambient_temp_c"] == f"sensor.agate_{NODE}_ambient_temperature"
    assert got["device_firmware"] == f"sensor.agate_{NODE}_firmware_version"


def test_legacy_unique_ids_are_found_too():
    states = set(IDS.values())
    found, missing = hd.resolve_ids(_rows(), states, registry=_registry("franklinwh"))
    assert missing == [] and len(found) == len(IDS)


def test_command_power_pct_is_not_command_power():
    states = set(IDS.values())
    found, _ = hd.resolve_ids(_rows(), states, set(states), registry=_registry())
    got = {f["key"]: f["entity_id"] for f in found}
    assert got["battery_command_power"] == f"number.{PFX}_command_power"
    assert got["battery_command_power_pct"] == f"number.{PFX}_command_power_2"


def test_command_power_pct_without_the_registry_is_not_command_power():
    """Fallback: two names with one slug must not both take the same entity."""
    states = set(IDS.values())
    found, _ = hd.resolve_ids(_rows(), states, set(states))
    got = {f["key"]: f["entity_id"] for f in found}
    assert got["battery_command_power"] != got["battery_command_power_pct"]
    assert got["battery_command_power_pct"] == f"number.{PFX}_command_power_2"


def test_registry_id_without_a_state_is_missing_not_guessed():
    states = set(IDS.values()) - {IDS["operating_mode"]}
    found, missing = hd.resolve_ids(_rows(), states, registry=_registry())
    assert "operating_mode" in {m["key"] for m in missing}


def test_a_registry_hit_is_not_reused_by_the_slug_fallback():
    """Command Power % is not in the registry (not published): the slug fallback must not
    hand it Command Power's entity."""
    reg = {k: v for k, v in _registry().items() if not k.endswith("_pct")}
    states = set(IDS.values()) - {IDS["battery_command_power_pct"]}
    found, missing = hd.resolve_ids(_rows(), states, set(states), registry=reg)
    assert "battery_command_power_pct" in {m["key"] for m in missing}


def test_bridge_problem_is_a_row_whatever_the_groups():
    for groups in (None, ["core"]):
        r = [r for r in hd.rows_for_node(NODE, groups) if r["key"] == "bridge_problem"]
        assert len(r) == 1 and r[0]["domain"] == "binary_sensor"
        assert r[0]["name"] == "Bridge problem" and r[0]["group"] == "diagnostic"


def test_every_published_gateway_entity_has_a_row():
    """Each discovery config this gateway publishes is on the card (when its group is)."""
    cfgs, _s, _a = ents.discovery_configs(NODE, {}, "p", "homeassistant")
    published = {c["unique_id"] for _t, c in cfgs}
    rows = {r["unique_ids"][0] for r in hd.rows_for_node(NODE)
            if r["key"] not in {b["key"] for b in ents.BRIDGE_STATUS_ENTITIES}}
    assert published == rows


# --- the endpoint -----------------------------------------------------------------------

@pytest.fixture
def ctx(tmp_path, monkeypatch):
    st = MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(environment, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "_settings", None)
    monkeypatch.setattr(db, "get_store", lambda s: st)
    state.reset_gateways()
    st.create_ha_instance(ha_id="self", name="HA", base_url="http://supervisor/core",
                          token="t", is_default=True)
    gw = state.register_gateway("g1", "192.0.2.110", "aGate")
    gw.serial = SERIAL
    monkeypatch.setattr(ha_instances, "states",
                        lambda u, t: [{"entity_id": e} for e in IDS.values()])
    monkeypatch.setattr(ha_instances, "device_entity_ids", lambda u, t, i: list(IDS.values()))
    # These tests are about matching ids, not about which entities are skipped (#1055):
    # nothing skipped, so the Modbus command rows are expected as before.
    from franklinwh_direct_connect_bridge import poller
    monkeypatch.setattr(poller, "ha_skip", lambda s, g: frozenset())
    yield gw
    state.reset_gateways()


def _card(diagnostics=True):
    c = TestClient(app_module.create_app())
    q = "&diagnostics=true" if diagnostics else ""
    return c.get(f"/api/ha/dashboard-yaml?gateway=g1{q}").json()


def test_operating_mode_select_is_in_controls(ctx, monkeypatch):
    monkeypatch.setattr(ha_instances, "entity_registry_ids", lambda u, t: _registry())
    y = _card()["yaml"]
    controls = y[y.index("— Controls"):y.index("— Diagnostics")]
    assert f"select.agate_{NODE}_operating_mode_control" in controls
    assert f"binary_sensor.{PFX}_bridge_problem" in y[y.index("— Diagnostics"):]
    assert f"number.{PFX}_command_power_2" in y


def test_registry_that_cannot_be_read_falls_back_to_names(ctx, monkeypatch):
    def boom(u, t):
        raise ConnectionError("websocket refused")
    monkeypatch.setattr(ha_instances, "entity_registry_ids", boom)
    d = _card()
    assert f"sensor.{PFX}_state_of_charge" in d["yaml"]
    assert f"number.{PFX}_command_power_2" in d["yaml"]
    assert d["errors"] == {}


def test_entity_registry_ids_reads_mqtt_rows(monkeypatch):
    calls = {}

    class FakeWs:
        def __init__(self, **kw):
            calls["kw"] = kw

        def __enter__(self): return self
        def __exit__(self, *a): return False

        def call(self, payload):
            calls["payload"] = payload
            return [{"platform": "mqtt", "unique_id": "fwh_dc_n_soc",
                     "entity_id": "sensor.x_soc"},
                    {"platform": "zha", "unique_id": "fwh_dc_n_grid_w",
                     "entity_id": "sensor.other"}]
    from franklinwh_direct_connect_bridge import ha_supervisor
    monkeypatch.setattr(ha_supervisor, "WsSession", FakeWs)
    got = ha_instances.entity_registry_ids("http://ha.local:8123", "t")
    assert got == {"fwh_dc_n_soc": "sensor.x_soc"}
    assert calls["payload"] == {"type": "config/entity_registry/list"}
    assert calls["kw"]["url"] == "http://ha.local:8123" and calls["kw"]["token"] == "t"
    ha_instances.entity_registry_ids("http://supervisor/core", "t")
    assert "url" not in calls["kw"]                     # the Supervisor's own proxy
