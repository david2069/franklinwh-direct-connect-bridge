"""An empty 1901 answer is "no generator data" (200, available false), not a 502.

G1 on release/0.5.81 (HAOS VM, mock gateway): /api/generator answered 502 three times,
because franklinwh-direct-connect-api 0.10.2+ raises EmptyReply for the Emulator's empty
1901 reply. The endpoint's own rule: 502 is for an aGate that was asked and did not answer.
"""
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import app as app_module, client, state


def _get(monkeypatch, exc):
    def boom(*a, **k):
        raise exc
    monkeypatch.setattr(client, "generator", boom)
    state.register_gateway("gw-gen", "192.0.2.10", "Test aGate")
    try:
        return TestClient(app_module.create_app()).get("/api/generator?gateway=gw-gen")
    finally:
        state.unregister_gateway("gw-gen")


def test_an_empty_answer_is_no_generator_data(monkeypatch):
    from franklinwh_direct_connect_api import EmptyReply
    r = _get(monkeypatch, EmptyReply(1901, {'opt': 0, 'result': 0}))
    assert r.status_code == 200
    assert r.json() == {"available": False, "enabled": False,
                        "reason": "The aGate answered without generator data."}


def test_no_answer_is_still_a_502(monkeypatch):
    r = _get(monkeypatch, TimeoutError("no frame 1902 within 20s"))
    assert r.status_code == 502
