/**
 * Solar tab — everything solar in one place.
 *
 * Exists because the firmware's naming defeats the generic Live Points view:
 * installPV1port vs PV1RatedPower, solarRelayStat (unindexed) vs loadRelay1Stat,
 * loadSolar1RatedPower vs a bare mainsSolarRatedPower. Grouping is the feature.
 */
document.addEventListener('alpine:init', () => {
  Alpine.data('solarTab', () => ({
    ...window.liveCapMixin('solar'),
    data: null, raw: null, loading: false, error: '', showRaw: false,
    auto: false, intervalS: 10, _timer: null,
    // Sub-tab (#967): overview | inputs | relays, remembered in this browser.
    view: (function () { try { const v = localStorage.getItem('fwh-solar-view'); return ['overview', 'inputs', 'relays'].includes(v) ? v : 'overview'; } catch (e) { return 'overview'; } })(),
    // What the solar sent to the grid is worth (#967), from /api/solar/export-value.
    exportValue: null,

    setView(v) {
      this.view = ['overview', 'inputs', 'relays'].includes(v) ? v : 'overview';
      try { localStorage.setItem('fwh-solar-view', this.view); } catch (e) { /* private mode */ }
    },

    init() {
      // The sidebar's Solar children open a sub-tab, and mark the open one (#967).
      this.$store.app.solarView = this.view;
      this.$watch('view', (v) => { this.$store.app.solarView = v; });
      window.addEventListener('fwh-open-solar', (e) => this.setView(e.detail && e.detail.view));
      this.$watch('$store.app.activeTab', (t) => {
        if (t === 'solar' && !this.data) this.load();
        if (t !== 'solar') this.stopAuto();
      });
      if (this.$store.app.activeTab === 'solar') this.load();
      clearOnGatewaySwitch(this, 'solar', () => { this.data = this.raw = null; });
    },

    async load() {
      this.loading = true; this.error = '';
      const gwq = this.$store.app.gwQuery();
      try {
        const r = await fetch('api/solar' + gwq);
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
        const d = await r.json();
        if (gwq === this.$store.app.gwQuery()) this.data = d;
      } catch (e) { this.error = e.message; this.data = null; }
      finally { this.loading = false; }
      this.loadExportValue();
    },

    // #967: shown only when exporting is allowed (the export limit isn't 0; a limit the
    // gateway doesn't report doesn't hide it) and an export
    // price is known (the Prices tab's source: billing plan, FranklinWH TOU, Dynamic).
    async loadExportValue() {
      const gwq = this.$store.app.gwQuery();
      try {
        const d = await (await fetch('api/solar/export-value' + gwq)).json();
        if (gwq !== this.$store.app.gwQuery()) return;
        this.exportValue = d;
      } catch (e) { this.exportValue = null; }
      this.$store.app.solarExport = this.exportShown ? this.exportValue : null;
    },
    get exportPermitted() {
      const x = this.data && this.data.export;
      return !!x && !(x.feed_max_w === 0 && !x.unlimited);
    },
    get exportShown() { return this.exportPermitted && !!(this.exportValue && this.exportValue.priced); },
    get exportBasisLabel() {
      return { billing: 'your billing plan', fwh_tou: 'the FranklinWH TOU schedule',
               dynamic: 'the Dynamic tariff source' }[this.exportValue && this.exportValue.basis] || '';
    },
    get exportNow() {
      const h = (this.exportValue && this.exportValue.hours) || [], t = Date.now() / 1000;
      const x = h.find(v => v.start <= t && t < v.end);
      return x ? x.sell_c_kwh : null;
    },
    fmtMoney(c) { return (c === null || c === undefined) ? '—' : (Math.abs(c) >= 100 ? '$' + (c / 100).toFixed(2) : c.toFixed(1) + ' c'); },

    async loadRaw() {
      this.showRaw = !this.showRaw;
      if (this.showRaw && !this.raw) {
        try { this.raw = await (await fetch('api/solar/raw' + this.$store.app.gwQuery())).json(); }
        catch (e) { this.error = e.message; }
      }
    },
    get rawJson() { return JSON.stringify(this.raw, null, 2); },

    toggleAuto() {
      this.auto = !this.auto;
      if (this.auto) { this._capStart(); this._timer = setInterval(() => this._tick(), this.intervalS * 1000); }
      else this.stopAuto();
    },
    // Auto-pause once the live session runs past the user's cap (Settings → Real-time limits).
    _tick() {
      if (this._capExpired()) { this._capTrip(); this.stopAuto(); return; }
      this.load();
    },
    _capRestart() { this.auto = true; this._timer = setInterval(() => this._tick(), this.intervalS * 1000); this.load(); },
    stopAuto() { clearInterval(this._timer); this._timer = null; this.auto = false; },

    fmtW(v)  { return (v === null || v === undefined) ? '—' : `${Math.round(v)} W`; },
    fmtKw(v) { return (v === null || v === undefined) ? '—' : `${v} kW`; },
    io(arr)  { return Array.isArray(arr) ? arr : null; },
  }));
});
