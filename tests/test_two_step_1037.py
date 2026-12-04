"""#1037: two-step sign-in with an authenticator app (TOTP, RFC 6238) for accounts that
sign in on the HTTPS port: password + code, or a code only from a trusted network, with
one-time recovery codes; admins can require it for admins and reset it on an account."""
import logging
import sqlite3
import time

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import app as app_module, auth, db, security, tls
from franklinwh_direct_connect_bridge.db import MetricsStore

pytestmark = pytest.mark.security_on
PW = "correct horse"
T0 = 1_800_000_000.0          # a fixed clock; steps are 30 s


@pytest.fixture
def store(tmp_path):
    s = MetricsStore(str(tmp_path / "m.db"))
    auth.ensure_tables(s)
    return s


def code_at(secret: str, now: float) -> str:
    return auth.totp(secret, int(now // auth.TOTP_STEP))


def enrol(store, name="ann", role="user", now=T0):
    """An account with two-step sign-in on: (account, secret, recovery codes)."""
    u = auth.create_user(store, name, PW, role)
    setup = auth.two_step_begin(store, u["id"])
    codes = auth.two_step_confirm(store, u["id"], code_at(setup["secret"], now), now=now)
    return u, setup["secret"], codes


# ── RFC 6238 ────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("t,sha1,sha256,sha512", [
    (59, "94287082", "46119246", "90693936"),
    (1111111109, "07081804", "68084774", "25091201"),
    (1111111111, "14050471", "67062674", "99943326"),
    (1234567890, "89005924", "91819424", "93441116"),
    (2000000000, "69279037", "90698825", "38618901"),
    (20000000000, "65353130", "77737706", "47863826"),
])
def test_rfc6238_appendix_b_vectors(t, sha1, sha256, sha512):
    step = t // 30
    assert auth.hotp(b"12345678901234567890", step, 8, "sha1") == sha1
    assert auth.hotp(b"12345678901234567890123456789012", step, 8, "sha256") == sha256
    assert auth.hotp(b"1234567890123456789012345678901234567890123456789012345678901234",
                     step, 8, "sha512") == sha512


def test_secret_is_base32_and_the_uri_names_the_account(store):
    u = auth.create_user(store, "ann", PW, "user")
    s = auth.two_step_begin(store, u["id"])
    assert len(s["secret"]) >= 32 and s["secret"].isalnum() and s["secret"].isupper()
    assert s["uri"].startswith("otpauth://totp/") and "ann" in s["uri"]
    assert f"secret={s['secret']}" in s["uri"] and "digits=6" in s["uri"] and "period=30" in s["uri"]
    assert s["qr_svg"].lstrip().startswith("<svg") or "<svg" in s["qr_svg"][:200]


# ── window and replay ──────────────────────────────────────────────────────────
def test_one_step_either_side_is_accepted_and_two_are_not(store):
    u, secret, _ = enrol(store)
    for i, off in enumerate((-30, 0, 30)):
        now = T0 + 1000 * (i + 1)
        assert auth.authenticate(store, "ann", PW, code=code_at(secret, now + off), now=now)
    for off in (-60, 60):
        now = T0 + 9000
        with pytest.raises(auth.AuthError, match="wrong"):
            auth.authenticate(store, "ann", PW, code=code_at(secret, now + off), now=now)


def test_a_code_cannot_be_used_twice(store):
    u, secret, _ = enrol(store)
    now = T0 + 300
    c = code_at(secret, now)
    assert auth.authenticate(store, "ann", PW, code=c, now=now)
    with pytest.raises(auth.AuthError, match="wrong"):
        auth.authenticate(store, "ann", PW, code=c, now=now + 5)
    # nor an older one from the window once a newer one was used
    with pytest.raises(auth.AuthError, match="wrong"):
        auth.authenticate(store, "ann", PW, code=code_at(secret, now - 30), now=now + 5)
    assert auth.authenticate(store, "ann", PW, code=code_at(secret, now + 30), now=now + 30)


def test_confirm_needs_a_right_code_and_setup_can_not_replace_a_working_one(store):
    u = auth.create_user(store, "ann", PW, "user")
    s = auth.two_step_begin(store, u["id"])
    with pytest.raises(auth.AuthError, match="code"):
        auth.two_step_confirm(store, u["id"], "000000", now=T0)
    assert auth.users(store)[0]["two_step"] == "password"
    auth.two_step_confirm(store, u["id"], code_at(s["secret"], T0), now=T0)
    assert auth.users(store)[0]["two_step"] == "password_code"
    with pytest.raises(auth.AuthError, match="already on"):
        auth.two_step_begin(store, u["id"])


# ── each mode ──────────────────────────────────────────────────────────────────
def test_password_only_is_the_default_and_ignores_a_code(store):
    auth.create_user(store, "ann", PW, "user")
    assert auth.users(store)[0]["two_step"] == "password"
    assert auth.authenticate(store, "ann", PW)
    assert auth.authenticate(store, "ann", PW, code="123456")


def test_password_and_code_asks_for_the_code_after_the_password(store):
    u, secret, _ = enrol(store)
    now = T0 + 600
    with pytest.raises(auth.CodeNeeded):
        auth.authenticate(store, "ann", PW, now=now)
    with pytest.raises(auth.AuthError, match="wrong username or password"):
        auth.authenticate(store, "ann", "bad password", code=code_at(secret, now), now=now)
    with pytest.raises(auth.AuthError, match="wrong"):
        auth.authenticate(store, "ann", PW, code="000000", now=now)
    assert auth.authenticate(store, "ann", PW, code=code_at(secret, now), now=now)["username"] == "ann"
    # a code alone is refused for a password + code account, with the code-only message
    with pytest.raises(auth.AuthError, match="wrong username or code"):
        auth.authenticate(store, "ann", None, code=code_at(secret, now + 30), now=now + 30,
                          code_only_ok=True)


def test_code_only_signs_in_with_the_username_and_a_code(store):
    u, secret, _ = enrol(store)
    auth.two_step_set_mode(store, u["id"], "code", code_at(secret, T0 + 60), now=T0 + 60)
    assert auth.users(store)[0]["two_step"] == "code"
    now = T0 + 600
    assert auth.authenticate(store, "ann", None, code=code_at(secret, now), now=now,
                             code_only_ok=True)["username"] == "ann"
    # the password + code way still works for it
    assert auth.authenticate(store, "ann", PW, code=code_at(secret, now + 30), now=now + 30)
    with pytest.raises(auth.CodeNeeded):
        auth.authenticate(store, "ann", PW, now=now + 60)


def test_code_only_from_an_untrusted_network_is_refused_whoever_it_names(store):
    u, secret, _ = enrol(store)
    auth.two_step_set_mode(store, u["id"], "code", code_at(secret, T0 + 60), now=T0 + 60)
    now = T0 + 600
    for name in ("ann", "nobody"):
        with pytest.raises(auth.AuthError, match="trusted network"):
            auth.authenticate(store, name, None, code=code_at(secret, now), now=now,
                              code_only_ok=False)


def test_code_only_is_allowed_from_a_listed_network_not_from_any():
    assert security.code_only_allowed("192.168.1.20", [security.ANY])        # private range
    assert security.code_only_allowed("127.0.0.1", [security.ANY])
    assert not security.code_only_allowed("203.0.113.9", [security.ANY])     # public, "any"
    assert security.code_only_allowed("203.0.113.9", ["203.0.113.0/24"])     # listed
    assert not security.code_only_allowed("192.168.1.20", ["10.0.0.0/8"])


def test_switching_mode_needs_a_code_and_off_drops_the_secret_and_codes(store):
    u, secret, codes = enrol(store)
    with pytest.raises(auth.AuthError, match="wrong"):
        auth.two_step_set_mode(store, u["id"], "code", "000000", now=T0 + 60)
    with pytest.raises(auth.AuthError, match="mode"):
        auth.two_step_set_mode(store, u["id"], "sms", code_at(secret, T0 + 60), now=T0 + 60)
    auth.two_step_set_mode(store, u["id"], "password", code_at(secret, T0 + 90), now=T0 + 90)
    row = auth._rows(store, "SELECT * FROM auth_users")[0]
    assert row["totp_secret"] == "" and row["totp_mode"] == "password"
    assert auth._rows(store, "SELECT COUNT(*) AS n FROM auth_recovery")[0]["n"] == 0
    assert auth.authenticate(store, "ann", PW, now=T0 + 120)


# ── lockout ────────────────────────────────────────────────────────────────────
def test_wrong_codes_count_towards_the_lockout(store):
    u, secret, _ = enrol(store)
    for i in range(auth.LOCK_AFTER):
        with pytest.raises(auth.AuthError, match="wrong"):
            auth.authenticate(store, "ann", PW, code="000000", now=T0 + 100 + i)
    with pytest.raises(auth.AuthError, match="try again in"):
        auth.authenticate(store, "ann", PW, code=code_at(secret, T0 + 110), now=T0 + 110)
    assert auth.authenticate(store, "ann", PW, code=code_at(secret, T0 + 180), now=T0 + 180)


def test_code_only_failures_lock_for_an_hour(store):
    u, secret, _ = enrol(store)
    auth.two_step_set_mode(store, u["id"], "code", code_at(secret, T0 + 60), now=T0 + 60)
    for i in range(auth.LOCK_AFTER):
        with pytest.raises(auth.AuthError, match="wrong username or code"):
            auth.authenticate(store, "ann", None, code="000000", now=T0 + 100 + i, code_only_ok=True)
    later = T0 + 100 + 30 * 60          # 30 min on: still locked (a password lock is 60 s)
    with pytest.raises(auth.AuthError, match="try again in"):
        auth.authenticate(store, "ann", None, code=code_at(secret, later), now=later, code_only_ok=True)
    after = T0 + 100 + auth.CODE_ONLY_LOCK_S + 10
    assert auth.authenticate(store, "ann", None, code=code_at(secret, after), now=after,
                             code_only_ok=True)


# ── recovery codes ─────────────────────────────────────────────────────────────
def test_ten_recovery_codes_hashed_each_usable_once(store):
    u, secret, codes = enrol(store)
    assert len(codes) == 10 and len(set(codes)) == 10
    hashes = [r["code_hash"] for r in auth._rows(store, "SELECT code_hash FROM auth_recovery")]
    assert len(hashes) == 10 and all(h.startswith("$argon2id$") for h in hashes)
    assert not any(c in h for c in codes for h in hashes)
    now = T0 + 600
    assert auth.authenticate(store, "ann", PW, code=codes[0].upper(), now=now)   # any case
    with pytest.raises(auth.AuthError, match="wrong"):
        auth.authenticate(store, "ann", PW, code=codes[0], now=now + 1)
    assert auth.two_step_status(store, u["id"])["recovery_left"] == 9
    assert auth.authenticate(store, "ann", PW, code=codes[1].replace("-", ""), now=now + 2)


# ── the secret stays secret ────────────────────────────────────────────────────
def test_the_secret_is_encrypted_at_rest_and_never_logged_or_listed(store, caplog):
    caplog.set_level(logging.DEBUG)
    u, secret, codes = enrol(store)
    raw = sqlite3.connect(store.path)
    dump = "\n".join(raw.iterdump())
    assert secret not in dump and secret.lower() not in dump
    auth.authenticate(store, "ann", PW, code=code_at(secret, T0 + 600), now=T0 + 600)
    blob = repr(auth.users(store)) + repr(auth.two_step_status(store, u["id"])) + repr(auth.activity(store))
    assert secret not in blob and secret not in caplog.text
    assert not any(c in caplog.text or c in blob for c in codes)


# ── admin: require and reset ───────────────────────────────────────────────────
def test_an_admin_without_two_step_is_sent_to_setup_when_it_is_required(store):
    boss = auth.create_user(store, "boss", PW, "admin")
    auth.create_user(store, "ann", PW, "user")
    assert auth.authenticate(store, "boss", PW)["two_step_setup"] is False
    auth.set_two_step_required(store, True, by="boss")
    assert auth.two_step_required(store)
    assert auth.authenticate(store, "boss", PW)["two_step_setup"] is True
    assert auth.authenticate(store, "ann", PW)["two_step_setup"] is False     # admins only
    s = auth.two_step_begin(store, boss["id"])
    auth.two_step_confirm(store, boss["id"], code_at(s["secret"], T0), now=T0)
    assert auth.authenticate(store, "boss", PW, code=code_at(s["secret"], T0 + 60),
                             now=T0 + 60)["two_step_setup"] is False
    with pytest.raises(auth.AuthError, match="required for admins"):
        auth.two_step_set_mode(store, boss["id"], "password", code_at(s["secret"], T0 + 90),
                               now=T0 + 90)
    assert any("two-step sign-in required for admins" in e["event"] for e in auth.activity(store))


def test_admin_reset_turns_it_off_and_is_recorded(store):
    u, secret, codes = enrol(store)
    auth.two_step_reset(store, u["id"], by="boss")
    assert auth.users(store)[0]["two_step"] == "password"
    assert auth.authenticate(store, "ann", PW, now=T0 + 600)
    assert auth._rows(store, "SELECT COUNT(*) AS n FROM auth_recovery")[0]["n"] == 0
    assert any(e["event"] == "two-step sign-in reset by boss" for e in auth.activity(store))


def test_command_line_password_reset_also_resets_two_step(store):
    enrol(store, "boss", "admin")
    pw = auth.reset_password(store, "boss")
    assert auth.authenticate(store, "boss", pw, now=T0 + 600)


def test_an_older_database_gets_the_new_columns(tmp_path):
    path = str(tmp_path / "old.db")
    c = sqlite3.connect(path)
    c.executescript("""
        CREATE TABLE auth_users(id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE, role TEXT NOT NULL,
            pw_hash TEXT NOT NULL DEFAULT '', enabled INTEGER NOT NULL DEFAULT 1,
            expires_at REAL, created_at REAL NOT NULL, last_login REAL,
            fail_count INTEGER NOT NULL DEFAULT 0, fail_since REAL NOT NULL DEFAULT 0,
            locked_until REAL NOT NULL DEFAULT 0);
        CREATE TABLE auth_sessions(token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL,
            created_at REAL NOT NULL, expires_at REAL NOT NULL);
    """)
    c.execute("INSERT INTO auth_users(username, role, pw_hash, created_at) VALUES "
              "('old', 'admin', ?, 1)", (auth._ph.hash(PW),))
    c.commit()
    c.close()
    s = MetricsStore(path)
    auth.ensure_tables(s)
    assert auth.users(s)[0]["two_step"] == "password"
    assert auth.authenticate(s, "old", PW)


# ── over HTTP ──────────────────────────────────────────────────────────────────
@pytest.fixture
def app(store, monkeypatch):
    monkeypatch.setattr(db, "get_store", lambda s: store)
    monkeypatch.setattr(tls, "running", lambda: True)
    monkeypatch.setitem(tls.status, "port", 8102)
    a = app_module.create_app()
    auth._exec(store, "DELETE FROM auth_users")
    security.set_enabled(store, True)
    return a


def https(app, ip="192.168.1.20"):
    return TestClient(app, base_url="https://bridge.lan:8102", client=(ip, 50000))


def test_http_sign_in_asks_for_the_code_then_signs_in(app, store):
    u, secret, _ = enrol(store, now=0)
    c = https(app)
    r = c.post("/api/auth/login", json={"username": "ann", "password": PW})
    assert r.status_code == 200 and r.json() == {"code_required": True}
    assert auth.COOKIE not in c.cookies
    assert c.get("/api/auth/me").json()["principal"] is None
    r = c.post("/api/auth/login", json={"username": "ann", "password": PW, "code": "000000"})
    assert r.status_code == 401
    r = c.post("/api/auth/login", json={"username": "ann", "password": PW,
                                        "code": code_at(secret, time.time())})
    assert r.status_code == 200 and r.json()["user"]["username"] == "ann"
    assert c.get("/api/auth/me").json()["principal"]["username"] == "ann"


def test_http_code_only_is_refused_from_an_untrusted_address(app, store):
    import time as _t
    u, secret, _ = enrol(store, now=_t.time() - 120)
    auth.two_step_set_mode(store, u["id"], "code", code_at(secret, _t.time() - 60), now=_t.time() - 60)
    store.set_config("security_trusted_networks", '["any"]')
    r = https(app, "203.0.113.9").post("/api/auth/login",
                                       json={"username": "ann", "code": code_at(secret, _t.time())})
    assert r.status_code == 401 and "trusted network" in r.json()["detail"]
    r = https(app, "192.168.1.20").post("/api/auth/login",
                                        json={"username": "ann", "code": code_at(secret, _t.time())})
    assert r.status_code == 200 and r.json()["user"]["username"] == "ann"


def test_http_setup_flow_and_the_secret_is_not_returned_after_it(app, store):
    import time as _t
    auth.create_user(store, "ann", PW, "user")
    c = https(app)
    assert c.post("/api/auth/login", json={"username": "ann", "password": PW}).status_code == 200
    st = c.get("/api/auth/two-step").json()
    assert st["mode"] == "password" and "secret" not in st
    s = c.post("/api/auth/two-step/setup").json()
    assert s["secret"] and s["qr_svg"] and s["uri"].startswith("otpauth://")
    r = c.post("/api/auth/two-step/confirm", json={"code": "000000"})
    assert r.status_code == 422
    r = c.post("/api/auth/two-step/confirm", json={"code": code_at(s["secret"], _t.time())})
    assert r.status_code == 200 and len(r.json()["recovery_codes"]) == 10
    for url in ("/api/auth/two-step", "/api/auth/me"):
        assert s["secret"] not in c.get(url).text
    admin = https(app)
    auth.create_user(store, "boss", PW, "admin")
    admin.post("/api/auth/login", json={"username": "boss", "password": PW})
    assert s["secret"] not in admin.get("/api/security/users").text
    assert c.post("/api/auth/two-step/setup").status_code == 422      # already on


def test_http_required_admin_session_is_held_at_setup(app, store):
    import time as _t
    auth.create_user(store, "boss", PW, "admin")
    auth.set_two_step_required(store, True, by="test")
    c = https(app)
    r = c.post("/api/auth/login", json={"username": "boss", "password": PW})
    assert r.status_code == 200 and r.json()["two_step_setup"] is True
    assert c.get("/api/security/users").status_code == 403           # held until set up
    page = c.get("/", follow_redirects=False)
    assert page.status_code == 303 and page.headers["location"].startswith("/signin?setup=1")
    s = c.post("/api/auth/two-step/setup").json()
    c.post("/api/auth/two-step/confirm", json={"code": code_at(s["secret"], _t.time())})
    assert c.get("/api/security/users").status_code == 200


def test_http_admin_require_and_reset_are_admin_only_and_refused_while_off(app, store):
    import time as _t
    u, secret, _ = enrol(store, now=_t.time() - 120)
    auth.create_user(store, "boss", PW, "admin")
    c = https(app)
    c.post("/api/auth/login", json={"username": "boss", "password": PW})
    viewer = https(app)
    auth.create_user(store, "vic", PW, "viewer")
    viewer.post("/api/auth/login", json={"username": "vic", "password": PW})
    assert viewer.put("/api/security/two-step", json={"require_admins": True}).status_code == 403
    assert viewer.post(f"/api/security/users/{u['id']}/two-step/reset").status_code == 403
    r = c.put("/api/security/two-step", json={"require_admins": True})
    assert r.status_code == 200 and r.json()["require_admins"] is True
    assert c.get("/api/security").json()["two_step_admins"] is True
    r = c.post(f"/api/security/users/{u['id']}/two-step/reset")
    assert r.status_code == 200 and r.json()["two_step"] == "password"
    assert any(e["event"] == "two-step sign-in reset by boss" for e in auth.activity(store))
    security.set_enabled(store, False)
    plain = TestClient(app)
    assert plain.put("/api/security/two-step", json={"require_admins": False}).status_code == 409
    assert plain.post(f"/api/security/users/{u['id']}/two-step/reset").status_code == 409
