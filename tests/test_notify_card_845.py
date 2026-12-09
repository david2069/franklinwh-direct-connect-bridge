"""#845 (owner 2026-11-26): Settings → Notifications only lists the HA instances, with one
link to the Home Assistant tab where they are added, edited, enabled/disabled and removed;
the list reloads when an instance changes anywhere; Connect to Home Assistant opens the
Home Assistant tab; Recent notifications sits in a fixed-height scroll area, with the full
list in Logs → Notifications."""
from pathlib import Path

from franklinwh_direct_connect_bridge import setup_wizard

ROOT = Path(__file__).resolve().parents[1] / "src/franklinwh_direct_connect_bridge"
SETTINGS = (ROOT / "templates/tabs/settings.html").read_text()
SET_JS = (ROOT / "static/js/settings_tab.js").read_text()
HA = (ROOT / "templates/tabs/ha.html").read_text()
HA_JS = (ROOT / "static/js/ha_tab.js").read_text()


def _block(src, start, end):
    i = src.index(start)
    return src[i:src.index(end, i)]


def test_settings_only_lists_the_instances_and_links_to_the_ha_tab():
    block = _block(SETTINGS, 'id="settings-ha-instances"', "<!-- ── Companion Devices ── -->")
    for gone in ("openAddInstance()", "toggleInstance(", "deleteInstance(", "saveInstance()"):
        assert gone not in block, gone
    assert "setActiveTab('ha')" in block and 'data-testid="manage-ha-instances"' in block
    for gone in ("async toggleInstance(", "async deleteInstance(", "openAddInstance()", "async saveInstance()"):
        assert gone not in SET_JS, gone


def test_the_ha_tab_can_enable_and_disable_in_one_click():
    assert "toggleEnabled(i)" in HA and "async toggleEnabled(" in HA_JS


def test_the_list_reloads_when_an_instance_changes():
    assert HA_JS.count("fwh-ha-instances-changed") >= 3            # save, remove, enable/disable
    assert "fwh-ha-instances-changed" in (ROOT / "static/js/setup_wizard.js").read_text()
    assert "@fwh-ha-instances-changed.window" in SETTINGS


def test_connect_to_home_assistant_opens_the_ha_tab():
    task = next(t for t in setup_wizard._TASKS if t[0] == "home_assistant")
    assert task[4] == {"open": {"tab": "ha"}}


def test_recent_notifications_scroll_in_a_fixed_height_with_the_full_list_in_logs():
    block = _block(SETTINGS, "<!-- ── Recent notifications", "<!-- Add-on note -->")
    assert 'data-testid="notify-recent"' in block and "overflow-y-auto" in block
    assert "logsView = 'notify'" in block
    logs = (ROOT / "templates/tabs/logs.html").read_text()
    assert "logsView === 'notify'" in logs and "viewPage($store.app.logsView)" in logs
    assert "for (const e of this.notifyLog || [])" in (ROOT / "static/js/logs_tab.js").read_text()
    assert "async loadNotifyLog(" in (ROOT / "static/js/logs_tab.js").read_text()
    from franklinwh_direct_connect_bridge import tab_access
    assert tab_access.read_allowed(("logs",), "/api/notify/log")
