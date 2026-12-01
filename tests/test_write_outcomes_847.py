"""#847: every write that reaches the aGate answers {ok, confirmed, detail} on top of what
it returned before. ok = accepted (the reply code checked); confirmed = read back as
changed, None when this call can't read it back; detail = one plain sentence."""
import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import app as app_module, client as client_module, state

GW = "gw-847"
G = f"?gateway={GW}"


@pytest.fixture
def c(monkeypatch):
    state.register_gateway(GW, "10.0.0.1", "Test")
    monkeypatch.setattr(client_module, "writes_enabled", lambda s: True)
    yield TestClient(app_module.create_app())
    state.unregister_gateway(GW)


def _shape(d):
    assert {"ok", "confirmed", "detail"} <= set(d), d
    assert isinstance(d["ok"], bool) and d["confirmed"] in (True, False, None)
    assert isinstance(d["detail"], str) and d["detail"]
    return d


def test_mode_changed_is_confirmed(c, monkeypatch):
    monkeypatch.setattr(client_module, "set_mode", lambda s, m, host=None: {
        "ok": True, "result": 0, "current_id_before": 2, "current_id_after": 3})
    d = _shape(c.post("/api/mode" + G, json={"mode": "tou", "confirm": True}).json())
    assert d["ok"] and d["confirmed"] is True and d["current_id_after"] == 3   # old fields kept


def test_mode_unchanged_is_not_claimed(c, monkeypatch):
    monkeypatch.setattr(client_module, "set_mode", lambda s, m, host=None: {
        "ok": True, "result": 0, "current_id_before": 2, "current_id_after": 2})
    d = _shape(c.post("/api/mode" + G, json={"mode": "tou", "confirm": True}).json())
    assert d["confirmed"] is None and "unchanged" in d["detail"]


def test_a_refusal_says_so(c, monkeypatch):
    monkeypatch.setattr(client_module, "set_mode", lambda s, m, host=None: {
        "ok": False, "result": 3, "current_id_before": 2, "current_id_after": 2})
    d = _shape(c.post("/api/mode" + G, json={"mode": "tou", "confirm": True}).json())
    assert d["ok"] is False and d["confirmed"] is False and "Refused" in d["detail"] and "3" in d["detail"]


def test_cloud_set_mode_and_grid_status(c, monkeypatch):
    monkeypatch.setattr(client_module, "set_mode", lambda s, m, host=None: {
        "ok": True, "result": 0, "current_id_before": 1, "current_id_after": 2})
    _shape(c.post("/api/cloud/set-mode" + G, json={"requestedOperatingMode": 2, "confirm": True}).json())
    monkeypatch.setattr(client_module, "set_offgrid", lambda s, on, soc, host=None: {"ok": True, "result": 0})
    d = _shape(c.post("/api/cloud/grid-status" + G, json={"status": "NORMAL", "confirm": True}).json())
    assert d["confirmed"] is None


def test_der_comms_applies_after_a_delay(c, monkeypatch):
    monkeypatch.setattr(client_module, "set_der_comms", lambda *a, **k: {"result": 0, "prior_der_comms": {}})
    d = _shape(c.post("/api/der-comms" + G, json={"sunspec_modbus": True}).json())
    assert d["ok"] and d["confirmed"] is None and "delay" in d["detail"]


def test_reboot(c, monkeypatch):
    monkeypatch.setattr(client_module, "reboot", lambda s, host=None: {"dropped": True, "detail": "reset by peer"})
    d = _shape(c.post("/api/reboot" + G, json={"confirm": True}).json())
    assert d["confirmed"] is None and d["dropped"] is True


@pytest.mark.parametrize("confirmed", [True, False])
def test_generator_keeps_the_librarys_read_back(c, monkeypatch, confirmed):
    lib = {"ok": True, "result": 0, "confirmed": confirmed, "mismatched": {} if confirmed else {"genStartElec": {}}}
    monkeypatch.setattr(client_module, "set_generator_soc", lambda *a, **k: dict(lib))
    monkeypatch.setattr(client_module, "set_generator_window", lambda *a, **k: dict(lib))
    monkeypatch.setattr(client_module, "set_generator_exercise", lambda *a, **k: dict(lib))
    for r in (c.put("/api/generator/soc" + G, json={"start_below": 20, "stop_above": 80}),
              c.put("/api/generator/window/1" + G, json={"enabled": True, "start": "01:00", "end": "02:00"}),
              c.put("/api/generator/exercise" + G, json={})):
        assert _shape(r.json())["confirmed"] is confirmed, r.json()


def test_circuit_power_and_discarded_schedule(c, monkeypatch):
    monkeypatch.setattr(client_module, "set_smart_circuit", lambda s, n, on, host=None: {
        "ok": True, "result": 0, "confirmed": True})
    assert _shape(c.post("/api/circuits/1/power" + G, json={"on": True}).json())["confirmed"] is True
    monkeypatch.setattr(client_module, "set_circuit_schedule", lambda *a, **k: {
        "ok": False, "result": 0, "confirmed": False, "discarded": True})
    d = _shape(c.put("/api/circuits/1/schedule" + G, json={"windows": []}).json())
    assert d["confirmed"] is False and "discard" in d["detail"]
