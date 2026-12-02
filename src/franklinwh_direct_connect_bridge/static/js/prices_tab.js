/**
 * Prices tab (#893): the prices now (billing plan, FranklinWH TOU rates or Dynamic tariff source, #916), Today and Tomorrow cards and a
 * 48-hour chart laid out as the Solar Forecast card (owner 2026-12-02): buy and feed-in
 * steps, a Now line, renewables on a % axis, the solar forecast underneath. Before now the
 * lines are the prices the bridge recorded (#910); after it, the source's forecast.
 * Data from GET /api/prices/days and GET /api/solar/forecast.
 */
const PRICES_W = 1000, PRICES_H = 300;
function pricesTab() {
  return {
    d: null, solar: null, loading: false, error: '', _t: null, tip: null,
    showRenewables: (() => { try { return localStorage.getItem('fwh-prices-renewables') !== '0'; } catch (e) { return true; } })(),
    showSolar: (() => { try { return localStorage.getItem('fwh-prices-solar') !== '0'; } catch (e) { return true; } })(),

    async init() {
      this.$watch('$store.app.activeTab', t => { if (t === 'prices') this.load(); });
      this.$watch('$store.app.selectedGateway', () => { if (this.$store.app.activeTab === 'prices') this.load(); });
      if (this.$store.app.activeTab === 'prices') await this.load();
      // Amber's prices change every 5 minutes; refresh while the tab is open.
      this._t = setInterval(() => { if (this.$store.app.activeTab === 'prices') this.load(); }, 5 * 60 * 1000);
    },
    destroy() { clearInterval(this._t); },
    async load() {
      this.loading = true; this.error = '';
      try {
        const r = await fetch('api/prices/days' + this.$store.app.gwQuery('?'));
        if (!r.ok) throw new Error('HTTP ' + r.status);
        this.d = await r.json();
      } catch (e) { this.error = e.message; }
      finally { this.loading = false; }
      if (this.$store.app.solarInstalled === false) { this.solar = null; return; }
      try {
        const r = await fetch('api/solar/forecast' + this.$store.app.gwQuery('?'));
        this.solar = r.ok ? await r.json() : null;
      } catch (e) { this.solar = null; }
    },
    toggleRenewables() { this.showRenewables = !this.showRenewables; try { localStorage.setItem('fwh-prices-renewables', this.showRenewables ? '1' : '0'); } catch (e) { /**/ } },
    toggleSolar() { this.showSolar = !this.showSolar; try { localStorage.setItem('fwh-prices-solar', this.showSolar ? '1' : '0'); } catch (e) { /**/ } },
    // Where the prices come from (#916): the billing plan, else the FranklinWH TOU rates,
    // else the Dynamic tariff source. Change source opens where that one is set.
    get basis() { return (this.d && this.d.basis) || null; },
    get basisLabel() {
      return ({ billing: 'Your billing plan (Billing & Utilities)', fwh_tou: 'FranklinWH TOU schedule',
                dynamic: 'Dynamic tariff source' })[this.basis] || 'No prices set up';
    },
    get fromRates() { return this.basis === 'billing' || this.basis === 'fwh_tou'; },
    openDynamic() {
      this.$store.app.setActiveTab('energy_costs');
      const sub = this.basis === 'dynamic' ? 'dynamic' : 'plans';
      setTimeout(() => window.dispatchEvent(new CustomEvent('fwh-open-billing', { detail: { sub } })), 50);
    },

    get names() { return (this.d && this.d.names) || { buy: 'Buy', sell: 'Sell' }; },
    get now() { return (this.d && this.d.now) || {}; },
    get today() { return ((this.d && this.d.days) || [])[0] || null; },
    get tomorrow() { return ((this.d && this.d.days) || [])[1] || null; },
    // In the meter's zone (the server's days are its midnights).
    _tz() { return (this.d && this.d.timezone) || undefined; },
    hhmm(ts) {
      if (ts == null) return '–';
      try { return new Date(ts * 1000).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', hour12: false, timeZone: this._tz() }); }
      catch (e) { return new Date(ts * 1000).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', hour12: false }); }
    },
    dayLabel(day) {
      if (!day) return '';
      try { return new Date(day.start * 1000).toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short', timeZone: this._tz() }); }
      catch (e) { return day.date; }
    },
    c(v) { return v == null ? '–' : Number(v).toFixed(1); },
    dur(s) {
      const m = Math.round((s || 0) / 60), h = Math.floor(m / 60);
      return h ? h + ' h' + (m % 60 ? ' ' + (m % 60) + ' min' : '') : m + ' min';
    },
    descriptor(v) { return v ? this.$store.app.sentence(String(v).replace(/_/g, ' ')) : ''; },

    // ── the chart: x over the two days, y in c/kWh; the SVG is PRICES_W × PRICES_H ──────
    get t0() { return this.today ? this.today.start : 0; },
    get t2() { return this.tomorrow ? this.tomorrow.end : 1; },
    x(t) { return Math.max(0, Math.min(PRICES_W, (t - this.t0) / (this.t2 - this.t0) * PRICES_W)); },
    get range() {
      const v = [];
      for (const i of (this.d && this.d.intervals) || []) v.push(i.buy, i.sell, i.lo, i.hi);
      for (const i of (this.d && this.d.actual) || []) v.push(i.buy, i.sell);
      v.push(this.now.buy_c_kwh, this.now.sell_c_kwh);
      const n = v.filter(x => x != null && isFinite(x));
      if (!n.length) return { lo: 0, hi: 10 };
      const lo = Math.min(0, ...n), hi = Math.max(1, ...n);
      return { lo: lo < 0 ? Math.floor(lo / 10) * 10 : 0, hi: Math.ceil(hi / 10) * 10 };
    },
    y(c) { const r = this.range; return PRICES_H - (c - r.lo) / (r.hi - r.lo) * PRICES_H; },
    // Recorded, then the forecast: one step line per side.
    _segs(side) {
      const a = ((this.d && this.d.actual) || []).map(i => ({ start: i.start, end: i.end, v: i[side] }));
      const f = ((this.d && this.d.intervals) || []).map(i => ({ start: i.start, end: i.end, v: i[side] }));
      return a.concat(f).filter(s => s.v != null && s.end > s.start);
    },
    stepPath(side) {
      let p = '', prevEnd = null;
      for (const s of this._segs(side)) {
        const x0 = this.x(s.start).toFixed(1), x1 = this.x(s.end).toFixed(1), y = this.y(s.v).toFixed(1);
        p += (prevEnd === s.start ? ` V${y} H${x1}` : ` M${x0} ${y} H${x1}`);
        prevEnd = s.end;
      }
      return p.trim();
    },
    get band() {
      return ((this.d && this.d.intervals) || []).filter(i => i.lo != null && i.hi != null).map(i => ({
        x: this.x(i.start), w: Math.max(0.5, this.x(i.end) - this.x(i.start)),
        y: this.y(i.hi), h: Math.max(0.5, this.y(i.lo) - this.y(i.hi)) }));
    },
    rectsPath(rects) {
      return rects.map(r => `M${r.x.toFixed(1)} ${r.y.toFixed(1)}h${r.w.toFixed(1)}v${r.h.toFixed(1)}h${(-r.w).toFixed(1)}Z`).join('');
    },
    get renewablesPoints() {
      return ((this.d && this.d.intervals) || []).filter(i => i.renewables != null)
        .map(i => this.x((i.start + i.end) / 2).toFixed(1) + ',' + (PRICES_H - i.renewables / 100 * PRICES_H).toFixed(1)).join(' ');
    },
    get hasRenewables() { return !!this.renewablesPoints; },
    // The solar forecast's hourly kW (PV-location local times, aligned by its UTC offset).
    get solarBars() {
      const h = (this.solar && this.solar.configured && this.solar.hourly) || [];
      const off = (this.solar && this.solar.utc_offset_seconds) || 0;
      const max = Math.max(0.05, ...h.map(b => b.kw || 0));
      return h.map(b => {
        const t = Date.parse(b.time.slice(0, 16) + 'Z') / 1000 - off;
        return { t, kw: b.kw, x: this.x(t), w: Math.max(0, this.x(t + 3600) - this.x(t)), h: (b.kw || 0) / max * PRICES_H * 0.4 };
      }).filter(b => b.w > 0 && b.kw > 0);
    },
    get zeroY() { return this.range.lo < 0 ? this.y(0) : null; },
    get nowPct() { return this.d ? this.x(Date.now() / 1000) / PRICES_W * 100 : null; },
    get splitPct() { return this.tomorrow ? this.x(this.tomorrow.start) / PRICES_W * 100 : null; },
    get ticks() {
      const out = [];
      for (let k = 0; k < 8; k++) out.push({ pct: k / 8 * 100, label: ['12AM', '6AM', '12PM', '6PM'][k % 4] });
      return out;
    },
    hover(ev) {
      const r = ev.currentTarget.getBoundingClientRect();
      const frac = Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width));
      const t = this.t0 + frac * (this.t2 - this.t0);
      const at = list => (list || []).find(i => i.start <= t && t < i.end) || null;
      const iv = at(this.d && this.d.actual) || at(this.d && this.d.intervals);
      const sb = this.solarBars.find(b => b.t <= t && t < b.t + 3600);
      this.tip = { time: this.hhmm(t), x: frac * 100, buy: iv && iv.buy, sell: iv && iv.sell,
                   recorded: !!at(this.d && this.d.actual), renewables: iv && iv.renewables,
                   solar: sb ? sb.kw : null };
    },
    lastChanged(v) {
      if (!v) return '';
      const s = Math.max(0, Math.round((Date.now() - Date.parse(v)) / 1000));
      return s < 60 ? s + ' s ago' : s < 3600 ? Math.round(s / 60) + ' min ago' : Math.round(s / 3600) + ' h ago';
    },
  };
}
