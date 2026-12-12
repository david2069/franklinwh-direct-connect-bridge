"""#1186: the app announces itself to the Marketplace companion integration.

At start, in the Home Assistant app only, the bridge posts a Supervisor discovery message
for ``franklinwh_direct_connect``: where it is and, with Security on, a token for the
account ``home-assistant-integration`` and the HTTPS certificate's fingerprint. Each start
makes a new token and revokes the one before. That account never counts as the install's
admin. Measured end to end on the HAOS test VM (2026-12-12, docs/developers/
marketplace-companion.md); these tests pin the bridge's half without a Supervisor.
"""
import pathlib
import urllib.error

import pytest
import yaml

from franklinwh_direct_connect_bridge import auth, companion, config, security, tls
from franklinwh_direct_connect_bridge.db import MetricsStore

pytestmark = pytest.mark.security_on
ROOT = pathlib.Path(__file__).resolve().parents[1]
FP = "AB:CD:" + ":".join(["00"] * 30)


@pytest.fixture
def store(tmp_path):
    s = MetricsStore(str(tmp_path / "m.db"))
    auth.ensure_tables(s)
    auth._exec(s, "DELETE FROM auth_users")
    security.set_enabled(s, True)
    return s


@pytest.fixture
def supervisor(monkeypatch):
    """A fake Supervisor: answers the app's own info, records what is posted."""
    sent = []

    def call(method, path, body=None, timeout=10):
        if (method, path) == ("GET", "/addons/self/info"):
            return {"data": {"hostname": "local-franklinwh-local-bridge"}}
        if (method, path) == ("POST", "/discovery"):
            sent.append(body)
            return {"data": {"uuid": "u1"}}
        raise AssertionError(f"unexpected {method} {path}")
    monkeypatch.setattr(companion, "IS_HA_ADDON", True)
    monkeypatch.setenv("SUPERVISOR_TOKEN", "sv-token")
    monkeypatch.setattr(companion, "_supervisor", call)
    monkeypatch.setitem(tls.status, "certfile", "/data/bridge.crt")
    monkeypatch.setattr(tls, "describe", lambda c: {"fingerprint_sha256": FP})
    monkeypatch.setattr(companion, "integration_installed", lambda: True)
    return sent


def _cfg(sent):
    assert sent[-1]["service"] == "franklinwh_direct_connect"
    return sent[-1]["config"]


def test_the_app_announces_where_it_is_and_how_to_call_it(store, supervisor):
    assert companion.announce(config.get_settings(), store) is True
    cfg = _cfg(supervisor)
    assert cfg["host"] == "local-franklinwh-local-bridge"
    assert cfg["port"] == 8101 and cfg["https_port"] == 8102
    assert cfg["security"] is True and cfg["fingerprint_sha256"] == FP
    who = auth.token_user(store, cfg["token"])
    assert who["username"] == auth.INTEGRATION_ACCOUNT and who["role"] == "admin"


def test_each_start_revokes_the_token_before(store, supervisor):
    s = config.get_settings()
    companion.announce(s, store)
    first = _cfg(supervisor)["token"]
    companion.announce(s, store)
    second = _cfg(supervisor)["token"]
    assert first != second
    assert auth.token_user(store, first) is None          # revoked
    assert auth.token_user(store, second) is not None
    mine = [t for t in auth.tokens(store) if t["name"] == companion.TOKEN_NAME]
    assert len(mine) == 1                                  # tokens don't pile up


def test_with_security_off_no_token_is_sent(store, supervisor):
    security.set_enabled(store, False)
    companion.announce(config.get_settings(), store)
    cfg = _cfg(supervisor)
    assert cfg["security"] is False and "token" not in cfg and "fingerprint_sha256" not in cfg
    assert auth.users(store) == []                         # no account made either


def test_the_integration_account_is_never_the_install_admin(store, supervisor):
    companion.announce(config.get_settings(), store)
    assert not auth.has_admin(store)                       # a new install still asks for one
    # A real admin still counts.
    auth.create_user(store, "owner", "correct horse", "admin")
    assert auth.has_admin(store)


def test_a_persons_account_of_that_name_is_left_alone(store, supervisor):
    auth.create_user(store, auth.INTEGRATION_ACCOUNT, "", "api")
    assert companion.announce(config.get_settings(), store) is False
    assert supervisor == []                                # nothing announced
    u = [u for u in auth.users(store) if u["username"] == auth.INTEGRATION_ACCOUNT][0]
    assert u["role"] == "api" and auth.tokens(store) == []


def test_outside_the_app_nothing_is_announced(store, supervisor, monkeypatch):
    monkeypatch.setattr(companion, "IS_HA_ADDON", False)
    assert companion.announce(config.get_settings(), store) is False
    assert supervisor == [] and auth.users(store) == []


def test_a_refused_announcement_never_stops_the_bridge(store, monkeypatch):
    def refuse(method, path, body=None, timeout=10):
        if method == "GET":
            return {"data": {"hostname": "h"}}
        raise urllib.error.HTTPError("http://supervisor/discovery", 403, "forbidden", {}, None)
    monkeypatch.setattr(companion, "IS_HA_ADDON", True)
    monkeypatch.setenv("SUPERVISOR_TOKEN", "sv-token")
    monkeypatch.setattr(companion, "_supervisor", refuse)
    monkeypatch.setattr(companion, "integration_installed", lambda: True)
    assert companion.announce(config.get_settings(), store) is False


def test_the_app_declares_the_service_it_announces():
    # The Supervisor refuses a discovery for a service the app doesn't list (403).
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    assert companion.SERVICE in cfg["discovery"]
    assert cfg["hassio_api"] is True


# ── only when the integration is installed (measured: otherwise HA logs an ERROR) ──

@pytest.mark.parametrize("installed", [False, None])
def test_without_the_integration_nothing_is_announced(store, supervisor, monkeypatch, installed):
    monkeypatch.setattr(companion, "integration_installed", lambda: installed)
    assert companion.announce(config.get_settings(), store) is False
    assert supervisor == [] and auth.users(store) == []   # no account, no token either


def test_it_asks_again_until_the_integration_is_installed(store, supervisor, monkeypatch):
    answers = iter([False, None, True])
    monkeypatch.setattr(companion, "integration_installed", lambda: next(answers))
    slept = []
    assert companion.announce_when_installed(config.get_settings(), store,
                                             sleep=slept.append, tries=5) is True
    assert slept == [companion.RECHECK_S] * 2 and len(supervisor) == 1


@pytest.mark.parametrize("error, expected", [
    (RuntimeError("websocket: Integration not found"), False),
    (RuntimeError("websocket: Unknown command."), None),
    (ConnectionError("refused"), None)])
def test_how_home_assistants_answer_is_read(monkeypatch, error, expected):
    from franklinwh_direct_connect_bridge import ha_supervisor

    def ws(payload, timeout=5.0):
        assert payload == {"type": "manifest/get", "integration": "franklinwh_direct_connect"}
        raise error
    monkeypatch.setattr(ha_supervisor, "ws_call", ws)
    assert companion.integration_installed() is expected
    monkeypatch.setattr(ha_supervisor, "ws_call", lambda payload, timeout=5.0: {"domain": "x"})
    assert companion.integration_installed() is True
