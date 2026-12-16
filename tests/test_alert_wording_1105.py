"""#1105: a control that timed out is not alerted as "Command refused" (nothing said no, and
the aGate may still have applied it); the code stays COMMAND_REFUSED, a machine value.
Also: the 4G alerts no longer say "The aGate aGate 1234" when the gateway's own name
starts with "aGate" (owner screenshot, 2026-12-16)."""
import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import alerts, app as app_module, config, db, state, troubleshoot


@pytest.mark.parametrize("result", ["timeout", "Timed out after 20 s", "no frame 1728 within 20s",
                                    {"ok": False, "detail": "the aGate did not answer: timed out"}])
def test_a_timeout_is_titled_timed_out(result):
    assert alerts.command_alert_title(result) == "Command timed out (outcome unknown)"


@pytest.mark.parametrize("result", ["Rejected by the aGate (Modbus exception: 3)", "refused", "",
                                    None, {"ok": False, "detail": "result 7"}])
def test_anything_else_keeps_the_catalogue_title(result):
    assert alerts.command_alert_title(result) is None


@pytest.fixture
def store():
    alerts.reset()
    yield db.get_store(config.get_settings())
    alerts.reset()


def test_the_audit_raises_command_refused_with_the_timed_out_title(store, monkeypatch):
    """Through the app's own _audit: the alert row carries the title, the code is unchanged."""
    seen = {}
    real = alerts.raise_event

    def spy(st, gw, code, message, **kw):
        seen.update(code=code, title=kw.get("title"))
        return real(st, gw, code, message, **kw)
    monkeypatch.setattr(alerts, "raise_event", spy)
    state.register_gateway("gw-1105", "192.0.2.5", "House")
    try:
        app = app_module.create_app()    # _audit is reached through a route that calls it
        monkeypatch.setattr(app_module.client, "writes_enabled", lambda s: True)

        def slow(s, mode, host=None):
            raise TimeoutError("no frame 1728 within 20s")
        monkeypatch.setattr(app_module.client, "set_mode", slow)
        r = TestClient(app).post("/api/mode?gateway=gw-1105", json={"mode": "self", "confirm": True})
        assert r.status_code == 502
    finally:
        state.unregister_gateway("gw-1105")
    assert seen == {"code": "COMMAND_REFUSED", "title": "Command timed out (outcome unknown)"}
    row = store.alerts(open_only=True, limit=5)[0]
    assert row["code"] == "COMMAND_REFUSED" and row["title"] == "Command timed out (outcome unknown)"


@pytest.mark.parametrize("label,expect", [("aGate 1234", "The aGate 1234 "),
                                          ("AGATE garage", "The AGATE garage "),
                                          ("House", "The aGate House ")])
def test_the_4g_texts_name_the_agate_once(label, expect):
    state.register_gateway("gw-4g", "192.0.2.6", label)
    try:
        texts = [troubleshoot.on_4g_detail("gw-4g")]
        assert all(t.startswith(expect) for t in texts)
        assert "aGate aGate" not in troubleshoot.the_agate("gw-4g")
    finally:
        state.unregister_gateway("gw-4g")


def test_every_4g_message_uses_the_one_helper():
    src = open(troubleshoot.__file__).read()
    assert "The aGate {gateway_name(" not in src
    assert src.count("the_agate(gateway_id)") >= 3
