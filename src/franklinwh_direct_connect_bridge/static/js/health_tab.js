/**
 * Health tab — firmware detail.
 *
 * Health is the firmware DETAIL page: it already spelled the tags out in plain
 * words while the Device tab showed raw four-letter codes, so the full data was
 * moved here rather than the reader being sent to the worse of the two.
 *
 * Loaded on demand: /api/firmware/all opens an aGate session and reads 1833 per
 * battery, so it is not something to poll.
 */
/** Plain-word labels. Raw tags stay visible so a value can still be matched back to
 *  the protocol field it came from. */
const FW_LABELS = {
  protocolVer: 'Protocol version', IBG_VER: 'Gateway firmware',
  APP_VER: 'Local service', AWS_VER: 'Cloud (IoT) service',
  SL_VER: 'SL_VER (undecoded)', METER_VER: 'Meter firmware',
  FPGA_VER: 'FPGA', DCDC_VER: 'DC-DC converter', INV_VER: 'Inverter',
  BMS_VER: 'BMS', BL_VER: 'Bootloader', TH_VER: 'Thermal board',
  SyHdVersion: 'Hardware model id', IBG_SN: 'Gateway serial',
  FHP_SN: 'aPower serial', BMS_SN: 'BMS serial', PE_SN: 'Power-electronics serial',
  fhp_sn: 'aPower serial', ibg_sn: 'Gateway serial', bms_sn: 'BMS serial',
  pe_sn: 'Power-electronics serial', ibg_ver: 'Gateway firmware',
  ibg_iot: 'Cloud (IoT) service', ibg_local: 'Local service',
  bms_ver: 'BMS', pe_ver: 'Power electronics',
};

/**
 * The firmware tree (#931): aGate ▸ aPower 1…n. Pure, so it can be checked on its own.
 *
 * What belongs to which aPower (the DC API library, 2026-12-02): the login manifest's
 * scalars are the aGate's. Some of its fields are lists, but nothing establishes that
 * entry i is aPower i (only one-aPower sites have been measured), so they stay with the
 * aGate as "reported lists". Per-aPower data comes only from 1833, keyed by device id.
 */
window.FWHFirmware = {
  label(key) { return FW_LABELS[key] || key; },

  treeOf(fw) {
    const g = (fw && fw.gateway) || {};
    const row = (k, v) => ({ key: k, label: this.label(k), value: v });
    const keys = Object.keys(g);
    const scalar = keys.filter(k => !Array.isArray(g[k]));
    return {
      agate: scalar.filter(k => !k.endsWith('_SN')).map(k => row(k, g[k])),
      serials: scalar.filter(k => k.endsWith('_SN')).map(k => row(k, g[k])),
      lists: keys.filter(k => Array.isArray(g[k])).map(k => row(k, g[k])),
      units: ((fw && fw.devices) || []).map(dev => ({
        id: dev.id, error: dev.error || '',
        rows: Object.keys(dev).filter(k => !['id', 'opt', 'result', 'reason', 'error'].includes(k))
                              .map(k => row(k, dev[k])),
      })),
    };
  },

  /** Every value in the tree, one row each: device, field, value, api_name. */
  exportRows(fw) {
    const t = this.treeOf(fw);
    const out = [];
    t.agate.concat(t.serials).forEach(r => out.push({ device: 'aGate', field: r.label, value: r.value, api_name: r.key }));
    t.lists.forEach(r => r.value.forEach((v, i) =>
      out.push({ device: 'aGate (reported list)', field: r.label, value: v, api_name: `${r.key}[${i + 1}]` })));
    t.units.forEach(u => {
      if (u.error) out.push({ device: `aPower ${u.id}`, field: 'error', value: u.error, api_name: '' });
      u.rows.forEach(r => out.push({ device: `aPower ${u.id}`, field: r.label, value: r.value, api_name: r.key }));
    });
    return out;
  },

  toCsv(rows) {
    const cell = v => { const s = v == null ? '' : String(v);
                        return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
    const cols = ['device', 'field', 'value', 'api_name'];
    return [cols.join(',')].concat(rows.map(r => cols.map(c => cell(r[c])).join(','))).join('\n') + '\n';
  },
};

document.addEventListener('alpine:init', () => {
  Alpine.data('healthTab', () => ({
    fw: null,
    loading: false,
    error: '',
    //: Sub-tab (#931, #1112): 'overview' (the daily summary and the connection), 'reports'
    //  (daily and weekly), 'connection' (connection, link & load, connections to the aGate)
    //  or 'firmware' (the tree, Advanced tools only). Remembered in this browser.
    sub: (function () { try { return localStorage.getItem('fwh-health-sub') || 'overview'; } catch (e) { return 'overview'; } })(),
    //: Which tree nodes are open: 'agate', 'lists', 'u<id>'.
    open: { agate: true },

    //: What is shown: the sub-tab; Firmware falls back to Overview without Advanced tools (#931).
    get view() {
      const v = ['overview', 'reports', 'connection', 'firmware'].includes(this.sub) ? this.sub : 'overview';
      return v === 'firmware' && !this.$store.app.advancedTools ? 'overview' : v;
    },
    setSub(v) {
      this.sub = v || 'overview';
      try { localStorage.setItem('fwh-health-sub', this.sub); } catch (e) { /* private mode */ }
    },

    init() {
      // #1112: the sidebar's Health entries open a sub-tab; the store knows which is shown.
      window.addEventListener('fwh-open-health', (e) => this.setSub(e.detail && e.detail.view));
      this.$store.app.healthView = this.view;
      this.$watch('view', (v) => { this.$store.app.healthView = v; });
      // The firmware read opens an aGate session, so it runs only when Firmware is shown.
      const shown = () => this.$store.app.activeTab === 'health' && this.view === 'firmware';
      this.$watch('view', (v) => { if (v === 'firmware' && !this.fw && shown()) this.load(); });
      this.$watch('$store.app.activeTab', () => { if (shown() && !this.fw) this.load(); });
      clearOnGatewaySwitch(this, 'health', () => { this.fw = null; });
    },

    async load() {
      if (this.view !== 'firmware') return;           // hidden: no aGate session for it
      this.loading = true; this.error = '';
      const gwq = this.$store.app.gwQuery();
      try {
        const r = await fetch('api/firmware/all' + gwq);
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
        const d = await r.json();
        if (gwq === this.$store.app.gwQuery()) this.fw = d;
      } catch (e) { this.error = e.message; }
      finally { this.loading = false; }
    },

    LABELS: FW_LABELS,

    label(key) { return FWHFirmware.label(key); },

    /** An array field carries one entry per aPower; show it as such. */
    value(v) { return Array.isArray(v) ? v.join(', ') : (v ?? '—'); },

    get gatewayRows() {
      const g = (this.fw && this.fw.gateway) || {};
      return Object.keys(g).filter(k => !k.endsWith('_SN')).map(k => [k, g[k]]);
    },
    get serialRows() {
      const g = (this.fw && this.fw.gateway) || {};
      return Object.keys(g).filter(k => k.endsWith('_SN')).map(k => [k, g[k]]);
    },
    get batteries() { return (this.fw && this.fw.devices) || []; },

    get tree() { return FWHFirmware.treeOf(this.fw); },
    /** One aPower opens on its own; with several, each starts closed (#931). */
    isOpen(node) {
      if (node in this.open) return this.open[node];
      return node.startsWith('u') && this.tree.units.length === 1;
    },
    toggle(node) { this.open = { ...this.open, [node]: !this.isOpen(node) }; },
    /** A closed aPower's one-line summary: its firmware versions. */
    unitSummary(u) {
      if (u.error) return u.error;
      return u.rows.filter(r => /_ver$/i.test(r.key) && r.value).map(r => `${r.label} ${r.value}`).join(' · ');
    },

    exportFw(fmt) {
      if (!this.fw) return;
      const rows = FWHFirmware.exportRows(this.fw);
      const body = fmt === 'json' ? JSON.stringify(rows, null, 2) : FWHFirmware.toCsv(rows);
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([body], { type: (fmt === 'json' ? 'application/json' : 'text/csv') + ';charset=utf-8' }));
      a.download = `fwh-firmware.${fmt}`; document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    },

    deviceRows(dev) {
      return Object.keys(dev)
        .filter(k => !['id', 'opt', 'result', 'reason', 'error'].includes(k))
        .map(k => [k, dev[k]]);
    },
  }));

  // The daily bridge-health report and the weekly battery report (owner 2026-11-15).
  // Bridge-wide: no gateway. ``kind`` is 'daily' or 'weekly'.
  Alpine.data('healthReport', (kind = 'daily') => ({
    kind, cur: null, past: [], tl: [], on: true, busy: false, err: '',

    init() {
      this.$watch('$store.app.activeTab', (t) => { if (t === 'health') this.load(); });
      if (this.$store.app.activeTab === 'health') this.load();
    },

    get r() { return (this.cur && this.cur.report) || {}; },

    async load(id) {
      this.err = '';
      try {
        const q = id ? `?id=${encodeURIComponent(id)}` : `?kind=${this.kind}`;
        const d = await (await fetch('api/health/report' + q)).json();
        this.cur = d.report; this.on = d[this.kind];
        this.past = (await (await fetch(`api/health/reports?kind=${this.kind}`)).json()).reports || [];
        this.tl = (await (await fetch(`api/health/timeline?kind=${this.kind}`)).json()).timeline || [];
      } catch (e) { this.err = String(e); }
    },

    // The timeline (#968): a cell a day (daily) or a week (weekly) in the report's colour.
    cellColor(level) {
      return level === 'red' ? 'var(--danger, #dc2626)' : level === 'amber' ? 'var(--warn, #f59e0b)'
        : level === 'green' ? 'var(--ok, #10b981)' : 'var(--border)';
    },
    cellTitle(c) {
      if (this.kind === 'weekly') {
        const n = c.counts || {};
        return `Week of ${c.period}: ` + (c.days ? `${n.green} green, ${n.amber} amber, ${n.red} red of ${c.days} days` : 'no daily reports');
      }
      return `${c.period}: ` + (c.level ? `${this.$store.app.sentence(c.level)} · ${c.headline}` : 'no report');
    },
    openCell(c) { if (c.id) this.open(c.id); },

    // A failing check that is likely the network (#968): go to that gateway's Network tab.
    openNetwork(gw) {
      const app = this.$store.app;
      if (gw && app.selectedGateway !== gw) app.selectGateway(gw);
      app.setActiveTab('network');
    },

    open(id) { this.load(id); },

    async runNow() {
      this.busy = true; this.err = '';
      try {
        const r = await fetch(`api/health/report/run?kind=${this.kind}`, { method: 'POST' });
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
        await this.load((await r.json()).id);
      } catch (e) { this.err = e.message; }
      finally { this.busy = false; }
    },

    async setOn(on) {
      this.err = '';
      try {
        const r = await fetch('api/health/report/settings', {
          method: 'PUT', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ [this.kind]: on }) });
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
        this.on = (await r.json())[this.kind];
      } catch (e) { this.err = e.message; }
    },

    num(v, unit = '') { return v == null ? '–' : `${Math.round(v * 100) / 100}${unit}`; },
    chipClass(level) { return level === 'red' ? 'error' : level === 'amber' ? 'warn' : 'ok'; },
    when(ts) { return ts ? new Date(ts * 1000).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : ''; },
    size(b) { return b == null ? '–' : b < 1048576 ? `${(b / 1024).toFixed(0)} KB` : `${(b / 1048576).toFixed(1)} MB`; },
  }));
});
