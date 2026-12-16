"""#1170: POST /api/mode with a mode the aGate's list doesn't have is the caller's error:
422, nothing written, and no "Command refused" alert. A transport failure stays 502."""
import contextlib

import pytest
from fastapi.testclient import TestClient
from franklinwh_direct_connect_api.client import DirectConnectClient
from franklinwh_direct_connect_api.transport import TransportError

from franklinwh_direct_connect_bridge import alerts, app as app_module, client as client_module
from franklinwh_direct_connect_bridge import config, db, state

GW = "gw-1170"
G = f"?gateway={GW}"
MODES = {"current_id": 2, "list": [
    {"id": 1, "name": "Time-of-Use", "scheduling_type": 1},
    {"id": 2, "name": "Self-Consumption", "scheduling_type": 2},
    {"id": 3, "name": "Emergency Backup", "scheduling_type": 3}]}


class _FakeC:
    """The library's own resolver over a fixed 1726 mode list; records what is written."""
    resolve_mode_id = DirectConnectClient.resolve_mode_id

    def __init__(self):
        self.written, self.lists = [], 0

    def login(self):
        pass

    def mode_list(self):
        self.lists += 1
        return MODES

    def set_mode(self, mode):
        self.written.append(mode)
        return {"result": 0}


@pytest.fixture
def fake(monkeypatch):
    c = _FakeC()
    monkeypatch.setattr(client_module, "_client", lambda s, host=None: contextlib.nullcontext(c))
    monkeypatch.setattr(client_module, "mode_list_due", lambda host: None)
    return c


def test_an_unknown_name_raises_unknown_mode_and_writes_nothing(fake):
    with pytest.raises(client_module.UnknownMode, match="unknown mode 'Turbo'"):
        client_module.set_mode(config.get_settings(), "Turbo", host="192.0.2.1")
    assert fake.written == []


def test_a_known_name_is_written_as_its_id_with_no_second_list_read(fake):
    out = client_module.set_mode(config.get_settings(), "backup", host="192.0.2.1")
    assert fake.written == [3] and out["ok"] is True
    assert fake.lists == 3          # before, the resolve, after: set_mode itself reads none


def test_unknown_mode_is_still_a_value_error_for_other_callers():
    assert issubclass(client_module.UnknownMode, ValueError)


@pytest.fixture
def api(monkeypatch):
    alerts.reset()
    state.register_gateway(GW, "192.0.2.1", "Test")
    monkeypatch.setattr(client_module, "writes_enabled", lambda s: True)
    yield TestClient(app_module.create_app()), db.get_store(config.get_settings())
    state.unregister_gateway(GW)
    alerts.reset()


def _refused(st):
    return [a for a in st.alerts(open_only=True, limit=50) if a["code"] == "COMMAND_REFUSED"]


def test_the_endpoint_answers_422_with_no_alert(api, fake):
    c, st = api
    r = c.post("/api/mode" + G, json={"mode": "Turbo", "confirm": True})
    assert r.status_code == 422
    assert "unknown mode 'Turbo'" in r.json()["detail"] and "Self-Consumption" in r.json()["detail"]
    assert _refused(st) == [] and fake.written == []


def test_a_transport_failure_is_still_502_and_alerted(api, monkeypatch):
    c, st = api

    def boom(s, mode, host=None):
        raise TransportError("host is down")
    monkeypatch.setattr(client_module, "set_mode", boom)
    assert c.post("/api/mode" + G, json={"mode": "self", "confirm": True}).status_code == 502
    assert len(_refused(st)) == 1
