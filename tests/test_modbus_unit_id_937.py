"""#937 (owner 2026-12-02): the Modbus client's unit id was hard-coded to 2. It is now a
setting per gateway (default 2, 1–247), used for every Modbus client connection and the
Test button, and Control says "default" or "set" for it, never "auto"."""
import json
import pathlib

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import app as app_module
from franklinwh_direct_connect_bridge import battery_control as bc
from franklinwh_direct_connect_bridge import db, state

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"


@pytest.fixture(autouse=True)
def _fresh():
    state.reset_gateways(); bc.set_unit_ids({})
    yield
    state.reset_gateways(); bc.set_unit_ids({})


def test_the_default_is_2_and_a_gateway_can_have_its_own():
    state.register_gateway("gA", "10.0.0.1", "A")
    state.register_gateway("gB", "10.0.0.2", "B")
    assert bc.unit_id_for("10.0.0.1") == 2
    bc.set_unit_ids({"gB": 7})
    assert bc.unit_id_for("10.0.0.1") == 2 and bc.unit_id_for("10.0.0.2") == 7
    assert bc.unit_id_for("10.0.0.2:9000") == 7          # the gateway's host:port


def test_every_connection_uses_it(monkeypatch):
    state.register_gateway("gB", "10.0.0.2", "B")
    bc.set_unit_ids({"gB": 9})
    seen = {}

    class Ctl:
        def __init__(self, host, port=502, unit_id=None, persistent=True):
            seen.update(host=host, unit_id=unit_id)

        def connect(self):
            return False
    monkeypatch.setattr(bc, "_lib", lambda: (Ctl, object))
    monkeypatch.setattr(bc, "_no_connect_writes", lambda c: None)
    with pytest.raises(Exception):
        bc._connect("10.0.0.2")
    assert seen == {"host": "10.0.0.2", "unit_id": 9}


@pytest.fixture
def c(tmp_path, monkeypatch):
    st = db.MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(db, "get_store", lambda *a, **k: st)
    state.register_gateway("gA", "10.0.0.1", "A")
    return TestClient(app_module.create_app()), st


def test_the_api_sets_reads_and_clears_it(c):
    client, st = c
    r = client.put("/api/modbus?gateway=gA", json={"unit_id": 5})
    assert r.status_code == 200 and r.json()["unit_id"] == 5 and r.json()["unit_id_set"] is True
    assert json.loads(st.get_config("modbus_unit_ids", "{}")) == {"gA": 5}
    g = client.get("/api/modbus?gateway=gA").json()
    assert g["unit_id"] == 5 and g["unit_id_set"] is True
    r = client.put("/api/modbus?gateway=gA", json={"unit_id": 0})      # 0 = back to the default
    assert r.json()["unit_id"] == 2 and r.json()["unit_id_set"] is False
    assert client.put("/api/modbus?gateway=gA", json={"unit_id": 248}).status_code == 422


def test_control_has_the_field_and_no_auto_for_the_unit():
    html = (PKG / "templates/tabs/settings.html").read_text()
    assert 'data-testid="modbus-unit-id"' in html
    assert "$store.app.modbus.unit_id_set ? 'set' : 'default'" in html
    js = (PKG / "static/js/app.js").read_text()
    body = js[js.index("async saveModbusOverride()"):js.index("async saveModbusOverride()") + 900]
    assert "unit_id" in body
