"""The Marketplace companion integration (#1186): the app announces itself to Home Assistant.

On Home Assistant OS (and Supervised), the app posts a discovery message to the Supervisor
for the service ``franklinwh_direct_connect``, which the app lists under ``discovery:`` in
its config. Home Assistant then starts the companion integration's ``async_step_hassio``,
and the integration knows where the bridge is without anyone typing an address.

Who can read the message (read 2026-12-12):
* Supervisor ``supervisor/api/discovery.py``: list and get are ``@require_home_assistant``,
  so only Home Assistant Core can read it; other apps can't.
* Home Assistant core 2026.12.0: config flows (where the message's data is used) need an admin
  (``components/config/config_entries.py``, ``require_admin``), and Core replays every
  discovery message at start (``components/hassio/discovery.py``).

With Security on, the message carries a token for the account ``home-assistant`` and the
HTTPS certificate's SHA-256 fingerprint, so the integration can call the API over HTTPS and
pin the bridge's own certificate. The bridge keeps only token hashes, so each start makes a
new token and revokes the one before: nothing secret is stored to announce it again.

Only when the integration is installed. Measured on the HAOS test VM (2026-12-12): with it
not installed, each announcement made Home Assistant log an ERROR with a traceback ("Cannot
find integration franklinwh_direct_connect"), twice per app start. So the bridge first asks
Home Assistant (websocket ``manifest/get``, which answers for an integration on disk whether
or not it is set up, and says "not found" without logging an error; core 2026.12.0
``websocket_api/commands.py``), and asks again every ``RECHECK_S`` until it is.
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import threading
import time
import urllib.error
import urllib.request

from .environment import IS_HA_ADDON

log = logging.getLogger(__name__)

#: The discovery service, equal to the companion integration's domain (Home Assistant
#: routes ``async_step_hassio`` by domain).
SERVICE = "franklinwh_direct_connect"
#: The account the integration's token belongs to (``auth.INTEGRATION_ACCOUNT``). Admin,
#: because adding a gateway is an admin call; it has a random password nobody is told, so
#: nobody signs in with it, and it never counts as the install's admin.
TOKEN_NAME = "Home Assistant integration"
TOKEN_DAYS = 365
_SUPERVISOR = "http://supervisor"
#: How often to ask again whether the integration is installed (installing it from the
#: Marketplace restarts Home Assistant, so this is the most it waits after that).
RECHECK_S = 300


def _supervisor(method: str, path: str, body: dict | None = None, timeout: float = 10) -> dict:
    token = os.environ.get("SUPERVISOR_TOKEN", "")
    req = urllib.request.Request(_SUPERVISOR + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {token}",
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode() or "{}")


def _account(store) -> int:
    """The id of the integration's account, made the first time. An account of that name
    that isn't an admin was made by a person: it is left alone (AuthError)."""
    from . import auth
    for u in auth.users(store):
        if u["username"] == auth.INTEGRATION_ACCOUNT:
            if u["role"] != "admin":
                raise auth.AuthError(f"an account named {auth.INTEGRATION_ACCOUNT} already "
                                     "exists and isn't the integration's; rename it")
            return u["id"]
    return auth.create_user(store, auth.INTEGRATION_ACCOUNT, secrets.token_urlsafe(24),
                            "admin")["id"]


def _fresh_token(store) -> str:
    """A new token for the integration; earlier ones of the same name are revoked."""
    from . import auth
    uid = _account(store)
    for t in auth.tokens(store):
        if t.get("user_id") == uid and t.get("name") == TOKEN_NAME:
            auth.revoke_token(store, t["id"])
    token, _ = auth.create_token(store, uid, TOKEN_NAME, TOKEN_DAYS)
    return token


def message(settings, store) -> dict:
    """The discovery config: where the bridge is, and with Security on how to call it."""
    from . import __version__, security, tls
    info = (_supervisor("GET", "/addons/self/info").get("data") or {})
    cfg = {"host": info.get("hostname") or "", "port": settings.http_port,
           "version": __version__, "security": bool(security.enabled(store))}
    if cfg["security"]:
        cfg["https_port"] = settings.https_port
        cfg["token"] = _fresh_token(store)
        cert = tls.status.get("certfile") or ""
        cfg["fingerprint_sha256"] = (tls.describe(cert).get("fingerprint_sha256")
                                     if cert else None)
    return cfg


def integration_installed() -> bool | None:
    """Whether Home Assistant has the companion integration: True, False (it says not
    found), or None (it couldn't be asked: starting, restarting). Never raises."""
    from . import ha_supervisor
    try:
        ha_supervisor.ws_call({"type": "manifest/get", "integration": SERVICE})
        return True
    except RuntimeError as e:
        return False if "not found" in str(e).lower() else None
    except Exception:  # noqa: BLE001 — Home Assistant not answering: ask again later
        return None


def announce(settings, store) -> bool:
    """Post the discovery message, if the integration is installed. Only in the app; never
    raises. True when sent."""
    if not IS_HA_ADDON or not os.environ.get("SUPERVISOR_TOKEN") or store is None:
        return False
    if integration_installed() is not True:
        return False
    try:
        cfg = message(settings, store)
        _supervisor("POST", "/discovery", {"service": SERVICE, "config": cfg})
        log.info("Home Assistant: announced this bridge to the FranklinWH Direct Connect "
                 "integration (%s:%s)", cfg["host"], cfg["port"])
        return True
    except urllib.error.HTTPError as e:
        log.warning("Home Assistant: the announcement for the integration was refused "
                    "(HTTP %s)", e.code)
    except Exception as e:  # noqa: BLE001 — the bridge runs the same without it
        log.warning("Home Assistant: the announcement for the integration wasn't sent: %s: %s",
                    type(e).__name__, e)
    return False


def announce_when_installed(settings, store, *, sleep=time.sleep, tries: int | None = None) -> bool:
    """Announce now if the integration is installed, else ask again every ``RECHECK_S``
    until it is (``tries`` bounds the loop, for tests). True once announced."""
    if not IS_HA_ADDON or not os.environ.get("SUPERVISOR_TOKEN") or store is None:
        return False
    n = 0
    while tries is None or n < tries:
        n += 1
        if announce(settings, store):
            return True
        sleep(RECHECK_S)
    return False


def start(settings, store) -> None:
    """At app start: announce in the background, so start-up never waits for it."""
    if IS_HA_ADDON and os.environ.get("SUPERVISOR_TOKEN") and store is not None:
        threading.Thread(target=announce_when_installed, args=(settings, store),
                         name="companion-announce", daemon=True).start()
