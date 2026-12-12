"""Accounts, sign-in and sessions (#457 phase 3), and API tokens (phase 4).

Bridge accounts sign in on the HTTPS port. Passwords are argon2id hashes; sessions are
random tokens kept as SHA-256 hashes. 5 failed sign-ins within 15 minutes lock the account
for 60 seconds. The last enabled admin can't be deleted, disabled, demoted or left to
expire. Home Assistant sidebar users have no account here.

An API token belongs to an account and carries its role; it is shown once and kept as a
SHA-256 hash, has an expiry and a last-used time, and can be revoked. ``api`` accounts
have no password: they only call the REST API, with a token.

Two-step sign-in (#1037): an account can add an authenticator-app code (TOTP, RFC 6238:
SHA-1, 6 digits, 30 s, one step either side) to its password, or, from a trusted network
only, sign in with the code alone. The secret is kept encrypted with a key in
``DATA_DIR/two_step.key``, never logged and never returned after setup; each code is used
once. Ten one-time recovery codes are kept as argon2id hashes. Wrong codes count towards
the lockout; with a code only, 5 wrong codes lock the account for an hour.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import struct
import time
from pathlib import Path
from urllib.parse import quote

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

log = logging.getLogger(__name__)

ROLES = ("admin", "user", "viewer", "api")
#: The roles that sign in with a password; ``api`` uses tokens only.
PASSWORD_ROLES = ("admin", "user", "viewer")
TOKEN_PREFIX = "fwhdc_"
TOKEN_DAYS = (30, 90, 365)
_USED_EVERY_S = 60
SESSION_S = 30 * 86400
COOKIE = "fwh_session"
LOCK_AFTER = 5
LOCK_WINDOW_S = 15 * 60
LOCK_S = 60
MIN_PASSWORD = 8
_NAME = re.compile(r"^[A-Za-z0-9._@-]{1,64}$")
_ph = PasswordHasher()           # argon2id, the library's defaults
_DUMMY = _ph.hash("not a password")

# Two-step sign-in (#1037)
TOTP_STEP = 30
TOTP_DIGITS = 6
TOTP_SKEW = 1                    # steps either side
TWO_STEP_MODES = ("password", "password_code", "code")
RECOVERY_CODES = 10
CODE_ONLY_LOCK_S = 3600
_RECOVERY_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
_REQUIRE_KEY = "security_two_step_admins"
ISSUER = "FranklinWH Direct Connect Bridge"


class AuthError(ValueError):
    """A refusal to show the user as it is."""


class CodeNeeded(AuthError):
    """The password is right and the account also needs a code (two-step sign-in)."""


def ensure_tables(store) -> None:
    with store._lock:
        store._conn.executescript("""
            CREATE TABLE IF NOT EXISTS auth_users(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                role TEXT NOT NULL,
                pw_hash TEXT NOT NULL DEFAULT '',
                enabled INTEGER NOT NULL DEFAULT 1,
                expires_at REAL,
                created_at REAL NOT NULL,
                last_login REAL,
                fail_count INTEGER NOT NULL DEFAULT 0,
                fail_since REAL NOT NULL DEFAULT 0,
                locked_until REAL NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS auth_sessions(
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS auth_log(
                ts REAL NOT NULL, username TEXT NOT NULL, event TEXT NOT NULL, ip TEXT);
            CREATE TABLE IF NOT EXISTS auth_roles(
                name TEXT PRIMARY KEY COLLATE NOCASE,
                tabs TEXT NOT NULL,
                actions TEXT NOT NULL,
                created_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS auth_tokens(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                token_hash TEXT NOT NULL UNIQUE,
                hint TEXT NOT NULL,
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL,
                last_used REAL);
            CREATE TABLE IF NOT EXISTS auth_recovery(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                code_hash TEXT NOT NULL,
                used_at REAL);
        """)
        # Two-step sign-in (#1037): columns added to an older database's tables.
        for table, col, ddl in (
                ("auth_users", "totp_mode", "TEXT NOT NULL DEFAULT 'password'"),
                ("auth_users", "totp_secret", "TEXT NOT NULL DEFAULT ''"),
                ("auth_users", "totp_pending", "TEXT NOT NULL DEFAULT ''"),
                ("auth_users", "totp_step", "INTEGER NOT NULL DEFAULT 0"),
                ("auth_sessions", "setup_only", "INTEGER NOT NULL DEFAULT 0")):
            have = {r[1] for r in store._conn.execute(f"PRAGMA table_info({table})")}
            if col not in have:
                store._conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
        store._conn.commit()


def _rows(store, sql: str, args=()) -> list[dict]:
    with store._lock:
        cur = store._conn.execute(sql, args)
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


def _exec(store, sql: str, args=()) -> int:
    with store._lock:
        cur = store._conn.execute(sql, args)
        store._conn.commit()
        return cur.lastrowid


# ── custom roles (standalone only, owner 2026-11-20) ──────────────────────────────
#: What a custom role may change besides its own password: battery commands (force,
#: release, mode, reserve, off-grid, acknowledging an alert) and schedules.
ROLE_ACTIONS = ("battery", "schedules")


def _role_row(r: dict, store) -> dict:
    n = _rows(store, "SELECT COUNT(*) AS n FROM auth_users WHERE role=? COLLATE NOCASE",
              (r["name"],))[0]["n"]
    return {"name": r["name"], "tabs": json.loads(r["tabs"]), "actions": json.loads(r["actions"]),
            "accounts": n}


def roles(store) -> list[dict]:
    return [_role_row(r, store) for r in
            _rows(store, "SELECT * FROM auth_roles ORDER BY name COLLATE NOCASE")]


def custom_role(store, name: str) -> dict | None:
    """The custom role called ``name`` (any case), or None."""
    r = _rows(store, "SELECT * FROM auth_roles WHERE name=?", (name,))
    return _role_row(r[0], store) if r else None


def save_role(store, name: str, tabs, actions) -> dict:
    """Add a custom role, or change the one with that name."""
    from . import environment, tab_access
    if not environment.account_feature("custom_roles"):
        raise AuthError("custom roles are for standalone installs (Docker and pip); "
                        "Home Assistant users get their role from their HA group")
    name = (name or "").strip()
    if not name or len(name) > 40:
        raise AuthError("a role's name is 1–40 characters")
    if name.lower() in ROLES:
        raise AuthError(f"'{name}' is a built-in role")
    bad = [t for t in tabs if t not in tab_access.TABS]
    if bad:
        raise AuthError(f"no such tab: {', '.join(bad)}")
    if not tabs:
        raise AuthError("a role needs at least one tab")
    bad = [a for a in actions if a not in ROLE_ACTIONS]
    if bad:
        raise AuthError(f"no such action: {', '.join(bad)} (one of {', '.join(ROLE_ACTIONS)})")
    tabs = [t for t in tab_access.TABS if t in tabs]
    actions = [a for a in ROLE_ACTIONS if a in actions]
    existed = custom_role(store, name)
    _exec(store, "INSERT INTO auth_roles(name, tabs, actions, created_at) VALUES (?,?,?,?) "
                 "ON CONFLICT(name) DO UPDATE SET tabs=excluded.tabs, actions=excluded.actions",
          (name, json.dumps(tabs), json.dumps(actions), time.time()))
    record(store, name, "role changed" if existed else "role created")
    return custom_role(store, name)


def delete_role(store, name: str) -> None:
    r = custom_role(store, name)
    if r is None:
        raise AuthError(f"no role '{name}'")
    if r["accounts"]:
        raise AuthError(f"'{r['name']}' is used by {r['accounts']} account"
                        f"{'s' if r['accounts'] != 1 else ''}; give them another role first")
    _exec(store, "DELETE FROM auth_roles WHERE name=?", (name,))
    record(store, r["name"], "role deleted")


def _role_name(store, role) -> str:
    """A built-in role, or a custom one's stored name; AuthError otherwise."""
    if role in ROLES:
        return role
    from . import environment
    r = custom_role(store, role) if isinstance(role, str) and environment.account_feature(
        "custom_roles") else None
    if r is None:
        names = list(ROLES) + [x["name"] for x in roles(store)]
        raise AuthError(f"the role must be one of {', '.join(names)}")
    return r["name"]


def _public(u: dict, now: float) -> dict:
    return {"id": u["id"], "username": u["username"], "role": u["role"],
            "enabled": bool(u["enabled"]), "expires_at": u["expires_at"],
            "expired": bool(u["expires_at"] and u["expires_at"] <= now),
            "locked": u["locked_until"] > now, "created_at": u["created_at"],
            "last_login": u["last_login"], "has_password": bool(u["pw_hash"]),
            "two_step": _mode(u)}


def _mode(u: dict) -> str:
    """The account's two-step mode; ``password`` unless a confirmed secret exists."""
    m = u.get("totp_mode") or "password"
    return m if m in TWO_STEP_MODES and u.get("totp_secret") else "password"


def users(store, now: float | None = None) -> list[dict]:
    now = time.time() if now is None else now
    return [_public(u, now) for u in _rows(store, "SELECT * FROM auth_users ORDER BY username")]


def _get(store, user_id: int) -> dict:
    r = _rows(store, "SELECT * FROM auth_users WHERE id=?", (user_id,))
    if not r:
        raise AuthError("no such account")
    return r[0]


#: The account the bridge makes for Home Assistant's companion integration (#1186). Nobody
#: signs in with it, so it never counts as "an admin": a new install still asks for its
#: first admin, and the last real admin still can't be removed.
INTEGRATION_ACCOUNT = "home-assistant-integration"


def _active_admin(u: dict, now: float) -> bool:
    return (u["role"] == "admin" and u["enabled"] and bool(u["pw_hash"])
            and u["username"] != INTEGRATION_ACCOUNT
            and not (u["expires_at"] and u["expires_at"] <= now))


def has_admin(store, now: float | None = None) -> bool:
    now = time.time() if now is None else now
    return any(_active_admin(u, now) for u in _rows(store, "SELECT * FROM auth_users"))


def _check_password(pw) -> str:
    if not isinstance(pw, str) or len(pw) < MIN_PASSWORD:
        raise AuthError(f"the password needs at least {MIN_PASSWORD} characters")
    return pw


def create_user(store, username: str, password: str, role: str,
                expires_at: float | None = None, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    if not isinstance(username, str) or not _NAME.match(username):
        raise AuthError("a username is 1–64 letters, digits or . _ @ -")
    role = _role_name(store, role)
    if _rows(store, "SELECT id FROM auth_users WHERE username=?", (username,)):
        raise AuthError(f"'{username}' already exists")
    pw_hash = "" if role == "api" else _ph.hash(_check_password(password))
    uid = _exec(store, "INSERT INTO auth_users(username, role, pw_hash, expires_at, created_at) "
                       "VALUES (?,?,?,?,?)", (username, role, pw_hash, expires_at, now))
    record(store, username, f"created ({role})")
    return _public(_get(store, uid), now)


def update_user(store, user_id: int, *, role=None, enabled=None, password=None,
                expires_at=..., now: float | None = None) -> dict:
    """Change an account. Refused when it would leave no enabled admin."""
    now = time.time() if now is None else now
    u = _get(store, user_id)
    new = dict(u)
    if role is not None:
        role = _role_name(store, role)
        if (role == "api") != (u["role"] == "api"):
            raise AuthError("an api account can't become a password account, or the other "
                            "way round; add a new account")
        new["role"] = role
    if enabled is not None:
        new["enabled"] = 1 if enabled else 0
    if expires_at is not ...:
        new["expires_at"] = expires_at
    if password is not None:
        if new["role"] == "api":
            raise AuthError("an api account has no password; it uses tokens")
        new["pw_hash"] = _ph.hash(_check_password(password))
        new["fail_count"], new["locked_until"] = 0, 0
    if _active_admin(u, now) and not _active_admin(new, now):
        others = [x for x in _rows(store, "SELECT * FROM auth_users WHERE id<>?", (user_id,))
                  if _active_admin(x, now)]
        if not others:
            raise AuthError("this is the last admin; add another admin first")
    _exec(store, "UPDATE auth_users SET role=?, enabled=?, pw_hash=?, expires_at=?, "
                 "fail_count=?, locked_until=? WHERE id=?",
          (new["role"], new["enabled"], new["pw_hash"], new["expires_at"],
           new["fail_count"], new["locked_until"], user_id))
    if not new["enabled"] or new["pw_hash"] != u["pw_hash"]:
        _exec(store, "DELETE FROM auth_sessions WHERE user_id=?", (user_id,))
    changes = [k for k in ("role", "enabled", "expires_at") if new[k] != u[k]]
    if new["pw_hash"] != u["pw_hash"]:
        changes.append("password")
    if changes:
        record(store, u["username"], "changed: " + ", ".join(changes))
    return _public(_get(store, user_id), now)


def delete_user(store, user_id: int, now: float | None = None) -> None:
    now = time.time() if now is None else now
    u = _get(store, user_id)
    if _active_admin(u, now) and not any(
            _active_admin(x, now)
            for x in _rows(store, "SELECT * FROM auth_users WHERE id<>?", (user_id,))):
        raise AuthError("this is the last admin; add another admin first")
    _exec(store, "DELETE FROM auth_sessions WHERE user_id=?", (user_id,))
    _exec(store, "DELETE FROM auth_tokens WHERE user_id=?", (user_id,))
    _exec(store, "DELETE FROM auth_users WHERE id=?", (user_id,))
    record(store, u["username"], "deleted")


def record(store, username: str, event: str, ip: str | None = None) -> None:
    _exec(store, "INSERT INTO auth_log(ts, username, event, ip) VALUES (?,?,?,?)",
          (time.time(), username, event, ip))
    _exec(store, "DELETE FROM auth_log WHERE rowid NOT IN "
                 "(SELECT rowid FROM auth_log ORDER BY ts DESC LIMIT 1000)")


def activity(store, limit: int = 50) -> list[dict]:
    return _rows(store, "SELECT ts, username, event, ip FROM auth_log ORDER BY ts DESC LIMIT ?",
                 (max(1, min(limit, 500)),))


def _fail(store, u: dict, now: float, ip, what: str, lock_s: int = LOCK_S) -> None:
    """Count a failed password or code towards the lockout."""
    since = u["fail_since"] if now - u["fail_since"] < LOCK_WINDOW_S else now
    count = (u["fail_count"] if since == u["fail_since"] else 0) + 1
    locked = now + lock_s if count >= LOCK_AFTER else 0
    _exec(store, "UPDATE auth_users SET fail_count=?, fail_since=?, locked_until=? WHERE id=?",
          (0 if locked else count, since, locked, u["id"]))
    record(store, u["username"], what + (f": locked for {lock_s} s" if locked else ""), ip)


def authenticate(store, username: str, password: str | None, ip: str | None = None,
                 now: float | None = None, *, code: str | None = None,
                 two_step: bool = True, code_only_ok: bool = False) -> dict:
    """The account, or AuthError. The same message for an unknown name and a wrong
    password, so names can't be probed.

    Two-step sign-in (#1037): an account with it on needs ``code`` (a 6-digit code or a
    recovery code) after the right password, and raises ``CodeNeeded`` without one. With
    no password, ``code`` alone signs in a "code only" account, and only when
    ``code_only_ok`` (the caller is on a trusted network). ``two_step=False`` checks the
    password only, for a signed-in account confirming it. The account returned carries
    ``two_step_setup``: an admin without two-step sign-in while it is required."""
    now = time.time() if now is None else now
    code_only = not password and bool(code)
    if code_only and not code_only_ok:
        record(store, str(username or "")[:64], "sign-in refused: code only from an untrusted "
                                                "network", ip)
        raise AuthError("signing in with a code only works from a trusted network; "
                        "use your password and code")
    bad = AuthError("wrong username or code" if code_only else "wrong username or password")
    r = _rows(store, "SELECT * FROM auth_users WHERE username=?", (username or "",))
    if not r:
        try:
            _ph.verify(_DUMMY, password or code or "")     # the same time as a real check
        except VerificationError:
            pass
        record(store, str(username or "")[:64], "sign-in failed: unknown name", ip)
        raise bad
    u = r[0]
    if u["locked_until"] > now:
        record(store, u["username"], "sign-in refused: locked", ip)
        raise AuthError(f"too many failed sign-ins; try again in {int(u['locked_until'] - now) + 1} s")
    how = ""
    if code_only:
        if _mode(u) != "code":
            _fail(store, u, now, ip, "sign-in failed: code only")
            raise bad
        how = _use_code(store, u, code, now)
        if not how:
            _fail(store, u, now, ip, "sign-in failed: wrong code", CODE_ONLY_LOCK_S)
            raise bad
        how = " with a code only" + (" (recovery code)" if how == "recovery" else "")
    else:
        try:
            ok = bool(u["pw_hash"]) and _ph.verify(u["pw_hash"], password or "")
        except (VerificationError, InvalidHashError):
            ok = False
        if not ok:
            _fail(store, u, now, ip, "sign-in failed")
            raise bad
        if two_step and _mode(u) != "password" and u["enabled"] and u["role"] != "api":
            if not code:
                raise CodeNeeded("enter the code from your authenticator app")
            how = _use_code(store, u, code, now)
            if not how:
                _fail(store, u, now, ip, "sign-in failed: wrong code")
                raise AuthError("wrong or already used code")
            how = " with a recovery code" if how == "recovery" else " with a code"
    if not u["enabled"]:
        record(store, u["username"], "sign-in refused: disabled", ip)
        raise AuthError("this account is disabled")
    if u["expires_at"] and u["expires_at"] <= now:
        record(store, u["username"], "sign-in refused: expired", ip)
        raise AuthError("this account has expired")
    if u["role"] == "api":
        raise bad
    _exec(store, "UPDATE auth_users SET fail_count=0, locked_until=0, last_login=? WHERE id=?",
          (now, u["id"]))
    record(store, u["username"], "signed in" + how, ip)
    out = _public(_get(store, u["id"]), now)
    out["two_step_setup"] = bool(two_step and u["role"] == "admin" and _mode(u) == "password"
                                 and two_step_required(store))
    return out


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_session(store, user_id: int, now: float | None = None, *,
                setup_only: bool = False) -> str:
    """A session cookie's token. ``setup_only``: an admin who must set up two-step
    sign-in first (#1037) reaches only their own account until they have."""
    now = time.time() if now is None else now
    token = secrets.token_urlsafe(32)
    _exec(store, "DELETE FROM auth_sessions WHERE expires_at<=?", (now,))
    _exec(store, "INSERT INTO auth_sessions(token_hash, user_id, created_at, expires_at, "
                 "setup_only) VALUES (?,?,?,?,?)",
          (_h(token), user_id, now, now + SESSION_S, 1 if setup_only else 0))
    return token


def session_user(store, token: str | None, now: float | None = None) -> dict | None:
    """The signed-in account for a session cookie, or None (unknown, expired, disabled)."""
    if not token:
        return None
    now = time.time() if now is None else now
    r = _rows(store, "SELECT u.*, s.setup_only AS s_setup FROM auth_sessions s "
                     "JOIN auth_users u ON u.id=s.user_id "
                     "WHERE s.token_hash=? AND s.expires_at>?", (_h(token), now))
    if not r or not r[0]["enabled"] or (r[0]["expires_at"] and r[0]["expires_at"] <= now):
        return None
    return {**_public(r[0], now), "setup_only": bool(r[0]["s_setup"])}


def end_session(store, token: str | None) -> None:
    if token:
        _exec(store, "DELETE FROM auth_sessions WHERE token_hash=?", (_h(token),))


def ensure_first_admin(store, settings, *, on_addon: bool | None = None, security_on: bool,
                       reveal=None) -> str | None:
    """Docker and pip: an admin from ``ADMIN_USERNAME``/``ADMIN_PASSWORD`` while none
    exists; with Security on and neither set, ``admin`` with a generated password, logged
    once, or handed to ``reveal`` (the startup banner) instead. The add-on makes its first
    admin from the sidebar instead. Returns what was done, for the log."""
    if on_addon is None:
        from . import environment
        on_addon = not environment.account_feature("first_admin_from_settings")
    if on_addon or has_admin(store):
        return None
    name, pw = settings.admin_username, settings.admin_password
    if name and pw:
        if _rows(store, "SELECT id FROM auth_users WHERE username=?", (name,)):
            return None
        create_user(store, name, pw, "admin")
        log.warning("Security: first admin '%s' created from ADMIN_USERNAME/ADMIN_PASSWORD.", name)
        return "from settings"
    if not security_on or _rows(store, "SELECT id FROM auth_users WHERE username='admin'"):
        return None
    pw = secrets.token_urlsafe(12)
    create_user(store, "admin", pw, "admin")
    if reveal is not None:
        reveal(pw)
    else:
        log.warning("Security: first admin created. Username: admin  Password: %s  (shown "
                    "once; change it under Settings → Admin → Security)", pw,
                    extra={"console_only": True})
    log.warning("Security: first admin 'admin' created; its password was printed to the "
                "console only, in the startup banner (docker logs, or the terminal the "
                "bridge runs in).")
    return "generated"


def reset_password(store, username: str) -> str:
    """For the command line: a new random password for ``username``, unlocked and enabled.
    A name that doesn't exist yet is created as an admin."""
    pw = secrets.token_urlsafe(12)
    r = _rows(store, "SELECT id FROM auth_users WHERE username=?", (username,))
    if r:
        update_user(store, r[0]["id"], password=pw, enabled=True, expires_at=None)
        _two_step_clear(store, r[0]["id"])      # a lost authenticator can lock you out too
    else:
        create_user(store, username, pw, "admin")
    record(store, username, "password reset from the command line (two-step sign-in off)"
           if r else "password reset from the command line")
    return pw


# ── two-step sign-in (#1037) ──────────────────────────────────────────────────────
def hotp(key: bytes, counter: int, digits: int = TOTP_DIGITS, algo: str = "sha1") -> str:
    """RFC 4226 HOTP; RFC 6238 TOTP is this with ``counter`` = the 30-second step."""
    mac = hmac.new(key, struct.pack(">Q", counter), getattr(hashlib, algo)).digest()
    off = mac[-1] & 0x0F
    n = struct.unpack(">I", mac[off:off + 4])[0] & 0x7FFFFFFF
    return str(n % 10 ** digits).zfill(digits)


def _b32(secret: str) -> bytes:
    s = secret.strip().replace(" ", "").upper()
    return base64.b32decode(s + "=" * (-len(s) % 8))


def totp(secret: str, step: int) -> str:
    """The 6-digit code for a base32 secret at a 30-second step."""
    return hotp(_b32(secret), step)


def _fernet():
    """The key that encrypts two-step secrets, made on first use in ``DATA_DIR``: a
    copy of the database alone (a backup) doesn't carry the secrets."""
    from cryptography.fernet import Fernet
    from . import environment
    p = Path(environment.DATA_DIR) / "two_step.key"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(Fernet.generate_key())
        except FileExistsError:
            pass
    return Fernet(p.read_bytes().strip())


def _seal(secret: str) -> str:
    return _fernet().encrypt(secret.encode()).decode()


def _open(sealed: str) -> str | None:
    from cryptography.fernet import InvalidToken
    if not sealed:
        return None
    try:
        return _fernet().decrypt(sealed.encode()).decode()
    except (InvalidToken, ValueError, OSError):
        log.warning("Two-step sign-in: a secret can't be decrypted (DATA_DIR/two_step.key "
                    "missing or changed); reset that account's two-step sign-in.")
        return None


def _match(secret: str | None, code: str, now: float, last_step: int) -> int | None:
    """The step a 6-digit code belongs to, within one step either side and later than
    the last one used; else None."""
    if not secret or not re.fullmatch(r"\d{6}", code):
        return None
    t = int(now // TOTP_STEP)
    for step in range(t - TOTP_SKEW, t + TOTP_SKEW + 1):
        if step > last_step and hmac.compare_digest(totp(secret, step), code):
            return step
    return None


def _norm_recovery(code: str) -> str:
    return re.sub(r"[\s-]", "", code or "").lower()


def _use_code(store, u: dict, code, now: float) -> str:
    """Check and use up a code: ``totp`` or ``recovery``, or ``""`` when wrong."""
    code = str(code or "").strip()
    if re.fullmatch(r"\d{6}", code.replace(" ", "")):
        step = _match(_open(u["totp_secret"]), code.replace(" ", ""), now, u["totp_step"])
        if step is None:
            return ""
        _exec(store, "UPDATE auth_users SET totp_step=? WHERE id=?", (step, u["id"]))
        return "totp"
    norm = _norm_recovery(code)
    if len(norm) != 10:
        return ""
    for r in _rows(store, "SELECT id, code_hash FROM auth_recovery WHERE user_id=? AND "
                          "used_at IS NULL", (u["id"],)):
        try:
            if _ph.verify(r["code_hash"], norm):
                _exec(store, "UPDATE auth_recovery SET used_at=? WHERE id=?", (now, r["id"]))
                return "recovery"
        except (VerificationError, InvalidHashError):
            continue
    return ""


def two_step_required(store) -> bool:
    """Whether admins must use two-step sign-in."""
    return store is not None and store.get_config(_REQUIRE_KEY) == "1"


def set_two_step_required(store, on: bool, *, by: str) -> None:
    store.set_config(_REQUIRE_KEY, "1" if on else "0")
    record(store, by, "two-step sign-in required for admins" if on
           else "two-step sign-in no longer required for admins")


def two_step_status(store, user_id: int) -> dict:
    """An account's own view: its mode and recovery codes left. Never the secret."""
    u = _get(store, user_id)
    left = _rows(store, "SELECT COUNT(*) AS n FROM auth_recovery WHERE user_id=? AND "
                        "used_at IS NULL", (user_id,))[0]["n"]
    return {"mode": _mode(u), "recovery_left": left,
            "required": u["role"] == "admin" and two_step_required(store)}


def _qr_svg(uri: str) -> str:
    import segno
    return segno.make(uri, error="m").svg_inline(scale=5, border=2, dark="#000",
                                                 light="#fff")


def two_step_begin(store, user_id: int) -> dict:
    """Start setup: a new secret, its ``otpauth://`` URI and QR code (SVG). Returned
    here only; it takes effect once a code from it is confirmed."""
    u = _get(store, user_id)
    if u["role"] not in PASSWORD_ROLES and u["role"] in ROLES:
        raise AuthError("an api account signs in with tokens only")
    if _mode(u) != "password":
        raise AuthError("two-step sign-in is already on; turn it off first to set up "
                        "another authenticator")
    secret = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
    _exec(store, "UPDATE auth_users SET totp_pending=? WHERE id=?", (_seal(secret), user_id))
    label = quote(f"{ISSUER}:{u['username']}")
    uri = (f"otpauth://totp/{label}?secret={secret}&issuer={quote(ISSUER)}"
           f"&algorithm=SHA1&digits={TOTP_DIGITS}&period={TOTP_STEP}")
    return {"secret": secret, "uri": uri, "qr_svg": _qr_svg(uri)}


def _new_recovery(store, user_id: int) -> list[str]:
    _exec(store, "DELETE FROM auth_recovery WHERE user_id=?", (user_id,))
    codes = []
    for _ in range(RECOVERY_CODES):
        c = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(10))
        codes.append(c[:5] + "-" + c[5:])
        _exec(store, "INSERT INTO auth_recovery(user_id, code_hash) VALUES (?,?)",
              (user_id, _ph.hash(c)))
    return codes


def two_step_confirm(store, user_id: int, code: str, now: float | None = None) -> list[str]:
    """Finish setup with a code from the new secret: two-step sign-in is on (password +
    code), and the ten recovery codes are returned, once."""
    now = time.time() if now is None else now
    u = _get(store, user_id)
    secret = _open(u["totp_pending"])
    if secret is None:
        raise AuthError("start the setup again: no new authenticator is waiting")
    step = _match(secret, str(code or "").replace(" ", ""), now, -1)
    if step is None:
        raise AuthError("that code doesn't match; check the time on your phone and try the "
                        "next code")
    _exec(store, "UPDATE auth_users SET totp_secret=totp_pending, totp_pending='', "
                 "totp_mode='password_code', totp_step=? WHERE id=?", (step, user_id))
    _exec(store, "UPDATE auth_sessions SET setup_only=0 WHERE user_id=?", (user_id,))
    record(store, u["username"], "two-step sign-in turned on")
    return _new_recovery(store, user_id)


def _two_step_clear(store, user_id: int) -> None:
    _exec(store, "UPDATE auth_users SET totp_mode='password', totp_secret='', totp_pending='', "
                 "totp_step=0 WHERE id=?", (user_id,))
    _exec(store, "DELETE FROM auth_recovery WHERE user_id=?", (user_id,))


def two_step_set_mode(store, user_id: int, mode: str, code: str,
                      now: float | None = None) -> dict:
    """Switch between password + code and code only, or turn it off (``password``),
    with a current code. Off is refused for an admin while admins must use it."""
    now = time.time() if now is None else now
    if mode not in TWO_STEP_MODES:
        raise AuthError(f"the mode must be one of {', '.join(TWO_STEP_MODES)}")
    u = _get(store, user_id)
    if _mode(u) == "password":
        raise AuthError("two-step sign-in is off; set it up first")
    if mode == "password" and u["role"] == "admin" and two_step_required(store):
        raise AuthError("two-step sign-in is required for admins")
    if u["locked_until"] > now:
        raise AuthError(f"too many failed sign-ins; try again in {int(u['locked_until'] - now) + 1} s")
    if _use_code(store, u, code, now) != "totp":
        _fail(store, u, now, None, "two-step change failed: wrong code")
        raise AuthError("wrong or already used code")
    if mode == "password":
        _two_step_clear(store, user_id)
        record(store, u["username"], "two-step sign-in turned off")
    else:
        _exec(store, "UPDATE auth_users SET totp_mode=? WHERE id=?", (mode, user_id))
        record(store, u["username"], "two-step sign-in: " + ("code only" if mode == "code"
                                                              else "password and code"))
    return two_step_status(store, user_id)


def two_step_reset(store, user_id: int, *, by: str) -> dict:
    """An admin turns an account's two-step sign-in off (a lost phone)."""
    u = _get(store, user_id)
    _two_step_clear(store, user_id)
    record(store, u["username"], f"two-step sign-in reset by {by}")
    return _public(_get(store, user_id), time.time())


# ── API tokens (phase 4) ──────────────────────────────────────────────────────────
def _token_public(r: dict, now: float) -> dict:
    return {"id": r["id"], "user_id": r["user_id"], "username": r.get("username"),
            "role": r.get("role"), "name": r["name"], "hint": r["hint"],
            "created_at": r["created_at"], "expires_at": r["expires_at"],
            "expired": r["expires_at"] <= now, "last_used": r["last_used"]}


def tokens(store, now: float | None = None) -> list[dict]:
    now = time.time() if now is None else now
    return [_token_public(r, now) for r in _rows(
        store, "SELECT t.*, u.username, u.role FROM auth_tokens t "
               "JOIN auth_users u ON u.id=t.user_id ORDER BY t.created_at DESC")]


def create_token(store, user_id: int, name: str, days: int,
                 now: float | None = None) -> tuple[str, dict]:
    """A new token for an account: ``(token, its listing)``. The token is shown once."""
    now = time.time() if now is None else now
    u = _get(store, user_id)
    name = (name or "").strip()
    if not name or len(name) > 64:
        raise AuthError("give the token a name (1–64 characters), e.g. what will use it")
    if days not in TOKEN_DAYS:
        raise AuthError(f"a token lasts {', '.join(map(str, TOKEN_DAYS))} days")
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    tid = _exec(store, "INSERT INTO auth_tokens(user_id, name, token_hash, hint, created_at, "
                       "expires_at) VALUES (?,?,?,?,?,?)",
                (user_id, name, _h(token), token[-4:], now, now + days * 86400))
    record(store, u["username"], f"token '{name}' created ({days} days)")
    r = _rows(store, "SELECT t.*, u.username, u.role FROM auth_tokens t "
                     "JOIN auth_users u ON u.id=t.user_id WHERE t.id=?", (tid,))[0]
    return token, _token_public(r, now)


def revoke_token(store, token_id: int) -> None:
    r = _rows(store, "SELECT t.name, u.username FROM auth_tokens t JOIN auth_users u "
                     "ON u.id=t.user_id WHERE t.id=?", (token_id,))
    if not r:
        raise AuthError("no such token")
    _exec(store, "DELETE FROM auth_tokens WHERE id=?", (token_id,))
    record(store, r[0]["username"], f"token '{r[0]['name']}' revoked")


def token_user(store, token: str | None, now: float | None = None) -> dict | None:
    """The account a Bearer token belongs to, or None (unknown, expired, revoked, or the
    account disabled or expired)."""
    if not token or not token.startswith(TOKEN_PREFIX):
        return None
    now = time.time() if now is None else now
    r = _rows(store, "SELECT t.id AS tid, t.last_used AS t_used, u.* FROM auth_tokens t "
                     "JOIN auth_users u ON u.id=t.user_id "
                     "WHERE t.token_hash=? AND t.expires_at>?", (_h(token), now))
    if not r or not r[0]["enabled"] or (r[0]["expires_at"] and r[0]["expires_at"] <= now):
        return None
    if not r[0]["t_used"] or now - r[0]["t_used"] >= _USED_EVERY_S:
        _exec(store, "UPDATE auth_tokens SET last_used=? WHERE id=?", (now, r[0]["tid"]))
    return _public(r[0], now)
