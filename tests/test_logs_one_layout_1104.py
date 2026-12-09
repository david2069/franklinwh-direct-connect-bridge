"""#1104 phase 1 (owner, 2026-12-06): "It's a bit jarring flipping through the logs.
Inconsistent formatting." and "We need to be able to export from an Export button drop-down:
CSV or JSON format of the currently displayed log."

Every Logs sub-tab now has the Bridge log's table (Time · Result · Source · Message, a day row
where the day changes), search and filters, pages of 100 and an Export menu (CSV, JSON; the
Bridge log keeps its .log). Notifications show one row per send. The sidebar lists the four.

The real logs_tab.js runs in headless Chrome with a stub store; no bridge, no aGate.
"""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
JS = (ROOT / "static/js/logs_tab.js").read_text()
LOGS = (ROOT / "templates/tabs/logs.html").read_text()
APP = (ROOT / "static/js/app.js").read_text()

# 2026-12-09 20:03:09 AEDT (UTC+11) = 09:03:09 UTC
T = 1796806989


@pytest.fixture(scope="module")
def page():
    pw = pytest.importorskip("playwright.sync_api")
    try:
        p = pw.sync_playwright().start()
        b = p.chromium.launch(channel="chrome", headless=True)
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no Chrome for Playwright here: {e}")
    pg = b.new_page()
    pg.add_script_tag(content="window.liveCapMixin = () => ({});\n" + JS)
    yield pg
    b.close()
    p.stop()


def run(page, body, arg=None):
    """Run ``body`` with ``t`` = a logsTab() whose store is a stub (host UTC+11)."""
    js = ("(arg) => { const t = logsTab(); t.$store = { app: {"
          " hostTzOffsetMin: 660, controlLog: arg && arg.controlLog || [],"
          " controlActionLabel: (a) => ({set_mode: 'Operating mode'}[a] || a),"
          " _fmtHostTime(ts, o) { return new Date((ts + 660 * 60) * 1000)"
          ".toLocaleString('en-US', { ...o, timeZone: 'UTC' }); } } };"
          " if (arg && arg.notifyLog) t.notifyLog = arg.notifyLog;"
          " if (arg && arg.appMsgs) t.appMsgs = arg.appMsgs;"
          " if (arg && arg.entries) t.entries = arg.entries;" + body + " }")
    return page.evaluate(js, arg)


def _n(ts, event, msg, device, ok=1):
    return {"ts": ts, "event": event, "gateway": "aGate", "message": msg, "device": device, "ok": ok}


# ── Notifications: one row per send ─────────────────────────────────────────────────────

def test_a_send_to_two_devices_is_one_row_listing_both(page):
    log = [_n(T, "mode_change", "Operating mode changed", "Phone"),
           _n(T + 0.2, "mode_change", "Operating mode changed", "Tablet"),
           _n(T - 60, "aGate_offline", "aGate is unreachable", "Phone")]
    rows = run(page, "return t.notifySends();", {"notifyLog": log})
    assert len(rows) == 2
    assert rows[0]["devices"] == ["Phone", "Tablet"] and rows[0]["status"] == "sent"
    assert rows[0]["sub"] == "aGate · Phone, Tablet"


def test_a_send_that_failed_on_one_device_says_so(page):
    log = [_n(T, "x", "m", "Phone", 1), _n(T, "x", "m", "Tablet", 0)]
    rows = run(page, "return t.notifySends();", {"notifyLog": log})
    assert rows[0]["status"] == "failed on 1" and rows[0]["statusCls"] == "error"
    log = [_n(T, "x", "m", "Phone", 0)]
    assert run(page, "return t.notifySends()[0].status;", {"notifyLog": log}) == "failed"


# ── Pagination ──────────────────────────────────────────────────────────────────────────

def test_pages_of_100_and_a_page_past_the_end_falls_back(page):
    out = run(page, """
      const list = Array.from({length: 250}, (_, i) => i);
      const a = [t.pages('audit', list), t.pageOf('audit', list).length, t.pageOf('audit', list)[0]];
      t.goPage('audit', list, 2); const b = [t.pageNo('audit', list), t.pageOf('audit', list).length];
      t.goPage('audit', list, 5); const c = t.pageNo('audit', list);
      const d = t.pageOf('audit', list.slice(0, 30)).length;      // a filter narrowed it
      return [a, b, c, d, t.pages('audit', [])];""")
    assert out == [[3, 100, 0], [3, 50], 3, 30, 1]


def test_the_bridge_log_is_paged_and_each_page_starts_with_its_day(page):
    entries = [{"ts": T - i * 60, "level": "INFO", "name": "x", "message": str(i)} for i in range(150)]
    out = run(page, """
      const p1 = t.rowsWithDays(); t.goPage('log', t.filtered(), 1); const p2 = t.rowsWithDays();
      return [p1.length, p2.length, !!p1[0].day, !!p2[0].day];""", {"entries": entries})
    assert out == [100, 50, True, True]


# ── Search and filters ──────────────────────────────────────────────────────────────────

AUDIT = [{"ts": T, "action": "set_mode", "source": "ha", "detail": "mode=self", "result": "ok", "ok": 1},
         {"ts": T - 10, "action": "set_mode", "source": "ui", "detail": "mode=sed",
          "result": "refused: needs the Cloud API", "ok": 0},
         {"ts": T - 20, "action": "cloud_login", "source": "", "detail": "status · d***@example.invalid",
          "result": "", "ok": None}]


def test_audit_filters_by_result_source_and_search(page):
    out = run(page, """
      const n = () => t.viewFiltered('audit').length; const r = [n()];
      t.f.audit.status = 'failed'; r.push(n()); t.f.audit.status = '';
      t.f.audit.source = 'ha'; r.push(n()); t.f.audit.source = '';
      t.f.audit.q = 'cloud api'; r.push(n()); t.f.audit.q = 'OPERATING'; r.push(n());
      return [r, t.options('audit', 'source')];""", {"controlLog": AUDIT})
    assert out == [[3, 1, 1, 1, 2], ["ha", "ui"]]


def test_notification_filters_by_event_and_device(page):
    log = [_n(T, "mode_change", "a", "Phone"), _n(T, "mode_change", "a", "Tablet"),
           _n(T - 5, "aGate_offline", "b", "Phone")]
    out = run(page, """
      t.f.notify.device = 'Tablet'; const a = t.viewFiltered('notify').length;
      t.f.notify.device = ''; t.f.notify.event = 'aGate_offline'; const b = t.viewFiltered('notify').length;
      return [a, b, t.options('notify', 'device'), t.options('notify', 'event')];""", {"notifyLog": log})
    assert out == [1, 1, ["Phone", "Tablet"], ["aGate_offline", "mode_change"]]


# ── Times and day rows ──────────────────────────────────────────────────────────────────

def test_app_messages_keep_the_agates_clock_with_the_same_day_rows(page):
    msgs = [{"gateway_id": "g", "msg_id": 1, "title": "Grid restored", "content": "c",
             "category": "Grid outage", "time": "2026-12-05 15:59:44", "seen_ts": T},
            {"gateway_id": "g", "msg_id": 2, "title": "Go Off-Grid", "content": "c",
             "category": "Other", "time": "2026-12-04 23:57:17", "seen_ts": T}]
    rows = run(page, "return t.viewPage('appmsg');", {"appMsgs": msgs})
    assert [r["time"] for r in rows] == ["3:59:44 PM", "11:57:17 PM"]
    assert [r["day"] for r in rows] == ["Saturday, December 5, 2026", "Friday, December 4, 2026"]


def test_host_time_with_its_offset(page):
    assert run(page, f"return t.hostIso({T});") == "2026-12-09T20:03:09+11:00"
    assert run(page, "return t.hostIso(null);") == ""


# ── Export ──────────────────────────────────────────────────────────────────────────────

def test_export_is_what_is_shown_with_every_field_and_the_time(page):
    out = run(page, """
      t.f.audit.status = 'failed';
      return [t.exportRecords('audit'), t.toCsv(t.exportRecords('audit'))];""", {"controlLog": AUDIT})
    recs, csv = out
    assert recs == [{"time": "2026-12-09T20:02:59+11:00", "action": "set_mode", "source": "ui",
                     "detail": "mode=sed", "result": "refused: needs the Cloud API", "ok": 0}]
    assert csv.splitlines() == ["time,action,source,detail,result,ok",
                                "2026-12-09T20:02:59+11:00,set_mode,ui,mode=sed,"
                                "refused: needs the Cloud API,0"]


def test_csv_quotes_commas_quotes_and_lists(page):
    csv = run(page, """return t.toCsv([{a: 'x, y', b: 'say "hi"', c: ['P', 'T'], d: null}]);""")
    assert csv == 'a,b,c,d\n"x, y","say ""hi""","[""P"",""T""]",\n'


def test_the_masked_email_is_exported_as_shown(page):
    recs = run(page, "return t.exportRecords('audit');", {"controlLog": AUDIT})
    assert any("d***@example.invalid" in json.dumps(r) for r in recs)


def test_app_message_export_says_the_time_is_the_agates_clock(page):
    msgs = [{"gateway_id": "g", "msg_id": 1, "title": "t", "content": "c", "category": "Other",
             "time": "2026-12-05 15:59:44", "seen_ts": T}]
    rec = run(page, "return t.exportRecords('appmsg')[0];", {"appMsgs": msgs})
    assert rec["time"] == "2026-12-05 15:59:44" and rec["time_zone"] == "aGate clock"
    assert rec["seen"] == "2026-12-09T20:03:09+11:00" and rec["title"] == "t"


def test_bridge_log_export_has_csv_and_json_and_keeps_the_log_file(page):
    entries = [{"ts": T, "level": "WARNING", "name": "pkg.notify", "message": "m"}]
    rec = run(page, "return t.exportRecords('log');", {"entries": entries})
    assert rec == [{"time": "2026-12-09T20:03:09+11:00", "level": "WARNING",
                    "source": "pkg.notify", "message": "m"}]
    assert "if (v === 'log' && fmt === 'log') return this.exportLogs();" in JS
    assert "@click=\"exportAs('log', 'log')\">Text (.log)</button>" in LOGS


# ── The page ────────────────────────────────────────────────────────────────────────────

def test_every_sub_tab_has_search_filters_export_and_pages():
    for v in ("audit", "notify", "appmsg"):
        assert f"x-model=\"f.{v}." in LOGS or v == "audit"
    assert "x-model=\"f[v].q\"" in LOGS and ":data-testid=\"'log-export-' + v\"" in LOGS
    assert 'data-testid="log-export-log"' in LOGS
    assert 'data-testid="log-pager"' in LOGS and 'data-testid="log-pager-log"' in LOGS
    assert ">CSV</button>" in LOGS and ">JSON</button>" in LOGS


def test_the_three_views_share_the_bridge_logs_columns_and_day_rows():
    i = LOGS.index('data-testid="log-view"')
    block = LOGS[i:LOGS.index("$store.app.logsView === 'log'\" class=\"space-y-4\"")]
    for col in ('<span class="w-20 shrink-0">Time</span>', 'class="w-24 shrink-0"',
                'class="w-28 shrink-0"', 'data-testid="log-day"', 'max-height:60vh'):
        assert col in block, col


def test_on_a_phone_the_message_gets_its_own_wrapped_line():
    """Owner, 2026-12-10 (screenshot): on a phone the message was off to the right and the
    category chip ran into it. A row wraps: time, result and source, then the message."""
    i = LOGS.index('data-testid="log-view"')
    block = LOGS[i:LOGS.index("$store.app.logsView === 'log'\" class=\"space-y-4\"")]
    assert "flex flex-wrap sm:flex-nowrap" in block
    assert 'basis-full sm:basis-auto sm:flex-1 min-w-0 whitespace-normal break-words' in block
    assert "min-w-max" not in block and "whitespace-nowrap sm:whitespace-normal" not in block
    assert 'class="chip chip-sm whitespace-nowrap"' in block


def test_the_sidebar_lists_the_four_sub_tabs():
    assert ("logs: [{ id: 'log', label: 'Bridge log' }, { id: 'audit', label: 'Audit trail' },\n"
            "             { id: 'notify', label: 'Notifications' }, { id: 'appmsg', label: 'FranklinWH app messages' }]"
            in APP)
    assert "if (group === 'logs') return this.logsView === c.id;" in APP
    assert "} else if (group === 'logs') {\n        this.logsView = c.id;" in APP


def test_the_notification_log_carries_each_events_label(tmp_path, monkeypatch):
    """Logs shows "Operating mode changed", not mode_change, without reading the trigger
    settings, which a Logs-only role can't (tab_access)."""
    from fastapi.testclient import TestClient
    from franklinwh_direct_connect_bridge import app as app_module, config, db, environment
    from franklinwh_direct_connect_bridge.db import MetricsStore
    store = MetricsStore(str(tmp_path / "m.db"))
    monkeypatch.setattr(environment, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "_settings", None)
    monkeypatch.setattr(db, "get_store", lambda s: store)
    d = TestClient(app_module.create_app()).get("/api/notify/log?limit=5").json()
    assert d["labels"]["mode_change"] == "Operating mode changed"
    assert "/api/notify/triggers" not in JS


# ── Owner, 2026-12-10 (phone): less chrome above the log ────────────────────────────────

TABS = ROOT / "templates/tabs"


@pytest.mark.parametrize("tab", ["logs", "solar", "circuits"])
def test_the_hidden_live_notice_takes_no_space(tab):
    """A hidden first child still took the space-y gap: the title sat 30 px down."""
    t = (TABS / f"{tab}.html").read_text()
    assert '<template x-if="liveCapped" hidden>' in t and 'x-show="liveCapped"' not in t


def test_each_sub_tabs_description_is_behind_the_help_button():
    assert 'data-testid="logs-help"' in LOGS and 'data-testid="logs-help-text"' in LOGS
    assert "matchMedia('(hover: hover)').matches" in LOGS            # a tap isn't a hover
    assert '@click="hov ? (hov = false) : (tip = !tip)"' in LOGS
    for gone in ("Stored in the metrics", "Every consequential control invoked",
                 "with each cloud status check (every 5 minutes by default)"):
        assert gone not in LOGS, gone
    assert "Sign in to the FranklinWH cloud" in LOGS            # what needs action stays
    assert "Storm Hedge active" in LOGS


def test_log_tables_use_the_small_chip():
    css = (ROOT / "static/css/design-system.css").read_text()
    assert ".chip.chip-sm {" in css and ".help-pop {" in css
    assert LOGS.count('class="chip chip-sm') == 2
