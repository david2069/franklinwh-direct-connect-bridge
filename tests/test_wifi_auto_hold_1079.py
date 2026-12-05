"""#1079: an automatic Wi-Fi try said "connected" and counted as a success at the first
reading of Wi-Fi, though the aGate went back to 4G minutes later (owner, 2026-12-06:
02:38 "Reconnected automatically · back on Wi-Fi in 21 s", ~02:54 currentNetType 4 again).

Now a connected try is held for HOLD_S (5 min); then one light network read (the
read-only confirm read) decides:
  * still on Wi-Fi: a success, the run resets (as before, only later);
  * back on 4G within the hold: a failed try, so the back-off and the pause after two
    failed sends apply, and Recent says so;
  * no reading: "couldn't confirm", nothing counted either way.
"""
from franklinwh_direct_connect_bridge import troubleshoot, wifi_auto

from test_wifi_auto_999 import MIN, T0, _audit, _on_4g, _tick, env  # noqa: F401


def _read(env, via):
    """What the confirm read sees: the aGate's 1118 currentNetType as net_cloud_via."""
    def read(gid):
        troubleshoot.note_local_network(gid, True, {"net_cloud_via": via},
                                        now=env["clock"]["now"])
        from franklinwh_direct_connect_bridge import state
        state.get_gateway(gid).net_read_ts = env["clock"]["now"]
        return True
    env["mp"].setattr(troubleshoot, "confirm_read", read)


def _no_read(env):
    env["mp"].setattr(troubleshoot, "confirm_read", lambda gid: False)


def _texts(st):
    return [h["text"] for h in st["history"]]


def test_connected_is_held_not_counted_at_once(env):
    _on_4g(env)
    st = _tick(env)
    assert st["state"] == "checking"
    assert any(t.startswith("Connected in 48 s · checking it stays on Wi-Fi") for t in _texts(st))
    assert not any("Reconnected automatically" in t for t in _texts(st))


def test_stays_on_wifi_for_the_hold_then_counts_as_success(env):
    _on_4g(env)
    _tick(env)
    _read(env, "WiFi")
    _tick(env, T0 + wifi_auto.HOLD_S)          # hold over: the confirm read runs
    st = _tick(env, T0 + wifi_auto.HOLD_S + MIN)
    assert st["state"] == "waiting" and st["paused"] is None and st["next_ts"] is None
    assert "Stayed on Wi-Fi for 5 min: reconnected" in _texts(st)
    assert _audit(env["store"])[0]["ok"] == 1


def test_back_on_4g_within_the_hold_counts_as_a_failed_try(env):
    _on_4g(env)
    _tick(env)
    _read(env, "4G")
    _tick(env, T0 + wifi_auto.HOLD_S)
    st = _tick(env, T0 + wifi_auto.HOLD_S + MIN)
    assert any(t.startswith("Back on 4G") and "counted as a failed try" in t for t in _texts(st))
    assert st["state"] != "checking"
    assert st["next_ts"] and st["next_ts"] > T0 + wifi_auto.HOLD_S   # waits, no instant retry
    assert _audit(env["store"])[0]["ok"] == 0


def test_a_poller_reading_of_4g_during_the_hold_fails_it_at_once(env):
    _on_4g(env)
    _tick(env)
    env["clock"]["now"] = T0 + 2 * MIN
    troubleshoot.note_local_network("gw-a", True, {"net_cloud_via": "WiFi"}, now=env["clock"]["now"])
    env["clock"]["now"] = T0 + 3 * MIN
    troubleshoot.note_local_network("gw-a", True, {"net_cloud_via": "4G"}, now=env["clock"]["now"])
    st = _tick(env)
    assert any(t.startswith("Back on 4G") for t in _texts(st))


def test_two_fallbacks_in_a_row_pause_as_two_failed_sends(env):
    _on_4g(env)
    _read(env, "4G")
    _tick(env)
    _tick(env, T0 + wifi_auto.HOLD_S)
    st = _tick(env, T0 + wifi_auto.HOLD_S + MIN)
    _tick(env, st["next_ts"])                  # second try, connects again …
    t2 = env["clock"]["now"]
    _tick(env, t2 + wifi_auto.HOLD_S)          # … and falls back again
    st = _tick(env, t2 + wifi_auto.HOLD_S + MIN)
    assert len(env["site"].sends) == 2
    assert st["state"] == "paused"


def test_no_reading_after_the_hold_is_not_counted_either_way(env):
    _on_4g(env)
    _tick(env)
    _no_read(env)
    _tick(env, T0 + wifi_auto.HOLD_S)
    st = _tick(env, T0 + wifi_auto.HOLD_S + wifi_auto.CONFIRM_WAIT_S + MIN)
    assert "Couldn't confirm it stayed on Wi-Fi: the aGate didn't answer the network read" in _texts(st)
    assert st["state"] != "checking" and st["paused"] is None


def test_a_manual_success_during_the_hold_ends_it(env):
    _on_4g(env)
    _tick(env)
    wifi_auto.on_manual_result("gw-a", {"ok": True, "outcome": "connected"})
    st = wifi_auto.status(env["store"], "gw-a")
    assert st["state"] != "checking"


def test_the_hold_survives_a_restart(env):
    _on_4g(env)
    _tick(env)
    wifi_auto.forget_memory()
    assert wifi_auto.status(env["store"], "gw-a")["state"] == "checking"


def test_the_wifi_tab_shows_the_checking_state():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
    html = (root / "templates" / "tabs" / "network.html").read_text()
    js = (root / "static" / "js" / "network_tab.js").read_text()
    assert "'checking'" in html and "a.state === 'checking'" in js
