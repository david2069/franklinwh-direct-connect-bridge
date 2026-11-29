"""#846: a reserve write reports the real outcome. ``ok`` only when the cloud replies
code 200 (otherwise the cloud's message); then the reserve is read back from the aGate
(1726, read-only) and ``confirmed`` says whether it shows the new value. HA and the
scheduler say "accepted, not yet confirmed" rather than "applied".
"""
import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import app as app_module
from franklinwh_direct_connect_bridge import client as client_module
from franklinwh_direct_connect_bridge import config, db, providers, state

OK = {"code": 200, "message": "Success", "success": True}
REFUSED = {"code": 181, "message": "Operation without permission", "success": False}


class _Store:
    def __init__(self):
        self.rows = []

    def log_control_event(self, action, **kw):
        self.rows.append({"action": action, **kw})

    def __getattr__(self, name):
        return lambda *a, **k: None


@pytest.fixture
def env(monkeypatch):
    state.reset_gateways()
    monkeypatch.setattr(client_module, "writes_enabled", lambda s: True)
    monkeypatch.setattr(providers, "cloud_auth_status", lambda: {"state": "valid", "error": None})
    monkeypatch.setattr(providers, "_lib_available", lambda m: True)
    monkeypatch.setattr(providers, "guard_login", lambda *a, **k: None)
    monkeypatch.setattr(providers, "note_login_result", lambda *a, **k: None)
    monkeypatch.setattr(providers, "_note_auth_success", lambda *a, **k: None)
    reply = {"cloud": OK}
    monkeypatch.setattr(providers, "_cloud_set_reserve",
                        lambda email, pw, gw, wm, soc: {"cloud": reply["cloud"], "prior": None})
    reads = {"value": 20}
    monkeypatch.setattr(client_module, "reserve_for_workmode",
                        lambda s, wm, host=None: reads["value"])
    monkeypatch.setattr(app_module, "RESERVE_READBACK", (0.0, 0.01))
    store = _Store()
    monkeypatch.setattr(db, "get_store", lambda s: store)
    monkeypatch.setenv("FWH_CLOUD_EMAIL", "a@b.c")
    monkeypatch.setenv("FWH_CLOUD_PASSWORD", "x")
    monkeypatch.delenv("FWH_CLOUD_GATEWAY", raising=False)
    monkeypatch.setattr(config, "_settings", None)
    a = state.register_gateway("gw-a", "10.0.0.1", "A")
    a.serial, a.serial_locked = "SERIALA", True
    yield {"reply": reply, "reads": reads, "store": store}
    monkeypatch.setattr(config, "_settings", None)
    state.reset_gateways()


def _post():
    return TestClient(app_module.create_app()).post("/api/cloud/reserve?gateway=gw-a",
                                                    json={"mode": "self", "soc": 20})


def test_a_cloud_refusal_is_not_ok_and_says_why(env):
    env["reply"]["cloud"] = REFUSED
    out = providers.set_reserve(config.get_settings(), "self", 20, serial="SERIALA")
    assert out["ok"] is False
    assert "181" in out["detail"] and "Operation without permission" in out["detail"]


def test_code_200_is_ok(env):
    assert providers.set_reserve(config.get_settings(), "self", 20, serial="SERIALA")["ok"] is True


def test_the_api_reports_a_refusal_as_an_error_and_audits_it(env):
    env["reply"]["cloud"] = REFUSED
    r = _post()
    assert r.status_code == 502
    assert "Operation without permission" in r.json()["detail"]
    assert env["store"].rows[-1]["ok"] is False


def test_the_api_confirms_by_reading_the_agate_back(env):
    d = _post().json()
    assert d["ok"] is True and d["confirmed"] is True and d["reads"] == 20


def test_a_read_back_that_does_not_match_is_not_confirmed(env):
    env["reads"]["value"] = 10
    d = _post().json()
    assert d["ok"] is True and d["confirmed"] is False and d["reads"] == 10


def test_ha_and_the_scheduler_do_not_say_applied():
    from pathlib import Path
    pkg = Path(app_module.__file__).parent
    for f in ("publish/__init__.py", "scheduler.py"):
        src = (pkg / f).read_text()
        assert "'applied via cloud'" not in src, f
        assert "accepted by the cloud, not yet confirmed" in src, f


def _ui():
    from pathlib import Path
    pkg = Path(app_module.__file__).parent
    return {n: (pkg / p).read_text() for n, p in (("js", "static/js/app.js"),
            ("dash", "templates/tabs/dashboard.html"), ("ctl", "templates/tabs/control.html"))}


def test_the_ui_tells_confirmed_from_not_yet_confirmed():
    u = _ui()
    assert "confirmed: !!d.confirmed" in u["js"] and "reads: d.reads" in u["js"]
    assert "resvStatus==='unconfirmed'" in u["dash"]
    assert "res.confirmed" in u["dash"] and "res.confirmed" in u["ctl"]


def test_the_reserve_dialog_shows_elapsed_of_the_maximum():
    u = _ui()
    assert "' s of max '" in u["dash"] and "RESERVE_MAX_S" in u["dash"]
