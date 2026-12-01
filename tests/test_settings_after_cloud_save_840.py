"""#840: saving the cloud sign-in dropped the Settings object, so everything given it at
startup (the Notifier's on/off among them) kept reading the old one. Push notifications
switched on afterwards stayed off until a restart. The saved keys now go onto the same
object."""
import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import app as app_module, cloud_status, config, environment, state


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(environment, "DATA_DIR", str(tmp_path))
    config._settings = None
    config.save_override("allow_writes", True)
    gw = state.GatewayState(id="gw-a", label="A", configured_host="192.0.2.1",
                            active_host="192.0.2.1", serial="SNMINE", serial_locked=True)
    monkeypatch.setitem(state._gateways, "gw-a", gw)
    monkeypatch.setattr(cloud_status, "verify_credentials",
                        lambda e, p, g: {"ok": True, "gateway": "SNMINE", "gateways": ["SNMINE"]})
    yield TestClient(app_module.create_app())
    config._settings = None


def test_push_switched_on_after_the_cloud_sign_in_reaches_the_startup_settings(api):
    startup = config.get_settings()                 # what the Notifier was built with
    startup.ha_notify = False                       # a new install: no HA instance yet
    r = api.post("/api/setup/cloud", json={"email": "a@b.c", "password": "x", "gateway": "snmine"})
    assert r.json()["saved"] is True
    assert config.get_settings() is startup
    assert startup.fwh_cloud_email == "a@b.c"       # the sign-in still takes effect now
    assert api.put("/api/settings", json={"ha_notify": True}).status_code == 200
    assert startup.ha_notify is True
