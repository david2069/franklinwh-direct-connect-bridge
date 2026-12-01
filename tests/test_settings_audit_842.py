"""#842: PUT /api/settings records one Audit trail entry per changed key (old → new;
secrets name the key only), and the Push notifications switch and Log level show their
result inside the card, not in a toast."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import app as app_module
from franklinwh_direct_connect_bridge import config, db, environment, providers

PKG = Path(app_module.__file__).parent


class _Store:
    def __init__(self):
        self.rows = []

    def log_control_event(self, action, **kw):
        self.rows.append((action, kw))

    def __getattr__(self, name):
        return lambda *a, **k: None


@pytest.fixture
def put(tmp_path, monkeypatch):
    st = _Store()
    monkeypatch.setattr(environment, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "_settings", None)
    monkeypatch.setattr(db, "get_store", lambda s=None: st)
    auth, loaded = dict(providers._cloud_auth), providers._breaker_loaded
    c = TestClient(app_module.create_app())

    def go(body):
        r = c.put("/api/settings", json=body)
        assert r.status_code == 200, r.text
        return [kw for a, kw in st.rows if a == "settings_change"]
    yield go
    providers._cloud_auth.clear()
    providers._cloud_auth.update(auth)
    providers._breaker_loaded = loaded


def test_each_changed_key_is_audited_old_to_new(put):
    config.get_settings().log_level = "info"
    config.get_settings().ha_notify = True
    rows = put({"log_level": "warning", "ha_notify": False})
    details = sorted(r["detail"] for r in rows)
    assert details == ["Log level: info → warning", "Push notifications: on → off"]
    assert all(r["ok"] is True and r["source"] == "ui" for r in rows)


def test_allow_writes_is_audited(put):
    config.get_settings().allow_writes = True
    rows = put({"allow_writes": False})
    assert [r["detail"] for r in rows] == ["Allow writes: on → off"]


def test_an_unchanged_value_is_not_audited(put):
    config.get_settings().log_level = "info"
    assert put({"log_level": "info"}) == []


def test_a_secret_names_the_key_but_never_the_value(put):
    rows = put({"ha_token": "s3cret-token-value"})
    assert [r["detail"] for r in rows] == ["Home Assistant token: changed"]
    assert "s3cret" not in repr(rows)


def test_the_switch_and_log_level_report_in_the_card_not_a_toast():
    js = (PKG / "static/js/settings_tab.js").read_text()
    html = (PKG / "templates/tabs/settings.html").read_text()
    body = re.search(r"async toggleMaster\(\) \{.*?\n    \},", js, re.S).group(0)
    assert "toast(" not in body and "notif.masterMsg" in body
    assert "dialog_msg('notif.masterMsg')" in html
    assert "saveLogLevel()" in html and "dialog_msg('logLevelMsg')" in html
    body = re.search(r"async saveLogLevel\(\) \{.*?\n    \},", js, re.S).group(0)
    assert "toast(" not in body and "logLevelMsg" in body
