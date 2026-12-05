"""#999 Phase 2: automatic Wi-Fi tries while the aGate is still on 4G, with back-off.

The spec is the owner's back-off on issue #999 (2026-12-04): back-off 30 min → 1 h → 2 h →
4 h, at most 4 tries a day; every try scans first and sends nothing when the check fails;
pause until someone acts after 3 scan failures in a row (not seen / too weak / no networks)
or 2 sends in a row that didn't connect; one notification when paused; resets on Wi-Fi by
any route, a manual success, Resume or a changed saved network; "Not today" until
midnight; a 4G-only site (#944) or no saved network: no automatic tries at all.

A fake clock drives :func:`wifi_auto.tick`; the library's scan and switch are stubbed
at the bridge's ``wifi_lan`` boundary with the shapes the library returns.
"""
import time

import pytest
from fastapi.testclient import TestClient

from franklinwh_direct_connect_bridge import (alerts, app as app_module, config, db,
                                               environment, security, state, tls,
                                               troubleshoot, wifi_auto, wifi_lan)

G = "gateway=gw-a"
T0 = time.mktime((2026, 12, 4, 0, 30, 0, 0, 0, -1))   # 00:30 local: one day holds the tests
MIN = 60.0


def _nets(*rows):
    return {"ts": 0, "scan_seconds": 13.0, "result": 0, "min_signal_pct": 30, "warnings": [],
            "networks": [{"ssid": s, "signal_pct": p, "secured": True, "usable": p >= 30,
                          "seen_count": 1} for s, p in rows]}


class Site:
    """The aGate as the stubs see it: its saved network, what each scan hears, and what
    each send does (``connected`` / ``timeout`` / ``refused``)."""

    def __init__(self):
        self.ssid = "Home-2G"
        self.scan = _nets(("Home-2G", 64), ("Garage-Ext", 41))
        self.outcome = "connected"
        self.scans = 0
        self.sends: list[str] = []


@pytest.fixture
def env(monkeypatch):
    state.reset_gateways()
    alerts.reset()
    troubleshoot.reset()
    troubleshoot.set_4g_settings({})
    wifi_lan.reset()
    monkeypatch.delenv("FWH_CLOUD_EMAIL", raising=False)
    monkeypatch.setattr(config, "_settings", None)
    s = config.get_settings()
    store = db.get_store(s)
    wifi_auto.reset(store)
    state.register_gateway("gw-a", "10.0.0.1", "Home aGate")
    site = Site()
    clock = {"now": T0}
    monkeypatch.setattr(wifi_auto, "clock", lambda: clock["now"])
    monkeypatch.setattr(wifi_lan, "saved_ssid", lambda s, host: site.ssid)

    def scan(s, host, gid):
        site.scans += 1
        return dict(site.scan, ts=clock["now"])

    monkeypatch.setattr(wifi_lan, "scan", scan)

    def start(s, host, gid, ssid, password=None, on_done=None, scan=None):
        site.sends.append(ssid)
        out = {"connected": {"ok": True, "outcome": "connected", "elapsed_s": 48.0},
               "timeout": {"ok": False, "outcome": "timeout", "elapsed_s": 180.0},
               "refused": {"ok": False, "outcome": "refused", "reasons": ["no fallback"]},
               }[site.outcome]
        on_done(dict(out, message=""))
        return True

    monkeypatch.setattr(wifi_lan, "start", start)
    sent = []
    monkeypatch.setattr(wifi_auto, "_notify_paused", lambda store, gid, text: sent.append(("paused", text)))
    monkeypatch.setattr(wifi_auto, "_notify_started", lambda store, gid, ssid: sent.append(("started", ssid)))
    store.record_link_probe("gw-a", "ok")
    yield {"store": store, "site": site, "clock": clock, "sent": sent, "mp": monkeypatch}
    alerts.reset()
    troubleshoot.reset()
    troubleshoot.set_4g_settings({})
    wifi_auto.reset(store)
    monkeypatch.setattr(config, "_settings", None)
    state.reset_gateways()


def _on_4g(env, minutes_ago=31):
    """The aGate's own reports: on 4G since ``minutes_ago``, so still on 4G now."""
    now = env["clock"]["now"]
    troubleshoot.note_local_network("gw-a", True, {"net_cloud_via": "4G"}, now=now - minutes_ago * MIN)
    troubleshoot.note_local_network("gw-a", True, {"net_cloud_via": "4G"}, now=now)


def _on_wifi(env):
    troubleshoot.note_local_network("gw-a", True, {"net_cloud_via": "WiFi"}, now=env["clock"]["now"])


def _tick(env, at=None):
    if at is not None:
        env["clock"]["now"] = at
    wifi_auto.tick(env["store"], sync=True)
    return wifi_auto.status(env["store"], "gw-a")


def _audit(store):
    return [r for r in store.control_log(limit=200) if r["action"] == "wifi_auto"]


# ── when it tries ────────────────────────────────────────────────────────────
def test_nothing_before_still_on_4g(env):
    troubleshoot.note_local_network("gw-a", True, {"net_cloud_via": "4G"}, now=T0)
    st = _tick(env, T0 + 5 * MIN)
    assert env["site"].scans == 0 and st["state"] == "waiting"


def test_first_try_when_still_on_4g_scans_then_sends_once(env):
    env["site"].outcome = "timeout"
    _on_4g(env)
    st = _tick(env)
    assert env["site"].scans == 1 and env["site"].sends == ["Home-2G"]
    assert st["tries_today"] == 1 and st["next_ts"] == T0 + 30 * MIN
    assert env["sent"][0] == ("started", "Home-2G")
    rows = _audit(env["store"])
    assert rows and "Home-2G seen at 64 %" in rows[0]["detail"] and rows[0]["result"] == "timeout"
    assert any("Home-2G seen at 64 %" in h["text"] for h in st["history"])


def test_back_off_30m_1h_2h_4h_and_4_a_day(env):
    env["site"].scan = _nets(("Garage-Ext", 41))      # never seen: no sends at all
    _on_4g(env)
    times = []
    t = T0
    for _ in range(12):
        st = _tick(env, t)
        if st["tries_today"] > len(times):
            times.append(t)
        t += 10 * MIN
        if st["state"] == "paused":
            break
    # 3 not-seen in a row pause before the day's limit: 30 min then 1 h between them.
    assert [round((b - a) / MIN) for a, b in zip(times, times[1:])] == [30, 60]
    assert env["site"].sends == []


def test_waits_double_and_the_day_holds_4(env):
    env["site"].outcome = "timeout"
    _on_4g(env)
    # Alternate kinds so neither pause rule fires: timeout, then not seen, then timeout...
    plan = ["timeout", "not_seen", "timeout", "not_seen", "timeout"]
    waits, last = [], None
    for kind in plan:
        env["site"].scan = _nets(("Home-2G", 64)) if kind == "timeout" else _nets(("Other", 50))
        st = wifi_auto.status(env["store"], "gw-a")
        due = st["next_ts"] or env["clock"]["now"]
        st = _tick(env, due)
        if last is not None:
            waits.append(round((due - last) / MIN))
        last = due
        if st["tries_today"] >= 4:
            break
    assert waits == [30, 60, 120]
    assert st["tries_today"] == 4 and st["state"] == "limit"
    n = env["site"].scans
    _tick(env, last + 5 * 3600)                       # still the same day: no 5th try
    assert env["site"].scans == n


def test_each_try_scans_first_and_sends_nothing_when_not_seen_weak_or_empty(env):
    _on_4g(env)
    for scan in (_nets(("Other", 70)), _nets(("Home-2G", 22)), _nets()):
        env["site"].scan = scan
        wifi_auto.resume(env["store"], "gw-a", by="test")
        _tick(env)
    assert env["site"].scans == 3 and env["site"].sends == []
    kinds = [r["result"] for r in _audit(env["store"])]
    assert set(kinds) == {"not_seen", "too_weak", "no_networks"}


# ── pause, with its own wording ──────────────────────────────────────────────
@pytest.mark.parametrize("scan,words", [
    (_nets(("Other", 70)), "Automatic Wi-Fi tries paused: Home-2G not seen in 3 scans"),
    (_nets(("Home-2G", 20)), "Automatic Wi-Fi tries paused: Home-2G too weak in 3 scans"),
    (_nets(), "Automatic Wi-Fi tries paused: the aGate's scan found no Wi-Fi networks 3 times. "
              "Is the router on?"),
])
def test_three_scan_failures_in_a_row_pause(env, scan, words):
    env["site"].scan = scan
    _on_4g(env)
    for _ in range(3):
        st = _tick(env, wifi_auto.status(env["store"], "gw-a")["next_ts"] or env["clock"]["now"])
    assert st["state"] == "paused" and st["paused"]["text"] == words
    assert env["sent"].count(("paused", words)) == 1           # ONE notification
    n = env["site"].scans
    for h in range(1, 48):                                       # holds: no midnight reset
        _tick(env, T0 + h * 3600)
    assert env["site"].scans == n and wifi_auto.status(env["store"], "gw-a")["state"] == "paused"
    assert [x for x in env["sent"] if x[0] == "paused"] == [("paused", words)]


def test_two_sends_that_did_not_connect_pause(env):
    env["site"].outcome = "timeout"
    _on_4g(env)
    _tick(env)
    st = _tick(env, T0 + 30 * MIN)
    assert env["site"].sends == ["Home-2G", "Home-2G"]
    assert st["state"] == "paused"
    assert st["paused"]["text"] == "Automatic Wi-Fi tries paused: Home-2G didn't connect twice"


def test_a_scan_failure_between_sends_breaks_the_run(env):
    env["site"].outcome = "timeout"
    _on_4g(env)
    _tick(env)
    env["site"].scan = _nets(("Other", 50))
    _tick(env, T0 + 30 * MIN)
    env["site"].scan = _nets(("Home-2G", 64))
    st = _tick(env, T0 + 90 * MIN)
    assert st["state"] != "paused"


# ── resets ───────────────────────────────────────────────────────────────────
def _paused(env):
    env["site"].scan = _nets()
    _on_4g(env)
    for _ in range(3):
        _tick(env, wifi_auto.status(env["store"], "gw-a")["next_ts"] or env["clock"]["now"])
    assert wifi_auto.status(env["store"], "gw-a")["state"] == "paused"


def test_resume_resets_to_the_first_step(env):
    _paused(env)
    wifi_auto.resume(env["store"], "gw-a", by="ui")
    st = wifi_auto.status(env["store"], "gw-a")
    assert st["paused"] is None and st["next_ts"] is None


def test_back_on_wifi_by_any_route_resets(env):
    _paused(env)
    _on_wifi(env)
    st = _tick(env, env["clock"]["now"] + MIN)
    assert st["paused"] is None and st["state"] == "waiting"
    assert any("Back on Wi-Fi" in h["text"] for h in st["history"])


def test_a_manual_success_resets(env):
    _paused(env)
    wifi_auto.on_manual_result("gw-a", {"ok": True, "outcome": "connected"})
    assert wifi_auto.status(env["store"], "gw-a")["paused"] is None


def test_a_changed_saved_network_resets(env):
    _paused(env)
    wifi_auto.note_ssid("gw-a", "New-Net")
    assert wifi_auto.status(env["store"], "gw-a")["paused"] is None


def test_a_success_stops_the_run(env):
    _on_4g(env)
    st = _tick(env)
    assert st["tries_today"] == 1 and st["paused"] is None
    # Until the aGate reports Wi-Fi, "still on 4G" stands: no try again straight away.
    assert st["next_ts"] == T0 + 30 * MIN
    _tick(env, T0 + MIN)
    assert len(env["site"].sends) == 1
    # Connected is held until the aGate stays on Wi-Fi (#1079), then counted.
    assert any(h["text"].startswith("Connected in 48 s · checking it stays on Wi-Fi")
               for h in st["history"])


# ── Not today, Reconnect now ─────────────────────────────────────────────────
def test_not_today_pauses_until_midnight(env):
    _on_4g(env)
    wifi_auto.not_today(env["store"], "gw-a")
    st = _tick(env)
    assert env["site"].scans == 0 and st["state"] == "not_today"
    lt = time.localtime(T0)
    midnight = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + 1, 0, 0, 0, 0, 0, -1))
    assert st["not_today_until"] == midnight
    _tick(env, midnight + MIN)
    assert env["site"].scans == 1


def test_reconnect_now_tries_at_once(env):
    env["site"].outcome = "timeout"
    _on_4g(env)
    _tick(env)
    wifi_auto.reconnect_now(env["store"], "gw-a")
    _tick(env, T0 + MIN)
    assert len(env["site"].sends) == 2


# ── when it never runs ───────────────────────────────────────────────────────
def test_a_4g_only_site_never_scans_or_tries(env):
    troubleshoot.set_4g_settings({"gw-a": {"only": True}})
    alerts.set_condition("gw-a", "AGATE_ON_4G", True, now=T0 - 3600)
    alerts.set_condition("gw-a", "AGATE_STILL_ON_4G", True, now=T0 - 1800)
    for h in range(0, 10):
        st = _tick(env, T0 + h * 3600)
    assert env["site"].scans == 0 and env["site"].sends == [] and env["sent"] == []
    assert st["state"] == "four_g_only"
    assert st["text"] == "This site uses 4G only: automatic Wi-Fi tries are off"


def test_no_saved_network_never_tries(env):
    env["site"].ssid = None
    _on_4g(env)
    st = _tick(env)
    assert env["site"].scans == 0 and env["site"].sends == [] and env["sent"] == []
    assert st["state"] == "no_saved" and st["tries_today"] == 0
    assert "no saved Wi-Fi network" in st["text"]


def test_turned_off_never_tries(env):
    wifi_auto.set_enabled(env["store"], "gw-a", False)
    _on_4g(env)
    st = _tick(env)
    assert env["site"].scans == 0 and st["state"] == "off"


def test_on_by_default_for_a_real_gateway_off_for_a_mock(env):
    assert wifi_auto.status(env["store"], "gw-a")["enabled"] is True
    state.get_gateway("gw-a").is_mock = True
    assert wifi_auto.status(env["store"], "gw-a")["enabled"] is False


def test_the_state_survives_a_restart(env):
    _paused(env)
    wifi_auto.forget_memory()
    assert wifi_auto.status(env["store"], "gw-a")["state"] == "paused"


# ── API and UI ───────────────────────────────────────────────────────────────
def test_api_resume_and_turn_off_are_admin_writes(env):
    c = TestClient(app_module.create_app())
    _paused(env)
    d = c.get("/api/network/wifi/auto?" + G).json()
    assert d["state"] == "paused" and d["max_per_day"] == 4
    assert c.post("/api/network/wifi/auto/resume?" + G).json()["paused"] is None
    assert c.put("/api/network/wifi/auto?" + G, json={"enabled": False}).json()["enabled"] is False
    acts = [r["action"] for r in env["store"].control_log(limit=50)]
    assert "wifi_auto_resume" in acts and "wifi_auto_setting" in acts


ING = {"X-Ingress-Path": "/api/hassio_ingress/x", "X-Remote-User-Name": "dana",
       "X-Remote-User-Groups": "system-users"}


@pytest.mark.security_on
def test_a_non_admin_cannot_change_it(env, monkeypatch):
    monkeypatch.setattr(environment, "IS_HA_ADDON", True)
    monkeypatch.setattr(tls, "running", lambda: True)
    security.set_enabled(env["store"], True)
    c = TestClient(app_module.create_app(), client=("172.30.32.2", 5000))
    assert c.post("/api/network/wifi/auto/resume?" + G, headers=ING).status_code == 403
    assert c.put("/api/network/wifi/auto?" + G, json={"enabled": False}, headers=ING).status_code == 403


def test_the_tick_runs_from_the_alert_monitor():
    import pathlib
    pkg = pathlib.Path(app_module.__file__).parent
    assert "wifi_auto.tick(" in (pkg / "alerts.py").read_text()


def test_the_card_follows_the_mock():
    import pathlib
    pkg = pathlib.Path(app_module.__file__).parent
    html = (pkg / "templates/tabs/network.html").read_text()
    for needle in ("Reconnect automatically", "Next try", "Recent", "Resume automatic tries",
                   'data-testid="wifi-auto"', "This site uses 4G only"):
        assert needle in html, needle
    js = (pkg / "static/js/network_tab.js").read_text()
    assert "' of ' + a.max_per_day + ' today)'" in js           # "14:12 (1 of 4 today)"


def test_notifications_use_actionable_buttons_and_the_brand():
    from franklinwh_direct_connect_bridge import notify, notify_buttons, notify_engine
    from franklinwh_direct_connect_bridge.actionable import templates
    title, msg = templates().render("wifi_auto_paused", gateway="Home aGate",
                                    reason="Automatic Wi-Fi tries paused: Home-2G not seen in 3 scans")
    assert title.startswith("FWH Direct Bridge · ") and "not seen in 3 scans" in msg
    title, _ = templates().render("wifi_auto_started", gateway="Home aGate", minutes=30, ssid="Home-2G")
    assert title == "FWH Direct Bridge · aGate still on 4G"
    assert {b.title for b in notify_buttons.wifi_auto_buttons()} == {"Reconnect now", "Not today"}
    assert notify_engine.DEFAULT_TRIGGERS["wifi_auto"]["enabled"] is True
