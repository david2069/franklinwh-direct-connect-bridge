"""#875: generator writes on a site with no generator answer 409, not 500.

franklinwh-direct-connect-api 0.7.0 raises ``AccessoryNotInstalled`` before sending
anything while ``genEn`` is not 1. The fake client here raises it, so neither the
library release nor an aGate is needed.
"""
import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import client as c, state
from franklinwh_direct_connect_bridge.app import create_app

GW = "gw-gen875"
G = f"?gateway={GW}"
MSG = "generator is not installed (genEn=0); nothing was sent"


@pytest.fixture(autouse=True)
def _gateway(monkeypatch):
    state.register_gateway(GW, "192.0.2.10", "Home")
    monkeypatch.setattr(c, "writes_enabled", lambda s: True)

    def raise_(*a, **kw):
        raise c.AccessoryNotInstalled(MSG)
    for name in ("set_generator_window", "set_generator_exercise", "set_generator_soc"):
        monkeypatch.setattr(c, name, raise_)
    yield


@pytest.mark.parametrize("path,body", [
    ("/api/generator/window/1", {"enabled": True, "start": "02:00", "end": "03:00"}),
    ("/api/generator/exercise", {"every_days": 14}),
    ("/api/generator/soc", {"start_below": 20, "stop_above": 80}),
])
def test_write_without_a_generator_answers_409_with_the_reason(path, body):
    r = TestClient(create_app(), raise_server_exceptions=False).put(path + G, json=body)
    assert r.status_code == 409
    assert r.json()["detail"] == MSG


def test_accessory_not_installed_is_a_runtime_error():
    assert issubclass(c.AccessoryNotInstalled, RuntimeError)
