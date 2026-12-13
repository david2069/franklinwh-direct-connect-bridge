/**
 * FranklinWH Local Bridge — Logs tab (P6).
 * Fetches the bridge's ring buffer from GET /api/logs (newest-first) on view + a 10s
 * auto-refresh. All filtering (level bucket / source / text) is client-side over the
 * fetched entries, to match the FranklinWH Modbus Bridge Logs page: level-count tiles,
 * a Source filter, and a TIME/LEVEL/SOURCE/MESSAGE table.
 */
function logsTab() {
  return {
    ...window.liveCapMixin('logs'),
    entries: [],
    total: null,           // server-reported total rows matching the range (for the footer)
    levelFilter: '',           // '' = all; else one of the 5 buckets (DEBUG..CRITICAL)
    source: '',                // '' = all sources; else exact logger name
    query: '',                 // free-text filter (message / logger / level)
    loading: false,
    paused: false,             // pause the 10s auto-refresh (freeze the view)
    _interval: null,

    // Time range over the persisted history (the server keeps up to 5000 lines). A
    // longer range loads more; because this bridge logs sparsely (startup / state /
    // errors, never routine polls) even "All" is cheap here.
    range: '24h',
    ranges: [
      { v: '1h',  label: 'Last 1h',  secs: 3600 },
      { v: '6h',  label: 'Last 6h',  secs: 21600 },
      { v: '24h', label: 'Last 24h', secs: 86400 },
      { v: '7d',  label: 'Last 7 days', secs: 604800 },
      { v: 'all', label: 'All time', secs: null },
    ],

    // The 5 display buckets (matches the Modbus Bridge tiles), each mapping from the
    // python/HA level names our buffer emits.
    buckets: ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'],

    // ── One layout on every sub-tab (#1104) ─────────────────────────────────────────────
    //: Rows a page, on all four sub-tabs.
    pageSize: 100,
    page: { log: 0, audit: 0, notify: 0, appmsg: 0 },
    //: Search and filters per sub-tab ('' = all). The Bridge log keeps its own above.
    f: {
      audit: { q: '', status: '', source: '' },
      notify: { q: '', status: '', event: '', device: '' },
      appmsg: { q: '', category: '' },
    },
    //: Which sub-tab's Export menu is open ('' = none).
    exportOpen: '',

    // Logs → Notifications (#845): every delivery, newest first; Settings shows the latest.
    notifyLog: [],
    //: Each notification event's label, as Settings → Notifications names it (#1104).
    eventLabels: {},
    async loadNotifyLog() {
      try {
        const d = await (await fetch('api/notify/log?limit=500')).json();
        this.notifyLog = (d && d.events) || [];
        this.eventLabels = (d && d.labels) || {};
      } catch (e) { this.notifyLog = []; }
    },
    // Logs → FranklinWH app messages (#1047): the app's messages the cloud watcher stored
    // for the gateway picked in the top bar, newest first. Read-only.
    appMsgs: [],
    appMsgCloud: true,
    appMsgStorm: null,
    async loadAppMsgs() {
      try {
        const d = await (await fetch('api/cloud/messages' + this.$store.app.gwQuery('?'))).json();
        this.appMsgs = (d && d.messages) || [];
        this.appMsgCloud = !!(d && d.cloud);
        this.appMsgStorm = d ? d.storm_active : null;
      } catch (e) { this.appMsgs = []; }
    },
    init() {
      // Settings' "All in Logs" opens this view; load it whenever it is shown.
      this.$watch('$store.app.logsView', (v) => {
        if (v === 'notify') this.loadNotifyLog();
        if (v === 'appmsg') this.loadAppMsgs();
      });
      this.$watch('$store.app.selectedGateway', () => {
        if (this.$store.app.logsView === 'appmsg') this.loadAppMsgs();
      });
      if (this.$store.app.logsView === 'notify') this.loadNotifyLog();
      if (this.$store.app.logsView === 'appmsg') this.loadAppMsgs();
      this.load();
      this._capMark();
      this._interval = setInterval(() => this._tick(), 10000);
    },
    // Auto-pause the live tail once it runs past the user's cap (Settings → Real-time limits).
    _tick() {
      if (this.paused) return;
      if (this._capExpired()) { this._capTrip(); clearInterval(this._interval); this._interval = null; return; }
      this.load();
    },
    _capRestart() { this._interval = setInterval(() => this._tick(), 10000); this.load(); },

    async load() {
      this.loading = true;
      try {
        // Server-side time-range over the persisted history, then filter the rest
        // (level / source / text) client-side.
        const params = new URLSearchParams({ limit: '5000' });
        const rr = this.ranges.find((x) => x.v === this.range);
        if (rr && rr.secs) params.set('since', String(Math.floor(Date.now() / 1000) - rr.secs));
        const r = await fetch('api/logs?' + params.toString());
        if (r.ok) {
          const d = await r.json();
          this.entries = (d && Array.isArray(d.entries)) ? d.entries : [];
          this.total = (d && typeof d.total === 'number') ? d.total : null;
        }
      } catch (e) {
        console.warn('[Bridge] logs load failed:', e.message);
      } finally {
        this.loading = false;
      }
    },

    // Map a raw level name to one of the 5 display buckets.
    bucketOf(lvl) {
      const l = String(lvl || '').toLowerCase();
      if (l === 'trace' || l === 'debug') return 'DEBUG';
      if (l === 'info' || l === 'notice') return 'INFO';
      if (l === 'warning' || l === 'warn') return 'WARNING';
      if (l === 'error') return 'ERROR';
      if (l === 'fatal' || l === 'critical') return 'CRITICAL';
      return 'INFO';
    },

    // Total count per bucket over ALL entries (the tiles show totals, not the filtered view).
    levelCounts() {
      const c = { DEBUG: 0, INFO: 0, WARNING: 0, ERROR: 0, CRITICAL: 0 };
      for (const e of this.entries) c[this.bucketOf(e.level)]++;
      return c;
    },

    // Unique logger names present, as {name, short} sorted by the short name — for the
    // Source dropdown, which shows the short name and filters on the full one (#239).
    sources() {
      const m = new Map();
      for (const e of this.entries) if (!m.has(e.name)) m.set(e.name, e.short || e.name);
      return [...m].map(([name, short]) => ({ name, short }))
        .sort((x, y) => x.short.localeCompare(y.short));
    },

    // Click a level tile: filter to that bucket, or clear if it's already active.
    setLevel(bucket) { this.levelFilter = (this.levelFilter === bucket) ? '' : bucket; },

    // The visible rows after level + source + text filters.
    filtered() {
      const q = this.query.trim().toLowerCase();
      return this.entries.filter((e) => {
        if (this.levelFilter && this.bucketOf(e.level) !== this.levelFilter) return false;
        if (this.source && e.name !== this.source) return false;
        if (q && !`${e.message} ${e.name} ${e.level}`.toLowerCase().includes(q)) return false;
        return true;
      });
    },

    // The shown lines with a day row wherever the calendar day changes, and before the
    // first line (#1120): "Last 7 days" showed times only, so 11:55 PM and 12:12 AM read
    // as one day. Host time, as the Time column.
    rowsWithDays() {
      // One page of them (#1104). The day row is worked out per page, so a page that
      // starts mid-day still says which day it is.
      let prev = null;
      return this.pageOf('log', this.filtered()).map((e) => {
        const day = this.fmtDay(e.ts);
        const out = { e, day: day !== prev ? day : '' };
        prev = day;
        return out;
      });
    },

    // ── Pagination (#1104) ────────────────────────────────────────────────────────────
    _size() { return this.pageSize || 100; },
    pages(v, list) { return Math.max(1, Math.ceil((list || []).length / this._size())); },
    //: The current page of ``list`` for sub-tab ``v``; a page past the end (after a
    //  filter narrowed the list) falls back to the last one.
    pageOf(v, list) {
      const last = this.pages(v, list) - 1;
      const p = Math.min(Math.max(0, (this.page || {})[v] || 0), last);
      return (list || []).slice(p * this._size(), (p + 1) * this._size());
    },
    pageNo(v, list) { return Math.min(this.page[v] || 0, this.pages(v, list) - 1) + 1; },
    goPage(v, list, delta) {
      const last = this.pages(v, list) - 1;
      this.page[v] = Math.min(Math.max(0, (this.pageNo(v, list) - 1) + delta), last);
    },

    // ── Audit trail, Notifications, FranklinWH app messages as one table (#1104) ──────
    //: The rows of sub-tab ``v`` in one shape: ``ts`` (epoch, host time) or ``clock`` (the
    //  aGate's own "YYYY-MM-DD HH:MM:SS"), a status chip, a source, a title, a message, a
    //  second line, and ``raw`` (every field the row carries, for Export).
    viewRows(v) {
      const app = this.$store.app;
      if (v === 'audit') {
        return (app.controlLog || []).map((e) => ({
          ts: e.ts, clock: null,
          status: e.ok === 1 ? 'ok' : (e.ok === 0 ? 'failed' : 'sent'),
          statusCls: e.ok === 1 ? 'ok' : (e.ok === 0 ? 'error' : 'muted'),
          source: e.source || '', title: app.controlActionLabel(e.action),
          message: e.detail || '', sub: e.result ? String(e.result) : '', raw: e,
          kind: app.eventKind ? app.eventKind({ action: e.action, ok: e.ok, source: e.source }) : '',   // #1181
        }));
      }
      if (v === 'notify') return this.notifySends();
      if (v === 'appmsg') {
        return (this.appMsgs || []).map((m) => ({
          ts: m.seen_ts, clock: m.time || null,
          status: m.category || 'Other', statusCls: 'muted',
          source: m.category || 'Other', title: m.title || 'Message',
          message: m.content || '', sub: '', raw: m,
        }));
      }
      return [];
    },
    //: Notifications, one row per send (#1104): the log has one row per device, so the
    //  same text repeated once for each phone. A send is the same second, event and text.
    notifySends() {
      const out = [], at = new Map();
      for (const e of this.notifyLog || []) {
        const k = `${Math.round(e.ts || 0)}|${e.event || ''}|${e.message || ''}`;
        let r = at.get(k);
        if (!r) {
          r = { ts: e.ts, clock: null, event: e.event || '',
                source: (this.eventLabels || {})[e.event] || e.event || '', title: '', message: e.message || '',
                gateway: e.gateway || '', devices: [], oks: [], raw: null };
          at.set(k, r); out.push(r);
        }
        if (e.device) r.devices.push(e.device);
        r.oks.push(e.ok);
      }
      for (const r of out) {
        const failed = r.oks.filter((o) => o === 0).length, sent = r.oks.filter((o) => o === 1).length;
        r.status = failed ? (sent ? `failed on ${failed}` : 'failed') : (sent ? 'sent' : '—');
        r.statusCls = failed ? 'error' : (sent ? 'ok' : 'muted');
        r.sub = [r.gateway, r.devices.join(', ')].filter(Boolean).join(' · ');
        r.raw = { ts: r.ts, event: r.event, gateway: r.gateway, message: r.message,
                  devices: r.devices, result: r.status };
        delete r.oks;
      }
      return out;
    },
    //: The choices of a filter: the values the loaded rows carry, sorted.
    options(v, key) {
      const pick = { status: (r) => r.status, source: (r) => r.source, event: (r) => r.source,
                     category: (r) => r.source, device: (r) => null };
      const vals = new Set();
      for (const r of this.viewRows(v)) {
        if (key === 'device') (r.devices || []).forEach((d) => vals.add(d));
        else { const x = pick[key](r); if (x) vals.add(x); }
      }
      return [...vals].sort((a, b) => String(a).localeCompare(String(b)));
    },
    //: The rows after the sub-tab's search and filters: what is shown, and what Export saves.
    viewFiltered(v) {
      const f = this.f[v] || {}, q = (f.q || '').trim().toLowerCase();
      return this.viewRows(v).filter((r) => {
        if (f.status && !(r.status === f.status || (f.status === 'failed' && r.statusCls === 'error'))) return false;
        if (f.source && r.source !== f.source) return false;
        if (f.event && r.source !== f.event) return false;
        if (f.category && r.source !== f.category) return false;
        if (f.device && !(r.devices || []).includes(f.device)) return false;
        if (q && ![r.title, r.message, r.sub, r.source, r.status, r.clock || this.fmtTime(r.ts)]
          .join(' ').toLowerCase().includes(q)) return false;
        return true;
      });
    },
    //: One page of them, with a day row wherever the day changes (#1120).
    viewPage(v) {
      let prev = null;
      return this.pageOf(v, this.viewFiltered(v)).map((r) => {
        const day = r.clock ? this.clockDay(r.clock) : this.fmtDay(r.ts);
        const out = { r, day: day !== prev ? day : '', time: r.clock ? this.clockTime(r.clock) : this.fmtTime(r.ts) };
        prev = day;
        return out;
      });
    },
    //: The aGate's clock text ("2026-12-05 15:59:44") as the same day heading and time as
    //  host-time rows; it is shown as the aGate gave it, never shifted.
    _clockDate(s) {
      const m = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?/.exec(String(s || ''));
      return m ? new Date(Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +(m[6] || 0))) : null;
    },
    clockDay(s) {
      const d = this._clockDate(s);
      return d ? d.toLocaleString('en-US', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' }) : '';
    },
    clockTime(s) {
      const d = this._clockDate(s);
      return d ? d.toLocaleString('en-US', { hour: 'numeric', minute: '2-digit', second: '2-digit', hour12: true, timeZone: 'UTC' }) : String(s || '');
    },

    // ── Export (#1104): CSV or JSON of what is shown, every page ───────────────────────
    //: An epoch as host time with its UTC offset, e.g. "2026-12-09T20:03:09+11:00".
    hostIso(ts) {
      if (ts == null || ts === '') return '';
      const off = this.$store.app.hostTzOffsetMin != null ? this.$store.app.hostTzOffsetMin
        : -new Date(ts * 1000).getTimezoneOffset();
      const d = new Date((ts + off * 60) * 1000).toISOString().slice(0, 19);
      const a = Math.abs(off), sign = off < 0 ? '-' : '+';
      return `${d}${sign}${String(Math.floor(a / 60)).padStart(2, '0')}:${String(a % 60).padStart(2, '0')}`;
    },
    //: The records Export writes for sub-tab ``v``: every field the row carries, plus
    //  ``time`` in host time with its offset (the aGate's own clock for app messages).
    exportRecords(v) {
      if (v === 'log') {
        return this.filtered().map((e) => ({ time: this.hostIso(e.ts), level: e.level,
                                             source: e.name, message: e.message }));
      }
      return this.viewFiltered(v).map((r) => {
        const rec = { time: r.clock ? r.clock : this.hostIso(r.ts) };
        if (r.clock) rec.time_zone = "aGate clock";
        for (const [k, val] of Object.entries(r.raw || {})) if (k !== 'ts') rec[k] = val;
        if (v === 'appmsg' && r.ts != null) rec.seen = this.hostIso(r.ts);
        return rec;
      });
    },
    toCsv(recs) {
      const keys = [];
      for (const r of recs) for (const k of Object.keys(r)) if (!keys.includes(k)) keys.push(k);
      const cell = (x) => {
        if (x == null) return '';
        const s = typeof x === 'object' ? JSON.stringify(x) : String(x);
        return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
      };
      return [keys.join(','), ...recs.map((r) => keys.map((k) => cell(r[k])).join(','))].join('\n') + '\n';
    },
    exportNames: { log: 'bridge-log', audit: 'audit-trail', notify: 'notifications', appmsg: 'app-messages' },
    exportAs(v, fmt) {
      this.exportOpen = '';
      if (v === 'log' && fmt === 'log') return this.exportLogs();
      const recs = this.exportRecords(v);
      const body = fmt === 'json' ? JSON.stringify(recs, null, 2) + '\n' : this.toCsv(recs);
      const blob = new Blob([body], { type: fmt === 'json' ? 'application/json' : 'text/csv' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `fwh-${this.exportNames[v] || v}-${Date.now()}.${fmt}`;
      a.click();
      URL.revokeObjectURL(url);
    },

    fmtDay(ts) {
      if (ts == null) return '';
      try { return this.$store.app._fmtHostTime(ts, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }); }
      catch (e) { return ''; }
    },

    // Download the currently-shown lines as a plain .log (respects all filters).
    exportLogs() {
      const lines = this.filtered().slice().reverse().map((e) => {  // oldest-first in the file
        const t = e.ts != null ? new Date(e.ts * 1000).toISOString() : '';
        return `${t} ${String(e.level).padEnd(7)} ${e.name}  ${e.message}`;
      });
      const blob = new Blob([lines.join('\n') + '\n'], { type: 'text/plain' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `fwh-bridge-${Date.now()}.log`;
      a.click();
      URL.revokeObjectURL(url);
    },

    // Level → chip colour class (matches the design-system chip palette).
    levelClass(lvl) {
      const b = this.bucketOf(lvl);
      if (b === 'ERROR' || b === 'CRITICAL') return 'error';
      if (b === 'WARNING') return 'warn';
      if (b === 'INFO') return 'ok';
      return 'muted';
    },

    fmtTime(ts) {                                   // app logs — HOST zone (system of record)
      if (ts == null) return '--';
      try { return this.$store.app._fmtHostTime(ts, { hour: 'numeric', minute: '2-digit', second: '2-digit', hour12: true }); }
      catch (e) { return String(ts); }
    },
  };
}
