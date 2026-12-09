"""#1120 (owner, 2026-12-06): the Bridge log with "Last 7 days" showed times only
("12:12:57 AM", then "11:55:12 PM"), so lines from two days read as one. A day row now
goes before the first line and wherever the calendar day changes, in host time like the
Time column. The export keeps the full timestamp per line."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
JS = (ROOT / "static" / "js" / "logs_tab.js").read_text()
APP = (ROOT / "static" / "js" / "app.js").read_text()
HTML = (ROOT / "templates" / "tabs" / "logs.html").read_text()


def _src(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)].strip().rstrip(",")


@pytest.fixture(scope="module")
def page():
    pw = pytest.importorskip("playwright.sync_api")
    try:
        p = pw.sync_playwright().start()
        b = p.chromium.launch(channel="chrome", headless=True)
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no Chrome for Playwright here: {e}")
    pg = b.new_page()
    yield pg
    b.close()
    p.stop()


def _rows(page, ts_list, offset_min=600):
    rows = _src(JS, "    rowsWithDays() {", "    fmtDay(ts) {")
    day = _src(JS, "    fmtDay(ts) {", "    // Download the currently-shown lines")
    host = _src(APP, "    _fmtHostTime(ts, opts) {", "    // The site zone's short name")
    js = ("(a) => { const store = { hostTzOffsetMin: a.off, " + host + " };"
          " const o = { $store: { app: store }, filtered() { return a.ts.map(t => ({ ts: t })); },"
          + rows + ", " + day + " }; return o.rowsWithDays().map(r => r.day); }")
    return page.evaluate(js, {"ts": ts_list, "off": offset_min})


# 2026-12-06 13:55:12 UTC = 23:55:12 on the 6th at UTC+10; +17 min = 00:12 on the 7th.
LATE, EARLY = 1796565312, 1796565312 + 17 * 60 + 45


def test_a_day_row_where_midnight_falls_between_two_lines(page):
    days = _rows(page, [EARLY, LATE])          # newest first, as the log lists them
    assert days[0] == "Monday, December 7, 2026"
    assert days[1] == "Sunday, December 6, 2026"


def test_one_day_gets_one_row_at_the_top(page):
    days = _rows(page, [LATE, LATE - 60, LATE - 3600])
    assert days[0] and days[1:] == ["", ""]


def test_the_day_is_the_hosts_not_utcs(page):
    assert _rows(page, [LATE], offset_min=0)[0] == "Sunday, December 6, 2026"
    assert _rows(page, [LATE], offset_min=600)[0] == "Sunday, December 6, 2026"
    assert _rows(page, [LATE], offset_min=660)[0] == "Monday, December 7, 2026"


def test_the_list_shows_the_rows_and_the_export_keeps_full_timestamps():
    assert 'x-for="(r, i) in rowsWithDays()"' in HTML and 'data-testid="log-day"' in HTML
    assert "new Date(e.ts * 1000).toISOString()" in JS
