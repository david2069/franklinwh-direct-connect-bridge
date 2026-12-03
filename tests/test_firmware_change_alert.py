"""Owner 2026-12-03: the aGate went from V12R02B60D00 to V12R02B65D00 and the bridge never
said so. The last version was kept in memory only, so an update while the bridge was
restarting (an add-on update, a reboot) was never seen. Now it is kept per gateway, and a
change raises a FIRMWARE_CHANGED alert as well as the push it already sent."""
from franklinwh_direct_connect_bridge import alerts, firmware_watch as fw
from franklinwh_direct_connect_bridge.db import MetricsStore


def _st(tmp_path):
    return MetricsStore(str(tmp_path / "m.db"))


def test_the_first_version_seen_is_no_change(tmp_path):
    st = _st(tmp_path)
    assert fw.observe(st, "gw1", "V12R02B60D00") is None
    assert fw.observe(st, "gw1", "V12R02B60D00") is None


def test_a_change_across_a_restart_is_seen(tmp_path):
    fw.observe(_st(tmp_path), "gw1", "V12R02B60D00")
    st = _st(tmp_path)                      # the bridge restarts: a new store object, same file
    assert fw.observe(st, "gw1", "V12R02B65D00") == "V12R02B60D00"
    assert fw.observe(st, "gw1", "V12R02B65D00") is None


def test_each_gateway_has_its_own(tmp_path):
    st = _st(tmp_path)
    fw.observe(st, "gw1", "A")
    assert fw.observe(st, "gw2", "B") is None


def test_no_version_read_changes_nothing(tmp_path):
    st = _st(tmp_path)
    fw.observe(st, "gw1", "A")
    assert fw.observe(st, "gw1", None) is None
    assert fw.observe(st, "gw1", "A") is None


def test_the_alert_is_an_event_with_both_versions(tmp_path):
    st = _st(tmp_path)
    assert alerts.CATALOGUE["FIRMWARE_CHANGED"]["kind"] == alerts.EVENT
    # critical: the dialog that stays until acknowledged, and Home Assistant (the owner asked
    # for a banner, not only the badge)
    assert alerts.CATALOGUE["FIRMWARE_CHANGED"]["severity"] == alerts.CRITICAL
    aid = alerts.raise_event(st, "gw1", "FIRMWARE_CHANGED", fw.message("Home", "A", "B"))
    assert aid is not None
    msg = fw.message("Home", "V12R02B60D00", "V12R02B65D00")
    assert "V12R02B60D00" in msg and "V12R02B65D00" in msg and "Home" in msg
