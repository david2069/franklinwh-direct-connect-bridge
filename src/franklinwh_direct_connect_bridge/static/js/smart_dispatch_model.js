/**
 * Smart Dispatch → Next 48 h (#1039 phase 1): the next 48 hours from now, hour by hour, from
 * GET /api/smart-dispatch/model (hems.model). Read-only: it changes nothing. The chart is laid
 * out as the Prices tab's (an SVG 1000 × 300, a Now line, a % axis on the right): solar as
 * bars, home load, battery (+ charge / − discharge) and grid (+ import / − export) as steps,
 * SoC dashed on the right axis.
 */
const MODEL_W = 1000, MODEL_H = 300;
function sdModel() {
  return {
    m: null, loading: false, error: '', tip: null, _loaded: false,

    init() {
      const want = () => this.$store.app.activeTab === 'smart_dispatch' && this.$store.app.smartDispatchView === 'model';
      const go = () => { if (want() && !this._loaded) this.load(); };
      this.$watch('$store.app.activeTab', go);
      this.$watch('$store.app.smartDispatchView', go);
      this.$watch('$store.app.selectedGateway', () => { this.m = null; this._loaded = false; go(); });
      go();
    },

    async load() {
      this._loaded = true; this.loading = true; this.error = '';
      const gwq = this.$store.app.gwQuery('?');
      try {
        const r = await fetch('api/smart-dispatch/model' + gwq);
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || ('HTTP ' + r.status));
        const d = await r.json();
        if (gwq === this.$store.app.gwQuery('?')) this.m = d;
      } catch (e) { this.error = e.message; }
      finally { this.loading = false; }
    },

    get hours() { return (this.m && this.m.hours) || []; },
    get totals() { return (this.m && this.m.totals) || null; },
    _tz() { return (this.m && this.m.timezone) || undefined; },
    hhmm(ts) {
      try { return new Date(ts * 1000).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', hour12: false, timeZone: this._tz() }); }
      catch (e) { return new Date(ts * 1000).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', hour12: false }); }
    },
    dayTime(ts) {
      try { return new Date(ts * 1000).toLocaleString(undefined, { weekday: 'short', hour: '2-digit', minute: '2-digit', hour12: false, timeZone: this._tz() }); }
      catch (e) { return this.hhmm(ts); }
    },
    kw(v) { return v == null ? '–' : Number(v).toFixed(2) + ' kW'; },
    kwh(v) { return v == null ? '–' : Number(v).toFixed(1) + ' kWh'; },
    pct(v) { return v == null ? '–' : Math.round(v) + '%'; },
    money(v) {
      if (v == null) return '–';
      const cur = this.m && this.m.currency;
      return (v < 0 ? '−' : '') + Math.abs(v).toFixed(2) + (cur ? ' ' + cur : '');
    },
    grid(h) { return h.grid_import_kw - h.grid_export_kw; },

    // ── the chart: x over the 48 hours, y in kW; SoC on the right (0–100 %) ──────────────
    get t0() { return this.hours.length ? this.hours[0].start : 0; },
    get t1() { const h = this.hours[this.hours.length - 1]; return h ? h.start + h.duration_s : 1; },
    x(t) { return Math.max(0, Math.min(MODEL_W, (t - this.t0) / (this.t1 - this.t0) * MODEL_W)); },
    get range() {
      const v = [];
      for (const h of this.hours) v.push(h.solar_kw, h.load_kw, h.battery_kw, this.grid(h));
      const n = v.filter(x => x != null && isFinite(x));
      if (!n.length) return { lo: 0, hi: 1 };
      return { lo: Math.floor(Math.min(0, ...n)), hi: Math.ceil(Math.max(1, ...n)) };
    },
    y(kw) { const r = this.range; return MODEL_H - (kw - r.lo) / (r.hi - r.lo) * MODEL_H; },
    get zeroY() { return this.range.lo < 0 ? this.y(0) : null; },
    stepPath(f) {
      let p = '', prevEnd = null;
      for (const h of this.hours) {
        const v = f(h);
        if (v == null) { prevEnd = null; continue; }
        const x0 = this.x(h.start).toFixed(1), x1 = this.x(h.start + h.duration_s).toFixed(1), y = this.y(v).toFixed(1);
        p += (prevEnd === h.start ? ` V${y} H${x1}` : ` M${x0} ${y} H${x1}`);
        prevEnd = h.start + h.duration_s;
      }
      return p.trim();
    },
    get solarPath() {
      const z = this.y(0);
      return this.hours.filter(h => h.solar_kw > 0).map(h => {
        const x = this.x(h.start) + 1, w = Math.max(0, this.x(h.start + h.duration_s) - this.x(h.start) - 2), top = this.y(h.solar_kw);
        return `M${x.toFixed(1)} ${top.toFixed(1)}h${w.toFixed(1)}V${z.toFixed(1)}h${(-w).toFixed(1)}Z`;
      }).join('');
    },
    get socPoints() {
      if (!this.hours.length || !this.totals) return '';
      const pts = [this.x(this.t0).toFixed(1) + ',' + (MODEL_H - this.totals.start_soc_pct / 100 * MODEL_H).toFixed(1)];
      for (const h of this.hours) pts.push(this.x(h.start + h.duration_s).toFixed(1) + ',' + (MODEL_H - h.soc_pct / 100 * MODEL_H).toFixed(1));
      return pts.join(' ');
    },
    get reserveY() { return this.m && this.m.reserve_pct != null ? MODEL_H - this.m.reserve_pct / 100 * MODEL_H : null; },
    // Local midnights, as the Prices chart's day split.
    get midnights() {
      const out = [];
      for (const h of this.hours) {
        if (h === this.hours[0]) continue;
        try {
          const hr = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', hour12: false, timeZone: this._tz() }).format(new Date(h.start * 1000));
          if (hr === '00' || hr === '24') out.push(this.x(h.start) / MODEL_W * 100);
        } catch (e) { /* no zone */ }
      }
      return out;
    },
    get ticks() {
      const out = [];
      for (let k = 0; k < 8; k++) out.push({ pct: k / 8 * 100, label: this.hhmm(this.t0 + k * 6 * 3600) });
      return out;
    },
    hover(ev) {
      const r = ev.currentTarget.getBoundingClientRect();
      const frac = Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width));
      const t = this.t0 + frac * (this.t1 - this.t0);
      const h = this.hours.find(x => x.start <= t && t < x.start + x.duration_s);
      this.tip = h ? { x: frac * 100, h } : null;
    },
  };
}
