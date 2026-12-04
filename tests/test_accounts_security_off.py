"""Accounts are refused while Security is off (owner 2026-12-05): with no sign-in they do
nothing, so only the first admin, the first step to turning Security on, can be added."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import app as app_module, auth, db, security, tls
from franklinwh_direct_connect_bridge.db import MetricsStore

pytestmark = pytest.mark.security_on
PW = "correct horse"


@pytest.fixture
def store(tmp_path):
    s = MetricsStore(str(tmp_path / "m.db"))
    auth.ensure_tables(s)
    return s


@pytest.fixture
def app(store, monkeypatch):
    monkeypatch.setattr(db, "get_store", lambda s: store)
    monkeypatch.setattr(tls, "running", lambda: True)
    monkeypatch.setitem(tls.status, "port", 8102)
    a = app_module.create_app()
    auth._exec(store, "DELETE FROM auth_users")
    return a


def test_off_refuses_every_account_change_once_an_admin_exists(app, store):
    security.set_enabled(store, False)
    boss = auth.create_user(store, "boss", PW, "admin")
    ann = auth.create_user(store, "ann", PW, "user")
    c = TestClient(app)
    for role in ("admin", "user", "viewer"):
        r = c.post("/api/security/users", json={"username": "x" + role, "password": PW, "role": role})
        assert r.status_code == 409 and "Security is off" in r.json()["detail"], role
    r = c.post("/api/security/users", json={"username": "ha-rest", "role": "api"})
    assert r.status_code == 409
    for change in ({"role": "viewer"}, {"enabled": False}, {"expires_at": 4102444800},
                   {"password": "a new password"}):
        r = c.patch(f"/api/security/users/{ann['id']}", json=change)
        assert r.status_code == 409 and "Security is off" in r.json()["detail"], change
    assert c.delete(f"/api/security/users/{ann['id']}").status_code == 409
    assert c.delete(f"/api/security/users/{boss['id']}").status_code == 409
    # nothing changed or deleted; the list is still readable
    users = {u["username"]: u for u in c.get("/api/security/users").json()["users"]}
    assert set(users) == {"boss", "ann"}
    assert users["ann"]["role"] == "user" and users["ann"]["enabled"]


def test_off_allows_only_the_first_admin_when_none_exists(app, store):
    security.set_enabled(store, False)
    c = TestClient(app)
    r = c.post("/api/security/users", json={"username": "ann", "password": PW, "role": "user"})
    assert r.status_code == 409 and "admin" in r.json()["detail"]
    r = c.post("/api/security/users", json={"username": "boss", "password": PW, "role": "admin"})
    assert r.status_code == 200 and r.json()["role"] == "admin"
    r = c.post("/api/security/users", json={"username": "boss2", "password": PW, "role": "admin"})
    assert r.status_code == 409                                   # one admin is enough
    assert c.put("/api/security/enabled", json={"enabled": True}).json() == {"enabled": True}


def test_on_everything_works_as_before(app, store):
    security.set_enabled(store, True)
    auth.create_user(store, "boss", PW, "admin")
    admin = TestClient(app, base_url="https://bridge.lan:8102")
    assert admin.post("/api/auth/login", json={"username": "boss", "password": PW}).status_code == 200
    uid = admin.post("/api/security/users", json={"username": "ann", "password": PW,
                                                  "role": "user"}).json()["id"]
    assert admin.patch(f"/api/security/users/{uid}", json={"role": "viewer"}).json()["role"] == "viewer"
    assert admin.patch(f"/api/security/users/{uid}", json={"enabled": False}).status_code == 200
    assert admin.patch(f"/api/security/users/{uid}", json={"password": "a new password"}).status_code == 200
    assert admin.delete(f"/api/security/users/{uid}").json() == {"ok": True}


def test_the_docker_bootstrap_still_makes_the_first_admin_while_off(store):
    import types
    s = types.SimpleNamespace(admin_username="boss", admin_password=PW)
    assert auth.ensure_first_admin(store, s, on_addon=False, security_on=False) == "from settings"
    assert auth.has_admin(store)


def test_the_card_says_so_and_disables_its_controls_while_off():
    root = Path(app_module.__file__).parent
    html = (root / "templates/tabs/settings.html").read_text()
    card = html.split('data-testid="accounts-section"')[1].split("<!-- Custom roles")[0]
    assert 'data-testid="accounts-off-notice"' in card
    assert "Security is off: accounts aren't used. Anyone on a trusted network gets in without signing in." in card
    assert 'data-testid="accounts-first-admin"' in card
    # every change control is disabled while off (the add row only for the first admin)
    for ctl in ("editAccount(u, { role:", "editAccount(u, { expires_at:", "editAccount(u, { enabled:",
                "security.resetFor = (", "deleteAccount(u)", "resetAccountPassword(u)"):
        tag = card.split(ctl)[0].rsplit("<", 1)[1] + card.split(ctl)[1].split(">", 1)[0]
        assert ':disabled="acctLocked()' in tag, ctl
    add = card.split('data-testid="account-add"')[1].split("dialog_msg")[0]
    assert add.count('acctAddLocked()') >= 4                       # username, password, role, button
    js = (root / "static/js/settings_tab.js").read_text()
    assert "acctLocked()" in js and "acctAddLocked()" in js and "acctFirstAdmin()" in js
    guide = (root.parents[1] / "docs/guide/security/sign-in-by-install.md").read_text()
    assert "Security is off: accounts aren't used" in guide
