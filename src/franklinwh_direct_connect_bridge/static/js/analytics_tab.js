/**
 * Analytics tab — power & state history from the bridge's SQLite store (/api/metrics).
 * The Cloud view's periods (one picker for both, owner 2026-11-09) stepped by site day,
 * week, month or year; multi-metric selection, line/area/bars, a stats strip, and CSV/JSON
 * export (via /api/admin/metrics/export). Chart.js is bundled globally.
 *
 * Time handling (#144, #145): every time on this tab is in the SELECTED gateway's site
 * zone ($store.app.siteTzOffsetMin, read from the aGate), falling back to the browser's
 * zone only when the gateway cannot say. The x axis is a real time axis (linear, in epoch
 * seconds), so spacing is proportional to time and a stretch with no samples shows as a
 * gap; lines are straight between samples, never smoothed.
 */

/** Tick steps the time axis may use, in seconds (all divide a day, or are whole days). */
const ANALYTICS_STEPS = [900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800, 604800];

/** The Cloud view's periods, used for Local too (the shared panel's own list once loaded). */
const ANALYTICS_PERIODS =
  [['day5', 'Day (5-min)'], ['dayhour', 'Day (hourly)'], ['week', 'Week'], ['month', 'Month'],
   ['year', 'Year'], ['lifetime', 'Lifetime'], ['custom', 'Custom']];

/** A custom From-To range (owner, 2026-11-10) draws as the period its length matches, the
 *  same slots as Cloud (franklinwh-ha-cloud-analytics fetch_range): 5-minute power to 2 days,
 *  hourly kWh to 31 days, daily to a year, monthly beyond. Epoch seconds. */
function analyticsRangeKind(start, end) {
  const span = end - start;
  if (span <= 2 * 86400) return 'day5';
  if (span <= 31 * 86400) return 'dayhour';
  if (span <= 366 * 86400) return 'month';
  return 'year';
}

/** The window a period covers on the site's calendar, as the Cloud view reads it: the day
 *  of `day` ('YYYY-MM-DD'), its Monday-to-Monday week, its month or its year; lifetime is
 *  the oldest stored sample to now. Epoch seconds, plus how finely to read it. */
function analyticsPeriodWindow(period, day, offMin, now, firstTs) {
  if (period === 'lifetime') return { start: Math.min(firstTs || now - 86400, now - 3600), end: now, points: 400 };
  let [y, mo, d] = day.split('-').map(Number);
  mo -= 1;
  if (period === 'week') d -= (new Date(Date.UTC(y, mo, d)).getUTCDay() + 6) % 7;
  if (period === 'month' || period === 'year') d = 1;
  if (period === 'year') mo = 0;
  const at = (yy, mm, dd) => Date.UTC(yy, mm, dd) / 1000 - offMin * 60;     // site midnight
  const start = at(y, mo, d);
  const end = period === 'year' ? at(y + 1, 0, 1) : period === 'month' ? at(y, mo + 1, 1)
    : at(y, mo, d + (period === 'week' ? 7 : 1));
  const read = period === 'day5' ? { bucket: 300 }
    : period === 'year' ? { points: 400 } : { bucket: 3600 };
  return Object.assign({ start, end }, read);
}

/** The same period one step earlier (dir -1) or later (+1), as a site day. */
function analyticsStepDay(period, day, dir) {
  const [y, mo, d] = day.split('-').map(Number);
  const t = period === 'year' ? Date.UTC(y + dir, 0, 1)
    : period === 'month' ? Date.UTC(y, mo - 1 + dir, 1)
    : Date.UTC(y, mo - 1, d + dir * (period === 'week' ? 7 : 1));
  return new Date(t).toISOString().slice(0, 10);
}

/** #853: the range of a measure, from its readings ``[{v, t}]`` (t: the reading's time or
 *  slot label): highest and lowest with the label of each, the median (one heavy day does not
 *  skew it) and the average. Null with fewer than two readings. */
function analyticsRange(pts) {
  const ok = (pts || []).filter(p => p && typeof p.v === 'number' && isFinite(p.v));
  if (ok.length < 2) return null;
  let high = ok[0], low = ok[0];
  for (const p of ok) { if (p.v > high.v) high = p; if (p.v < low.v) low = p; }
  const vs = ok.map(p => p.v).sort((a, b) => a - b), mid = vs.length >> 1;
  const median = vs.length % 2 ? vs[mid] : (vs[mid - 1] + vs[mid]) / 2;
  return { high: { v: high.v, t: high.t }, low: { v: low.v, t: low.t }, median,
           avg: vs.reduce((a, v) => a + v, 0) / vs.length, n: vs.length };
}

/** Where each kWh slot starts and ends: hours for Day (hourly), days for Week and Month,
 *  months for Year, years for Lifetime; epoch seconds on the site's calendar. */
function analyticsSlotEdges(period, win, offMin, now) {
  const at = (y, m, d, h) => Date.UTC(y, m, d, h || 0) / 1000 - offMin * 60;
  const f = new Date((win.start + offMin * 60) * 1000);
  const y = f.getUTCFullYear(), m = f.getUTCMonth(), d = f.getUTCDate(), h0 = f.getUTCHours();
  const out = [];
  if (period === 'lifetime') {
    for (let yy = y; !out.length || out[out.length - 1] <= now; yy++) out.push(at(yy, 0, 1));
    return out;
  }
  for (let i = 0; ; i++) {
    const t = period === 'dayhour' ? at(y, m, d, h0 + i) : period === 'year' ? at(y, m + i, 1) : at(y, m, d + i);
    out.push(t);
    if (t >= win.end) return out;
  }
}

/** The power/energy axis as the Cloud view draws it: zero always shown, four nice steps
 *  (1, 2, 5 × 10ⁿ) from min(0, data) to max(0, data), so both charts get the same scale. */
function analyticsYRange(values) {
  const nice = (x) => { const p = Math.pow(10, Math.floor(Math.log10(x))); const m = x / p;
    return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 5 ? 5 : 10) * p; };
  const v = values.filter(x => x != null && isFinite(x));
  let hi = Math.max(0, ...v), lo = Math.min(0, ...v);
  if (hi === lo) hi = lo + 1;
  const step = nice((hi - lo) / 4);
  return { min: Math.floor(lo / step) * step, max: Math.ceil(hi / step) * step, step };
}

/** How long a history is, as people say it: "1 year 23 days", "5 days", "today". */
function analyticsSpan(fromTs, toTs) {
  const days = Math.floor((toTs - fromTs) / 86400);
  if (days < 1) return 'today';
  const y = Math.floor(days / 365), d = days % 365;
  const years = y ? y + ' year' + (y === 1 ? '' : 's') : '', ds = d ? d + ' day' + (d === 1 ? '' : 's') : '';
  return [years, ds].filter(Boolean).join(' ');
}

/** A line's point radius: a value with no value either side (Lifetime's one year, a sample
 *  between gaps) has nothing to join, so it is drawn as a dot. */
function analyticsLonePoint(c) {
  const d = c.dataset.data, i = c.dataIndex, has = (j) => d[j] && d[j].y != null;
  return has(i) && !has(i - 1) && !has(i + 1) ? 3 : 0;
}

/** Cloud's series for the kWh periods; charge and export below zero. */
const ANALYTICS_ENERGY = [
  { key: 'home', label: 'Home load' },
  { key: 'solar', label: 'Solar' },
  { key: 'battery_discharge', label: 'Battery discharged' },
  { key: 'battery_charge', label: 'Battery charged', below: true },
  { key: 'grid_import', label: 'Grid imported' },
  { key: 'grid_export', label: 'Grid exported', below: true },
  { key: 'soc', label: 'SoC', pct: true },
];

/** One colour per series for Local and Cloud (owner, 2026-11-10): the defaults (Cloud's,
 * with SoC apart from the battery's greens) and presets for a dark or light background. */
const ANALYTICS_COLOURS = {
  defaults: { home: '#5b8def', solar: '#e8b100', battery_discharge: '#2fae6b', battery_charge: '#7fd1a3',
              grid_import: '#d1453b', grid_export: '#8a94a3', soc: '#d946ef', generator: '#9b6bd6' },
  dark: { home: '#60a5fa', solar: '#facc15', battery_discharge: '#22c55e', battery_charge: '#86efac',
          grid_import: '#f87171', grid_export: '#94a3b8', soc: '#e879f9', generator: '#c4b5fd' },
  light: { home: '#2563eb', solar: '#ca8a04', battery_discharge: '#15803d', battery_charge: '#4ade80',
           grid_import: '#dc2626', grid_export: '#64748b', soc: '#c026d3', generator: '#7c3aed' },
};
/** The colours dialog's palette (owner, 2026-11-10: the browser's own picker covered the
 *  dialog on iPadOS): bright and deep tones that read on dark and light backgrounds. */
const ANALYTICS_PALETTE = [
  '#ef4444', '#f97316', '#f59e0b', '#eab308', '#e8b100', '#84cc16', '#22c55e', '#2fae6b',
  '#10b981', '#7fd1a3', '#14b8a6', '#06b6d4', '#0ea5e9', '#3b82f6', '#5b8def', '#6366f1',
  '#8b5cf6', '#a855f7', '#d946ef', '#ec4899', '#f43f5e', '#d1453b', '#94a3b8', '#64748b',
];
/** The colours dialog's rows; Local's power series share Cloud's. */
const ANALYTICS_COLOUR_ROWS = [
  ['home', 'Home load'], ['solar', 'Solar'], ['battery_discharge', 'Battery discharged (Local: Battery)'],
  ['battery_charge', 'Battery charged'], ['grid_import', 'Grid imported'],
  ['grid_export', 'Grid exported (Local: Grid)'], ['soc', 'SoC'], ['generator', 'Generator'],
];
/** Cloud's detailed metrics (Details ▾): [key, label, the colour it takes until one is
 *  picked]. Each is sent as --ca-<key> (franklinwh-ha-cloud-analytics 0.1.25). */
const ANALYTICS_DETAIL_ROWS = [
  ['solar_to_home', 'Solar to home', 'solar'], ['solar_to_battery', 'Solar to battery', 'solar'],
  ['solar_to_grid', 'Solar to grid', 'solar'], ['grid_to_home', 'Grid to home', 'grid_import'],
  ['grid_to_battery', 'Grid to battery', 'grid_import'], ['battery_to_home', 'Battery to home', 'battery_discharge'],
  ['battery_to_grid', 'Battery to grid', 'battery_discharge'], ['generator_to_home', 'Generator to home', 'generator'],
  ['generator_to_battery', 'Generator to battery', 'generator'],
  ['home_from_solar', 'Home use supplied by solar', 'solar'], ['home_from_grid', 'Home use supplied by the grid', 'grid_import'],
  ['home_from_battery', 'Home use supplied by the battery', 'battery_discharge'],
  ['home_from_generator', 'Home use supplied by the generator', 'generator'],
  ['battery_from_solar', 'Battery charged from solar', 'solar'], ['battery_from_grid', 'Battery charged from the grid', 'grid_import'],
  ['battery_from_generator', 'Battery charged from the generator', 'generator'],
  ['grid_export_from_solar', 'Grid export that came from solar', 'solar'],
  ['grid_export_from_battery', 'Grid export that came from the battery', 'battery_discharge'],
  ['v2l', 'Vehicle-to-load (V2L) total', 'home'], ['v2l_to_home', 'V2L to home', 'home'], ['v2l_to_battery', 'V2L to battery', 'home'],
];
const ANALYTICS_COLOUR_OF = { load_w: 'home', solar_w: 'solar', battery_w: 'battery_discharge',
                              grid_w: 'grid_export', generator_w: 'generator' };
/** The shared panel's tokens for each colour. */
const ANALYTICS_CLOUD_VARS = {
  home: ['--ca-home'], solar: ['--ca-solar'], battery_discharge: ['--ca-battery', '--ca-battery_discharge'],
  battery_charge: ['--ca-battery_charge'], grid_import: ['--ca-grid_import'],
  grid_export: ['--ca-grid', '--ca-grid_export'], soc: ['--ca-soc'], generator: ['--ca-generator'],
};

function analyticsTab() {
  return {
    // the shared panel's periods, then Custom (a From-To range, the bridge's own picker)
    periods: ((window.FWHCloudAnalytics && FWHCloudAnalytics.PERIODS) || ANALYTICS_PERIODS)
      .filter(p => p[0] !== 'custom').concat([['custom', 'Custom']]),
    metricDefs: [
      { key: 'soc', label: 'SoC', pct: true },
      // Cloud's colours (colourOf), so a day looks the same from either source (owner, 2026-11-10)
      { key: 'grid_w', label: 'Grid' },
      { key: 'solar_w', label: 'Solar' },
      { key: 'battery_w', label: 'Battery' },
      { key: 'load_w', label: 'Home load' },
      { key: 'generator_w', label: 'Generator' },
    ],
    metrics: { soc: true, grid_w: true, solar_w: true, battery_w: true, load_w: true, generator_w: false,
               home: true, solar: true, battery_discharge: true, battery_charge: true, grid_import: true, grid_export: true },
    // the period, one for Local and Cloud, remembered in this browser
    period: (() => { try { const p = localStorage.getItem('fwh-analytics-period'); return ANALYTICS_PERIODS.some(x => x[0] === p) ? p : 'day5'; } catch (e) { return 'day5'; } })(),
    day: null,            // the site day the shown period holds ('YYYY-MM-DD'); null = today
    firstTs: null,        // the oldest stored sample for this gateway (epoch s)
    cloudData: null,      // the Cloud panel's last payload (onData), for the cards
    cloudSince: null,     // the day the aGate was activated on the cloud ('YYYY-MM-DD')
    capacityKwh: null,    // Settings → constants' battery capacity, for the cycles card
    // line | area | bars | flow, remembered in this browser like the Cloud view's style
    // unset: lines for Day (5-min), bars for the kWh periods, as the Cloud view does
    style: (() => { try { const t = localStorage.getItem('fwh-analytics-style'); return ['line', 'area', 'bars', 'flow'].includes(t) ? t : null; } catch (e) { return null; } })(),
    // Stacked bars (owner, 2026-11-10): sources above zero, uses below; Local and Cloud
    stacked: (() => { try { return localStorage.getItem('fwh-analytics-stacked') === '1'; } catch (e) { return false; } })(),
    // the styled date picker: open, and the day its calendar shows
    pickerOpen: false,
    pickerCursor: null,
    pickerFor: 'period',  // what the calendar picks: the period's day, or the range's From or To
    // Custom: From and To in site wall-clock ('YYYY-MM-DDTHH:MM', To not included), remembered
    range: (() => { try { const r = JSON.parse(localStorage.getItem('fwh-analytics-range') || 'null');
      return r && /^\d{4}-\d\d-\d\dT\d\d:\d\d$/.test(r.from) && /^\d{4}-\d\d-\d\dT\d\d:\d\d$/.test(r.to) ? r : null; } catch (e) { return null; } })(),
    draft: { date: null, h: '00', m: '00' },   // the From or To being picked
    rangeErr: '',
    // the series colours, remembered in this browser; the dialog that picks them
    colours: (() => {
      try { return Object.assign({}, ANALYTICS_COLOURS.defaults, JSON.parse(localStorage.getItem('fwh-analytics-colours') || '{}')); }
      catch (e) { return Object.assign({}, ANALYTICS_COLOURS.defaults); }
    })(),
    colourRows: ANALYTICS_COLOUR_ROWS,
    detailRows: ANALYTICS_DETAIL_ROWS,
    detailColoursOpen: false,
    coloursOpen: false,
    // Explain (#588): the dialog's state; its results stay in the dialog
    explainOpen: false, explainBusy: false, explainErr: '', explainData: null,
    explainObjs: [], explainChoices: [],
    // Range (#853): under the cards, and Explain's section open; each remembered per browser
    showRange: (() => { try { return localStorage.getItem('fwh-analytics-range') === '1'; } catch (e) { return false; } })(),
    rangeOpen: (() => { try { return localStorage.getItem('fwh-analytics-range-open') === '1'; } catch (e) { return false; } })(),
    colourPalette: ANALYTICS_PALETTE,
    colourEdit: null,     // the series whose palette is open in the dialog
    // Day views: the stretch shown (owner, 2026-11-10), 'HH:MM' each; null = the day's own edge
    dayFrom: null,
    dayTo: null,
    // Flow (#543): the period's arcs in kWh, where they came from, and what went wrong
    flow: null,
    flowNote: '',
    flowWarn: false,
    flowErr: '',
    series: [],
    bucketS: null,        // the server's bucket size for the loaded series (power only)
    coverage: null,       // kWh periods: the share of the period with samples
    win: null,            // the {start, end} the loaded series was asked for
    loading: false,
    _chart: null,
    // Local (this bridge's samples) or Cloud (the FranklinWH cloud's history, #215).
    source: (() => { try { return localStorage.getItem('fwh-analytics-source') === 'cloud' ? 'cloud' : 'local'; } catch (e) { return 'local'; } })(),
    _cloud: null,
    _stale: false,        // the source changed on the Dashboard; read again when shown

    init() {
      // A zone that arrives (or changes with the gateway) after the first draw moves the
      // site's midnights: read the period again.
      this.$watch('$store.app.siteTzOffsetMin', () => { if (this.win && this.source === 'local') this.load(); });
      this.$watch('$store.app.selectedGateway', () => {
        this.cloudSince = null; this.cloudData = null;      // another aGate: its own history
        if (this.$store.app.activeTab !== 'analytics') return;
        if (this.chartType === 'flow') this.loadFlow();
        else if (this.source === 'cloud') { if (this._cloud) this._cloud.reload(); } else this.load();
      });
      lazyTab(this, 'analytics', () => { this.load(); this.loadCardFacts(); });
      // Local | Cloud picked on the Dashboard's Energy Flow card: the same choice here, read
      // when this tab is next shown; until one is picked, Cloud when signed in, as the card
      window.addEventListener('fwh-source', (e) => {
        const d = e.detail || {};
        if (d.from === 'analytics' || d.source === this.source) return;
        this.source = d.source;
        if (this.$store.app.activeTab === 'analytics') this.load(); else this._stale = true;
      });
      this.$watch('$store.app.activeTab', (t) => { if (t === 'analytics' && this._stale) { this._stale = false; this.load(); } });
      this.$watch('$store.app.cloudAvailable', (ok) => {
        let picked = null;
        try { picked = localStorage.getItem('fwh-analytics-source'); } catch (e) { /* private mode */ }
        if (ok && !picked && this.source === 'local') {
          this.source = 'cloud';
          if (this.$store.app.activeTab === 'analytics') this.load(); else this._stale = true;
        }
      });

      // The Dashboard's Energy Flow card opens its period here (#543).
      window.addEventListener('fwh-analytics-flow', (e) => {
        const d = e.detail || {};
        if (ANALYTICS_PERIODS.some(x => x[0] === d.period)) this.period = d.period;
        this.source = d.source === 'cloud' ? 'cloud' : 'local';
        this.style = 'flow';
        this.day = !d.day || d.day >= this.today ? null : d.day;
        this.loadFlow();
      });
      // the Sankey is laid out from its width: draw it again when that changes
      if (window.ResizeObserver && this.$refs.flow) {
        let last = 0;
        new ResizeObserver((e) => {
          const w = Math.round(e[0].contentRect.width);
          if (w && Math.abs(w - last) > 12) { last = w; this.drawFlow(); }
        }).observe(this.$refs.flow);
      }
    },

    setSource(src) {
      this.source = src;
      try { localStorage.setItem('fwh-analytics-source', src); } catch (e) { /* private mode */ }
      // one choice with the Dashboard's Energy Flow card (owner, 2026-11-10)
      window.dispatchEvent(new CustomEvent('fwh-source', { detail: { source: src, from: 'analytics' } }));
      this.load();
    },

    /** The shared panel opens on a range: Custom's, or a Day view's From / To in its slots. */
    get cloudRange() {
      if (this.period === 'custom') return { range: this.rangeOrDefault };
      const r = this.dayRange;
      return r ? { period: 'custom', range: Object.assign({ res: this.period === 'dayhour' ? 'hour' : '5min' }, r) } : {};
    },

    /** Settings → Integrations, scrolled to the FranklinWH Cloud API card. */
    openCloudSettings() {
      Alpine.store('app').setActiveTab('settings');
      window.dispatchEvent(new CustomEvent('fwh-open-settings', { detail: { sub: 'integrations', tab: 'cloud', card: 'settings-cloud-api' } }));
    },

    /** The shared cloud panel, mounted once; it reads the gateway picked in the top bar. */
    mountCloud() {
      if (this._cloud || !window.FWHCloudAnalytics) return;
      this._cloud = FWHCloudAnalytics.mount(this.$refs.cloud, {
        endpoint: 'api/analytics/cloud',
        params: () => ({ gateway: this.$store.app.selectedGateway || '' }),
        periodPicker: false, period: this.period,        // the picker at the top serves both
        height: 380,                                      // as tall as the Local chart
        styleControl: false, style: this.cloudStyle,      // Line | Area | Bars at the top serves both
        stackControl: false, stacked: this.stacked,       // and Stack
        navControl: false, date: this.startDay,           // and the date picker
        refreshControl: false, statusBelow: true,         // Refresh at the top; the note under the chart, as Local's
        socAxis: 'auto',                                  // the SoC axis only with SoC to draw (owner, 2026-11-15)
        onData: (p) => { this.cloudData = p; },           // the cards under the chart, from the same read
        ...this.cloudRange,                               // Custom's From-To, or a Day view's From / To
      });
      this.applyCloudColours();
    },

    // ---- site-zone helpers ------------------------------------------------------------
    /** Site UTC offset in minutes; the browser's own offset when the gateway can't say. */
    get offMin() {
      const o = this.$store.app.siteTzOffsetMin;
      return o == null ? -new Date().getTimezoneOffset() : o;
    },
    get zoneLabel() {
      return this.$store.app.siteTzLabel || 'browser time';
    },
    /** The time axis's zone (#50): the site's short name, else this browser's. */
    get zoneShort() {
      const a = this.$store.app;
      return a.siteTzOffsetMin != null && a.siteTzShort ? a.siteTzShort
        : 'your time' + (a._viewerTzShort() ? ' ' + a._viewerTzShort() : '');
    },
    /** Site wall-clock fields of an epoch-seconds ts (read with getUTC*). */
    siteDate(ts) { return new Date((ts + this.offMin * 60) * 1000); },
    /** 'YYYY-MM-DDTHH:MM' in site wall-clock → epoch seconds, or NaN. */
    fromSiteLocal(str) {
      const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(str || '');
      if (!m) return NaN;
      return Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]) / 1000 - this.offMin * 60;
    },
    /** Epoch seconds → 'YYYY-MM-DDTHH:MM' in site wall-clock (for the inputs). */
    toSiteLocal(ts) { return this.siteDate(ts).toISOString().slice(0, 16); },
    hhmm(ts) { return this.siteDate(ts).toISOString().slice(11, 16); },
    // In the browser's own date format (5 Nov, Nov 5); siteDate's UTC fields are the site's
    // wall clock, so it is formatted as UTC.
    dayLabel(ts, year) {
      return new Intl.DateTimeFormat(undefined, Object.assign({ day: 'numeric', month: 'short', timeZone: 'UTC' },
        year ? { year: 'numeric' } : {})).format(this.siteDate(ts));
    },
    stamp(ts) { return this.dayLabel(ts) + ' ' + this.hhmm(ts); },
    monthLabel(ts, year) {
      return new Intl.DateTimeFormat(undefined, Object.assign({ month: 'short', timeZone: 'UTC' },
        year ? { year: '2-digit' } : {})).format(this.siteDate(ts));
    },

    get today() { return this.toSiteLocal(Math.floor(Date.now() / 1000)).slice(0, 10); },
    get window() {
      if (this.period === 'custom') {
        const r = this.rangeOrDefault, end = this.fromSiteLocal(r.to);
        let start = this.fromSiteLocal(r.from);
        // the first slot starts on its own hour, midnight or 1st, as Cloud's does
        const f = this.siteDate(start), off = this.offMin * 60, k = this.kind;
        if (k === 'dayhour') start = Date.UTC(f.getUTCFullYear(), f.getUTCMonth(), f.getUTCDate(), f.getUTCHours()) / 1000 - off;
        if (k === 'month') start = Date.UTC(f.getUTCFullYear(), f.getUTCMonth(), f.getUTCDate()) / 1000 - off;
        if (k === 'year') start = Date.UTC(f.getUTCFullYear(), f.getUTCMonth(), 1) / 1000 - off;
        return { start, end, bucket: 300 };
      }
      const r = this.dayRange;
      if (r) {
        let start = this.fromSiteLocal(r.from);
        if (this.period === 'dayhour') start -= (start + this.offMin * 60) % 3600;   // on its hour
        return { start, end: this.fromSiteLocal(r.to), bucket: 300 };
      }
      return this.baseWindow;
    },
    /** The period's own window, before any From / To. */
    get baseWindow() {
      return analyticsPeriodWindow(this.period, this.day || this.today, this.offMin,
        Math.floor(Date.now() / 1000), this.firstTs);
    },
    /** Day views: From → To on the shown day ('YYYY-MM-DDTHH:MM'); a To at or before From is
     *  the next day's. null when neither is set (the whole day). */
    get dayRange() {
      if (!this.timeMode || (!this.dayFrom && !this.dayTo)) return null;
      const day = this.day || this.today;
      const next = new Date(Date.parse(day + 'T00:00:00Z') + 86400000).toISOString().slice(0, 10);
      const to = !this.dayTo ? `${next}T00:00`
        : this.dayTo > (this.dayFrom || '00:00') ? `${day}T${this.dayTo}` : `${next}T${this.dayTo}`;
      return { from: `${day}T${this.dayFrom || '00:00'}`, to };
    },
    /** The slots drawn: the period's own, or for Custom the period its length matches. */
    get kind() {
      if (this.period !== 'custom') return this.period;
      const r = this.rangeOrDefault;
      return analyticsRangeKind(this.fromSiteLocal(r.from), this.fromSiteLocal(r.to));
    },
    /** Custom's range; until one is picked, yesterday and today. */
    get rangeOrDefault() {
      if (this.range) return this.range;
      const y = new Date(Date.parse(this.today + 'T00:00:00Z') - 86400000).toISOString().slice(0, 10);
      const t = new Date(Date.parse(this.today + 'T00:00:00Z') + 86400000).toISOString().slice(0, 10);
      return { from: y + 'T00:00', to: t + 'T00:00' };
    },
    /** How a From or To reads on its button: 5 Nov 2026 22:00. */
    rangeLabel(v) {
      const [y, m, d] = v.slice(0, 10).split('-').map(Number);
      return new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
        .format(new Date(Date.UTC(y, m - 1, d))) + ' ' + v.slice(11, 16);
    },
    /** From or To: the calendar opens on its day, the time grid on its time. */
    openRange(which) {
      const v = this.rangeOrDefault[which];
      this.draft = { date: v.slice(0, 10), h: v.slice(11, 13), m: v.slice(14, 16) };
      this.rangeErr = '';
      if (this.pickerOpen && this.pickerFor === which) { this.pickerOpen = false; return; }
      this.pickerFor = which; this.pickerCursor = this.draft.date; this.pickerOpen = true;
    },
    /** Apply: the range picked, shown at once on Local and Cloud; To must be after From. */
    applyRange() {
      const v = `${this.draft.date}T${this.draft.h}:${this.draft.m}`;
      const r = Object.assign({}, this.rangeOrDefault, { [this.pickerFor]: v });
      if (r.to <= r.from) { this.rangeErr = 'To must be after From.'; return; }
      this.range = r; this.rangeErr = ''; this.pickerOpen = false;
      try { localStorage.setItem('fwh-analytics-range', JSON.stringify(r)); } catch (e) { /* private mode */ }
      this.load();
    },
    /** The first day of the shown period, for the day picker (as the Cloud view shows it). */
    get startDay() { return this.toSiteLocal(this.period === 'custom' ? this.window.start : this.baseWindow.start).slice(0, 10); },

    /** The time span picker: one for both views. */
    setPeriod(v) {
      this.period = v;
      if (this._cloud && this.style !== 'flow') this._cloud.setStyle(this.cloudStyle);   // Lifetime: bars
      try { localStorage.setItem('fwh-analytics-period', v); } catch (e) { /* private mode */ }
      this.load();
    },
    /** The day picker: the period that holds that day. */
    jumpTo(day) {
      if (!day) return;
      this.day = day > this.today ? null : day;
      this.load();
    },
    refresh() {
      if (this.chartType === 'flow') this.loadFlow(true);
      else if (this.source === 'cloud') { if (this._cloud) this._cloud.reload(); } else this.load();
    },
    /** ‹ / ›: the day, week, month or year before or after this one. */
    stepWindow(dir) {
      const d = analyticsStepDay(this.period, this.startDay, dir);
      this.day = d > this.today ? null : d;
      this.load();
    },
    /** Back to the period that holds today. */
    goToday() { this.day = null; this.load(); },
    get atToday() { return this.baseWindow.end > Math.floor(Date.now() / 1000); },
    get atOldest() {     // this bridge's history; the cloud's goes further back
      return this.source === 'local' && this.firstTs != null && this.window.start <= this.firstTs;
    },
    setChartType(t) {
      const wasFlow = this.chartType === 'flow';
      this.style = t;
      try { localStorage.setItem('fwh-analytics-style', t); } catch (e) { /* private mode */ }
      if (this._cloud && t !== 'flow') this._cloud.setStyle(this.cloudStyle);
      if (t === 'flow') this.loadFlow();
      else if (wasFlow) this.load();
      else this.render();
    },
    toggleMetric(k) { this.metrics[k] = !this.metrics[k]; this.render(); },
    /** Day (5-min) is power in kW; the other periods are kWh per hour, day, month or year,
     *  with Cloud's series, as the Cloud view shows them (owner, 2026-11-09). */
    get energyMode() { return this.kind !== 'day5'; },
    colourOf(key) { return this.colours[ANALYTICS_COLOUR_OF[key] || key] || '#8a94a3'; },
    setColour(key, v) { this.colours[key] = v; this.saveColours(); },
    /** A colour typed as #rrggbb; anything else is left until it is one. */
    setColourHex(key, v) {
      v = (v || '').trim();
      if (!v.startsWith('#')) v = '#' + v;
      if (/^#[0-9a-f]{6}$/i.test(v)) this.setColour(key, v.toLowerCase());
    },
    /** Dark or Light background: the preset's colours, remembered as the viewer's own. */
    useColourPreset(name) { this.colours = Object.assign({}, ANALYTICS_COLOURS[name]); this.saveColours(); },
    resetColours() {
      this.colours = Object.assign({}, ANALYTICS_COLOURS.defaults);
      try { localStorage.removeItem('fwh-analytics-colours'); } catch (e) { /* private mode */ }
      this.applyColours();
    },
    saveColours() {
      try { localStorage.setItem('fwh-analytics-colours', JSON.stringify(this.colours)); } catch (e) { /* private mode */ }
      this.applyColours();
    },
    applyColours() {
      this.applyCloudColours();
      if (this.source === 'local' && this.chartType !== 'flow' && this.series.length) this.render();
    },
    /** Cloud: the shared panel reads its series colours from --ca-* tokens. */
    applyCloudColours() {
      const el = this.$refs.cloud;
      if (!el) return;
      for (const k in ANALYTICS_CLOUD_VARS) {
        for (const v of ANALYTICS_CLOUD_VARS[k]) el.style.setProperty(v, this.colours[k]);
      }
      // the detailed metrics: their own colour once picked, else their source's
      for (const [k] of ANALYTICS_DETAIL_ROWS) {
        if (this.colours[k]) el.style.setProperty('--ca-' + k, this.colours[k]); else el.style.removeProperty('--ca-' + k);
      }
    },
    /** A detailed metric's colour as drawn: its own, or its source's. */
    detailColour(r) { return this.colours[r[0]] || this.colours[r[2]]; },
    /** Back to its source's colour. */
    clearDetailColour(k) { delete this.colours[k]; this.saveColours(); },
    get chips() { return this.energyMode ? ANALYTICS_ENERGY : this.metricDefs; },
    get chartType() {
      return this.style && !this.chartBlocked(this.style) ? this.style : (this.energyMode ? 'bars' : 'line');
    },
    /** Why a chart type isn't offered for the shown period, or '' (owner, 2026-11-15): Lifetime
     *  is one total a year, so a line or area joins partial years (and Cloud draws nothing for
     *  a single year); it is shown as bars. */
    chartBlocked(t) {
      return this.period === 'lifetime' && (t === 'line' || t === 'area')
        ? 'Lifetime is one total a year: shown as bars' : '';
    },
    /** The style the Cloud panel draws: the picked one, or bars where it isn't offered. */
    get cloudStyle() { return this.style && this.chartBlocked(this.style) ? 'bars' : this.style; },
    get unit() { return this.energyMode ? 'kWh' : 'kW'; },

    /** What the Chart button says: the type shown (Line until one is picked for a day). */
    get chartLabel() {
      const t = this.chartType;
      return t === 'flow' ? 'Flow' : t === 'area' ? 'Area' : t === 'bars' ? (this.stacked ? 'Bars stacked' : 'Bars') : 'Line';
    },
    /** Bars or Bars stacked. */
    setBars(on) { this.setStacked(on); this.setChartType('bars'); },
    setStacked(on) {
      this.stacked = on;
      try { localStorage.setItem('fwh-analytics-stacked', on ? '1' : '0'); } catch (e) { /* private mode */ }
      if (this._cloud) this._cloud.setStacked(on);
      this.render();
    },

    // ---- the date picker ------------------------------------------------------------
    /** The shown period, as the button says it: 9 Nov 2026, Week of 2 Nov 2026, October
     *  2026, 2026 (in the browser's own format). */
    get periodLabel() {
      const [y, m, d] = this.startDay.split('-').map(Number), at = new Date(Date.UTC(y, m - 1, d));
      const f = (o) => new Intl.DateTimeFormat(undefined, Object.assign({ timeZone: 'UTC' }, o)).format(at);
      if (this.period === 'year') return String(y);
      if (this.period === 'month') return f({ month: 'long', year: 'numeric' });
      const day = f({ day: 'numeric', month: 'short', year: 'numeric' });
      return this.period === 'week' ? 'Week of ' + day : day;
    },
    /** The Day views take a From and a To (owner, 2026-11-10), on the chart and on Flow. */
    get timeMode() { return this.period === 'day5' || this.period === 'dayhour'; },
    get pickerHours() { return Array.from({ length: 24 }, (_, i) => String(i).padStart(2, '0')); },
    /** Day (5-min): the minute snaps to the 5-minute slots. */
    get pickerMinutes() { return Array.from({ length: 12 }, (_, i) => String(i * 5).padStart(2, '0')); },
    /** How the From / To buttons read: 06:00, and the next day's To marked. */
    get dayFromLabel() { return this.dayFrom || '00:00'; },
    get dayToLabel() {
      const r = this.dayRange;
      if (!r) return '24:00';
      return r.to.slice(0, 10) === (this.day || this.today) ? r.to.slice(11) : (r.to.slice(11) === '00:00' ? '24:00' : r.to.slice(11) + ' +1 day');
    },
    /** From or To on a Day view: the time grid opens on its time, then Apply. */
    openDayTime(which) {
      const which2 = which === 'from' ? 'dayfrom' : 'dayto';
      if (this.pickerOpen && this.pickerFor === which2) { this.pickerOpen = false; return; }
      const v = (which === 'from' ? this.dayFrom : this.dayTo) || '00:00';
      this.draft = { date: this.day || this.today, h: v.slice(0, 2), m: v.slice(3, 5) };
      this.rangeErr = ''; this.pickerFor = which2; this.pickerOpen = true;
    },
    applyDayTime() {
      const v = `${this.draft.h}:${this.period === 'day5' ? this.draft.m : '00'}`;
      if (this.pickerFor === 'dayfrom') this.dayFrom = v === '00:00' ? null : v; else this.dayTo = v === '00:00' ? null : v;
      this.pickerOpen = false;
      this.load();
    },
    /** The whole day again. */
    clearDayTimes() { this.dayFrom = null; this.dayTo = null; this.pickerOpen = false; this.load(); },
    get pickerMode() { return this.period === 'year' ? 'years' : this.period === 'month' ? 'months' : 'days'; },
    openPicker() {
      if (this.pickerOpen && this.pickerFor !== 'period') { this.pickerFor = 'period'; return; }
      this.pickerFor = 'period'; this.pickerCursor = this.startDay; this.pickerOpen = !this.pickerOpen;
    },
    /** The oldest day there is: this bridge's first sample; the cloud's history is its own. */
    get minDay() { return this.source === 'local' && this.firstTs ? this.toSiteLocal(this.firstTs).slice(0, 10) : null; },
    // the calendar (partials/calendar.html, FWHCalendar): on the cursor's month, year or years
    get pickerTitle() { return FWHCalendar.title(this.pickerCursor || this.startDay, this.pickerMode); },
    /** ‹ › inside the calendar: a month, a year, or twelve years. */
    pickerStep(dir) { this.pickerCursor = FWHCalendar.step(this.pickerCursor || this.startDay, this.pickerMode, dir); },
    get pickerAtEnd() { return FWHCalendar.atEnd(this.pickerCursor || this.startDay, this.pickerMode, this.today); },
    /** Six Monday-to-Sunday weeks around the cursor's month; a week period marks its week. */
    get pickerDays() {
      const range = this.pickerFor === 'from' || this.pickerFor === 'to';
      // To is where the range stops (not included), so it may be tomorrow's midnight
      const maxDay = this.pickerFor === 'to' ? new Date(Date.parse(this.today + 'T00:00:00Z') + 86400000).toISOString().slice(0, 10) : this.today;
      return FWHCalendar.days(this.pickerCursor || this.startDay, { sel: range ? this.draft.date : this.startDay,
        week: this.period === 'week' && !range, today: this.today, maxDay, minDay: this.minDay });
    },
    get pickerMonths() {
      return FWHCalendar.months(this.pickerCursor || this.startDay, { sel: this.startDay, today: this.today, minDay: this.minDay });
    },
    get pickerYears() {
      return FWHCalendar.years(this.pickerCursor || this.startDay, { sel: this.startDay, today: this.today, minDay: this.minDay });
    },
    pick(iso) {
      if (this.pickerFor === 'from' || this.pickerFor === 'to') { this.draft.date = iso; this.rangeErr = ''; return; }   // then a time, then Apply
      this.pickerOpen = false; this.jumpTo(iso);
    },
    /** The styled time grid (owner, 2026-11-10): the Day views' time, or From / To's. */
    get gridHour() { return this.draft.h; },
    get gridMinute() { return this.draft.m; },
    get gridMinutes() { return this.pickerFor === 'from' || this.pickerFor === 'to' || this.period === 'day5'; },
    pickHour(h) { this.draft.h = h; },
    pickMinute(m) { this.draft.m = m; },

    async load() {
      if (this.chartType === 'flow') return this.loadFlow();
      // Cloud: the shared panel reads the period and day picked here, in one read
      if (this.source === 'cloud') {
        if (!this.cloudSince) this.loadCardFacts();
        if (!this._cloud) this.mountCloud();
        else if (this.period === 'custom') { this.range = this.rangeOrDefault; this._cloud.setRange(this.range.from, this.range.to); }
        else if (this.dayRange) { const r = this.dayRange; this._cloud.setRange(r.from, r.to, this.period === 'dayhour' ? 'hour' : '5min'); }
        else this._cloud.setPeriod(this.period, this.startDay);
        return;
      }
      this.loading = true;
      try {
        const w = this.window;
        if (this.energyMode) {
          const edges = analyticsSlotEdges(this.kind, w, this.offMin, Math.floor(Date.now() / 1000));
          const d = await (await fetch(`api/metrics/energy?edges=${edges.join(',')}`
            + this.$store.app.gwQuery('&'))).json();
          // one row per slot that has samples: its start and end, each series' kWh, avg SoC
          this.series = ((d && d.starts) || []).map((t, i) => {
            const p = { ts: t, end: edges[i + 1], soc: d.soc[i] };
            for (const k in d.series) p[k] = d.series[k][i];
            return p;
          }).filter(p => p.solar != null);
          this.coverage = d ? d.coverage : null;
          this.bucketS = null;
          this.firstTs = (d && d.first_ts) || null;
          this.win = { start: edges[0], end: edges[edges.length - 1] };
          this.edges = edges;
          // Lifetime starts at the oldest sample, known only after the first read
          if (this.period === 'lifetime' && this.firstTs && this.firstTs < edges[0]) { this.load(); return; }
        } else {
          const url = `api/metrics?start=${w.start}&end=${w.end}`
            + (w.bucket ? `&bucket=${w.bucket}` : `&points=${w.points}`) + this.$store.app.gwQuery('&');
          const d = await (await fetch(url)).json();
          this.series = (d && d.series) || [];
          this.bucketS = (d && d.bucket_s) || null;
          this.firstTs = (d && d.first_ts) || null;
          this.win = w;
        }
        this.render();
      } catch (e) {
        this.series = [];
        this.$store.app.toast('History load failed: ' + e.message, 'error');
      } finally { this.loading = false; }
    },

    /** Points for one metric, with a null wherever samples are missing, so the line breaks
     *  instead of being drawn straight across the gap. */
    pointsFor(key) {
      const def = this.chips.find(m => m.key === key) || {};
      // Stacked bars are a balance, as Cloud draws them: home is a use, so below zero
      const below = def.below || (this.stacked && this.chartType === 'bars' && (key === 'home' || key === 'load_w'));
      // kWh: one point mid-slot; power: kW (SoC stays %)
      if (this.energyMode) {
        return this.series.map(p => ({ x: (p.ts + p.end) / 2,
          y: p[key] == null ? null : below ? -p[key] : p[key] }));
      }
      const scale = def.pct ? 1 : 1000;
      const out = [];
      const gap = (this.bucketS || 60) * 2.5;
      let prev = null;
      for (const p of this.series) {
        if (prev != null && p.ts - prev > gap) out.push({ x: prev + (this.bucketS || 60), y: null });
        out.push({ x: p.ts, y: p[key] == null ? null : (below ? -p[key] : p[key]) / scale });
        prev = p.ts;
      }
      return out;
    },

    /** Tick positions aligned to the site's clock (00:00, 06:00, …), at most `max` (fewer
     *  on a phone, so the labels don't run together). */
    ticksFor(start, end, max = 8) {
      const span = Math.max(1, end - start);
      const off = this.offMin * 60;
      const out = [];
      if (span > 62 * 86400) {
        // a year or more: ticks on the 1st of every one, two, three … months
        const s = this.siteDate(start), e = this.siteDate(end);
        const months = (e.getUTCFullYear() - s.getUTCFullYear()) * 12 + e.getUTCMonth() - s.getUTCMonth() + 1;
        const k = Math.max(1, Math.ceil(months / max));
        for (let i = 0; i <= months; i += k) {
          const t = Date.UTC(s.getUTCFullYear(), s.getUTCMonth() + i, 1) / 1000 - off;
          if (t >= start && t <= end) out.push(t);
        }
        return { step: 2592000, ticks: out };
      }
      const step = ANALYTICS_STEPS.find(s => span / s <= max) || ANALYTICS_STEPS[ANALYTICS_STEPS.length - 1];
      for (let t = Math.ceil((start + off) / step) * step - off; t <= end; t += step) out.push(t);
      return { step, ticks: out };
    },

    render() {
      this.$nextTick(() => {
        const el = this.$refs.canvas;
        if (!el || !window.Chart) return;
        const w = this.win || this.window;
        const max = Math.max(3, Math.min(8, Math.floor((el.parentElement.clientWidth || 800) / 80)));
        let { step, ticks } = this.ticksFor(w.start, w.end, max);
        // kWh slots: labelled as the Cloud view labels its bars (owner, 2026-11-10), every
        // n-th slot from the first, under the bar's middle, at most 8 (4 on a phone)
        let slotTick = null;
        if (this.energyMode && this.edges && this.edges.length > 1) {
          const e = this.edges, n = e.length - 1, every = Math.ceil(n / ((el.parentElement.clientWidth || 800) < 520 ? 4 : 8));
          slotTick = {};
          ticks = [];
          for (let i = 0; i < n; i += every) { const mid = (e[i] + e[i + 1]) / 2; ticks.push(mid); slotTick[mid] = e[i]; }
        }
        const self = this;
        // Bars draw each bucket's power as a bar; SoC (its own % axis) stays a line.
        const bars = this.chartType === 'bars', stack = bars && this.stacked;
        const datasets = this.chips.filter(m => this.metrics[m.key]).map(m => ({
          type: bars && !m.pct ? 'bar' : 'line',
          order: m.pct ? 0 : 1,
          label: m.label,
          data: this.pointsFor(m.key),
          borderColor: this.colourOf(m.key),
          backgroundColor: this.chartType === 'area' ? this.colourOf(m.key) + '26' : this.colourOf(m.key),
          fill: this.chartType === 'area' && !m.pct,
          yAxisID: m.pct ? 'y1' : 'y',
          borderWidth: 1.5, pointRadius: analyticsLonePoint,
          tension: 0,          // straight between samples: smoothing invented shapes (#145)
          spanGaps: false,     // a missing stretch stays a gap
        }));
        const onY = datasets.filter(d => d.yAxisID === 'y');
        // the SoC % axis only when a SoC line has a value (owner, 2026-11-15: an empty one)
        const socShown = datasets.some(d => d.yAxisID === 'y1' && d.data.some(p => p.y != null));
        // stacked: the range is each slot's pile above zero and below it
        const sums = {};
        if (stack) onY.forEach(d => d.data.forEach(p => {
          if (p.y == null) return;
          const s = sums[p.x] || (sums[p.x] = [0, 0]);
          s[p.y > 0 ? 0 : 1] += p.y;
        }));
        const yr = analyticsYRange(stack ? Object.values(sums).flat() : onY.flatMap(d => d.data.map(p => p.y)));
        const cfg = {
          type: 'line',
          data: { datasets },
          options: {
            responsive: true, maintainAspectRatio: false, animation: false, parsing: true,
            interaction: { mode: 'nearest', axis: 'x', intersect: false },
            plugins: {
              legend: { display: false },
              tooltip: {
                enabled: true,
                callbacks: {
                  title: (items) => !items.length ? ''
                    : self.energyMode ? self.slotLabel(self.series[items[0].dataIndex]) : self.stamp(items[0].parsed.x),
                  label: (it) => it.parsed.y == null ? null : `${it.dataset.label}: `
                    + (it.dataset.yAxisID === 'y1' ? it.parsed.y + ' %'
                      : Math.abs(it.parsed.y).toFixed(Math.abs(it.parsed.y) >= 100 ? 0 : 2) + ' ' + self.unit),
                },
              },
            },
            scales: {
              x: {
                title: { display: true, text: 'Time (' + self.zoneShort + ')', color: '#64748b', font: { size: 10 } },
                type: 'linear', min: w.start, max: w.end, stacked: stack,
                offset: false,     // bars inside the period's edges, as the Cloud view draws them
                afterBuildTicks: (axis) => { axis.ticks = ticks.map(v => ({ value: v })); },
                ticks: {
                  color: '#64748b', font: { size: 10 }, maxRotation: 0, autoSkip: false,
                  // HH:MM, with the short date on a second line where the day changes;
                  // whole-day steps show the date only.
                  callback: (v, i) => {
                    if (slotTick && slotTick[v] != null) {
                      // a custom range in hours: the date under the time where the day changes
                      if (self.period === 'custom' && self.kind === 'dayhour'
                          && (i === 0 || self.dayLabel(slotTick[ticks[i - 1]]) !== self.dayLabel(slotTick[v]))) {
                        return [self.hhmm(slotTick[v]), self.dayLabel(slotTick[v])];
                      }
                      return self.slotTickLabel(slotTick[v]);
                    }
                    if (step >= 2592000) return self.monthLabel(v, w.end - w.start > 400 * 86400);
                    if (step >= 86400) return self.dayLabel(v);
                    const newDay = i === 0 || self.dayLabel(ticks[i - 1]) !== self.dayLabel(v);
                    return newDay ? [self.hhmm(v), self.dayLabel(v)] : self.hhmm(v);
                  },
                },
                grid: { color: 'rgba(148,163,184,.08)' },
              },
              y: { position: 'left', title: { display: true, text: self.unit, color: '#64748b' },
                   min: yr.min, max: yr.max, stacked: stack,
                   ticks: { color: '#64748b', font: { size: 10 }, stepSize: yr.step },
                   grid: { color: 'rgba(148,163,184,.08)' } },
              y1: { position: 'right', min: 0, max: 100, display: socShown,
                    title: { display: true, text: 'SoC %', color: self.colourOf('soc') },
                    ticks: { color: self.colourOf('soc'), font: { size: 10 } }, grid: { drawOnChartArea: false } },
            },
          },
        };
        if (this._chart) this._chart.destroy();
        this._chart = new Chart(el, cfg);
      });
    },

    /** A kWh slot's name in the readout: the hour, the day, the month or the year. */
    /** A kWh slot's tick, as the Cloud view writes it: 03:00, 5 Nov, Jan, 2025. */
    slotTickLabel(start) {
      if (this.kind === 'dayhour') return this.hhmm(start);
      if (this.kind === 'year') return this.monthLabel(start, this.period === 'custom');
      if (this.kind === 'lifetime') return String(this.siteDate(start).getUTCFullYear());
      return this.dayLabel(start);
    },
    slotLabel(p) {
      if (!p) return '';
      if (this.kind === 'dayhour') return this.stamp(p.ts) + '–' + this.hhmm(p.end);
      if (this.kind === 'week' || this.kind === 'month') {
        return new Intl.DateTimeFormat(undefined, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
          .format(this.siteDate(p.ts));
      }
      if (this.kind === 'year') {
        return new Intl.DateTimeFormat(undefined, { month: 'long', year: 'numeric', timeZone: 'UTC' }).format(this.siteDate(p.ts));
      }
      return String(this.siteDate(p.ts).getUTCFullYear());
    },

    /** What the chart actually shows: samples, bucket, first → last, and the zone. */
    get caption() {
      const s = this.series;
      if (!s.length) return '';
      if (this.energyMode) {
        const noun = { dayhour: 'hour', week: 'day', month: 'day', year: 'month', lifetime: 'year' }[this.kind];
        let txt = `kWh per ${noun}, summed from this bridge's power samples (an estimate, not a meter)`
          + (this.coverage != null ? ` · samples for ${Math.round(this.coverage * 100)}% of the period` : '')
          + ` · ${this.zoneLabel}`;
        if (this.firstTs) txt += ` · history from ${this.dayLabel(this.firstTs, true)}`;
        return txt;
      }
      const b = this.bucketS;
      const bucket = !b ? '' : b < 3600 ? ` · ${Math.round(b / 60)}-min buckets` : ` · ${+(b / 3600).toFixed(1)}-h buckets`;
      let txt = `${s.length} points${bucket} · data ${this.stamp(s[0].ts)} → ${this.stamp(s[s.length - 1].ts)}`
        + ` · ${this.zoneLabel}`;
      const w = this.win;
      if (w && b && s[0].ts - w.start > 2 * b) txt += ` · no data before ${this.stamp(s[0].ts)}`;
      if (this.firstTs) txt += ` · history from ${this.dayLabel(this.firstTs, true)}`;
      return txt;
    },

    /** The battery capacity (for cycles) and, on Cloud, where the cloud's history starts. */
    async loadCardFacts() {
      try { const c = (await (await fetch('api/constants')).json()).values || {};
            this.capacityKwh = c.battery_capacity_kwh > 0 ? c.battery_capacity_kwh : null; } catch (e) { /* no cycles card */ }
      if (this.source !== 'cloud' || this.cloudSince) return;
      try { this.cloudSince = (await (await fetch('api/analytics/cloud/since' + this.$store.app.gwQuery())).json()).since || null; }
      catch (e) { /* no history card */ }
    },

    /** The history card (owner, 2026-11-15: "history should show the period shown in the
     *  chart"): the period in view, then how long the shown source has data for. */
    get historyCard() {
      const now = Date.now() / 1000;
      const since = this.source === 'cloud'
        ? (this.cloudSince ? this.fromSiteLocal(this.cloudSince + 'T00:00') : null)   // the site's midnight
        : this.firstTs;
      const note = since == null ? null : analyticsSpan(since, now) + ', '
        + (this.source === 'cloud' ? 'cloud' : 'this bridge') + ', since ' + this.dayLabel(since, true);
      return this.shownRange ? { label: 'History', value: this.shownRange, note } : null;
    },
    /** The period the chart shows, in the browser's own format: 15 Nov 2026, 9–15 Nov 2026,
     *  1–30 Nov 2026, 1 Jan – 31 Dec 2026; a Day view's From / To and Custom with their
     *  times. Lifetime runs from the shown source's first day to today. */
    get shownRange() {
      let start, end;
      const now = Math.floor(Date.now() / 1000);
      if (this.period === 'lifetime') {
        start = this.source === 'cloud'
          ? (this.cloudSince ? this.fromSiteLocal(this.cloudSince + 'T00:00') : null) : this.firstTs;
        end = now;
        if (start == null) return null;
      } else {
        const w = this.window;
        start = w.start; end = w.end;
      }
      const whole = (t) => (t + this.offMin * 60) % 86400 === 0;
      const days = this.period === 'lifetime' || (whole(start) && whole(end));
      const o = Object.assign({ day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' },
        days ? {} : { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
      const f = new Intl.DateTimeFormat(undefined, o);
      const a = this.siteDate(start), b = this.siteDate(days && this.period !== 'lifetime' ? end - 1 : end);
      return f.formatRange ? f.formatRange(a, b) : f.format(a) + ' – ' + f.format(b);
    },

    /** The period's totals as cards, from whichever source is shown: kWh periods get the
     *  energy balance and what it means; a day of power gets the peaks. */
    /** Explain (#588): the shown period's trends and suggestions for the objectives. */
    async explain(objs) {
      this.explainOpen = true; this.explainBusy = true; this.explainErr = '';
      try {
        const q = new URLSearchParams({ source: this.source });
        if (this.source === 'cloud') { q.set('period', this.period); q.set('date', this.startDay); }
        else { const w = this.win || this.window; q.set('start', w.start); q.set('end', w.end); }
        if (objs) q.set('objectives', objs.join(','));
        const r = await fetch('api/analytics/insights?' + q + this.$store.app.gwQuery('&'));
        const d = await r.json();
        this.explainData = d;
        this.explainErr = d.error || (r.ok ? '' : String(d.detail || r.status));
        if (d.objective_choices) this.explainChoices = Object.entries(d.objective_choices);
        if (d.objectives) this.explainObjs = d.objectives.map(o => o.id);
      } catch (e) {
        this.explainErr = "Couldn't explain this period: " + e;
      }
      this.explainBusy = false;
    },
    async toggleObjective(id) {
      const on = this.explainObjs.includes(id);
      this.explainObjs = on ? this.explainObjs.filter(o => o !== id) : [...this.explainObjs, id];
      try {
        await fetch('api/analytics/insights/objectives' + this.$store.app.gwQuery(), {
          method: 'PUT', headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ objectives: this.explainObjs }) });
      } catch (e) { /* the answer below still follows the picks */ }
      this.explain(this.explainObjs);
    },
    explainEffect(e) {
      if (!e) return '';
      const parts = [];
      // insights' sign: above zero is less from the grid (a saving), below zero more (a cost);
      // the words carry it, so a number never reads against its note (owner, 2026-11-15)
      if (e.kwh_month != null) parts.push('≈ ' + Math.abs(e.kwh_month).toFixed(0)
        + (e.kwh_month < 0 ? ' kWh a month more from the grid' : ' kWh a month less from the grid'));
      if (e.money_month != null) parts.push('≈ $' + Math.abs(e.money_month).toFixed(0) + ' a month '
        + (e.money_month < 0 ? 'more on the bill' : 'saved'));
      return parts.join(' · ');
    },
    suggestionLink(a) {
      return ({ mode: 'Open Control (mode)', reserve: 'Open Control (reserve)',
                schedule: 'Open Scheduler (templates)', schedules: 'Open Scheduler' })[(a || {}).type] || 'Open';
    },
    /** For a fuller answer: the page where it is set (Billing & Utilities → Plans & meters
     *  for a tariff), the way Settings → Setup opens it. */
    openMissing(m) {
      this.explainOpen = false;
      window.dispatchEvent(new CustomEvent('fwh:open-setup-task', { detail: { open: m.open } }));
    },
    openSuggestion(a) {
      const tab = ['mode', 'reserve'].includes((a || {}).type) ? 'control' : 'scheduler';
      this.explainOpen = false;
      this.$store.app.setActiveTab(tab);
    },

    setShowRange(on) {
      this.showRange = !!on;
      try { localStorage.setItem('fwh-analytics-range', on ? '1' : '0'); } catch (e) { /* private mode */ }
    },
    setRangeOpen(on) {
      this.rangeOpen = !!on;
      try { localStorage.setItem('fwh-analytics-range-open', on ? '1' : '0'); } catch (e) { /* private mode */ }
    },
    /** A Cloud label as a short name: 18:40, 12 Nov, Nov 2026, 2025. */
    cloudRangeLabel(l) {
      l = String(l ?? '');
      if (/^\d{4}-\d{2}-\d{2}$/.test(l)) {
        return new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'short', timeZone: 'UTC' })
          .format(new Date(l + 'T00:00:00Z'));
      }
      if (/^\d{4}-\d{2}$/.test(l)) {
        return new Intl.DateTimeFormat(undefined, { month: 'short', year: 'numeric', timeZone: 'UTC' })
          .format(new Date(l + '-01T00:00:00Z'));
      }
      const hm = l.match(/(\d{2}:\d{2})(:\d{2})?$/);
      return hm ? hm[1] : l;
    },
    /** #853: each card's range for the period shown, by card label, from the readings already
     *  loaded (no extra read). Day: power readings (peak at a time, median, low). Week, Month,
     *  Year, Lifetime: the slots' kWh (highest and lowest slot, median, average a slot). */
    get ranges() {
      const out = {};
      let pick, unit, socPts = [];
      if (this.source === 'cloud') {
        const d = this.cloudData;
        if (!d || d.empty) return out;
        const labels = d.labels || [];
        const pts = (k, f) => (((d.series || []).find(x => x.key === k) || {}).values || [])
          .map((v, i) => ({ v: typeof v === 'number' ? f(v) : null, t: this.cloudRangeLabel(labels[i]) }));
        unit = d.unit === 'kWh' ? 'kWh' : 'kW';
        pick = (k) => pts(k, v => unit === 'kWh' ? Math.abs(v) : (k === 'grid' ? Math.max(0, v) : v));
        socPts = pts('soc', v => v);
      } else {
        const s = this.series;
        if (!s.length) return out;
        if (this.energyMode) {
          unit = 'kWh';
          pick = (k) => s.map(p => ({ v: typeof p[k] === 'number' ? Math.abs(p[k]) : null, t: this.slotTickLabel(p.ts) }));
        } else {
          unit = 'kW';
          const local = { solar: 'solar_w', home: 'load_w', grid: 'grid_w' };
          pick = (k) => s.map(p => ({ v: typeof p[local[k]] === 'number'
                                        ? (k === 'grid' ? Math.max(0, p[local[k]]) : p[local[k]]) / 1000 : null,
                                      t: this.hhmm(p.ts) }));
        }
        socPts = s.map(p => ({ v: p.soc, t: this.energyMode ? this.slotTickLabel(p.ts) : this.hhmm(p.ts) }));
      }
      const n1 = (v) => (Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(1));
      const slot = { dayhour: 'hour', week: 'day', month: 'day', year: 'month', lifetime: 'year' }[this.kind] || 'slot';
      const put = (label, key) => {
        const r = analyticsRange(pick(key));
        if (!r) { out[label] = 'Range: not enough readings for this period.'; return; }
        out[label] = unit === 'kWh'
          ? `highest ${slot} ${n1(r.high.v)} kWh (${r.high.t}) · median ${n1(r.median)} · lowest ${n1(r.low.v)} (${r.low.t}) · average ${n1(r.avg)} a ${slot}`
          : `peak ${n1(r.high.v)} kW at ${r.high.t} · median ${n1(r.median)} kW · low ${n1(r.low.v)} kW`;
      };
      if (unit === 'kWh') {
        for (const [label, key] of [['Solar', 'solar'], ['Home load', 'home'], ['Grid imported', 'grid_import'],
                                     ['Grid exported', 'grid_export'], ['Battery discharged', 'battery_discharge'],
                                     ['Battery charged', 'battery_charge']]) put(label, key);
      } else {
        put('Peak solar', 'solar'); put('Peak home', 'home'); put('Peak grid import', 'grid');
      }
      const soc = analyticsRange(socPts);
      if (soc) out['Avg SoC'] = `high ${Math.round(soc.high.v)}% at ${soc.high.t} · low ${Math.round(soc.low.v)}% at ${soc.low.t}`;
      return out;
    },
    /** A card's range line; none for the ratio cards, cycles and history. */
    rangeFor(label) { return this.ranges[label] || ''; },
    /** Explain's Range section: every measure that has one, in the cards' order. */
    get rangeLines() {
      const r = this.ranges;
      return this.stats.filter(c => r[c.label]).map(c => ({ label: c.label, text: r[c.label] }));
    },

    get stats() {
      const kwh = (v) => (v >= 100 ? v.toFixed(0) : v.toFixed(1)) + ' kWh';
      const pct = (v) => v == null || !isFinite(v) ? '–' : Math.round(Math.max(0, Math.min(1, v)) * 100) + '%';
      let tot = null, socs = [], peaks = null;
      if (this.source === 'cloud') {
        const d = this.cloudData;
        if (!d || d.empty) return [];
        const vals = (k) => ((d.series || []).find(x => x.key === k) || {}).values || [];
        const num = (k) => vals(k).filter(v => typeof v === 'number');
        socs = num('soc');
        if (d.unit === 'kWh') {
          const sum = (k) => num(k).reduce((a, v) => a + Math.abs(v), 0);
          tot = { solar: sum('solar'), home: sum('home'), grid_import: sum('grid_import'), grid_export: sum('grid_export'),
                  battery_discharge: sum('battery_discharge'), battery_charge: sum('battery_charge') };
        } else {
          const mx = (k) => Math.max(0, ...num(k)) * 1000;   // kW → W
          peaks = { solar: mx('solar'), home: mx('home'), grid: mx('grid') };
        }
      } else {
        const s = this.series;
        if (!s.length) return [];
        const nums = (k) => s.map(p => p[k]).filter(v => typeof v === 'number');
        if (this.energyMode) {
          const sum = (k) => s.reduce((t, p) => t + Math.abs(p[k] || 0), 0);
          tot = { solar: sum('solar'), home: sum('home'), grid_import: sum('grid_import'), grid_export: sum('grid_export'),
                  battery_discharge: sum('battery_discharge'), battery_charge: sum('battery_charge') };
        } else {
          peaks = { solar: Math.max(0, ...nums('solar_w')), home: Math.max(0, ...nums('load_w')), grid: Math.max(0, ...nums('grid_w')) };
        }
        socs = nums('soc');
      }
      const avgSoc = socs.length ? Math.round(socs.reduce((x, y) => x + y, 0) / socs.length) + '%' : null;
      const out = [];
      if (tot) {
        out.push({ label: 'Solar', value: kwh(tot.solar) }, { label: 'Home load', value: kwh(tot.home) },
                 { label: 'Grid imported', value: kwh(tot.grid_import) }, { label: 'Grid exported', value: kwh(tot.grid_export) },
                 { label: 'Battery discharged', value: kwh(tot.battery_discharge) },
                 { label: 'Battery charged', value: kwh(tot.battery_charge) },
                 { label: 'Self-sufficiency', value: tot.home ? pct(1 - tot.grid_import / tot.home) : '–',
                   note: 'home load not from the grid' },
                 { label: 'Solar used on site', value: tot.solar ? pct(1 - tot.grid_export / tot.solar) : '–',
                   note: 'solar not exported' });
        if (this.capacityKwh) out.push({ label: 'Battery cycles', value: (tot.battery_discharge / this.capacityKwh).toFixed(1),
                                         note: 'discharged ÷ ' + this.capacityKwh + ' kWh' });
      } else if (peaks) {
        const fmtW = (v) => Math.abs(v) >= 1000 ? (v / 1000).toFixed(1) + ' kW' : Math.round(v) + ' W';
        out.push({ label: 'Peak solar', value: fmtW(peaks.solar) }, { label: 'Peak home', value: fmtW(peaks.home) },
                 { label: 'Peak grid import', value: fmtW(peaks.grid) });
      }
      if (avgSoc) out.push({ label: 'Avg SoC', value: avgSoc });
      if (this.historyCard) out.push(this.historyCard);
      return out;
    },

    /** Flow (#543): the period's arcs, from this bridge's samples (an estimate) or from the
     *  cloud's own breakdown (metered). */
    async loadFlow(refresh) {
      this.loading = true; this.flowErr = '';
      try {
        const w = this.window;
        if (this.source === 'cloud') {
          const r = this.period === 'custom' ? this.rangeOrDefault : this.dayRange;    // Custom, or a Day view's From / To
          const what = r ? `period=custom&from=${r.from}&to=${r.to}` : `period=${this.period}&date=${this.startDay}`;
          const d = await (await fetch(`api/analytics/cloud?${what}`
            + (refresh ? '&refresh=1' : '') + this.$store.app.gwQuery('&'))).json();
          this.flowWarn = false;
          if (d.error) { this.flow = null; this.flowErr = d.error; }
          else if (!d.flows) { this.flow = null; this.flowErr = 'The cloud has no flow breakdown for this period.'; }
          else { this.flow = d.flows; this.flowNote = 'Metered by the FranklinWH cloud.'; }
        } else {
          const d = await (await fetch(`api/energy/flow?start=${w.start}&end=${w.end}`
            + this.$store.app.gwQuery('&'))).json();
          this.firstTs = d.first_ts || null;
          // Lifetime starts at the oldest sample, known only after the first read
          if (this.period === 'lifetime' && this.firstTs && this.firstTs < w.start) { await this.loadFlow(); return; }
          const q = d.quality || {}, pct = Math.round((q.coverage || 0) * 100);
          this.flow = q.samples ? d.flows : null;
          this.flowWarn = !!q.samples && pct < 95;
          if (!q.samples) this.flowErr = 'No samples recorded by this bridge for this period.';
          this.flowNote = this.flowWarn ? `Partial data: this bridge recorded ${pct}% of this period. An estimate from its power samples, not a meter.`
            : 'Estimated from this bridge\'s power samples, not a meter.';
        }
      } catch (e) {
        this.flow = null; this.flowErr = 'Energy flow unavailable: ' + e.message;
      } finally { this.loading = false; }
      this.$nextTick(() => this.drawFlow());
    },
    drawFlow() {
      const el = this.$refs.flow;
      if (!el || this.chartType !== 'flow') return;
      if (!this.flow || !window.FWHSankey) { el.innerHTML = ''; return; }
      window.FWHSankey.render(el, this.flow, { height: 380 });     // as tall as the charts
    },
    /** The node totals under the Sankey, from its arcs. */
    get flowNodes() {
      const f = this.flow || {}, g = (k) => Number(f[k]) || 0;
      return {
        solar: g('solar_to_home') + g('solar_to_battery') + g('solar_to_grid'),
        home: g('solar_to_home') + g('battery_to_home') + g('grid_to_home'),
        battery_charge: g('solar_to_battery') + g('grid_to_battery'),
        battery_discharge: g('battery_to_home') + g('battery_to_grid'),
        grid_import: g('grid_to_home') + g('grid_to_battery'),
        grid_export: g('solar_to_grid') + g('battery_to_grid'),
      };
    },
    kwh(v) { const n = Number(v) || 0; return `${n.toFixed(n >= 10 ? 1 : 2)} kWh`; },

    /** Flow: the period's totals, each arc and node in kWh. */
    exportFlow(fmt) {
      {
        if (!this.flow) return;
        const r = this.rangeOrDefault;
        const name = `fwh-flow-${this.source}-${this.period}` + (this.period === 'lifetime' ? ''
          : this.period === 'custom' ? `-${r.from.replace(':', '')}-${r.to.replace(':', '')}` : `-${this.startDay}`) + `.${fmt}`;
        const body = fmt === 'json'
          ? JSON.stringify({ source: this.source, period: this.period, start: this.startDay, unit: 'kWh',
                             flows: this.flow, nodes: this.flowNodes, note: this.flowNote }, null, 2)
          : 'item,kWh\n' + Object.entries(this.flow).concat(Object.entries(this.flowNodes))
              .map(([k, v]) => `${k},${v}`).join('\n') + '\n';
        const a = document.createElement('a');
        a.href = URL.createObjectURL(new Blob([body], { type: (fmt === 'json' ? 'application/json' : 'text/csv') + ';charset=utf-8' }));
        a.download = name; document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      }
    },

    exportData(fmt) {
      if (this.chartType === 'flow') return this.exportFlow(fmt);
      // Cloud: the shared panel downloads the period it shows.
      if (this.source === 'cloud') { if (this._cloud) this._cloud.exportData(fmt); return; }
      // The same window the chart shows, not "the last N hours" (#145).
      const w = this.win || this.window;
      window.location = `api/admin/metrics/export?fmt=${fmt}&start=${w.start}&end=${w.end}`
        + this.$store.app.gwQuery('&');
    },
  };
}
