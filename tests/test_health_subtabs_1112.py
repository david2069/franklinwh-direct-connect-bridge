"""#1112: Health gets sub-tabs, listed in the sidebar, so it isn't one long page.

Owner, 2026-12-06: "There needs to be a sidebar hierarchy as there is so much info:
sub-tabs? Scrolling is annoyingly slow, a long page of indeterminate length." Overview keeps
the summary first; Reports holds the daily and weekly reports; Connection holds network
health. No card leaves Health; Firmware stays an Advanced tools sub-tab.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
HTML = (ROOT / "templates" / "tabs" / "health.html").read_text()
JS = (ROOT / "static" / "js" / "health_tab.js").read_text()
APP = (ROOT / "static" / "js" / "app.js").read_text()


def _shown_on(marker: str) -> str:
    """The x-show of the card that contains ``marker``."""
    i = HTML.index(marker)
    start = HTML.rfind('<div x-show="', 0, i)
    return re.match(r'<div x-show="([^"]+)"', HTML[start:]).group(1)


def test_the_sub_tabs():
    i = HTML.index('data-testid="health-subtabs"')
    bar = HTML[i:i + 600]
    assert "['overview','Overview'],['reports','Reports'],['connection','Connection']" in bar
    assert "setSub(t[0])" in bar


def test_each_card_is_on_its_sub_tab():
    assert _shown_on("healthReport('daily')") == "view === 'overview' || view === 'reports'"
    assert _shown_on("healthReport('weekly')") == "view === 'reports'"
    assert _shown_on('>Connection</div>') == "view === 'overview' || view === 'connection'"
    assert _shown_on("api/diagnostics/link") == "view === 'connection'"
    assert _shown_on('data-testid="conn-monitor"') == "view === 'connection'"
    assert _shown_on('data-testid="fw-tree"') == "view === 'firmware'"


def test_the_monitor_refreshes_only_while_its_sub_tab_is_shown():
    card = HTML[HTML.index('data-testid="conn-monitor"'):]
    assert "view === 'connection') load(); }, 10000)" in card[:6000]


def test_the_choice_is_remembered_and_the_sidebar_opens_it():
    assert "localStorage.getItem('fwh-health-sub')" in JS and "localStorage.setItem('fwh-health-sub'" in JS
    assert "window.addEventListener('fwh-open-health'" in JS
    assert "health: [{ id: 'overview', label: 'Overview' }, { id: 'reports', label: 'Reports' }" in APP
    assert "if (group === 'health') return this.healthView === c.id;" in APP
    assert "new CustomEvent('fwh-open-health', { detail: { view: c.id } })" in APP
