/**
 * Scheduler tab — time windows that run a local action and optional HA actions.
 *
 * The action list comes from the server, including which actions are UNAVAILABLE
 * and why. Force charge / discharge / standby are Modbus-only; showing them here
 * greyed with the reason is more honest than hiding them, because someone coming
 * from the Modbus Bridge will look for them.
 */
document.addEventListener('alpine:init', () => {
  // The field the variable picker (#462) inserts into. Kept outside Alpine's reactive
  // state: a proxied DOM element cannot be focused or have its selection set.
  let varTarget = null;
  // The value picker's rows, rebuilt only when their source list changes (#values phase 2).
  let valueRowsMemo = null, haRowsMemo = null;
  Alpine.data('schedulerTab', () => ({
    ...importWindowMixin('importText'),
    schedules: [], actions: {}, unavailable: {}, force_available: false, force_reason: '',
    sensors: [], ops: [], gateways: [],
    gwZones: {},          // gateway id -> {off: UTC offset (min), short: 'AEDT'} (#161)
    haNames: {},   // exposed HA entity_id -> friendly name (condition-label enrichment)
    importMsg: null, formMsg: null,              // results shown inside their dialog (#293)
    explainId: null,                           // per-schedule plain-language explanation
    // The last level chosen, per browser (#336); Medium when storage is unavailable.
    explainLevel: (() => {
      try { return ['min', 'medium', 'full'].includes(localStorage.getItem('fwh-explain-level'))
        ? localStorage.getItem('fwh-explain-level') : 'medium'; } catch { return 'medium'; }
    })(),
    devices: [],
    instances: [],
    haEntities: [],   // controllable exposed HA entities for the guided picker
    advRepeat: false,
    exitTestResult: null,
    listFilter: 'all',   // all | enabled | disabled
    // Cards | Compact | Table (owner 2026-11-24), this browser only.
    listView: (() => {
      try { const v = localStorage.getItem('fwh-sched-view'); return ['cards', 'compact', 'table'].includes(v) ? v : 'cards'; }
      catch { return 'cards'; }
    })(),
    sourceFilter: 'all', // all | user | smart_dispatch (the schedule's origin tag)
    logSource: '',       // '' | user | smart_dispatch
    trigger_types: [], cron_available: false, presetSel: '',
    loading: false, error: '', busy: false,
    form: null,
    testResult: null,
    traceByCid: {},
    _cidSeq: 0,
    text_rhs_ops: [],
    numeric_ops: [],
    presets: [],
    presetOpen: false,
    importReport: null,
    view: 'schedules',       // schedules | timeline | history | tou
    // FranklinWH TOU (owner 2026-11-16): the cloud schedule's copy, and its import dialog.
    tou: null, touBusy: false, touMsg: null, touTip: '',
    touImp: { open: false, power: 100, plan: null, msg: null, done: false },
    // The TOU editor (#421): one season's day type, or the first schedule.
    touEd: { open: false, title: '', month: 1, day_type: 3, blocks: [], creating: false, confirming: false, msg: null },
    touRestoreAsk: null,
    timeline: null,
    timelineGw: '',          // a gateway's id, or '*' for every gateway (#579)
    logEvents: null,
    logFilter: '',
    // Debug monitor (#345): polled only while the card is open on the History view.
    mon: { open: false, lines: [], since: 0, entry: '', paused: false, copied: '',
           max: 500, tick_s: 15, err: '' },
    _monTimer: null,
    // Variable picker (#462): one modal shared by every {x} button.
    varPick: { open: false, q: '', live: {}, liveOk: false, liveMsg: '', at: 0 },
    haStates: {},     // exposed HA "instance:entity" -> state, for the picker's kind and value
    // Condition rows (owner, 2026-11-04): the sensor column's width and the sensor drop
    // list's size, once dragged; remembered in this browser. Null until then.
    condW: (() => { try { return Number(localStorage.getItem('fwh-sched-cond-w')) || null; } catch { return null; } })(),
    condList: (() => { try { return JSON.parse(localStorage.getItem('fwh-sched-list-size')) || null; } catch { return null; } })(),

    init() {
      this.$watch('$store.app.activeTab', (t) => { if (t === 'scheduler' && !this.schedules.length) this.load(); });
      this.$watch('$store.app.activeTab', () => this._monSchedule());
      this.$watch('view', () => this._monSchedule());
      this.$watch('view', (v) => { Alpine.store('app').schedulerView = v; });
      window.addEventListener('fwh-open-tou', () => this.setView('tou'));
      window.addEventListener('fwh-open-scheduler', (e) => this.setView((e.detail && e.detail.view) || 'schedules'));
      if (this.$store.app.activeTab === 'scheduler') this.load();
    },

    get canWrite() { return !!this.$store.app.summary.writes_enabled; },

    async load() {
      this.loading = true; this.error = '';
      try {
        const r = await fetch('api/schedules');
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
        const d = await r.json();
        this.schedules = d.schedules || [];
        this.actions = d.actions || {};
        this.unavailable = d.unavailable || {};
        this.force_available = !!d.force_available;
        this.force_reason = d.force_reason || '';
        this.trigger_types = d.trigger_types || [];
        this.cron_available = !!d.cron_available;
        this.sensors = d.sensors || [];
        this.gateways = d.gateways || [];
        this.loadGatewayZones();
        this.ops = d.ops || [];
        this.text_rhs_ops = d.text_rhs_ops || [];
        this.numeric_ops = d.numeric_ops || [];
        try {
          this.devices = (await (await fetch('api/ha/notify-devices')).json()).devices || [];
        } catch { this.devices = []; }
        try {
          this.instances = (await (await fetch('api/ha/instances')).json()).instances || [];
        } catch { this.instances = []; }
        this.loadHaEntities();
      } catch (e) { this.error = e.message; }
      finally { this.loading = false; }
    },

    async setView(v) {
      this.view = v;
      if (v === 'timeline') await this.loadTimeline();
      if (v === 'tou') await this.loadTou();
      if (v === 'history') this.logEvents = (await (await fetch('api/schedules/log?limit=200')).json()).events;
    },

    async loadTimeline() {
      if (!this.timelineGw) this.timelineGw = this.$store.app.selectedGateway || '';
      const q = this.timelineGw === '*' ? '?all=true'
        : (this.timelineGw ? `?gateway=${encodeURIComponent(this.timelineGw)}` : this.$store.app.gwQuery());
      this.timeline = await (await fetch('api/schedules/timeline' + q)).json();
    },
    segLabel(seg) {
      if (seg.conditional) return 'while its conditions hold';
      if ((seg.blocks || []).length > 2 || seg.trigger_type === 'interval' || seg.trigger_type === 'cron')
        return `${seg.blocks.length}× from ${this.hhmm(seg.start_min)}`;
      return this.hhmm(seg.start_min) + (seg.end_min !== seg.start_min ? '–' + this.hhmm(seg.end_min) : '')
        + (seg.wraps_midnight ? ' (+1d)' : '');
    },

    // ─── FranklinWH TOU ───
    async loadTou() {
      try {
        const r = await fetch('api/cloud/tou/schedule' + this.$store.app.gwQuery());
        const d = await r.json();
        if (!r.ok) throw new Error(d.detail || r.statusText);
        this.tou = d;
      } catch (e) { this.touMsg = { kind: 'danger', text: "Couldn't load the TOU schedule: " + e.message }; }
    },
    async syncTou() {
      this.touBusy = true; this.touMsg = null;
      try {
        const r = await fetch('api/cloud/tou/schedule/sync' + this.$store.app.gwQuery(), { method: 'POST' });
        const d = await r.json();
        if (!r.ok) throw new Error(d.detail || r.statusText);
        this.tou = d;
        this.touMsg = { kind: 'ok', text: 'Read from the FranklinWH cloud ' + this.when(d.latest.checked_ts) + '.' };
      } catch (e) { this.touMsg = { kind: 'danger', text: e.message }; }
      finally { this.touBusy = false; }
    },
    touReason(r) { return { start: 'at start-up', 'tou-mode': 'TOU mode set', manual: 'Sync now', daily: 'daily re-read', edit: 'saved here', restore: 'restored here' }[r] || r; },
    // Admins, with writes on: the server refuses anyone else.
    get canEditTou() { const me = this.$store.app.me; return !!(this.tou && this.tou.can_edit && (!me || me.role === 'admin')); },
    openTouEdit(si, di) {
      const s = this.tou.latest.schedule.seasons[si], d = s.days[di];
      this.touEd = { open: true, title: s.name + ' · ' + d.name, month: s.months[0], day_type: d.day_type || 3,
        blocks: d.blocks.map(b => ({ start: b.start, end: b.end === '23:59' ? '24:00' : b.end, dispatch_id: b.dispatch_id, wave: b.wave })),
        creating: false, confirming: false, msg: null };
    },
    // Today's season and day type, as the aGate runs it.
    openTouEditToday() {
      const now = new Date(), m = now.getMonth() + 1, wd = (now.getDay() + 6) % 7;
      const seasons = this.tou.latest.schedule.seasons;
      const si = seasons.findIndex(s => s.months.includes(m));
      if (si < 0) return;
      const di = seasons[si].days.findIndex(d => (d.weekdays || []).includes(wd));
      this.openTouEdit(si, Math.max(0, di));
    },
    openTouCreate() {
      this.touEd = { open: true, title: 'New schedule · every day, all year', month: new Date().getMonth() + 1, day_type: 3,
        blocks: [{ start: '00:00', end: '24:00', dispatch_id: 6, wave: 'Off-peak' }], creating: true, confirming: false, msg: null };
    },
    // Blocks stay end to end: a block's end is the next one's start.
    touEdEnd(i) { const b = this.touEd.blocks; if (b[i + 1]) b[i + 1].start = b[i].end; this.touEd.confirming = false; },
    touEdSplit(i) {
      const b = this.touEd.blocks[i], [s, e] = [b.start, b.end].map(t => { const [h, m] = t.split(':').map(Number); return h * 60 + m; });
      const mid = Math.round((s + e) / 2 / 30) * 30;
      if (mid <= s || mid >= e) return;
      const hm = v => String(Math.floor(v / 60)).padStart(2, '0') + ':' + String(v % 60).padStart(2, '0');
      this.touEd.blocks.splice(i + 1, 0, { ...b, start: hm(mid) });
      b.end = hm(mid); this.touEd.confirming = false;
    },
    touEdRemove(i) {
      const b = this.touEd.blocks;
      if (b.length < 2) return;
      if (i > 0) b[i - 1].end = b[i].end; else b[1].start = '00:00';
      b.splice(i, 1); this.touEd.confirming = false;
    },
    async saveTouEdit() {
      if (!this.touEd.confirming) { this.touEd.confirming = true; return; }
      this.touBusy = true; this.touEd.msg = null;
      try {
        const r = await fetch('api/cloud/tou/schedule/day' + this.$store.app.gwQuery(), {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ month: this.touEd.month, day_type: this.touEd.day_type, blocks: this.touEd.blocks, confirm: true }) });
        const d = await r.json();
        if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : r.statusText);
        this.tou = d;
        this.touEd.msg = d.saved.verified
          ? { kind: 'ok', text: `Saved, and read back the same. The schedule as it was is backup #${d.saved.backup_id}.` }
          : { kind: 'warn', text: `Saved, but the schedule read back differs: ${d.saved.mismatch.join('; ')}. Backup #${d.saved.backup_id} has it as it was.` };
      } catch (e) { this.touEd.msg = { kind: 'danger', text: "Couldn't save: " + e.message }; }
      finally { this.touBusy = false; this.touEd.confirming = false; }
    },
    async restoreTou(id) {
      if (this.touRestoreAsk !== id) { this.touRestoreAsk = id; return; }
      this.touBusy = true; this.touMsg = null;
      try {
        const r = await fetch('api/cloud/tou/backups/' + id + '/restore' + this.$store.app.gwQuery(), {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ confirm: true }) });
        const d = await r.json();
        if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : r.statusText);
        this.tou = d;
        this.touMsg = d.saved.verified
          ? { kind: 'ok', text: `Backup #${id} put back, and read back the same. The schedule before it is backup #${d.saved.backup_id}.` }
          : { kind: 'warn', text: `Backup #${id} sent, but the schedule read back differs. The schedule before it is backup #${d.saved.backup_id}.` };
      } catch (e) { this.touMsg = { kind: 'danger', text: "Couldn't restore: " + e.message }; }
      finally { this.touBusy = false; this.touRestoreAsk = null; }
    },
    touRate(v) { return v == null ? '—' : String(v); },
    /** A season's day type as table rows: each block with its band's rates, then any band
     *  with a rate but no block that day, so every rate still shows. */
    touDayRows(d) {
      const rates = d.rates || {};
      const rows = (d.blocks || []).map(b => ({ ...b, buy: (rates[b.wave] || {}).buy, sell: (rates[b.wave] || {}).sell }));
      const used = new Set(rows.map(r => r.wave));
      for (const [k, r] of Object.entries(rates)) if (!used.has(k)) rows.push({ wave: k, buy: r.buy, sell: r.sell });
      return rows;
    },
    touPct(hhmm) { const [h, m] = String(hhmm).split(':').map(Number); return Math.min(100, (h * 60 + m) / 14.4); },
    // A span on the bridge's bar, for its hover title and the line a tap shows (#421)
    touSpanTip(b) { return b.name + ' · ' + b.label + ' · ' + b.start + '–' + b.end + (b.clash ? ' · clashes with TOU' : ''); },
    // Force spans in the TOU colour of the same battery direction, so like matches like
    // Smart Dispatch's palette (owner 2026-12-02): a TOU dispatch as a plan action.
    touAction(id) { return { 8: 'charge', 3: 'charge', 7: 'discharge', 2: 'hold', 6: 'self', 1: 'self' }[id] || ''; },
    touShort(id) { return { 8: 'Charge', 3: 'Solar charge', 7: 'Export', 2: 'Standby', 6: 'Self', 1: 'To home' }[id] || ''; },
    touSpanColour(b) { return FWHPalette.action({ standby: 'hold' }[b.direction] || b.direction); },
    touColour(id) { return FWHPalette.action(this.touAction(id)); },
    touBandColour(w) { return FWHPalette.band(w); },
    /** Today's blocks merged into runs of the same value, as Smart Dispatch draws its rows. */
    touRuns(key) {
      const out = [];
      for (const b of (this.tou && this.tou.today) || []) {
        const v = b[key], last = out[out.length - 1];
        if (last && last.v === v && last.end === b.start) { last.end = b.end; continue; }
        out.push({ v, start: b.start, end: b.end, dispatch_id: b.dispatch_id, dispatch: b.dispatch, wave: b.wave });
      }
      return out;
    },
    /** A label inside a bar segment only where it fits (Smart Dispatch's rule, ~6.5 px a character). */
    touFits(b, label) {
      const w = this.$refs.touBar ? this.$refs.touBar.clientWidth : 0;
      return !!label && (this.touPct(b.end) - this.touPct(b.start)) / 100 * w > label.length * 6.5 + 6;
    },
    touWhen(e) {
      const D = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
      const M = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
      return `${e.fire_at} for ${e.duration_min} min · ${e.days.length ? e.days.map(d => D[d]).join(' ') : 'every day'}`
        + ` · ${e.months.length ? e.months.map(m => M[m - 1]).join(' ') : 'all year'}`;
    },
    async openTouImport() {
      this.touImp = { open: true, power: 100, plan: null, msg: null, done: false };
      await this.loadTouPlan();
    },
    async loadTouPlan() {
      try {
        const r = await fetch('api/cloud/tou/schedule/import?power_pct=' + Number(this.touImp.power || 100) + this.$store.app.gwQuery('&'));
        const d = await r.json();
        if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : r.statusText);
        this.touImp.plan = d;
      } catch (e) { this.touImp.msg = { kind: 'danger', text: e.message }; }
    },
    async doTouImport() {
      this.touBusy = true; this.touImp.msg = null;
      try {
        const r = await fetch('api/cloud/tou/schedule/import' + this.$store.app.gwQuery(), {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ power_pct: Number(this.touImp.power || 100) }) });
        const d = await r.json();
        if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : r.statusText);
        this.touImp.done = true;
        this.touImp.msg = { kind: 'ok', text: `Created ${d.created.length} schedule(s), disabled: `
          + d.created.map(c => c.name).join('; ') + '. Enable them on Schedules and set Self-Consumption when ready.' };
        await this.load();
        await this.loadTou();
      } catch (e) { this.touImp.msg = { kind: 'danger', text: "Couldn't import: " + e.message }; }
      finally { this.touBusy = false; }
    },
    editById(id) {
      const s = this.schedules.find(x => x.id === id);
      if (s) this.editEntry(s);
    },

    hhmm(min) {
      const m = ((min % 1440) + 1440) % 1440;
      return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
    },
    when(ts) { return this.$store.app._fmtHostTime(ts); },   // scheduler activity log — HOST zone

    // ─── Activity log filtering + status colours ───
    get logStatuses() {
      const counts = {};
      for (const e of (this.logEvents || [])) counts[e.status] = (counts[e.status] || 0) + 1;
      const order = ['fired', 'executed', 'exit', 'waiting', 'gated', 'missed', 'error', 'manual', 'created', 'updated', 'enabled', 'disabled', 'stopped', 'deferred', 'deleted', 'dispatch-start', 'dispatch-end', 'vpp-start', 'vpp-stop', 'orphan'];
      return Object.entries(counts)
        .sort((a, b) => (order.indexOf(a[0]) + 1 || 99) - (order.indexOf(b[0]) + 1 || 99))
        .map(([status, n]) => ({ status, n }));
    },
    _isBatteryEvent(e) { return e.schedule_id === '_batt' || e.schedule_id === '_vpp'; },
    get batteryLogCount() { return (this.logEvents || []).filter(e => this._isBatteryEvent(e)).length; },
    logSourceCount(src) { return (this.logEvents || []).filter(e => (e.source || 'user') === src).length; },
    get filteredLog() {
      const evs = (this.logEvents || []).filter(e => !this.logSource || (e.source || 'user') === this.logSource);
      if (!this.logFilter) return evs;
      if (this.logFilter === '_battery_') return evs.filter(e => this._isBatteryEvent(e));
      return evs.filter(e => e.status === this.logFilter);
    },
    setLogFilter(s) { this.logFilter = (this.logFilter === s ? '' : s); },

    // ─── Timeline chart helpers ───
    modeColor(m) {
      const s = (m || '').toLowerCase();
      if (s.includes('self')) return '#34d399';
      if (s.includes('time') || s.includes('tou')) return '#38bdf8';
      if (s.includes('backup')) return '#c4b5fd';
      return '#94a3b8';
    },
    get modeLegend() {
      const seen = {}, out = [];
      for (const m of (this.timeline?.lanes || []).flatMap(l => l.modes || [])) {
        if (!seen[m.mode]) { seen[m.mode] = 1; out.push({ mode: m.mode, color: this.modeColor(m.mode) }); }
      }
      return out;
    },
    /** SoC polyline points in the SVG's 0..1440 x / 0..100 y space (band = top 12). */
    socPointsFor(lane) {
      return (lane?.soc || [])
        .map(p => `${p.min},${(98 - (Math.max(0, Math.min(100, p.soc)) / 100) * 82).toFixed(1)}`)
        .join(' ');
    },
    fireColor(status) {
      return { fired: '#34d399', exit: '#38bdf8', gated: '#94a3b8', error: '#fb7185' }[status] || '#fbbf24';
    },

    /** The chart interior as an SVG string — <template x-for> does not work inside
     *  an <svg> (SVG namespace), so build the children and inject via x-html. */
    svgFor(t) {
      if (!t) return '';
      const L = (x1,y1,x2,y2,stroke,w,dash='') =>
        `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${stroke}" stroke-width="${w}"${dash?` stroke-dasharray="${dash}"`:''} vector-effect="non-scaling-stroke"/>`;
      let o = '';
      for (const h of [6,12,18]) o += L(h*60,0,h*60,100,'rgba(148,163,184,0.22)',1);
      for (const m of (t.modes||[]))
        o += `<rect x="${m.start_min}" y="0" width="${Math.max(0.5,m.end_min-m.start_min)}" height="12" fill="${this.modeColor(m.mode)}" opacity="0.55"/>`;
      const pts = this.socPointsFor(t);
      if (pts)
        o += `<polyline points="${pts}" fill="none" stroke="#38bdf8" stroke-width="1.5" vector-effect="non-scaling-stroke"/>`;
      for (const f of (t.fires||[])) o += L(f.min,14,f.min,100,this.fireColor(f.status),1,'2 2');
      o += L(t.now_min,0,t.now_min,100,'#fbbf24',1.5);
      return o;
    },
    statusStyle(s) {
      const m = { fired: '#34d399', executed: '#34d399', exit: '#38bdf8', waiting: '#fbbf24',
                  gated: '#94a3b8', missed: '#fb923c', error: '#fb7185', manual: '#c4b5fd',
                  'dispatch-start': '#22d3ee', 'dispatch-end': '#94a3b8',
                  'vpp-start': '#fbbf24', 'vpp-stop': '#94a3b8', orphan: '#fb7185',
                  created: '#2dd4bf', updated: '#94a3b8', enabled: '#34d399',
                  disabled: '#94a3b8', deleted: '#fb7185', stopped: '#fb923c',
                  deferred: '#fbbf24' };
      const c = m[s] || '#94a3b8';
      return `background:${c}22;color:${c}`;
    },

    // ─── Actions ─────────────────────────────────
    async openPresets() {
      if (!this.presets.length) {
        this.presets = (await (await fetch('api/schedules/presets')).json()).presets || [];
      }
      this.presetOpen = true;
    },

    /** Load a preset INTO the editor (disabled), not fire it — you review first. */
    loadPreset(p) {
      const b = this.blank();
      this.form = { ...b, ...(p.spec || {}), name: p.name, enabled: false,
                    action: { ...(p.spec?.action || { kind: '' }) },
                    conditions: JSON.parse(JSON.stringify(p.spec?.conditions || [])),
                    entry_hold_s: p.spec?.entry_hold_s ?? 0,
                    ha_actions: this._haToForm(this._rowsWithAsk(p.spec)) };
      this.presetOpen = false;
      this.testResult = null;
      this.traceByCid = {};
      this._ensureCids();
      // Reveal the advanced repeat controls if any are in use.
      this.advRepeat = !!(this.form.months.length || this.form.day_of_month
                          || this.form.start_date || this.form.end_date);
    },

    /** Download all schedules as a portable bundle. */
    exportOpen: false,
    async exportAll(fmt) {
      try {
        const q = fmt === 'automations' ? '?fmt=automations' : '';
        const bundle = await (await fetch('api/schedules/export' + q)).json();
        const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: 'application/json' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = fmt === 'automations' ? 'franklinwh-automations.json' : 'franklinwh-schedules.json';
        a.click();
        URL.revokeObjectURL(a.href);
        this.exportOpen = false;
        // What the Modbus Bridge format can't carry, said rather than dropped (#580).
        if ((bundle.warnings || []).length)
          this.$store.app.toast(`Exported. ${bundle.warnings.join(' ')}`, 'info');
      } catch (e) { this.$store.app.toast(`Export failed: ${e.message}`, 'error'); }
    },

    /** Pick a file, dry-run validate it, show the report before committing. */
    triggerImport() { this.$refs.importFile.click(); },
    async onImportFile(ev) {
      const file = ev.target.files[0];
      ev.target.value = '';
      if (!file) return;
      const err = await this.importText(await file.text());
      if (err) this.$store.app.toast(err, 'error');
    },
    /** Dry-run a schedules bundle (file or pasted text) and show the report. Resolves to
     *  an error message for the import window, or null when the report is up. */
    async importText(text) {
      let bundle;
      try {
        bundle = JSON.parse(text);
      } catch (e) {
        return `Not valid JSON — ${e.message}`;
      }
      this._importBundle = bundle;
      try {
        const r = await fetch('api/schedules/import?dry_run=true' + this.$store.app.gwQuery('&'), {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(bundle),
        });
        const data = await r.json();
        // A rejected bundle (wrong type / bad shape) returns an error object with no
        // count/importable — show WHY instead of an "undefined of undefined" dialog.
        if (!r.ok) {
          this.importReport = null;
          return `Import rejected: ${data.detail || r.statusText || 'unrecognised bundle'}`;
        }
        this.importMsg = null;
        this.importReport = data;
        return null;
      } catch (e) { return `Import failed to read: ${e.message}`; }
    },
    async confirmImport() {
      this.importMsg = null;
      try {
        const r = await fetch('api/schedules/import?dry_run=false' + this.$store.app.gwQuery('&'), {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(this._importBundle),
        });
        const out = await r.json();
        if (!r.ok) throw new Error(out.detail || r.statusText);
        this.importReport = null;         // close first: a toast is for after the dialog (#293)
        this.$store.app.toast(
          `Imported ${(out.created || []).length} (disabled for review)`, 'success');
        await this.load();
      } catch (e) { this.importMsg = { kind: 'danger', text: `Import failed: ${e.message}` }; }
    },

    blank() {
      return { id: '', name: '', enabled: true, fire_at: '18:00', duration_min: 90,
               match: 'all', gateway_id: this.$store.app.selectedGateway || '',   // #379
               gateway_scope: 'one',                                            // #578
               restore_on_exit: false,                                          // #580
               conditions: [], exit_conditions: [],
               exit_match: 'all', entry_hold_s: 0, action: { kind: '' }, ha_actions: [],
               days: [], months: [], day_of_month: null, start_date: null, end_date: null,
               priority: 0, conflict: 'override',
               trigger_type: 'daily', windows: [], interval_min: 30, anchor: '', cron: '0 3 * * *' };
    },
    // Actionable notification (#576): a notify row with actionable: true carries the
    // buttons ({label, then: run|skip, reply}; none = Yes / No), the wait, what no reply
    // does and who is asked (send_to: absent or {type: all}, or {type: device, ids}). Its
    // message is the question. One per schedule, On entry.
    _actionableToForm(h) {
      const st = h && h.send_to;
      return {
        timeout_min: (h && h.timeout_min) || 5, if_no_reply: (h && h.if_no_reply) || 'skip',
        choices: ((h && h.choices) || []).map(c => ({ label: c.label || '', then: c.then || 'run', reply: !!c.reply })),
        send_to: st && st.type === 'device' ? { to: 'device', ids: [...(st.ids || [])] } : { to: 'all', ids: [] },
      };
    },
    /** A schedule's rows, with a not-yet-moved ``ask`` shown as its Actionable row. */
    _rowsWithAsk(spec) {
      const rows = [...((spec && spec.ha_actions) || [])];
      const a = spec && spec.ask;
      if (a && a.question && !rows.some(h => h.actionable)) {
        rows.unshift({ ha_kind: 'notify', when: 'fire', actionable: true, title: a.title || '',
                       message: a.question, timeout_min: a.timeout_min, if_no_reply: a.if_no_reply,
                       choices: a.choices, send_to: a.send_to });
      }
      return rows;
    },
    /** The schedule's Actionable notification row (saved or in the form), or null. */
    askOf(s) {
      return this._rowsWithAsk(s).find(h => h.actionable && h.ha_kind !== 'service') || null;
    },
    actionableTaken(i) { return !!this.form && this.form.ha_actions.some((h, j) => j !== i && h.actionable); },
    onActionable(ha) {
      if (ha.actionable) { ha.when = 'fire'; ha.guard.enabled = false; }
      if ((ha.on_tap_open || 'default') === 'default') ha.on_tap_button = !!ha.actionable;   // its usual Open button
    },
    // Who Ask before continuing asks (owner, 2026-11-12: it never said). Only Companion apps
    // (mobile_app) show the buttons, so only they are listed and asked.
    _showsButtons(d) { return (d.service || '').replace(/^notify\./, '').startsWith('mobile_app_'); },
    /** The Chosen devices list: every Companion app, a switched-off one marked (off), and a
     *  chosen one removed since marked (removed), so it can still be unticked. */
    askDeviceChoices(ids) {
      const out = this.devices.filter(d => this._showsButtons(d))
        .map(d => ({ id: d.id, label: d.alias + (d.enabled ? '' : ' (off)') }));
      (ids || []).filter(i => !this.devices.some(d => d.id === i))
        .forEach(i => out.push({ id: i, label: `${i} (removed)` }));
      return out;
    },
    /** The names of the phones an Actionable notification goes to (a form or saved row). */
    askedNames(a) {
      if (!a || !a.actionable) return '';
      const st = a.send_to || {};
      const chosen = (st.to || st.type) === 'device' ? (st.ids || []) : null;
      return this.devices.filter(d => d.enabled && this._showsButtons(d)
                                      && (chosen === null || chosen.includes(d.id)))
        .map(d => d.alias).join(', ');
    },
    // ── Send to (#1129, owner 2026-12-07): one multi-select in the top row for plain and
    //    actionable notifications. Search, All, None; the list scrolls, never grows the row.
    //    Plain: ha.device_ids. Actionable: ha.send_to {to: 'all' | 'device', ids}, Companion
    //    apps only (only they show buttons).
    toChoices(ha) {
      const list = ha.actionable ? this.askDeviceChoices(ha.send_to.ids)
        : this.devices.map(d => ({ id: d.id, label: d.alias + (d.enabled ? '' : ' (off)') }));
      const q = (ha.to_q || '').trim().toLowerCase();
      return q ? list.filter(d => d.label.toLowerCase().includes(q)) : list;
    },
    toChecked(ha, id) {
      return ha.actionable ? (ha.send_to.to === 'all' || ha.send_to.ids.includes(id))
        : (ha.device_ids || []).includes(id);
    },
    toToggle(ha, id) {
      if (ha.actionable) {
        if (ha.send_to.to === 'all') {   // from "all": every phone but this one
          ha.send_to.ids = this.askDeviceChoices([]).map(d => d.id).filter(x => x !== id);
          ha.send_to.to = 'device';
        } else {
          const i = ha.send_to.ids.indexOf(id);
          i >= 0 ? ha.send_to.ids.splice(i, 1) : ha.send_to.ids.push(id);
        }
      } else {
        ha.device_ids = ha.device_ids || [];
        const i = ha.device_ids.indexOf(id);
        i >= 0 ? ha.device_ids.splice(i, 1) : ha.device_ids.push(id);
      }
    },
    toAll(ha) {
      if (ha.actionable) { ha.send_to.to = 'all'; ha.send_to.ids = []; }
      else ha.device_ids = this.devices.filter(d => d.enabled).map(d => d.id);
    },
    toNone(ha) {
      if (ha.actionable) { ha.send_to.to = 'device'; ha.send_to.ids = []; }
      else ha.device_ids = [];
    },
    toSummary(ha) {
      if (ha.actionable && ha.send_to.to === 'all') return 'All enabled phones';
      const ids = ha.actionable ? ha.send_to.ids : (ha.device_ids || []);
      if (!ids.length) return 'Nobody chosen';
      const names = ids.map(id => { const d = this.devices.find(x => x.id === id); return d ? d.alias : id + ' (removed)'; });
      return names.length > 3 ? `${names.length} phones: ${names.slice(0, 2).join(', ')}, …` : names.join(', ');
    },
    /** What the schedule's notify rows send, shown beside Ask so the two are read together. */
    alsoNotified(f) {
      if (!f) return '';
      const when = { fire: 'On entry, once the answer runs it', exit: 'On exit', both: 'On entry and exit' };
      return (f.ha_actions || []).filter(h => h.ha_kind !== 'service' && !h.actionable
                                              && ((h.device_ids || []).length || h.device_id)).map(h => {
        const ids = (h.device_ids || []).length ? h.device_ids : [h.device_id];
        const names = ids.map(id => { const d = this.devices.find(x => x.id === id); return d ? d.alias : id; });
        return `${names.join(', ')} (${when[h.when || 'fire'] || h.when})`;
      }).join(', ');
    },
    newEntry() {
      this.formMsg = null;
      this.testResult = null; this.traceByCid = {}; this.advRepeat = false;
      this.form = this.blank();
      this._formBaseline = JSON.stringify(this.form);
    },
    editEntry(s) {
      this.formMsg = null;
      this.testResult = null;
      this.form = {
        id: s.id, name: s.name, enabled: s.enabled,
        fire_at: s.fire_at || '18:00', duration_min: s.duration_min ?? 0,
        match: s.match || 'all', gateway_id: s.gateway_id || '',
        gateway_scope: s.gateway_scope || 'one',
        restore_on_exit: !!s.restore_on_exit,
        conditions: JSON.parse(JSON.stringify(s.conditions || [])),
        exit_conditions: JSON.parse(JSON.stringify(s.exit_conditions || [])),
        exit_match: s.exit_match || 'all',
        days: [...(s.days || [])], months: [...(s.months || [])],
        day_of_month: s.day_of_month ?? null,
        start_date: s.start_date || null, end_date: s.end_date || null,
        priority: s.priority ?? 0, conflict: s.conflict || 'override',
        trigger_type: s.trigger_type || 'daily',
        windows: (s.windows || []).map(w => ({ ...w })),
        interval_min: s.interval_min ?? 30, anchor: s.anchor || '', cron: s.cron || '0 3 * * *',
        entry_hold_s: s.entry_hold_s ?? 0,
        action: JSON.parse(JSON.stringify(s.action || { kind: '' })),
        ha_actions: this._haToForm(this._rowsWithAsk(s)),
        // (advRepeat toggled below once form is built)
      };
      this.traceByCid = {};
      this._ensureCids();
      // Snapshot AFTER the form is fully built, so "changed" means the user changed it
      // and not that we finished constructing it.
      this._formBaseline = JSON.stringify(this.form);
    },

    //: A snapshot of the form as it was opened. Unsaved work is the thing being protected,
    //: so "is it dirty" has to be a comparison, not a flag someone has to remember to set.
    _formBaseline: '',

    get formDirty() {
      return !!this.form && JSON.stringify(this.form) !== this._formBaseline;
    },

    /** Close the editor. NEVER silently: unsaved edits are asked about first.
     *
     *  A schedule form is minutes of work — conditions, windows, HA actions. Dismissing
     *  it on a stray click outside the dialog threw all of that away with no warning and
     *  no undo, which is why the backdrop no longer closes it at all.
     */
    async closeForm(force = false) {
      if (!force && this.formDirty) {
        const go = await this.$store.app.confirmDialog(
          'You have unsaved changes to this schedule. Close it and lose them?',
          { title: 'Discard your changes?', danger: true });
        if (!go) return;
      }
      this.form = null; this.testResult = null; this._formBaseline = '';
    },
    /** Duplicate an existing schedule into the editor as a NEW (unsaved) entry —
     *  the original is untouched until you save the copy. */
    duplicate(s) {
      this.editEntry(s);              // rehydrates conditions + ha_action guards
      this.form.id = '';             // no id -> saves as a new schedule
      this.form.name = 'Copy of ' + (s.name || 'schedule');
      this.form.enabled = false;
      this.testResult = null; this.traceByCid = {};
    },

    newHaGuard() {
      return { enabled: false, sensor: this.sensors[0]?.id || '', op: '<', value: 0,
               value2: 0, value_kind: 'value', value_sensor: '' };
    },
    addHa() {
      // the same fields a loaded row gets (_haToForm), so ticking Actionable has its
      // buttons, recipients and wait to show (#739)
      this.form.ha_actions.push({ ha_kind: 'notify', device_id: this.devices[0]?.id || '',
        device_ids: this.devices[0] ? [this.devices[0].id] : [], to_q: '',
        when: 'fire', title: '', message: '', data: '',
        actionable: false, ...this._actionableToForm(null), ...this._onTapToForm(null),
        guard: this.newHaGuard() });
    },
    addHaService() {
      this.form.ha_actions.push({ ha_kind: 'service', raw: false, instance_id: '',
        when: 'fire', entity_id: '', domain: '', service: 'turn_on', data: {}, guard: this.newHaGuard() });
    },

    // ─── guided HA-entity picker (parity with the Modbus bridge) ───
    async loadHaEntities() {
      try {
        const CTRL = ['switch', 'input_boolean', 'light', 'select', 'input_select',
                      'number', 'input_number', 'button', 'scene', 'script'];
        const d = await (await fetch('api/ha/entities?exposed=true&limit=1000')).json();
        const all = d.entities || [];
        // Friendly-name map for ALL exposed entities — condition sensors include
        // non-controllable domains (binary_sensor, sensor, …), so this is broader
        // than the controllable action list below.
        const names = {};
        const states = {};
        for (const e of all) {
          if (e.name && e.name !== e.entity_id) names[e.entity_id] = e.name;
          states[e.instance_id + ':' + e.entity_id] = e.state;
        }
        this.haNames = names;
        this.haStates = states;
        this._enrichHaSensorLabels();
        this.haEntities = all
          .filter(e => CTRL.includes(e.domain))
          .map(e => ({ instance_id: e.instance_id, instance: e.instance, entity_id: e.entity_id,
                       domain: e.domain, options: e.options || null, min: e.min, max: e.max, step: e.step,
                       state: e.state,
                       label: `${e.name || e.entity_id} (${e.entity_id})` }));
      } catch { this.haEntities = []; }
    },
    /** Rewrite HA-live condition sensor labels (id "ha:<inst>:<entity>") to the
     *  entity's friendly name — the instance is already the optgroup, so the label
     *  just needs the human name (Modbus-bridge parity). Falls back to entity_id. */
    _enrichHaSensorLabels() {
      let changed = false;
      for (const s of this.sensors) {
        if (!s.id || !s.id.startsWith('ha:')) continue;
        const eid = s.id.split(':').slice(2).join(':');
        const fn = this.haNames[eid];
        if (fn && s.label !== fn) { s.label = fn; changed = true; }
      }
      if (changed) this.sensors = [...this.sensors];
    },
    /** The entity action's picker rows: controllable entities, grouped by HA instance. */
    get haPickRows() {
      const ents = this.haEntities;
      if (haRowsMemo && haRowsMemo.src === ents) return haRowsMemo.rows;
      const g = {};
      for (const e of ents) (g[e.instance || 'HA'] ||= []).push(e);
      const rows = [];
      for (const [instance, list] of Object.entries(g)) {
        for (const e of list) rows.push({ id: e.instance_id + '::' + e.entity_id, label: e.label, group: instance,
                                          source: 'ha', instance_id: e.instance_id, instance,
                                          domain: e.domain, state: e.state });
      }
      haRowsMemo = { src: ents, rows };
      return rows;
    },
    /** The label of the entity an action has chosen, for its picker button. */
    haEntityLabel(a) {
      const m = this.haEntityMeta(a);
      return m ? m.label : (a.entity_id || '');
    },
    haEntityMeta(a) {
      return this.haEntities.find(e => e.instance_id === a.instance_id && e.entity_id === a.entity_id) || null;
    },
    /** Domain -> widget kind. */
    haControlKind(a) {
      const d = a.domain || (this.haEntityMeta(a) || {}).domain;
      if (['switch', 'input_boolean', 'light'].includes(d)) return 'toggle';
      if (['select', 'input_select'].includes(d)) return 'select';
      if (['number', 'input_number'].includes(d)) return 'number';
      if (d === 'button') return 'press';
      if (['scene', 'script'].includes(d)) return 'run';
      return 'toggle';
    },
    _defaultServiceFor(domain) {
      if (['select', 'input_select'].includes(domain)) return 'select_option';
      if (['number', 'input_number'].includes(domain)) return 'set_value';
      if (domain === 'button') return 'press';
      if (['scene', 'script'].includes(domain)) return 'turn_on';
      return 'turn_on';
    },
    /** Composite "instance_id::entity_id" -> set the action's instance/entity/domain/service. */
    onHaEntityPick(a, composite) {
      const [iid, ...rest] = (composite || '').split('::');
      const eid = rest.join('::');
      a.instance_id = iid || ''; a.entity_id = eid || '';
      const meta = this.haEntities.find(e => e.instance_id === a.instance_id && e.entity_id === a.entity_id);
      a.domain = meta ? meta.domain : '';
      a.service = this._defaultServiceFor(a.domain);
      a.data = {};
    },
    removeHa(i) { this.form.ha_actions.splice(i, 1); },
    /** Stored ha_action -> editor form (guard leaf|null -> {enabled,...}). */
    _guardToForm(g) {
      return { enabled: !!g, sensor: g?.sensor || (this.sensors[0]?.id || ''), op: g?.op || '<',
               value: g?.value ?? 0, value2: g?.value2 ?? 0, value_kind: g?.value_kind || 'value',
               value_sensor: g?.value_sensor || '' };
    },
    _haToForm(list) {
      return (list || []).map(h => ({
        ha_kind: h.ha_kind || 'notify', when: h.when || 'fire',
        device_id: h.device_id || '', title: h.title || '', message: h.message || '',
        // #1129: a plain notify can go to several phones; one saved device is a list of one.
        device_ids: (Array.isArray(h.device_ids) && h.device_ids.length) ? [...h.device_ids]
          : (h.device_id ? [h.device_id] : []),
        to_q: '',
        instance_id: h.instance_id || '', domain: h.domain || '', service: h.service || '',
        entity_id: h.entity_id || '',
        // guided data is an object; raw data is a JSON string. Keep whatever was saved.
        data: (h.data && typeof h.data === 'object') ? JSON.parse(JSON.stringify(h.data)) : (h.data || (h.entity_id ? {} : '')),
        raw: !!h.raw,
        actionable: !!h.actionable, ...this._actionableToForm(h), ...this._onTapToForm(h),
        guard: this._guardToForm(h.guard) }));
    },
    // "On tap, open" (notify_links.scheduled): absent = Default, with an Open button on an
    // Ask and none on a Notify, as before the choice existed. A bridge tab goes to This
    // Home Assistant only (opened on the bridge's start page: HA doesn't pass the tab on);
    // a Home Assistant page (a relative path) to every instance.
    _onTapToForm(h) {
      const o = (h && h.on_tap) || {};
      return { on_tap_open: o.open || 'default', on_tap_tab: o.tab || 'scheduler',
               on_tap_path: o.path || '',
               on_tap_button: ('button' in o) ? !!o.button : !!(h && h.actionable) };
    },
    /** Form -> stored on_tap, or null (Default with its usual button: saved as before). */
    _onTapFromForm(h) {
      const open = h.on_tap_open || 'default';
      if (open === 'default' && !!h.on_tap_button === !!h.actionable) return null;
      if (open === 'none') return { open };
      const o = { open, button: !!h.on_tap_button };
      if (open === 'tab') o.tab = h.on_tap_tab;
      if (open === 'ha') o.path = (h.on_tap_path || '').trim();
      return o;
    },
    /** The bridge tabs a notification can open (notify_links.TAB_TITLES). */
    get onTapTabs() { return Object.entries(this.$store.app.tabTitles); },
    /** The Open button's title for the row's choice (notify_links.LINK_LABEL for the
     *  bridge: Home Assistant opens it on its start page, never a tab). */
    onTapButtonTitle(h) {
      return h.on_tap_open === 'ha' ? 'Open in Home Assistant' : 'Open bridge';
    },
    /** Editor form -> stored ha_action (guard {enabled,...} -> leaf|omitted). */
    _haFromForm(list) {
      return (list || []).map(h => {
        let out;
        if (h.ha_kind === 'service') {
          out = { ha_kind: 'service', raw: !!h.raw, when: h.when || 'fire',
                  instance_id: h.instance_id || '', domain: h.domain || '', service: h.service || '',
                  entity_id: h.entity_id || '',
                  data: (h.data && typeof h.data === 'object') ? h.data : (h.data || '') };
        } else if (h.actionable) {       // Actionable notification (#576): goes On entry
          out = { ha_kind: 'notify', actionable: true, when: 'fire', title: h.title || '',
                  message: h.message || '', timeout_min: Number(h.timeout_min) || 0,
                  if_no_reply: h.if_no_reply };
          if ((h.choices || []).length) {
            out.choices = h.choices.map(c => c.reply ? { label: c.label, then: c.then, reply: true }
                                                     : { label: c.label, then: c.then });
          }
          if (h.send_to && h.send_to.to === 'device') out.send_to = { type: 'device', ids: [...h.send_to.ids] };
        } else {
          const ids = (h.device_ids || []).filter(Boolean);
          out = { ha_kind: 'notify', device_id: ids[0] || '', device_ids: ids, when: h.when || 'fire',
                  title: h.title || '', message: h.message || '' };
        }
        if (h.ha_kind !== 'service') {
          const tap = this._onTapFromForm(h);
          if (tap) out.on_tap = tap;
        }
        const g = h.guard;
        if (g && g.enabled) {
          const leaf = { sensor: g.sensor, op: g.op };
          if (this.isTextRhs(g.op)) leaf.value = g.value ?? '';
          else if ((g.value_kind || 'value') === 'sensor') { leaf.value_kind = 'sensor'; leaf.value_sensor = g.value_sensor || ''; }
          else { leaf.value = this._coerceVal(g.value); if (g.op === 'between') leaf.value2 = this._coerceVal(g.value2); }
          out.guard = leaf;
        }
        return out;
      });
    },

    /** Params differ per action, so the editor asks only for what applies. */
    actionParams(kind) { return (this.actions[kind] || {}).params || []; },

    /** The three operating work modes, read from the gateway itself.
     *  `workmode` (1 TOU / 2 Self / 3 Backup) is the stable alias — the id is a
     *  site-specific GUID and the name can be a tariff ("Solar & Battery Plan"),
     *  so neither travels. Offering a free-text box here was the bug: it let a
     *  meaningless value like 0 be typed in. */
    get modeOptions() {
      const alias = { 1: 'tou', 2: 'self', 3: 'backup' };
      const modes = (this.$store.app.summary.mode || {}).modes || [];
      if (modes.length) {
        return modes
          .filter(m => alias[m.workmode])
          .map(m => ({ value: alias[m.workmode], label: m.name }));
      }
      return [{ value: 'tou', label: 'Time-of-Use' },
              { value: 'self', label: 'Self-Consumption' },
              { value: 'backup', label: 'Emergency Backup' }];
    },

    /** Params that get a picker rather than a text box. */
    paramChoices(param) {
      if (param === 'mode') return this.modeOptions;
      if (param === 'on') return [{ value: 'true', label: 'On' },
                                  { value: 'false', label: 'Off' }];
      if (param === 'circuit') return [1, 2, 3].map(n => ({ value: n, label: `Circuit ${n}` }));
      if (param === 'direction') return [
        { value: 'charge', label: 'Force charge' },
        { value: 'discharge', label: 'Force discharge' },
        { value: 'standby', label: 'Force standby (hold)' }];
      if (param === 'unit') return [
        { value: 'pct', label: '% of inverter power' },
        { value: 'kw', label: 'kW' }];
      return null;
    },

    /** Friendly labels for the force action's params (the generic editor shows the
     *  raw key otherwise). */
    paramLabel(param) {
      return ({ mode: 'Operating mode', direction: 'Direction', unit: 'Power unit',
                power: 'Power', target_soc: 'Target SoC (%, optional)',
                soc: 'SoC (%)' })[param] || param;
    },

    /** Seed sensible defaults when the force action is first chosen, so an empty
     *  form does not silently dispatch 0 W. */
    onActionKind() {
      // A battery action is one gateway's (#578): All gateways goes back to the one named.
      if (this.form.action.kind) this.form.gateway_scope = 'one';
      if (this.form.action.kind !== 'force') return;
      const a = this.form.action;
      if (!a.direction) a.direction = 'discharge';
      if (!a.unit) a.unit = 'pct';
      if (a.power === undefined || a.power === '' || a.power === null) a.power = 100;
      if (a.target_soc === undefined || a.target_soc === null) a.target_soc = '';
    },

    // The gateway picker (#578): a gateway's id, or "*" for All gateways. The rule keeps
    // its gateway_id under All gateways; the engine reads gateway_scope.
    get gwPick() { return this.form.gateway_scope === 'all' ? '*' : this.form.gateway_id; },
    set gwPick(v) {
      if (v === '*') { this.form.gateway_scope = 'all'; return; }
      this.form.gateway_scope = 'one';
      this.form.gateway_id = v;
    },
    gatewayLabel(s) {
      if (String(s.gateway_scope || 'one').toLowerCase() === 'all') return 'All gateways';
      return this.gatewayName(s.gateway_id);
    },

    // ─── list: status filter, active-now, next-fire, per-entry stop ───
    setListView(v) {
      this.listView = v;
      try { localStorage.setItem('fwh-sched-view', v); } catch { /* this browser only */ }
    },
    /** The action line: battery action (or none), gateway, HA actions, who is asked. */
    actionText(s) {
      const k = s.action && s.action.kind;
      const parts = [k ? ((this.actions[k] || {}).label || k) : 'No gateway action'];
      if (this.gateways.length > 1 || s.gateway_scope === 'all') parts.push(this.gatewayLabel(s));
      if ((s.ha_actions || []).length) parts.push(s.ha_actions.length + ' HA action(s)');
      const ask = this.askOf(s);
      if (ask) parts.push('asks ' + (this.askedNames(ask) || 'no Companion app') + ' first');
      return parts.join(' · ');
    },
    get hasSmartDispatch() { return (this.schedules || []).some(s => s.origin === 'smart_dispatch'); },
    get filteredSchedules() {
      const src = this.sourceFilter;
      const all = (this.schedules || []).filter(s => src === 'all' || (s.origin || 'user') === src);
      if (this.listFilter === 'enabled') return all.filter(s => s.enabled);
      if (this.listFilter === 'disabled') return all.filter(s => !s.enabled);
      return all;
    },
    get hiddenCount() { return (this.schedules || []).length - this.filteredSchedules.length; },
    get activeCount() { return (this.schedules || []).filter(s => s.active_now).length; },

    /** Human "next fire" from the server-computed epoch. */
    // ── each schedule runs on its gateway's clock (#161) ──
    /** Each gateway's site zone, once per load: schedule times are shown on it. */
    async loadGatewayZones() {
      const out = {};
      for (const g of this.gateways) {
        try {
          const r = await (await fetch('api/site/timezone?gateway=' + encodeURIComponent(g.id))).json();
          if (r && r.available && r.offset_minutes != null) {
            out[g.id] = { off: r.offset_minutes, short: this.$store.app._tzShort(r) };
          }
        } catch (e) { /* that gateway's times fall back to the selected one's */ }
      }
      this.gwZones = out;
    },
    /** The zone a schedule's times are in: its gateway's; All gateways or unknown: the
     *  selected gateway's, else this browser's. */
    gwZone(gid) {
      const z = this.gwZones[gid];
      if (z) return z;
      const a = this.$store.app;
      if (a.siteTzOffsetMin != null) return { off: a.siteTzOffsetMin, short: a.siteTzShort };
      return { off: -new Date().getTimezoneOffset(), short: 'your time' };
    },
    /** "AEDT", or for All gateways "each gateway's own time" when their zones differ. */
    zoneNote(s) {
      if (s && s.gateway_scope === 'all' && this.zonesDiffer) return "each gateway's own time";
      return this.gwZone(s && s.gateway_id).short || 'site time';
    },
    /** Gateways in more than one zone (a warning above the list). */
    get zonesDiffer() {
      return new Set(Object.values(this.gwZones).map(z => z.off)).size > 1;
    },
    get zoneList() {
      return this.gateways.filter(g => this.gwZones[g.id])
        .map(g => (g.name || g.id) + ': ' + this.gwZones[g.id].short).join(', ');
    },

    /** Human "next fire" from the server-computed epoch, on the schedule's gateway clock
     *  (it was in this browser's zone, #161). */
    /** A one-off whose date has passed (#920): still enabled, nothing left to fire. Shown
     *  as Done; its enable state is left as it is. */
    isDone(s) {
      const once = s.trigger_type === 'once' || (s.start_date && s.start_date === s.end_date);
      return !!(s.enabled && once && s.end_date && !s.next_fire && !s.active_now);
    },
    nextFireLabel(s) {
      if (this.isDone(s)) return 'done';
      if (!s.enabled) return 'disabled';
      const ts = s.next_fire;
      if (!ts) return '—';
      const z = this.gwZone(s.gateway_id);
      // Wall-clock fields on that clock, read with getUTC*.
      const at = (ms) => new Date(ms + z.off * 60000);
      const d = at(ts * 1000), now = at(Date.now());
      const day = (x) => x.toISOString().slice(0, 10);
      const tmr = new Date(now.getTime() + 86400000);
      const pad = (n) => String(n).padStart(2, '0');
      const hm = `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`;
      const tag = z.short ? ' ' + z.short : '';
      if (day(d) === day(now)) {
        const mins = Math.round((ts * 1000 - Date.now()) / 60000);
        if (mins <= 0) return 'in its window';
        if (mins < 60) return `in ${mins} min`;
        return `today ${hm}${tag}`;
      }
      if (day(d) === day(tmr)) return `tomorrow ${hm}${tag}`;
      const within = (ts * 1000 - Date.now()) / 86400000 < 6.5;
      const opt = within ? { weekday: 'short', timeZone: 'UTC' } : { day: '2-digit', month: 'short', timeZone: 'UTC' };
      return `${d.toLocaleDateString(undefined, opt)} ${hm}${tag}`;
    },

    async stopEntry(s) {
      const go = await this.$store.app.confirmDialog(
        `Stop "${s.name}" now? Its running battery dispatch will be released (the schedule stays enabled).`,
        { title: 'Stop this schedule?', danger: true });
      if (!go) return;
      try {
        const r = await fetch(`api/schedules/${s.id}/stop`, { method: 'POST' });
        const d = await r.json();
        this.$store.app.toast(d.stopped ? `Stopped "${s.name}"` : (d.result || 'nothing to stop'),
                              d.stopped ? 'success' : 'info');
        await this.load();
      } catch (e) { this.$store.app.toast(`Stop failed: ${e.message}`, 'error'); }
    },

    async save() {
      this._clearHidden();
      if (this.form.trigger_type === 'once') this.form.end_date = this.form.start_date;
      if (this.form.id) {
        const live = (this.schedules || []).find(x => x.id === this.form.id);
        if (live && live.active_now &&
            !(await this.$store.app.confirmDialog(
              'This schedule is running now — saving will apply the changes to the window in progress.',
              { title: 'Save while it is running?' }))) return;
      }
      this.busy = true;
      try {
        const body = { ...this.form,
          conditions: this._buildTree(this.form.conditions, false),
          exit_conditions: this._buildTree(this.form.exit_conditions, false),
          exit_match: this.form.exit_match || 'all',
          entry_hold_s: Number(this.form.entry_hold_s) || 0,
          ha_actions: this._haFromForm(this.form.ha_actions) };
        delete body.id;
        const url = this.form.id ? `api/schedules/${this.form.id}` : 'api/schedules';
        const r = await fetch(url, {
          method: this.form.id ? 'PUT' : 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
        const out = await r.json();
        if (!r.ok) throw new Error(out.detail || r.statusText);
        this.closeForm(true);     // saved — there is nothing left to lose
        this.$store.app.toast('Schedule saved', 'success');
        await this.load();
      } catch (e) { this.formMsg = { kind: 'danger', text: `Save failed: ${e.message}` }; }
      finally { this.busy = false; }
    },

    async toggle(s) {
      try {
        const body = { name: s.name, enabled: !s.enabled, fire_at: s.fire_at,
                       duration_min: s.duration_min, match: s.match,
                       gateway_id: s.gateway_id || '',
                       conditions: s.conditions || [], action: s.action || {},
                       ha_actions: s.ha_actions || [] };
        const r = await fetch(`api/schedules/${s.id}`, {
          method: 'PUT', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
        if (!r.ok) throw new Error((await r.json()).detail || r.statusText);
        await this.load();
      } catch (e) { this.$store.app.toast(`Failed: ${e.message}`, 'error'); }
    },

    async remove(s) {
      const ok = await this.$store.app.confirmDialog(
        `Delete "${s.name}"? To pause it instead, switch it off.`,
        { title: 'Delete schedule', danger: true });
      if (!ok) return;
      try {
        await fetch(`api/schedules/${s.id}`, { method: 'DELETE' });
        await this.load();
      } catch (e) { this.$store.app.toast(`Failed: ${e.message}`, 'error'); }
    },

    /** Evaluate against live values WITHOUT firing — shows each row's actual. */
    async verify(s) {
      this.busy = true;
      try {
        // The schedule's own gateway, else the one on screen (#379).
        // The schedule's own gateway, not the top bar's (#580).
        const r = await fetch(`api/schedules/${s.id}/test` + (s.gateway_id ? `?gateway=${encodeURIComponent(s.gateway_id)}` : this.$store.app.gwQuery()), { method: 'POST' });
        this.testResult = { id: s.id, ...(await r.json()) };
      } catch (e) { this.$store.app.toast(`Test failed: ${e.message}`, 'error'); }
      finally { this.busy = false; }
    },

    /** Run the actions now, ignoring the window. This performs REAL actions. */
    async runNow(s) {
      const ok = await this.$store.app.confirmDialog(
        `Run "${s.name}" now? Its actions will execute immediately, ignoring the window.`,
        { title: 'Run schedule now', danger: true });
      if (!ok) return;
      this.busy = true;
      try {
        const r = await fetch(`api/schedules/${s.id}/run` + this.$store.app.gwQuery(),
                              { method: 'POST' });
        const out = await r.json();
        if (!r.ok) throw new Error(out.detail || r.statusText);
        this.$store.app.toast((out.results || []).join(' · ') || 'nothing to do', 'info');
        await this.load();
      } catch (e) { this.$store.app.toast(`Run failed: ${e.message}`, 'error'); }
      finally { this.busy = false; }
    },

    // ─── Condition tree (nestable ALL/ANY groups + Value|Lookup) ───
    isGroup(c) { return !!(c && c.conditions); },
    isTextRhs(op) { return this.text_rhs_ops.includes(op); },
    /** The operators for a value: a text value gets no numeric comparison. */
    opsFor(sid) {
      const s = this.sensors.find(x => x.id === sid);
      return s && s.text ? this.ops.filter(o => !this.numeric_ops.includes(o)) : this.ops;
    },
    _newLeaf() {
      return { sensor: this.sensors[0]?.id || '', op: '<', value: 0, value2: 0,
               value_kind: 'value', value_sensor: '', _cid: ++this._cidSeq };
    },
    addRow() { this.form.conditions.push(this._newLeaf()); },
    addGroup() { this.form.conditions.push({ match: 'all', conditions: [this._newLeaf()], _cid: ++this._cidSeq }); },
    removeCond(i) { this.form.conditions.splice(i, 1); },
    addToGroup(g) { (g.conditions ||= []).push(this._newLeaf()); },
    removeFromGroup(g, j) { g.conditions.splice(j, 1); },

    // Exit conditions use the SAME nestable ALL/ANY builder as entry conditions.
    addExitRow() { (this.form.exit_conditions ||= []).push(this._newLeaf()); },
    addExitGroup() { (this.form.exit_conditions ||= []).push({ match: 'all', conditions: [this._newLeaf()], _cid: ++this._cidSeq }); },
    removeExitCond(i) { this.form.exit_conditions.splice(i, 1); },

    /** The sensor field in a condition row. It fills the row until its grip is dragged;
     *  after that every row's field has the dragged width (wider ones push the rest of
     *  the row onto the next line), never past the row. */
    condSensorStyle() {
      const base = { minWidth: '150px', marginRight: '16px' };   // margin: room for the grip
      return this.condW
        ? { ...base, flex: `0 0 ${this.condW}px`, maxWidth: 'calc(100% - 16px)' }
        : { ...base, flex: '1 1 0%' };
    },
    /** Drag the grip just right of a condition's sensor field to widen or narrow it. */
    startCondResize(ev) {
      const grip = ev.currentTarget;
      const wrap = grip.parentElement;
      const row = wrap.parentElement;
      const cs = getComputedStyle(row);
      const inner = row.clientWidth - (parseFloat(cs.paddingLeft) || 0) - (parseFloat(cs.paddingRight) || 0);
      const minW = parseFloat(getComputedStyle(wrap).minWidth) || 150;
      const maxW = Math.max(minW, inner - (parseFloat(getComputedStyle(wrap).marginRight) || 0));
      const startX = ev.clientX, startW = wrap.getBoundingClientRect().width;
      grip.classList.add('dragging');
      const move = (e) => {
        this.condW = Math.round(Math.min(maxW, Math.max(minW, startW + e.clientX - startX)));
      };
      const up = () => {
        grip.classList.remove('dragging');
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', up);
        try { localStorage.setItem('fwh-sched-cond-w', String(this.condW)); } catch { /* this browser only */ }
      };
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', up);
    },
    /** Size of a sensor drop list once its corner has been dragged; until then the
     *  240px minimum width and the max-h-60 class apply. */
    condListStyle() { return this.condList ? { width: `${this.condList.w}px` } : {}; },
    condListScrollStyle() { return this.condList ? { maxHeight: `${this.condList.h}px` } : {}; },
    /** Drag a sensor drop list's bottom-right corner to resize it. Never smaller than
     *  the default, never past the dialog's edges. */
    startListResize(ev) {
      const grip = ev.currentTarget;
      const list = grip.closest('[data-testid="sensor-list"]');
      const scroll = list.querySelector('[data-testid="sensor-list-scroll"]');
      const box = (list.closest('[x-data^="dialogSize"]') || document.documentElement).getBoundingClientRect();
      const r = list.getBoundingClientRect(), sr = scroll.getBoundingClientRect();
      const rem = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
      const minW = 240, minH = 15 * rem;   // min-width:240px, max-h-60
      const maxW = Math.max(minW, Math.min(box.right, window.innerWidth) - r.left - 8);
      const maxH = Math.max(minH, Math.min(box.bottom, window.innerHeight) - sr.top - 8);
      const startX = ev.clientX, startY = ev.clientY;
      const startW = r.width, startH = Math.max(sr.height, (this.condList && this.condList.h) || minH);
      grip.classList.add('dragging');
      const move = (e) => {
        this.condList = {
          w: Math.round(Math.min(maxW, Math.max(minW, startW + e.clientX - startX))),
          h: Math.round(Math.min(maxH, Math.max(minH, startH + e.clientY - startY))),
        };
      };
      const up = () => {
        grip.classList.remove('dragging');
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', up);
        // A release outside the list mustn't count as a click outside it (that closes it).
        const eat = (e) => e.stopPropagation();
        window.addEventListener('click', eat, { capture: true, once: true });
        setTimeout(() => window.removeEventListener('click', eat, { capture: true }), 0);
        try { localStorage.setItem('fwh-sched-list-size', JSON.stringify(this.condList)); } catch { /* this browser only */ }
      };
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', up);
    },

    triggerLabel(t) {
      return ({ window: 'Recurring windows', once: 'One-off date', daily: 'Daily at time',
                weekly: 'Weekly at time', interval: 'Every N minutes', monthly: 'Monthly / calendar',
                cron: 'Custom cron', always: 'Always (sensor-driven)' })[t] || t;
    },
    get showFireAt() { return ['daily', 'weekly', 'monthly', 'once'].includes(this.form.trigger_type); },
    get showDays() { return ['window', 'weekly'].includes(this.form.trigger_type); },
    get showWindows() { return this.form.trigger_type === 'window'; },   // a one-off uses Fire at (#580)
    get showDate() { return this.form.trigger_type === 'once'; },
    get showMonthly() { return this.form.trigger_type === 'monthly'; },
    get showInterval() { return this.form.trigger_type === 'interval'; },
    get showCron() { return this.form.trigger_type === 'cron'; },
    get showAlways() { return this.form.trigger_type === 'always'; },

    addWindow() { (this.form.windows ||= []).push({ start: '06:00', end: '09:00' }); },
    removeWindow(i) { this.form.windows.splice(i, 1); },

    /** Seed sensible defaults when the trigger type changes so no field is left empty. */
    onTriggerType() {
      this._clearHidden();
      const t = this.form.trigger_type;
      if (t === 'window' && !(this.form.windows || []).length) this.addWindow();
      if (t === 'interval' && !this.form.interval_min) this.form.interval_min = 30;
      if (t === 'cron' && !this.form.cron) this.form.cron = '0 3 * * *';
    },

    /** The editor's gateway for Test and live values (#580): the schedule's, else the
     *  top bar's (All gateways, or no form open). */
    _formGwQuery() {
      const g = this.form && this.form.gateway_scope !== 'all' && this.form.gateway_id;
      return g ? `?gateway=${encodeURIComponent(g)}` : this.$store.app.gwQuery();
    },
    /** Clear what the trigger doesn't show (#580): a hidden field still restricts the
     *  run, so weekly → daily kept running on the old weekdays. */
    _clearHidden() {
      const f = this.form;
      if (!this.showDays) f.days = [];
      if (!this.showMonthly) { f.months = []; f.day_of_month = null; }
      if (!this.showWindows) f.windows = [];
      if (this.showAlways) { f.start_date = null; f.end_date = null; }
    },

    get triggerPresets() {
      return [
        { id: '', label: '— choose a preset —' },
        { id: 'every15', label: 'Every 15 minutes', spec: { trigger_type: 'interval', interval_min: 15 } },
        { id: 'every30', label: 'Every 30 minutes', spec: { trigger_type: 'interval', interval_min: 30 } },
        { id: 'hourly', label: 'Hourly', spec: { trigger_type: 'interval', interval_min: 60 } },
        { id: 'daily8', label: 'Every day 08:00', spec: { trigger_type: 'daily', fire_at: '08:00' } },
        { id: 'weekdays', label: 'Weekdays 18:00', spec: { trigger_type: 'weekly', days: [0, 1, 2, 3, 4], fire_at: '18:00' } },
        { id: 'weekly_sun', label: 'Weekly (Sun) 00:00', spec: { trigger_type: 'weekly', days: [6], fire_at: '00:00' } },
        { id: 'monthly1', label: 'Monthly (1st)', spec: { trigger_type: 'monthly', day_of_month: 1, fire_at: '00:00' } },
        { id: 'quarterly', label: 'Quarterly (1st)', spec: { trigger_type: 'monthly', day_of_month: 1, months: [1, 4, 7, 10], fire_at: '00:00' } },
        { id: 'annually', label: 'Annually (Jan 1)', spec: { trigger_type: 'monthly', day_of_month: 1, months: [1], fire_at: '00:00' } },
        { id: 'nightly3', label: 'Nightly 03:00 (cron)', spec: { trigger_type: 'cron', cron: '0 3 * * *' } },
      ];
    },
    applyPreset() {
      const p = this.triggerPresets.find(x => x.id === this.presetSel);
      this.presetSel = '';
      if (!p || !p.spec) return;
      Object.assign(this.form, { days: [], months: [], day_of_month: null, windows: [] }, p.spec);
      this.onTriggerType();
    },

    toggleDay(i) {
      const a = (this.form.days ||= []);
      const k = a.indexOf(i);
      if (k >= 0) a.splice(k, 1); else { a.push(i); a.sort((x, y) => x - y); }
    },
    toggleMonth(m) {
      const a = (this.form.months ||= []);
      const k = a.indexOf(m);
      if (k >= 0) a.splice(k, 1); else { a.push(m); a.sort((x, y) => x - y); }
    },
    /** Short human recurrence label for the editor + list cards. */
    recurrenceLabel(e) {
      const tt = e.trigger_type || 'daily';
      if (tt === 'always') return 'Always (sensor-driven)';
      if (tt === 'interval') return `Every ${e.interval_min || '?'} min`;
      if (tt === 'cron') return `Cron: ${e.cron || '?'}`;
      if (tt === 'once') return e.start_date ? ('Once on ' + e.start_date) : 'One-off';
      if (tt === 'window' && (e.windows || []).length)
        return e.windows.map(w => `${w.start}–${w.end}`).join(', ');
      const DOW = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
      const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
      const parts = [];
      const days = e.days || [];
      if (days.length) {
        const set = [...days].sort((a, b) => a - b);
        if (set.length === 7) parts.push('Daily');
        else if (set.join(',') === '0,1,2,3,4') parts.push('Weekdays');
        else if (set.join(',') === '5,6') parts.push('Weekends');
        else parts.push(set.map(d => DOW[d]).join(' '));
      }
      if (e.day_of_month) parts.push('day ' + e.day_of_month);
      const months = e.months || [];
      if (months.length && months.length < 12) parts.push(months.map(m => MON[m - 1]).join(' '));
      if (e.start_date && e.start_date === e.end_date) return 'once on ' + e.start_date;
      if (e.start_date) parts.push('from ' + e.start_date);
      if (e.end_date) parts.push('until ' + e.end_date);
      return parts.length ? parts.join(' · ') : 'Every day';
    },

    // ─────────────────────────────────────────────────────────────────────────
    // Plain-language explainability (min / medium / full) — the "what will this
    // automation actually do?" panel, in the spirit of the FWHAI automations dialog.
    // Built from the same labels the picker uses, so HA entities read as their
    // friendly names and sensors/ops/values read as written.
    // ─────────────────────────────────────────────────────────────────────────
    _opPhrase(op) {
      return ({ '<': 'is below', '<=': 'is at most', '==': 'is', '!=': 'is not',
        '>=': 'is at least', '>': 'is above', 'between': 'is between', 'in': 'is one of',
        'not_in': 'is not one of', 'matchlist': 'matches one of', 'not_matchlist': 'matches none of',
        'like': 'is like', 'not_like': 'is not like' })[op] || op;
    },
    _leafPhrase(leaf) {
      const name = this.sensorLabel(leaf.sensor);
      const op = this._opPhrase(leaf.op);
      let rhs;
      if (leaf.value_kind === 'sensor') rhs = '“' + this.sensorLabel(leaf.value_sensor) + '”';
      else if (leaf.op === 'between') rhs = `${leaf.value} and ${leaf.value2}`;
      else rhs = String(leaf.value);
      return `${name} ${op} ${rhs}`;
    },
    _condPhrase(nodes, match, depth) {
      if (!nodes || !nodes.length) return '';
      const join = (match === 'any') ? ' OR ' : ' AND ';
      const parts = nodes.map(n => {
        if (this.isGroup(n)) {
          const inner = this._condPhrase(n.conditions, n.match || 'all', (depth || 0) + 1);
          return `(${inner})`;
        }
        return this._leafPhrase(n);
      });
      return parts.join(join);
    },
    _triggerPhrase(s) {
      const rec = this.recurrenceLabel(s);
      const tt = s.trigger_type || 'daily';
      let at = '';
      if (tt !== 'window' && tt !== 'interval' && tt !== 'cron' && tt !== 'always' && s.fire_at)
        at = ` at ${s.fire_at}`;
      const dur = s.duration_min ? ` for ${s.duration_min} min` : '';
      return `${rec}${at}${dur}`;
    },
    /** A force's power in the unit it was saved in (#921): pct as is, kw as is, w → kW. */
    _powerPhrase(a) {
      if (a.power === '' || a.power == null) return null;
      const n = Number(a.power);
      if (a.unit === 'pct') return `${n}% power`;
      const kw = a.unit === 'kw' ? n : n / 1000;
      return `${Number(kw.toFixed(2))} kW`;
    },
    _actionPhrase(s) {
      const a = s.action || {}; const out = [];
      if (a.kind === 'force') {
        const dir = a.direction || 'discharge';
        const pw = this._powerPhrase(a);
        let t = `force ${dir}` + (pw ? ` at ${pw}` : '');
        if (a.target_soc !== '' && a.target_soc != null) t += ` until SoC reaches ${a.target_soc}%`;
        out.push(t);
      } else if (a.kind === 'set_mode') {
        const m = (this.modeOptions.find(o => o.value === a.mode) || {}).label || a.mode;
        out.push(`set the operating mode to ${m}`);
      } else if (a.kind === 'smart_circuit') {
        out.push(`turn ${String(a.on) === 'true' || a.on === true ? 'ON' : 'OFF'} smart circuit ${a.circuit}`);
      } else if (a.kind === 'offgrid') {
        out.push(String(a.on) === 'true' || a.on === true ? 'go off-grid' : 'reconnect to the grid');
      } else if (a.kind === 'reserve_soc') {
        out.push(`set the reserve SoC to ${a.soc}%`);
      } else if (a.kind === 'notify') {
        out.push('send a Home Assistant notification');
      } else if (a.kind) {
        out.push((this.actions[a.kind] || {}).label || a.kind);
      }
      // An HA action runs at entry, at exit, or both (#335); say which, in the Modbus
      // Bridge's words ("… when it ends").
      const when = { exit: ' when it ends', both: ' when it starts and when it ends' };
      for (const h of (s.ha_actions || [])) {
        const at = when[h.when] || '';
        if (h.ha_kind === 'service') {
          const ent = this.haNames[h.entity_id] || h.entity_id || 'an entity';
          const svc = (h.service || 'call').replace(/_/g, ' ');
          out.push(`${svc} “${ent}”${at}`);
        } else if (!h.actionable) {     // the actionable one is the ASK step
          out.push(`notify a companion device${at}`);
        }
      }
      return out.length ? out.join(', then ') : 'take no gateway action';
    },
    /** Compose the explanation at a verbosity level: 'min' | 'medium' | 'full'. */
    explain(s, level) {
      const trig = this._triggerPhrase(s);
      const act = this._actionPhrase(s);
      const conds = this._condPhrase(s.conditions, s.match || 'all', 0);
      const exits = this._condPhrase(s.exit_conditions, s.exit_match || 'all', 0);
      const ask = this.askOf(s);
      const asked = ask ? (this.askedNames(ask) || 'no Companion app') : '';
      if (level === 'min') {
        return asked ? `${trig} → ask ${asked} → ${act}.` : `${trig} → ${act}.`;
      }
      if (level === 'medium') {
        let t = `When ${trig}`;
        if (conds) t += `, and only if ${conds}`;
        if (asked) t += `, ask ${asked} first`;
        t += `, ${act}.`;
        if (exits) t += ` End early when ${exits}.`;
        if (s.gateway_scope === 'all') t += ' On every gateway, each with its own values.';
        if (s.origin_reason) t += ` Why: ${s.origin_reason}.`;
        return t;
      }
      // full — labelled, multi-line
      const lines = [];
      lines.push(`WHEN   ${trig}.`);
      lines.push(conds ? `IF     ${conds} (${(s.match || 'all') === 'any' ? 'any' : 'all'} must hold).`
                       : `IF     no extra conditions — fires whenever the schedule is due.`);
      if (asked) lines.push(`ASK    ${asked}: "${ask.message}" (Actionable notification; ${ask.if_no_reply === 'continue' ? 'no reply: continue' : 'no reply: skip'}).`);
      lines.push(`DO     ${act}.`);
      if (exits) lines.push(`UNTIL  it ends early when ${exits} (${(s.exit_match || 'all') === 'any' ? 'any' : 'all'}).`);
      if (s.gateway_id || s.gateway_scope === 'all') lines.push(`ON     ${this.gatewayLabel(s)}.`);
      if (s.entry_hold_s) lines.push(`HOLD   conditions must stay true for ${s.entry_hold_s}s before firing.`);
      if (s.origin_reason) lines.push(`WHY    Smart Dispatch: ${s.origin_reason}.`);
      return lines.join('\n');
    },
    toggleExplain(s) { this.explainId = (this.explainId === s.id) ? null : s.id; },
    setExplainLevel(lv) {
      this.explainLevel = lv;
      try { localStorage.setItem('fwh-explain-level', lv); } catch { /* private mode */ }
    },
    // ── Debug monitor (#345) ──
    get monLines() {
      const l = this.mon.entry ? this.mon.lines.filter(x => x.entry_id === this.mon.entry)
                               : this.mon.lines;
      return l.slice().reverse();                      // newest first
    },
    get monEntries() {
      const m = new Map();
      for (const l of this.mon.lines) m.set(l.entry_id, l.name);
      return [...m].map(([id, name]) => ({ id, name }));
    },
    monToggle() {
      this.mon.open = !this.mon.open;
      this._monSchedule();
    },
    _monSchedule() {
      const want = this.mon.open && this.view === 'history'
                   && this.$store.app.activeTab === 'scheduler';
      if (want && !this._monTimer) {
        this.monPoll();
        this._monTimer = setInterval(() => this.monPoll(), 5000);
      } else if (!want && this._monTimer) {
        clearInterval(this._monTimer); this._monTimer = null;
      }
    },
    async monPoll() {
      if (this.mon.paused) return;
      try {
        const r = await fetch(`api/scheduler/monitor?since=${this.mon.since}`);
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const d = await r.json();
        this.mon.max = d.max || 500; this.mon.tick_s = d.tick_s || 15; this.mon.err = '';
        // The bridge restarted: its counter is behind ours, so start over.
        if ((d.last ?? 0) < this.mon.since) { this.mon.since = 0; this.mon.lines = []; return this.monPoll(); }
        const add = d.lines || [];
        if (add.length) {
          this.mon.lines = this.mon.lines.concat(add).slice(-this.mon.max);
          this.mon.since = add[add.length - 1].seq;
        }
      } catch (e) {
        this.mon.err = `Monitor unavailable: ${e.message}`;
      }
    },
    monClear() { this.mon.lines = []; },                // this view only; the ring is untouched
    monLine(l) {
      return `${this.when(l.ts)}  ${l.name}${l.target ? ' · ' + this.gatewayName(l.target) : ''}`
             + `  ${l.state}  ${l.detail}`;
    },
    monTrace(l) {
      return (l.conditions || []).map(c =>
        `${c.kind}: ${c.sensor} ${c.op} ${c.op === 'between' ? c.value + '..' + c.value2 : c.value}`
        + ` (live=${c.live_value}) → ${c.result ? 'true' : 'false'}`).join('\n')
        || 'No conditions.';
    },
    async monCopy() {
      const text = this.monLines.map(l => this.monLine(l) + '\n  '
                     + this.monTrace(l).replace(/\n/g, '\n  ')).join('\n');
      const ok = await this.$store.app.copyText(text);
      this.mon.copied = ok ? 'Copied' : 'Copying is blocked here — select the text and press Ctrl/Cmd+C';
      setTimeout(() => this.mon.copied = '', ok ? 2000 : 6000);
    },
    monStateStyle(st) {
      return ({ blocked: 'background:#f8717122;color:#f87171',
                retrying: 'background:#f8717122;color:#f87171',
                running: 'background:#34d39922;color:#34d399',
                ready: 'background:#34d39922;color:#34d399',
                holding: 'background:#fbbf2422;color:#fbbf24',
                deferred: 'background:#fbbf2422;color:#fbbf24',
                skipped: 'background:#fbbf2422;color:#fbbf24' })[st] || '';
    },

    /** A history row's gateway, by name (#205). */
    gatewayName(id) { return (this.gateways.find(g => g.id === id) || {}).name || id; },

    /** Give every leaf a stable _cid so a Test Verification result maps back to
     *  its row even inside a group. */
    _ensureCids(nodes = this.form?.conditions || []) {
      for (const n of nodes) {
        if (!n._cid) n._cid = ++this._cidSeq;
        if (this.isGroup(n)) this._ensureCids(n.conditions || []);
      }
    },
    /** Flatten the tree to a single list for rendering — Alpine dislikes a
     *  dynamic <template x-for> nested inside another. Each item references the
     *  real node object so x-model still mutates the tree. */
    _flatten(list) {
      const out = [];
      (list || []).forEach((c, i) => {
        if (this.isGroup(c)) {
          out.push({ kind: 'group', node: c, i });
          (c.conditions || []).forEach((cc, j) =>
            out.push({ kind: 'grouprow', node: cc, group: c, i, j }));
          if (!(c.conditions || []).length) out.push({ kind: 'groupempty', node: c, i });
        } else {
          out.push({ kind: 'row', node: c, i });
        }
      });
      return out;
    },
    get flatConds() { this._ensureCids(this.form?.conditions || []); return this._flatten(this.form?.conditions || []); },
    get flatExit() { this._ensureCids(this.form?.exit_conditions || []); return this._flatten(this.form?.exit_conditions || []); },
    _coerceVal(v) {
      if (v === '' || v === null || v === undefined) return v;
      const n = Number(v);
      return (typeof v === 'string' && v.trim() !== '' && !isNaN(n)) ? n : v;
    },
    /** Serialise the editor tree for the API. withCid=true for Test Verify (so
     *  results map to rows); false for save. Prunes empty nested groups. */
    _buildTree(nodes, withCid) {
      const out = [];
      for (const c of nodes || []) {
        if (this.isGroup(c)) {
          const kids = this._buildTree(c.conditions || [], withCid);
          if (kids.length) out.push({ match: c.match || 'all', conditions: kids });
          continue;
        }
        const row = { sensor: c.sensor, op: c.op };
        if (this.isTextRhs(c.op)) {
          row.value = c.value ?? '';                       // raw string (list/pattern)
        } else if ((c.value_kind || 'value') === 'sensor') {
          row.value_kind = 'sensor'; row.value_sensor = c.value_sensor || '';
        } else {
          row.value = this._coerceVal(c.value);
          if (c.op === 'between') row.value2 = this._coerceVal(c.value2);
        }
        if (withCid) row.cid = c._cid;
        out.push(row);
      }
      return out;
    },

    /** Test Verification — evaluate the UNSAVED tree against live values. */
    async testExit() {
      this.busy = true;
      try {
        this._ensureCids(this.form.exit_conditions);
        const body = { match: this.form.exit_match || 'all',
                       conditions: this._buildTree(this.form.exit_conditions, true) };
        const r = await fetch('api/schedules/evaluate' + this._formGwQuery(), {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
        const out = await r.json();
        if (!r.ok) throw new Error(out.detail || r.statusText);
        const by = { ...this.traceByCid };
        for (const row of out.per_condition || []) if (row.cid != null) by[row.cid] = row;
        this.traceByCid = by;                          // shared: exit cids are distinct from entry
        this.exitTestResult = { result: out.result };
      } catch (e) { this.formMsg = { kind: 'danger', text: `Test failed: ${e.message}` }; }
      finally { this.busy = false; }
    },
    async testVerify() {
      this.busy = true;
      try {
        this._ensureCids();
        const body = { match: this.form.match || 'all',
                       conditions: this._buildTree(this.form.conditions, true) };
        const r = await fetch('api/schedules/evaluate' + this._formGwQuery(), {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
        const out = await r.json();
        if (!r.ok) throw new Error(out.detail || r.statusText);
        const by = {};
        for (const row of out.per_condition || []) if (row.cid != null) by[row.cid] = row;
        this.traceByCid = by;
        this.testResult = { result: out.result };
      } catch (e) { this.formMsg = { kind: 'danger', text: `Test failed: ${e.message}` }; }
      finally { this.busy = false; }
    },

    // per-row verdict, from the last Test Verification
    condTested(c) { return c._cid != null && this.traceByCid[c._cid] !== undefined; },
    condLive(c) { const t = this.traceByCid[c._cid]; return t ? t.live_value : undefined; },
    condPassed(c) { return this.condTested(c) && this.traceByCid[c._cid].result === true; },
    condFailed(c) { return this.condTested(c) && this.traceByCid[c._cid].result === false; },
    _condNoValue(c) { return this.condTested(c) && (this.condLive(c) === null || this.condLive(c) === undefined); },
    condVerdict(c) {
      if (!this.condTested(c)) return '';
      if (this._condNoValue(c)) return `no value`;
      const v = this.fmtLive(c.sensor, this.condLive(c));
      return this.condPassed(c) ? `live ${v} (pass)` : `live ${v} (fail)`;
    },
    condVerdictClass(c) {
      if (this._condNoValue(c)) return 'text-amber-400';
      return this.condPassed(c) ? 'text-emerald-400' : 'text-rose-400';
    },
    /** A row whose value's feature is off, not set up or in error (#471). The row is
     *  kept as it is; it only warns. */
    condFeatureWarning(c) {
      const s = c && this.sensors.find(x => x.id === c.sensor);
      const why = s && this.sensorInactive(s);
      return why ? `${why} — this condition can't be met` : '';
    },
    condRingClass(c) {
      if (!this.condTested(c)) return '';
      if (this._condNoValue(c)) return 'ring-1 ring-amber-400/60 rounded';
      return this.condPassed(c) ? 'ring-1 ring-emerald-400/60 rounded' : 'ring-1 ring-rose-400/60 rounded';
    },

    // Duration hold (entry_hold_s) <-> HH:MM:SS
    secToHms(s) {
      s = Math.max(0, Number(s) || 0);
      const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
      return [h, m, sec].map(n => String(n).padStart(2, '0')).join(':');
    },
    hmsToSec(str) {
      const p = String(str || '').split(':').map(n => parseInt(n, 10) || 0);
      while (p.length < 3) p.unshift(0);
      return p[0] * 3600 + p[1] * 60 + p[2];
    },

    deviceName(id) {
      const d = this.devices.find(x => x.id === id);
      return d ? d.alias : '(device missing)';
    },
    sensorLabel(id) {
      const s = this.sensors.find(x => x.id === id);
      return s ? s.label : id;
    },
    /** Why a value can't be picked: its feature (#471), or an accessory the schedule's
     *  gateway doesn't have (#698). Under All gateways only when no gateway has it. */
    sensorInactive(x) {
      if (x.inactive) return x.inactive;
      if (this.form && this.form.gateway_scope !== 'all' && x.inactive_gw)
        return x.inactive_gw[this.form.gateway_id] || '';
      return '';
    },
    /** The value picker's rows (conditions and {x}), in group order, with where each comes
     *  from: the bridge, or an HA instance (its domain and state for the kind chips). */
    get valuePickRows() {
      const groups = this.sensorGroups, states = this.haStates;
      if (valueRowsMemo && valueRowsMemo.src === this.sensors && valueRowsMemo.states === states) return valueRowsMemo.rows;
      const rows = [];
      for (const g of groups) {
        for (const x of g.sensors) {
          const ha = String(x.id || '').startsWith('ha:');
          const eid = ha ? x.id.split(':').slice(2).join(':') : '';
          rows.push({ ...x, group: g.name, source: ha ? 'ha' : 'bridge',
                      instance: ha ? g.name : '',
                      domain: ha ? (x.domain || eid.split('.')[0]) : '',
                      state: ha ? states[(x.instance_id || '') + ':' + eid] : undefined });
        }
      }
      valueRowsMemo = { src: this.sensors, states, rows };
      return rows;
    },
    /** Current values for a condition picker: read once, again when a minute old. */
    loadPickLive() {
      if (this.varPick.at && Date.now() - this.varPick.at < 60000) return;
      this.loadVarLive();
    },

    /** Sensors grouped for the <optgroup> picker: Gateway, then each HA instance —
     *  the "HA Live: …" grouping the Modbus Bridge shows. */
    get sensorGroups() {
      const groups = {};
      for (const s of this.sensors) {
        const g = s.group || 'Gateway';
        (groups[g] = groups[g] || []).push(s);
      }
      // Gateway first, HA instances after, alphabetical.
      const order = Object.keys(groups).sort((a, b) =>
        (a === 'Gateway' ? -1 : b === 'Gateway' ? 1 : a.localeCompare(b)));
      return order.map(name => ({ name, sensors: groups[name] }));
    },

    // ── Variable picker (#462) ────────────────────────────────────────────────
    /** Remember where the caret was when a field loses focus, so the picker inserts there. */
    noteCaret(el) {
      el._varCaret = [el.selectionStart, el.selectionEnd];
    },
    openVarPicker(btn) {
      varTarget = btn.closest('[data-var-field]').querySelector('[data-var-target]');
      this.varPick.q = '';
      this.varPick.open = true;
      this.loadVarLive();
      // The search box is the picker's own; it takes focus on wider screens (value_picker.js).
    },
    closeVarPicker() {
      this.varPick.open = false;
      this.varPick.q = '';
      const el = varTarget;
      if (el) this.$nextTick(() => el.focus());
    },
    /** Insert %id% at the remembered caret (the end if the field was never focused), tell
     *  x-model, then put focus back with the caret after the inserted text. */
    insertVar(id) {
      const el = varTarget;
      this.varPick.open = false;
      this.varPick.q = '';
      if (!el) return;
      const tok = '%' + id + '%';
      const v = el.value || '';
      const [s, e] = el._varCaret || [v.length, v.length];
      el.value = v.slice(0, s) + tok + v.slice(e);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
      const pos = s + tok.length;
      el._varCaret = [pos, pos];
      this.$nextTick(() => { el.focus(); el.setSelectionRange(pos, pos); });
    },
    /** Live values for the picker rows, from the editor's own Test endpoint: one leaf per
     *  sensor, read back from the trace. None when there is no gateway to read. */
    async loadVarLive() {
      this.varPick.liveMsg = '';
      this.varPick.at = Date.now();
      try {
        const conditions = this.sensors.map((x, i) => ({ sensor: x.id, op: '==', value: null, cid: 'var' + i }));
        const r = await fetch('api/schedules/evaluate' + this._formGwQuery(), {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ match: 'any', conditions }),
        });
        const out = await r.json();
        if (!r.ok) throw new Error(out.detail || r.statusText);
        const live = {};
        for (const row of out.per_condition || []) live[row.sensor] = row.live_value;
        this.varPick.live = live;
        this.varPick.liveOk = true;
      } catch (e) {
        this.varPick.liveOk = false;
        this.varPick.liveMsg = `Live values unavailable: ${e.message}`;
      }
    },
    /** A live number as a message prints it without a format (scheduler.format_value):
     *  % and W 0 decimals, kW and kWh 1; other numbers up to 3. Conditions use the raw value. */
    fmtLive(id, v) {
      if (typeof v !== 'number') return String(v);
      const n = String(id || '').startsWith('ha:') ? null
        : /_(pct|w)$/.test(id) ? 0 : /_(kw|kwh)$/.test(id) ? 1 : null;
      if (n === null) return Number.isInteger(v) ? String(v) : String(+v.toFixed(3));
      const out = v.toFixed(n);
      return Number(out) === 0 ? (0).toFixed(n) : out;
    },
  }));
});
