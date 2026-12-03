"""#918: JSON answers say charset=utf-8, so a browser opening one directly (Safari did)
shows "→" rather than "â†’". Refusals from the security middleware included."""
import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import app as app_module, security


@pytest.fixture
def client():
    return TestClient(app_module.create_app())


def test_an_api_answer_says_utf8(client):
    r = client.get("/openapi.json")
    assert r.headers["content-type"].replace(" ", "") == "application/json;charset=utf-8"


def test_a_refusal_says_utf8(client, monkeypatch):
    monkeypatch.setattr(security, "allowed", lambda *a, **k: False)
    monkeypatch.setattr(security, "log_refused", lambda *a, **k: None)
    r = client.get("/api/system")
    assert r.status_code == 403 and "→" in r.json()["detail"]
    assert r.headers["content-type"].replace(" ", "") == "application/json;charset=utf-8"
