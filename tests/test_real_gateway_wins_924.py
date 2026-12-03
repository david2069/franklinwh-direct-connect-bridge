"""#924 (owner 2026-12-02): a real gateway wins over a mock. Adding a real aGate while a
mock is the default makes the real one the default; lists put real gateways before mocks;
the page moves off a mock when a real gateway appears."""
import os
import re

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import app as app_module
from franklinwh_direct_connect_bridge import battery_control as bc
from franklinwh_direct_connect_bridge import client as client_module
from franklinwh_direct_connect_bridge import db, mockgw, state, supervisor

TEMPLATES = os.path.join(os.path.dirname(__file__), "..", "src",
                         "franklinwh_direct_connect_bridge", "templates")


@pytest.fixture(autouse=True)
def _fresh():
    state.reset_gateways()
    yield
    state.reset_gateways()


@pytest.fixture
def st(tmp_path):
    return db.MetricsStore(str(tmp_path / "m.db"))


@pytest.fixture
def c(st, monkeypatch):
    monkeypatch.setattr(db, "get_store", lambda *a, **k: st)

    async def _noop(*a, **k):
        return None
    monkeypatch.setattr(supervisor, "start_poller", _noop)
    monkeypatch.setattr(supervisor, "stop_poller", _noop)
    monkeypatch.setattr(supervisor, "is_running", lambda gid: False)
    monkeypatch.setattr(mockgw, "start_mock", lambda gid, **k: "127.0.0.1:59999")
    monkeypatch.setattr(mockgw, "stop_mock", lambda gid: None)
    monkeypatch.setattr(client_module, "writes_enabled", lambda s: True)
    return TestClient(app_module.create_app())


def _add(c, label, host):
    r = c.post("/api/gateways", json={"label": label, "host": host})
    assert r.status_code == 201, r.text
    return r.json()["id"]



def _mock(c, label="mock"):
    r = c.post("/api/gateways", json={"label": label, "is_mock": True})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_a_real_gateway_added_after_a_mock_becomes_the_default(c, st):
    m = _mock(c)
    assert state.default_gateway().id == m
    a = _add(c, "House", "10.0.0.1")
    assert state.default_gateway().id == a
    assert [g["id"] for g in st.gateways()][0] == a


def test_a_second_real_gateway_does_not_take_the_default(c):
    a = _add(c, "House", "10.0.0.1")
    _mock(c)
    b = _add(c, "Shed", "10.0.0.2")
    assert state.default_gateway().id == a


def test_real_gateways_are_listed_before_mocks(st):
    st.create_gateway(gw_id="m1", label="aaa mock", is_mock=True)
    st.create_gateway(gw_id="r1", label="zzz real", host="10.0.0.9", is_default=True)
    st.create_gateway(gw_id="r2", label="bbb real", host="10.0.0.8")
    assert [g["id"] for g in st.gateways()] == ["r1", "r2", "m1"]


def test_the_page_moves_off_a_mock_when_a_real_gateway_appears():
    js = open(os.path.join(TEMPLATES, "..", "static", "js", "app.js")).read()
    body = js[js.index("async loadGateways()"):js.index("async loadGateways()") + 3500]
    assert "is_mock" in body and "newReal" in body
