/**
 * FranklinWH Local Bridge — Frontend App State
 * Alpine.js global store. Polls GET /api/summary and drives the shell.
 */

// ── Utilities ────────────────────────────────────────────────
const fmt = {
  w:   (v) => (v != null ? `${Math.round(v)}` : '--'),
  pct: (v) => (v != null ? `${Math.round(v)}%` : '--'),
  soc: (v) => (v != null ? `${Math.round(v)}` : '--'),
  socPct: (v) => (v != null ? `${Math.round(v)}%` : '--'),   // whole number + unit
  ms:  (v) => (v != null ? `${Math.round(v)}` : '--'),
};

// SoC ring stroke colour by level.
/**
 * Defer a tab's first fetch until the tab is actually shown.
 *
 * Every tab is mounted with `x-show`, not `x-if`, so its component is alive from
 * page load whether or not you are looking at it. Six tabs fetched in `init()`,
 * which meant opening ANY page fired an aGate session for the Network scan, the
 * MQTT entity list, the grid read and more — and over a slow link those failed and
 * toasted errors for tabs the user was not on.
 *
 * Returns `{ reload }`: a no-op until the first real load has happened, so a
 * gateway-change watcher cannot resurrect the eager behaviour it was meant to fix.
 */
function lazyTab(cmp, key, loader) {
  let loaded = false;
  const run = () => { if (loaded) return; loaded = true; return loader(); };
  if (cmp.$store.app.activeTab === key) run();
  cmp.$watch('$store.app.activeTab', (t) => { if (t === key) run(); });
  return {
    get loaded() { return loaded; },
    reload: () => (loaded ? loader() : undefined),
  };
}

/**
 * Drop what a per-gateway tab shows when the gateway changes (#352), so nothing read
 * from one gateway can be written to another: its controls go with the data. The tab
 * reloads at once if it's on screen, else on its next showing (its `!data` check).
 */
function clearOnGatewaySwitch(cmp, key, clear) {
  cmp.$watch('$store.app.selectedGateway', () => {
    clear();
    if (cmp.$store.app.activeTab === key && cmp.load) cmp.load();
  });
}

/**
 * A fetch failure in words. Browsers throw a bare "Load failed" (Safari) or
 * "Failed to fetch" (Chrome) with no URL, status or cause — which tells the user
 * nothing and tells a bug report less.
 */
function fetchErrorText(e, url) {
  const m = (e && e.message) || String(e);
  if (/load failed|failed to fetch|networkerror/i.test(m)) {
    return `could not reach ${url} — the request never completed `
         + `(bridge unreachable, request blocked, or the link timed out)`;
  }
  return `${url}: ${m}`;
}

/**
 * The import window (owner 2026-11-18): an import button opens this first — Choose file…,
 * Paste JSON, Cancel — because on Android the file picker is the system's full-screen
 * browser with no Cancel. Spread into a component with the name of its import method,
 * which takes the JSON text and resolves to an error message (shown in the window) or
 * null (done: the window closes). Markup: partials/import_window.html.
 */
function importWindowMixin(submit) {
  return {
    impWin: { open: false, text: '', msg: '', busy: false },
    openImportWindow() { this.impWin = { open: true, text: '', msg: '', busy: false }; },
    closeImportWindow() { this.impWin.open = false; },
    impPickFile() { this.$refs.impWinFile.click(); },
    async impFileChosen(ev) {
      const file = ev.target.files[0];
      ev.target.value = '';
      if (!file) return;                       // the picker was backed out of: stay here
      await this._impSubmit(await file.text());
    },
    async impPasteSubmit() { await this._impSubmit(this.impWin.text); },
    async _impSubmit(text) {
      this.impWin.busy = true;
      this.impWin.msg = '';
      try {
        const err = await this[submit](text);
        if (err) this.impWin.msg = err; else this.impWin.open = false;
      } catch (e) {
        this.impWin.msg = String((e && e.message) || e);
      } finally { this.impWin.busy = false; }
    },
  };
}

function socColour(soc) {
  if (soc == null) return 'var(--text-muted)';
  if (soc >= 80) return 'var(--ok)';
  if (soc >= 30) return 'var(--accent)';
  if (soc >= 15) return 'var(--warn)';
  return 'var(--danger)';
}

// Power value colour: battery charge/discharge, grid import/export, solar.
function powerColour(watts, type) {
  if (watts == null) return 'var(--text-muted)';
  if (type === 'battery') return watts < 0 ? 'var(--ok)' : watts > 0 ? 'var(--warn)' : 'var(--text-muted)';
  if (type === 'grid')    return watts > 0 ? 'var(--danger)' : watts < 0 ? 'var(--ok)' : 'var(--text-muted)';
  if (type === 'solar')   return watts > 0 ? 'var(--solar)' : 'var(--text-muted)';
  return 'var(--text-primary)';
}

// ── Main Alpine App ──────────────────────────────────────────
/** The guide page for each tab, relative to the published guide (#306). A tab with no
 *  page of its own opens its place in the Tour. Anchors are the published headings' ids;
 *  tests/test_guide_links.py checks each one against the Markdown source. */
const GUIDE_PAGES = {
  dashboard: 'tour/#the-tabs', battery: 'battery-dispatch/',
  analytics: 'energy-and-costs/#analytics', energy_costs: 'energy-and-costs/#billing-utilities', prices: 'energy-and-costs/#prices-tab',
  smart_dispatch: 'hems/smart-dispatch/',
  solar: 'energy-and-costs/#solar-forecast', scheduler: 'scheduler/',
  circuits: 'tour/#the-tabs', generator: 'generator/', health: 'tour/#the-tabs',
  ha: 'ha-setup-and-notifications/', mqtt: 'home-assistant/', network: 'tour/#the-tabs',
  grid: 'control/#grid-inverter-limits-are-unverified', device: 'tour/#the-tabs',
  control: 'control/', logs: 'tour/#logs', terminal: 'tour/#terminal',
  settings: 'tour/#settings-by-sub-tab',
};

document.addEventListener('alpine:init', () => {

  Alpine.store('app', {
    // ── State ──────────────────────────────────────────────
    summary: {},
    // ── Build freshness ────────────────────────────────────
    // A dashboard tab stays open for days. Poll the asset token and offer a
    // reload when the bridge has been rebuilt, rather than letting someone stare
    // at a fixed bug that is already fixed on disk.
    buildAsset: '',
    newBuild: false,

    dismissedAsset: '',

    async checkBuild() {
      try {
        const v = await (await fetch('api/version', { cache: 'no-store' })).json();
        if (!this.buildAsset) { this.buildAsset = v.asset; return; }
        // Show the modal for a genuinely newer build, unless the user already
        // said "Later" for this exact build (don't nag every 30s).
        if (v.asset && v.asset !== this.buildAsset && v.asset !== this.dismissedAsset) {
          this.pendingAsset = v.asset;
          this.newBuild = true;
        }
      } catch { /* offline or restarting — try again next tick */ }
    },

    pendingAsset: '',
    dismissBuild() { this.dismissedAsset = this.pendingAsset; this.newBuild = false; },
    reloadForBuild() { location.reload(true); },

    // ── Multi-gateway (reads/monitoring) ───────────────────
    gateways: [],
    // Multi-gateway = single view at a time. ALWAYS defaults to the first defined
    // gateway on load (not a persisted selection); the topbar/in-card switcher changes
    // it for the session.
    selectedGateway: (window.FWH_BOOT && window.FWH_BOOT.gateway) || '',   // the default (#383)
    activeTab: localStorage.getItem('fwh-tab') || 'dashboard',

    // The guide page for the tab on screen, so Guide opens what the user is looking at
    // rather than the guide's front page (#306, as the Modbus Bridge). Paths are relative
    // to the published guide; anchors are the published headings' ids.
    guideBase: document.body.dataset.guideUrl || '',
    guideUrl(page) {
      const p = page !== undefined ? page : (GUIDE_PAGES[this.activeTab] || '');
      return this.guideBase + p;
    },

    // Title shown in the topbar. A map, not a ternary chain — the chain it
    // replaced had no arm for battery/device/logs and fell through to a
    // literal 'Health', so three tabs displayed the wrong name.
    // ── mobile bottom nav ── dynamic: as many tabs as fit the width, rest under More.
    // Ordered tab registry (icon = sidebar SVG inner markup) for the DYNAMIC bottom bar.
    _navTabsAll: [
      { key: 'dashboard', title: 'Home', icon: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/> <rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>' },
      { key: 'battery', title: 'Battery', icon: '<rect x="2" y="7" width="18" height="10" rx="2"/><path d="M22 11v2"/><path d="M6 11v2"/>' },
      { key: 'analytics', title: 'Analytics', icon: '<path d="M3 3v18h18"/><path d="M7 14l3-4 3 3 4-6"/>' },
      { key: 'energy_costs', title: 'Billing', icon: '<circle cx="12" cy="12" r="9"/><path d="M14.8 9.5a2.5 2.5 0 0 0-2.3-1.5c-1.4 0-2.5.9-2.5 2s1.1 2 2.5 2 2.5.9 2.5 2-1.1 2-2.5 2a2.5 2.5 0 0 1-2.3-1.5M12 6.5v11"/>' },
      { key: 'smart_dispatch', title: 'Dispatch', icon: '<path d="M3 17l5-5 4 4 8-8"/><path d="M14 8h6v6"/>' },
      { key: 'prices', title: 'Prices', icon: '<path d="M3 20h18"/><path d="M4 16h4v-5h4v3h4V7h4"/>' },
      { key: 'solar', title: 'Solar', icon: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>' },
      { key: 'scheduler', title: 'Schedule', icon: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>' },
      { key: 'circuits', title: 'Circuits', icon: '<path d="M9 2v6"/><path d="M15 2v6"/><path d="M6 8h12v4a6 6 0 0 1-12 0z"/><path d="M12 18v4"/>' },
      { key: 'generator', title: 'Generator', icon: '<rect x="3" y="9" width="18" height="11" rx="2"/><path d="M7 9V6a2 2 0 0 1 2-2h6a2 2 0 0 1 2 2v3"/><path d="M11 13l-2 3h4l-2 3"/>' },
      { key: 'health', title: 'Health', icon: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>' },
      { key: 'ha', title: 'HA', icon: '<path stroke-linecap="round" stroke-linejoin="round" d="M3 11l9-8 9 8"/> <path stroke-linecap="round" stroke-linejoin="round" d="M5 10v10h14V10"/>' },
      { key: 'mqtt', title: 'MQTT', icon: '<circle cx="12" cy="12" r="2"/> <path stroke-linecap="round" d="M16.24 7.76a6 6 0 0 1 0 8.49M7.76 16.24a6 6 0 0 1 0-8.49"/> <path stroke-linecap="round" d="M19.07 4.93a10 10 0 0 1 0 14.14M4.93 19.07a10 10 0 0 1 0-14.14"/>' },
      { key: 'network', title: 'Network', icon: '<circle cx="12" cy="12" r="9"/><path stroke-linecap="round" d="M3 12h18M12 3a15 15 0 0 1 0 18M12 3a15 15 0 0 0 0 18"/>' },
      { key: 'grid', title: 'Grid', icon: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M3 15h18M9 3v18M15 3v18"/>' },
      { key: 'device', title: 'Device', icon: '<rect x="4" y="4" width="16" height="16" rx="2"/> <rect x="9" y="9" width="6" height="6"/> <path stroke-linecap="round" d="M9 1v3M15 1v3M9 20v3M15 20v3M1 9h3M1 15h3M20 9h3M20 15h3"/>' },
      { key: 'control', title: 'Control', icon: '<line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/> <line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/> <line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/> <line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/>' },
      { key: 'logs', title: 'Logs', icon: '<path stroke-linecap="round" stroke-linejoin="round" d="M4 6h16M4 12h16M4 18h10"/>' },
      { key: 'settings', title: 'Settings', icon: '<circle cx="12" cy="12" r="3"/> <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>' },
    ],
    //: Whether this gateway has a generator (1901 genEn OR configured). Device-metric
    //  tabs/columns for absent hardware are hidden rather than showing a permanent 0 W.
    //: First-run setup. `prompt` only controls whether we OFFER it — the wizard is
    //  always reachable from Settings, and skipping never disables anything.
    setup: { state: 'pending', should_prompt: false, steps: [], required_satisfied: false },
    setupDismissed: false,

    //: Bound to the inputs; seeded from the wizard so the fields show the stored value.
    setupExpected: { agates: 1, apowers: 1 },
    setupExpectedError: '',

    async saveSetupExpected() {
      this.setupExpectedError = '';
      try {
        const r = await fetch('api/setup/expected', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(this.setupExpected),
        });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) { this.setupExpectedError = d.detail || `HTTP ${r.status}`; return; }
        await this.loadSetup();
      } catch (e) { this.setupExpectedError = String(e); }
    },

    setupTz: '',
    setupTzError: '',

    // Every IANA zone the browser knows, for a demo site where no aGate can be read.
    allZones() {
      try { return Intl.supportedValuesOf('timeZone'); } catch (e) { return []; }
    },

    async saveSetupTimezone() {
      this.setupTzError = '';
      try {
        const r = await fetch('api/setup/timezone', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ timezone: this.setupTz }),
        });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) { this.setupTzError = d.detail || `HTTP ${r.status}`; return; }
        await this.loadSetup();
      } catch (e) { this.setupTzError = String(e); }
    },

    async loadSetup() {
      try {
        const r = await fetch('api/setup' + this.gwQuery('?'));
        if (r.ok) {
          this.setup = await r.json();
          const step = (this.setup.steps || []).find(s => s.id === 'expected');
          if (step && step.values) this.setupExpected = { ...step.values };
        }
      } catch (e) { /* never block the UI on the wizard */ }
    },

    //: The modal is open on first run and owns that moment. The banner is the quieter
    //  reminder for afterwards — showing both at once says the same thing twice, with one
    //  of them hidden behind the other.
    setupModalOpen: false,

    get setupPrompt() {
      return !!(this.setup.should_prompt && !this.setupDismissed && !this.setupModalOpen);
    },

    //: The result of the last Mark complete / Mark not complete, shown on the Setup card
    //  and kept there (#395). A failure used to look the same as success.
    setupStateMsg: null,

    async setSetupState(value) {
      const DONE = { done: 'Setup marked complete.', pending: 'Setup marked not complete.',
                     skipped: 'Setup skipped.' };
      try {
        const r = await fetch('api/setup/state', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ state: value }),
        });
        const d = await r.json().catch(() => ({}));
        this.setupStateMsg = r.ok
          ? { ok: true, text: DONE[value] || 'Saved.' }
          : { ok: false, text: `Not saved: ${d.detail || 'the bridge refused it'} (HTTP ${r.status}).` };
      } catch (e) {
        // The banner still dismisses locally.
        this.setupStateMsg = { ok: false, text: `Not saved: ${e}` };
      }
      this.setupDismissed = true;
      await this.loadSetup();
    },

    //: Is the generator FEATURE switched on (1901 genEn)? Gates generator METRICS only
    //  (a permanent 0 W otherwise). Never gates the tab: the official app always shows it
    //  so the user can switch it on, and the bridge cannot know what is wired up (#238).
    generatorEnabled: false,
    //: The registry filtered to what this gateway actually has — feeds barMax/barTabs/
    //  overflowTabs and the bottom nav. Generator drops out when no genset is present.
    //: One ordering drives BOTH navs. The sidebar and the bottom bar used to be two
    //  hand-maintained lists that had drifted apart in order AND in naming; they now
    //  read the same registry, differing only in label width (tabTitles = long form
    //  for the sidebar, tab.title = short form for the 64px bar slots).
    //  Pinning: 'dashboard' is locked first and always on, everywhere. 'settings' is
    //  locked on and always second in the SIDEBAR, but floats in the bar order — bar
    //  slots are scarce (~5 on a phone) and Settings is always reachable under More.
    NAV_PIN: { dashboard: 'both', settings: 'sidebar' },
    navPinned(key) { return this.NAV_PIN[key] || ''; },
    navLabel(key) { return this.tabTitles[key] || key; },

    //: Every tab, except Solar when there is none (owner, 2026-11-13): the gateway's API
    //  reports no AC PV ports and no remote solar, or System Setup says none (DC is set
    //  there). Never on a guess (#238): unknown keeps it.
    //  Prices only when prices are known: billing plan, FranklinWH TOU rates or Dynamic tariff (#893, #916).
    get navAvailable() {
      // Device is an advanced tool (owner 2026-12-02, #932): only with Advanced tools on.
      const drop = k => (k === 'solar' && this.solarInstalled === false) || (k === 'prices' && !this.priceSource)
        || (k === 'device' && !this.advancedTools);
      return this._navTabsAll.filter(t => !drop(t.key));
    },
    //: The available tabs this account's role may open (a custom role's tabs; all otherwise).
    get navPermitted() {
      return this.roleTabs ? this.navAvailable.filter(t => this.tabAllowed(t.key)) : this.navAvailable;
    },
    //: A custom role's tabs (standalone, from /api/auth/me); null = every tab. The bridge
    //  refuses the other tabs' data whatever this shows.
    roleTabs: null,
    //: Who is signed in ({username, role, via}), or null when nobody is (Security off).
    me: null,
    userMenuOpen: false,
    async signOut() {
      try { await fetch('api/auth/logout', { method: 'POST' }); } catch (e) { /* signing in again works either way */ }
      location.href = 'signin';
    },
    tabAllowed(key) { return !this.roleTabs || this.roleTabs.includes(key); },
    async _loadRoleTabs() {
      try {
        const r = await fetch('api/auth/me');
        const d = r.ok ? await r.json() : {};
        this.me = d.principal || null;
        this.roleTabs = Array.isArray(d.tabs) ? d.tabs : null;
      } catch (e) { this.roleTabs = null; this.me = null; }
      if (!this.tabAllowed(this.activeTab)) {
        const first = this._navTabsAll.find(t => this.tabAllowed(t.key));
        if (first) this.setActiveTab(first.key);
      }
    },
    //: true / false / null (not known yet), for the active gateway.
    solarInstalled: null,
    async _loadSolarInstalled() {
      if (!this.selectedGateway) { this.solarInstalled = null; return; }
      try {
        const r = await fetch('api/system-setup' + this.gwQuery());
        this.solarInstalled = r.ok ? ((await r.json()).solar_installed ?? null) : null;
      } catch (e) { this.solarInstalled = null; }
      if (this.solarInstalled === false && this.activeTab === 'solar') this.setActiveTab('dashboard');
    },

    //: 'billing' / 'fwh_tou' / 'dynamic', or null: no prices, no Prices tab (#893, #916).
    priceSource: null,
    async _loadPriceSource() {
      try {
        const r = await fetch('api/prices/source' + this.gwQuery('?'));
        // billing / fwh_tou / dynamic, or null: no prices anywhere (#916)
        this.priceSource = r.ok ? ((await r.json()).basis || null) : null;
      } catch (e) { return; }                       // unreachable: keep what it was
      if (!this.priceSource && this.activeTab === 'prices') this.setActiveTab('dashboard');
    },

    navPrefs: [],
    _navDefaults() {
      return this._navTabsAll.map(t => ({ id: t.key, on: true }));
    },
    _loadNavPrefs() {
      let p = null;
      try { p = JSON.parse(localStorage.getItem('fwh-local-nav') || 'null'); } catch (e) { /**/ }
      const def = this._navDefaults();
      const byId = Object.fromEntries(def.map(d => [d.id, d]));
      const out = [];
      (Array.isArray(p) ? p : []).forEach(s => {
        if (byId[s.id]) { out.push({ id: s.id, on: !!s.on }); delete byId[s.id]; }
      });
      // Tabs added in an upgrade append rather than vanish for anyone with saved prefs.
      Object.values(byId).forEach(d => out.push({ ...d }));
      this.navPrefs = out;
    },
    _saveNavPrefs() {
      try { localStorage.setItem('fwh-local-nav', JSON.stringify(this.navPrefs)); } catch (e) { /**/ }
    },
    toggleNavItem(id) {
      if (this.navPinned(id)) return;              // pinned tabs cannot be hidden
      this.navPrefs = this.navPrefs.map(x => x.id === id ? { ...x, on: !x.on } : x);
      this._saveNavPrefs();
    },
    moveNavItem(id, dir) {
      if (this.navPinned(id) === 'both') return;   // dashboard is locked first
      const arr = this.navPrefs;
      const i = arr.findIndex(x => x.id === id);
      const j = i + dir;
      if (i < 0 || j < 0 || j >= arr.length) return;
      if (this.navPinned(arr[j].id) === 'both') return;
      const next = [...arr];
      [next[i], next[j]] = [next[j], next[i]];
      this.navPrefs = next;
      this._saveNavPrefs();
    },
    resetNavPrefs() { this.navPrefs = this._navDefaults(); this._saveNavPrefs(); },

    //: Every available tab in the user's order, pinned-first — the list the cog edits.
    get navOrdered() {
      const by = Object.fromEntries(this.navPermitted.map(t => [t.key, t]));
      const seen = new Set();
      const out = [];
      this.navPrefs.forEach(p => { if (by[p.id] && !seen.has(p.id)) { seen.add(p.id); out.push({ ...by[p.id], on: !!p.on }); } });
      this.navPermitted.forEach(t => { if (!seen.has(t.key)) out.push({ ...t, on: true }); });
      const pin = out.filter(t => this.navPinned(t.key) === 'both');
      return [...pin, ...out.filter(t => this.navPinned(t.key) !== 'both')];
    },

    //: Bottom bar — visible tabs only, in that order.
    get navTabs() { return this.navOrdered.filter(t => t.on || this.navPinned(t.key)); },
    //: Tabs switched off in Customise → Navbar: off the bar, still under More (tour.md).
    get hiddenTabs() { return this.navOrdered.filter(t => !(t.on || this.navPinned(t.key))); },

    //: Sidebar — same list, but Settings is hoisted to second.
    get sidebarTabs() {
      const v = this.navTabs;
      const st = v.find(t => t.key === 'settings');
      if (!st) return v;
      const rest = v.filter(t => t.key !== 'settings');
      return [rest[0], st, ...rest.slice(1)].filter(Boolean);
    },
    bottomTabKeys: ['dashboard', 'battery', 'solar', 'scheduler'],
    // Live viewport width (horizontal only — stable on iOS URL-bar scroll, so no thrash).
    winW: (typeof window !== 'undefined' ? window.innerWidth : 1024),
    // How many bar slots fit: ~64px per button, min 4, max the whole registry.
    get barMax() { return Math.max(4, Math.min(this.navTabs.length + (this.hiddenTabs.length ? 1 : 0), Math.floor((this.winW || 375) / 64))); },
    // Tabs shown on the bar; if not everything fits, the last slot is "More".
    // A hidden tab needs the More slot even when every shown tab would fit.
    get barTabs() { const m = this.barMax, n = this.navTabs.length + (this.hiddenTabs.length ? 1 : 0);
                    return m >= n ? this.navTabs : this.navTabs.slice(0, m - 1); },
    get overflowTabs() { const m = this.barMax, n = this.navTabs.length + (this.hiddenTabs.length ? 1 : 0);
                         return (m >= n ? [] : this.navTabs.slice(m - 1)).concat(this.hiddenTabs); },
    get showMore() { return this.overflowTabs.length > 0; },
    moreOpen: false,
    tabTitles: {
      dashboard: 'Dashboard', control: 'Control', mqtt: 'MQTT',
      settings: 'Settings', health: 'Health', battery: 'Battery',
      circuits: 'Smart Circuits', generator: 'Generator', solar: 'Solar',
      ha: 'Home Assistant', scheduler: 'Scheduler',
      device: 'Device', logs: 'Logs', analytics: 'Analytics', energy_costs: 'Billing & Utilities',
      smart_dispatch: 'Smart Dispatch', prices: 'Prices',
      network: 'Network', grid: 'Grid & Inverter',
    },
    get tabTitle() {
      if (this.activeTab === 'systemview') return 'System view';   // a page under Dashboard (#1084), not a bar tab
      return this.tabTitles[this.activeTab]
        || (this.activeTab || '').replace(/^./, c => c.toUpperCase());
    },
    get moreTabList() { return this.overflowTabs.map(t => [t.key, t.title]); },  // legacy shape

    sidebarCollapsed: false,   // set in init(): collapsed on mobile, saved pref on desktop
    // ── sidebar ────────────────────────────────────────────
    // The nav rail is cramped on a phone, so start it collapsed on narrow screens
    // (the icon rail + hover labels still navigate). On desktop honour a saved
    // preference. A manual toggle persists on desktop only, so a phone session
    // never overwrites the desktop layout choice.
    _mqNarrow: null,
    narrow: false,   // drives sidebar vs bottom-nav (matchMedia + navLayout override)
    terminalOpen: false,   // global terminal drawer (launched from either nav; the drawer syncs)
    toggleTerminal() { if (!this.advancedTools) return; this.terminalOpen = !this.terminalOpen; },

    //: Advanced / admin tools, OFF by default. Gates a CATEGORY, not one button, so
    //  anything later judged admin-only joins this gate rather than inventing its own.
    //  Browser-local for now; when user profiles arrive this becomes a server-side
    //  role and the controls stop depending on which device you happen to be on.
    advancedTools: false,
    setAdvancedTools(on) {
      this.advancedTools = !!on;
      if (!this.advancedTools) this.terminalOpen = false;   // never leave it open behind the gate
      // The Device tab goes with it (#932): never leave it open behind the gate either.
      if (!this.advancedTools && this.activeTab === 'device') this.setActiveTab('dashboard');
      try { localStorage.setItem('fwh-local-advanced', this.advancedTools ? '1' : '0'); } catch (e) { /**/ }
    },
    _loadAdvancedTools() {
      try { this.advancedTools = localStorage.getItem('fwh-local-advanced') === '1'; } catch (e) { /**/ }
      // A Device tab remembered from before, with Advanced tools now off: start on the Dashboard.
      if (!this.advancedTools && this.activeTab === 'device') this.setActiveTab('dashboard');
    },
    // Nav layout override: 'auto' = by width (< 768 = bottom bar; tablets/desktop = sidebar),
    // 'sidebar' / 'bottom' force one regardless of width. Persisted per-browser.
    navLayout: localStorage.getItem('fwh-nav-layout') || 'auto',
    _computeNarrow() {
      if (this.navLayout === 'sidebar') return false;
      if (this.navLayout === 'bottom') return true;
      return this._mqNarrow ? this._mqNarrow.matches
                            : window.matchMedia('(max-width: 699px)').matches;
    },
    initSidebar() {
      // 700 px cutover: phones (<= 699) get the bottom bar; all iPads/desktop get the
      // sidebar by default. The navLayout override wins over this. Keep this number and
      // the matchMedia below in step — the comment said 768 while the query said 699.
      this._mqNarrow = window.matchMedia('(max-width: 699px)');
      const saved = localStorage.getItem('fwh-sidebar-collapsed');
      this.narrow = this._computeNarrow();
      this.sidebarCollapsed = this._mqNarrow.matches ? true : (saved === '1');
      // On a real rotate/resize across the phone boundary (only when Auto), tuck the rail away.
      this._mqNarrow.addEventListener('change', (e) => {
        this.narrow = this._computeNarrow();
        if (e.matches && this.navLayout === 'auto') this.sidebarCollapsed = true;
      });
      // Track width for the dynamic bottom bar (innerWidth doesn't change on vertical scroll).
      window.addEventListener('resize', () => { this.winW = window.innerWidth; });
      // A scroll of the page closes the top-bar menus; a scroll inside one doesn't.
      document.addEventListener('scroll', (e) => {
        if (this.anyTopbarMenuOpen && !(e.target.closest && e.target.closest('.tb-menu'))) this.closeTopbarMenus();
      }, { capture: true, passive: true });
    },
    setNavLayout(v) {
      this.navLayout = (v === 'sidebar' || v === 'bottom') ? v : 'auto';
      localStorage.setItem('fwh-nav-layout', this.navLayout);
      this.narrow = this._computeNarrow();
    },

    // ── First-connection legal disclaimer (unofficial app) ──────────────────
    showDisclaimer: false,

    disclaimer: null,      // { title, lines[], issues_url, docs_url, version, agreed }
    agreedChecked: false,  // the "I have read and agree" checkbox
    _clientId() {
      let id = null;
      try { id = localStorage.getItem('fwh-client-id'); } catch (e) { /* private mode */ }
      if (!id) {
        id = (self.crypto && crypto.randomUUID) ? crypto.randomUUID()
             : 'c-' + Math.abs((Date.now() ^ (this.winW || 0)) >>> 0).toString(36);
        try { localStorage.setItem('fwh-client-id', id); } catch (e) { /* ignore */ }
      }
      return id;
    },
    async _loadDisclaimer() {
      // The DB is the source of truth: once anyone on this installation has agreed, nobody
      // is asked again (#303). The client id only labels the acceptance in the audit record.
      try {
        const cid = encodeURIComponent(this._clientId());
        this.disclaimer = await (await fetch('api/disclaimer?client_id=' + cid)).json();
        if (this.disclaimer && !this.disclaimer.agreed) this.showDisclaimer = true;
      } catch (e) { /* if it can't load, don't block the app */ }
    },
    async ackDisclaimer() {
      this.showDisclaimer = false;
      // Only persist "don't show again" when the user ticked "I agree"; otherwise it
      // reappears next load. When agreed: record in the DB + write the agreement to the log.
      if (this.agreedChecked) {
        try {
          fetch('api/disclaimer/ack', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ client_id: this._clientId() }),
          });
        } catch (e) { /* best-effort */ }
      }
    },
    setSidebar(v) {
      this.sidebarCollapsed = v;
      if (window.matchMedia('(min-width: 700px)').matches) {
        localStorage.setItem('fwh-sidebar-collapsed', v ? '1' : '0');
      }
    },
    toggleSidebar() { this.setSidebar(!this.sidebarCollapsed); },

    theme: localStorage.getItem('fwh-theme') || 'dark',
    accent: localStorage.getItem('fwh-accent') || '',   // '' = default green (#22c55e)
    accents: [
      { name: 'Emerald', color: '#22c55e' },
      { name: 'Ocean',   color: '#06b6d4' },
      { name: 'Sky',     color: '#3b82f6' },
      { name: 'Violet',  color: '#8b5cf6' },
      { name: 'Amber',   color: '#f59e0b' },
      { name: 'Rose',    color: '#f43f5e' },
    ],
    setAccent(color) {
      this.accent = color || '';
      const r = document.documentElement.style;
      const props = ['--accent','--primary-color','--primary-dark','--primary-light','--accent-glow','--border-accent'];
      if (!color) { props.forEach(p => r.removeProperty(p)); localStorage.removeItem('fwh-accent'); return; }
      r.setProperty('--accent', color);
      r.setProperty('--primary-color', color);
      r.setProperty('--primary-dark',  `color-mix(in srgb, ${color} 82%, black)`);
      r.setProperty('--primary-light', `color-mix(in srgb, ${color} 72%, white)`);
      r.setProperty('--accent-glow',   `color-mix(in srgb, ${color} 15%, transparent)`);
      r.setProperty('--border-accent', `color-mix(in srgb, ${color} 32%, transparent)`);
      localStorage.setItem('fwh-accent', color);
    },
    version: '--',
    batteryActive: 'Not Active',   // active WSet force dispatch (topbar Release)
    batteryHeld: [],               // every force this bridge holds (Site view's Release)
    batteryRemaining: null,
    batteryBackend: null,          // the path of that force: 'sunspec' or '17000' (#1167)
    toasts: [],
    _toastId: 0,
    _interval: null,

    // ── real-time caps (global, per-surface; minutes, 0 = no limit) ──
    // Configurable in Settings → Real-time limits; persisted per browser. Reads
    // fall back to liveCapDefaults for any surface the user has not set.
    liveCaps: {},
    // ── dashboard card customisation (show/hide; per browser) ──
    dashCardDefaults: {
      socRing: true, powerFlow: true, battery: true, energyToday: true, energyFlow: true,
      operatingMode: true, diagnostics: true, solarForecast: true, powerHistory: true, livePoints: true,
    },
    dashCardList: [
      ['socRing', 'State of Charge'], ['powerFlow', 'Power Flow'], ['battery', 'Battery'],
      ['energyToday', 'Energy'], ['energyFlow', 'Energy Flow'], ['operatingMode', 'Operating Mode'],
      ['diagnostics', 'Diagnostics'], ['solarForecast', 'Solar Forecast'], ['powerHistory', 'Power History'], ['livePoints', 'Live Points'],
    ],
    dashCards: {},
    //: User-chosen card order (array of keys). Defaults to the dashCardList order; any new
    //  cards not yet in a saved order are appended so an upgrade never drops one.
    dashOrder: [],
    get _dashKeys() { return this.dashCardList.map(c => c[0]); },
    _loadDashCards() {
      try {
        const saved = JSON.parse(localStorage.getItem('fwh-local-dash-cards') || '{}');
        this.dashCards = { ...this.dashCardDefaults, ...(saved && typeof saved === 'object' ? saved : {}) };
      } catch (e) { this.dashCards = { ...this.dashCardDefaults }; }
      try {
        const ord = JSON.parse(localStorage.getItem('fwh-local-dash-order') || '[]');
        const valid = Array.isArray(ord) ? ord.filter(k => this._dashKeys.includes(k)) : [];
        this.dashOrder = [...valid, ...this._dashKeys.filter(k => !valid.includes(k))];
      } catch (e) { this.dashOrder = [...this._dashKeys]; }
    },
    //: CSS `order` for a card so the flat dashboard grid renders in the chosen sequence.
    dashCardStyle(key) {
      // Return an OBJECT, not a string. Alpine merges an object :style property-by-property,
      // so it preserves the `display:none` that x-show sets when the card is hidden. A STRING
      // :style rewrites cssText and wipes that display, so a hidden card kept rendering — most
      // visibly the Diagnostics card (a .metrics-grid, display:grid, not a .card). Same class of
      // bug as the terminal-drawer :style-string clobber.
      const i = this.dashOrder.indexOf(key);
      return { order: String(i < 0 ? 99 : i) };
    },
    //: Ordered [key,label] rows for the customise modal.
    get dashOrderedList() {
      const by = Object.fromEntries(this.dashCardList);
      return this.dashOrder.map(k => [k, by[k]]).filter(r => r[1]);
    },
    _saveDashOrder() {
      try { localStorage.setItem('fwh-local-dash-order', JSON.stringify(this.dashOrder)); } catch (e) { /**/ }
    },
    moveDashCard(key, dir) {
      const i = this.dashOrder.indexOf(key);
      const j = i + dir;
      if (i < 0 || j < 0 || j >= this.dashOrder.length) return;
      const next = [...this.dashOrder];
      [next[i], next[j]] = [next[j], next[i]];
      this.dashOrder = next;
      this._saveDashOrder();
    },
    toggleDashCard(key) {
      this.dashCards = { ...this.dashCards, [key]: !this.dashCards[key] };
      try { localStorage.setItem('fwh-local-dash-cards', JSON.stringify(this.dashCards)); } catch (e) { /**/ }
    },
    resetDashCards() {
      this.dashCards = { ...this.dashCardDefaults };
      this.dashOrder = [...this._dashKeys];
      try {
        localStorage.removeItem('fwh-local-dash-cards');
        localStorage.removeItem('fwh-local-dash-order');
      } catch (e) { /**/ }
    },

    // ── topbar customisation (show/hide + reorder; per browser) ──
    //  Mirrors the Modbus Bridge "Topbar Preferences". The gateway selector and the
    //  connection status are LOCKED (always shown) and intentionally NOT in these lists.
    topbarPrefsOpen: false,
    topbarPrefs: { centre: [], right: [] },
    _topbarDefaults() {
      return {
        centre: [
          { id: 'clock', label: 'Gateway time and your time', on: true },
          { id: 'mode', label: 'Operating mode', on: true },
          { id: 'status', label: 'VPP / Force / Off-grid', on: true },
          { id: 'charge', label: 'Charge state', on: true },
          { id: 'soc', label: 'State of charge', on: true },
          { id: 'latency', label: 'Round-trip latency', on: true },
        ],
        right: [
          { id: 'systemview', label: 'System view', on: true },
          { id: 'cards', label: 'Cards (dashboard)', on: true },
          { id: 'rawkeys', label: 'Raw keys </>', on: true },
          { id: 'refresh', label: 'Refresh', on: true },
          { id: 'theme', label: 'Theme', on: true },
          { id: 'release', label: 'Release', on: true },
          { id: 'user', label: 'Signed-in user', on: true },
        ],
      };
    },
    _loadTopbarPrefs() {
      let p = null;
      try { p = JSON.parse(localStorage.getItem('fwh-local-topbar') || 'null'); } catch (e) { /**/ }
      const def = this._topbarDefaults();
      // Merge saved on/off + order onto defaults so a new item added in an upgrade still shows.
      const merge = (group) => {
        const saved = (p && Array.isArray(p[group])) ? p[group] : [];
        const byId = Object.fromEntries(def[group].map(d => [d.id, d]));
        const out = [];
        saved.forEach(s => { if (byId[s.id]) { out.push({ ...byId[s.id], on: !!s.on }); delete byId[s.id]; } });
        Object.values(byId).forEach(d => out.push({ ...d }));
        return out;
      };
      this.topbarPrefs = { centre: merge('centre'), right: merge('right') };
    },
    _saveTopbarPrefs() {
      try { localStorage.setItem('fwh-local-topbar', JSON.stringify(this.topbarPrefs)); } catch (e) { /**/ }
    },
    _tbItem(id) {
      const p = this.topbarPrefs;
      return (p.centre || []).concat(p.right || []).find(x => x.id === id);
    },
    topbarShow(id) { const it = this._tbItem(id); return it ? it.on : true; },
    topbarOrder(id) {
      let i = (this.topbarPrefs.centre || []).findIndex(x => x.id === id);
      if (i >= 0) return i;                         // centre indicators: 0..n
      i = (this.topbarPrefs.right || []).findIndex(x => x.id === id);
      return i >= 0 ? 100 + i : 999;                // right buttons: always after centre
    },
    toggleTopbarItem(group, id) {
      const arr = this.topbarPrefs[group] || [];
      const next = arr.map(x => x.id === id ? { ...x, on: !x.on } : x);
      this.topbarPrefs = { ...this.topbarPrefs, [group]: next };
      this._saveTopbarPrefs();
    },
    moveTopbarItem(group, id, dir) {
      const arr = this.topbarPrefs[group] || [];
      const i = arr.findIndex(x => x.id === id);
      const j = i + dir;
      if (i < 0 || j < 0 || j >= arr.length) return;
      const next = [...arr];
      [next[i], next[j]] = [next[j], next[i]];
      this.topbarPrefs = { ...this.topbarPrefs, [group]: next };
      this._saveTopbarPrefs();
    },
    resetTopbarPrefs() { this.topbarPrefs = this._topbarDefaults(); this._saveTopbarPrefs(); },

    // ── Customise dialog (#585, as the Modbus Bridge) ──
    //  One dialog for the top bar, the navbar and the Dashboard cards (customise.js).
    //  Saved at once under the keys above; Undo steps back one change at a time.
    showCustomise: false,
    customiseSection: 'topbar',      // topbar | nav | cards
    _custUndo: [],
    openCustomise(section) {
      this.customiseSection = section || 'topbar';
      this._custUndo = [];
      this.topbarPrefsOpen = false;
      this.showCustomise = true;
    },
    custSnapshot() {
      this._custUndo.push(JSON.stringify({ nav: this.navPrefs, top: this.topbarPrefs,
                                           cards: this.dashCards, order: this.dashOrder }));
    },
    get canUndoCustomise() { return this._custUndo.length > 0; },
    undoCustomise() {
      const s = this._custUndo.pop();
      if (!s) return;
      const v = JSON.parse(s);
      this.navPrefs = v.nav; this.topbarPrefs = v.top;
      this.dashCards = v.cards; this.dashOrder = v.order;
      this._saveNavPrefs(); this._saveTopbarPrefs(); this._saveDashOrder();
      try { localStorage.setItem('fwh-local-dash-cards', JSON.stringify(this.dashCards)); } catch (e) { /**/ }
    },
    resetCustomise(section) {
      this.custSnapshot();
      if (section === 'nav') this.resetNavPrefs();
      else if (section === 'cards') this.resetDashCards();
      else this.resetTopbarPrefs();
    },
    //: Put a row at index ``to`` of its list (a drag). Dashboard stays first in the navbar.
    placeTopbarItem(group, id, to) {
      const arr = [...(this.topbarPrefs[group] || [])];
      const from = arr.findIndex(x => x.id === id);
      if (from < 0 || from === to || to < 0 || to >= arr.length) return;
      const [it] = arr.splice(from, 1);
      arr.splice(to, 0, it);
      this.topbarPrefs = { ...this.topbarPrefs, [group]: arr };
      this._saveTopbarPrefs();
    },
    placeNavItem(id, to) {
      if (this.navPinned(id) === 'both') return;
      const keys = this.navOrdered.map(t => t.key);
      const from = keys.indexOf(id);
      const first = keys.filter(k => this.navPinned(k) === 'both').length;
      to = Math.max(first, Math.min(keys.length - 1, to));
      if (from < 0 || from === to) return;
      keys.splice(from, 1);
      keys.splice(to, 0, id);
      const on = Object.fromEntries(this.navPrefs.map(p => [p.id, p.on]));
      this.navPrefs = keys.map(k => ({ id: k, on: on[k] !== undefined ? on[k] : true }));
      this._saveNavPrefs();
    },
    placeDashCard(key, to) {
      const order = [...this.dashOrder];
      const from = order.indexOf(key);
      if (from < 0 || from === to || to < 0 || to >= order.length) return;
      order.splice(from, 1);
      order.splice(to, 0, key);
      this.dashOrder = order;
      this._saveDashOrder();
    },
    liveCapDefaults: { dashboard: 60, battery: 30, solar: 30, circuits: 30, logs: 30 },
    liveCapOptions: [5, 15, 30, 60, 0],
    liveCapSurfaces: [
      { key: 'dashboard', label: 'Dashboard', note: 'live power poll (every 5s)' },
      { key: 'battery',   label: 'Battery',   note: 'Auto / Chart / Watch-live' },
      { key: 'solar',     label: 'Solar',     note: 'Auto-refresh' },
      { key: 'circuits',  label: 'Smart Circuits', note: 'Monitoring Auto-refresh' },
      { key: 'logs',      label: 'Logs',      note: 'live tail (every 10s)' },
    ],
    liveCapLabel(m) { return m > 0 ? m + ' min' : 'no limit'; },
    liveCapMinutes(surface) {
      const c = this.liveCaps[surface];
      return Number.isFinite(c) ? c : (this.liveCapDefaults[surface] || 0);
    },
    setLiveCap(surface, minutes) {
      this.liveCaps = { ...this.liveCaps, [surface]: Number(minutes) };
      try { localStorage.setItem('fwh-live-caps', JSON.stringify(this.liveCaps)); } catch (e) { /* private mode */ }
    },
    _loadLiveCaps() {
      try {
        const raw = JSON.parse(localStorage.getItem('fwh-live-caps') || '{}');
        if (raw && typeof raw === 'object') this.liveCaps = raw;
      } catch (e) { /* corrupt / unavailable — keep defaults */ }
    },
    // Dashboard cap runtime (its poll lives in this store, not a component).
    dashCapped: false,
    _dashStartedAt: null,
    _dashExpired() {
      // Real-time capping DISABLED (2026-09-21) — see live_cap.js. Never auto-pause.
      return false;
    },
    _dashTick() {
      if (this._dashExpired()) { this.dashCapped = true; this._dashStartedAt = null; this._pausePoll(); return; }
      this.poll();
    },
    resumeDashboard() {
      this.dashCapped = false; this._dashStartedAt = Date.now();
      this._resumePoll(); this.poll();
    },

    // ── Connection state (banner + details modal) ──────────
    // poll() used to swallow failures with a console.warn, so if the bridge went
    // away the UI silently served stale data. Track it explicitly instead and
    // surface a banner, mirroring the FWHAI reconnect UX.
    conn: {
      online: true,          // last poll succeeded
      offlineSince: null,    // epoch ms of the first consecutive failure
      attempt: 0,            // consecutive failed attempts
      nextRetryIn: null,     // seconds until the next automatic attempt
      lastError: '',
      detailsOpen: false,
      dismissed: false,      // banner hidden by the user until reconnect
      sessionEnded: false,   // a 401: the session ended; retrying can't fix it
      checks: {              // per-component probe results for the modal
        web:    { label: 'Bridge API',   state: 'ok', detail: '' },
        poller: { label: 'Device poller', state: 'ok', detail: '' },
        agate:  { label: 'aGate · Direct Connect',  state: 'ok', detail: '' },
      },
    },
    _retryTimer: null,
    //: Backoff schedule in seconds; the last value repeats. Short at first so a
    //: container restart recovers quickly, then backs off to stay quiet.
    _retryBackoff: [2, 2, 5, 5, 10, 15, 30],

    // ── Power History (Chart.js) ───────────────────────────
    // Range menu aligned with the FranklinWH Modbus Bridge (Live … 30d).
    histRanges: ['live', '30m', '1h', '2h', '4h', '6h', '8h', '12h', '18h', '24h', '3d', '5d', '7d', '30d'],
    histRange: '6h',
    // Aggregation resolution (matches the Modbus Bridge "Auto" dropdown). Auto = the backend
    // picks a per-span default; else an explicit bucket (raw = no aggregation).
    histBuckets: ['auto', 'raw', '1m', '5m', '15m', '30m', '1h'],
    histBucket: 'auto',
    _bucketSeconds: { auto: null, raw: 0, '1m': 60, '5m': 300, '15m': 900, '30m': 1800, '1h': 3600 },
    histExpanded: false,
    histLoading: false,
    histCustomOpen: false,          // custom "Range…" picker (matches the Modbus Bridge)
    histCustomMsg: null,            // its validation message, shown inside it (#293)
    histCustomStart: '',
    histCustomEnd: '',
    _chart: null,

    histRangeLabel(r) {
      if (r === 'live') return 'Live';
      if (r === 'custom') return 'Custom';
      return r;
    },

    histBucketLabel(b) { return b === 'auto' ? 'Auto' : b === 'raw' ? 'Raw' : b; },

    // `&bucket=` query fragment for the current resolution ('' when Auto → backend default).
    _bucketQuery() {
      const s = this._bucketSeconds[this.histBucket];
      return (s === null || s === undefined) ? '' : '&bucket=' + s;
    },

    // Change resolution and re-load the current range (or custom window).
    setBucket(b) {
      this.histBucket = b;
      if (this.histRange === 'custom') this.applyCustomRange();
      else this.loadHistory(this.histRange);
    },

    _dtLocal(d) {
      const p = (n) => String(n).padStart(2, '0');
      return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
    },

    // Open the custom-range form, seeding sensible defaults (last 24h) if empty.
    openCustomRange() {
      if (!this.histCustomStart || !this.histCustomEnd) {
        const now = new Date();
        this.histCustomStart = this._dtLocal(new Date(now.getTime() - 86400000));
        this.histCustomEnd = this._dtLocal(now);
      }
      this.histCustomMsg = null;
      this.histCustomOpen = true;
    },

    // Apply an explicit start/end window (bucketed to ~300 points by the backend).
    async applyCustomRange() {
      if (!this.histCustomStart || !this.histCustomEnd) return;
      const start = Math.floor(new Date(this.histCustomStart).getTime() / 1000);
      const end = Math.floor(new Date(this.histCustomEnd).getTime() / 1000);
      // Shown in the popover, which stays open to fix it (#293).
      if (!(end > start)) { this.histCustomMsg = { kind: 'danger', text: 'End must be after start' }; return; }
      this.histCustomMsg = null;
      this.histRange = 'custom';
      this.histCustomOpen = false;
      this.histLoading = true;
      try {
        if (!this.selectedGateway) return;
        const gwq = this.gwQuery('&');
        // Explicit bucket if chosen; else ~300 points across the custom window.
        const bq = this.histBucket === 'auto' ? '&points=300' : this._bucketQuery();
        const r = await fetch(`api/metrics?start=${start}&end=${end}${bq}${gwq}`);
        const d = await r.json();
        this.renderChart(d.series || []);
      } catch (e) {
        console.warn('[Bridge] custom range load failed:', e.message);
      } finally {
        this.histLoading = false;
      }
    },
    _histInterval: null,
    _hidden: false,   // browser tab backgrounded (visibilitychange) — pause heavy work
    _booted: false,       // first paint done — a roster change may now drive the UI
    _gwIntervalMs: 0,     // current roster cadence (10s with no gateway, 120s with one)
    _gwInterval: null,
    _lastSeries: [],                 // last-loaded series (for client-side CSV export)

    // ── Display units (client-side only; localStorage, no server round-trip) ─
    powerUnit: localStorage.getItem('fwh-power-unit') || 'W',   // 'W' | 'kW'
    tempUnit: localStorage.getItem('fwh-temp-unit') || 'C',     // 'C' | 'F' | 'both'
    showRawKeys: localStorage.getItem('fwh-show-keys') === '1', // show raw key/cmdType by labels
    siteTzOffsetMin: null,   // aGate-local UTC offset (min) for time axes; null = fall back to browser tz
    siteTzLabel: '',
    siteTzShort: '',         // the site zone's short name for alert/Troubleshoot times (#728)
    clockNow: Date.now(),    // the top bar's clock (#50, #148), ticked every 30 s
    hostTzOffsetMin: null,   // integration-host UTC offset (min) for system-of-record times
    hostTzLabel: '',

    // ── Live Points (on-demand raw power_flow; NOT auto-polled) ─────────────
    livePoints: null,
    livePointsOpen: false,
    livePointsLoading: false,

    // ── Field-schema + command catalog (loaded once; label/group raw fields) ─
    // Shared by the Device tab and Live Points so their labelling can't drift.
    fieldSchema: {},   // raw_key -> { label, group, unit }
    catalog: {},       // cmd name -> { description, cmd, write }

    // ── Lifecycle ──────────────────────────────────────────
    init() {
      document.documentElement.setAttribute('data-theme', this.theme);
      this._openNavGroup(this.activeTab);   // the page it opens on shows its parts (#926)
      this._loadDisclaimer();   // first-connection legal-disclaimer modal (once per browser)
      if (this.accent) this.setAccent(this.accent);   // restore custom accent
      // A live polling UI WILL hit transient network failures (a bridge restart, flaky aGate
      // wifi). Those reject background fetches; without a handler each becomes a red
      // "Unhandled Promise Rejection: [object Object]" flood in the console. De-noise
      // NETWORK rejections only (log once, concisely) — real programming errors fall through
      // and still surface. See DEF-BROWSER-MEMORY / console-noise.
      if (!window._fwhRejHandler) {
        window._fwhRejHandler = true;
        window.addEventListener('unhandledrejection', (ev) => {
          const r = ev.reason;
          const msg = String((r && (r.message || r)) || '');
          if (/load failed|failed to fetch|networkerror|could not connect|network connection was lost|the request timed out/i.test(msg)) {
            console.warn('[Bridge] background request failed (transient network):', msg);
            ev.preventDefault();   // expected blip — don't treat as a fatal unhandled error
          }
        });
      }
      this._loadLiveCaps();
      this._loadDashCards();
      this._loadAdvancedTools();
      this._loadTopbarPrefs();
      this._loadNavPrefs();
      this._loadRoleTabs();
      this.initSidebar();
      // A tap on a bridge notification opens it on a tab: #<tab>, #logs/<view> or
      // #troubleshoot/<gateway> (notify_links.py). After the other stores have registered.
      // Start page (#926): System view is a page since #1084, opened here rather than by
      // the package (inline mode leaves Start on to the host).
      if (this.startPage === 'systemview') this.setActiveTab('systemview');
      setTimeout(() => this.openFromHash(), 0);
      window.addEventListener('hashchange', () => this.openFromHash());
      // Static labelling metadata — fetch once (no device I/O, cheap, cached).
      this.loadFieldSchema();
      this.loadCatalog();
      this.loadReserveProvider();   // is reserve editable? (cloud provider present)
      // Roster is on the same slow cadence as history — load once, then refresh slowly.
      this.loadGateways();
      this._loadGeneratorInstalled();
      this._loadSolarInstalled();
      this._loadPriceSource();
      this.poll();
      this._dashStartedAt = Date.now();
      this._interval = setInterval(() => this._dashTick(), 10000);
      this._clockTimer = setInterval(() => { this.clockNow = Date.now(); }, 30000);
      // History is heavier than the 5s poll — load once, then refresh slowly.
      this.loadSiteTz();
      this.loadSetup();
      this.loadHostTz();
      this.loadHistory(this.histRange);
      // Only refresh the Power History chart while the dashboard is visible — recreating it
      // on a hidden canvas every 60s is pure churn (DEF-BROWSER-MEMORY).
      this._histInterval = setInterval(() => { if (this.activeTab === 'dashboard' && !this._hidden) this.loadHistory(this.histRange); }, 90000);
      this._gwIntervalMs = 120000;
      this._gwInterval = setInterval(() => { if (!this._hidden) this.loadGateways(); }, 120000);
      // Everything above is the first paint; from here a roster change must drive the UI
      // itself rather than waiting for the user to touch the switcher.
      this._booted = true;
      this._tuneGatewayPoll();
      this.pollBattery();
      this._batInterval = setInterval(() => { if (!this._hidden) this.pollBattery(); }, 15000);
      // Pause polling + free the Power History canvas while the browser tab is BACKGROUNDED —
      // Safari reloads hidden tabs holding 'significant memory' (DEF-BROWSER-MEMORY). Resume +
      // refresh on return. Respects the dashboard idle-cap (don't auto-resume a capped session).
      document.addEventListener('visibilitychange', () => {
        if (document.hidden) {
          this._hidden = true;
          this._pausePoll();
          if (this._chart) { this._chart.destroy(); this._chart = null; }
        } else {
          this._hidden = false;
          this._shownAt = Date.now();
          if (!this.dashCapped) { this._resumePoll(); this.poll(); }
          if (this.activeTab === 'dashboard') this.loadHistory(this.histRange);
          if (this.activeTab === 'battery') this.pollBattery();
        }
      });
      this.checkBuild();                                   // record the token now
      this._buildInterval = setInterval(() => this.checkBuild(), 60000);
    },

    // ── Multi-gateway ──────────────────────────────────────
    async loadGateways() {
      try {
        const r = await fetch('api/gateways');
        if (!r.ok) return;
        const list = await r.json();
        const hadNone = !this.gateways.length;
        const known = new Set(this.gateways.map(g => g.id));
        this.gateways = Array.isArray(list) ? list : [];
        // The active gateway: the default (listed first) when the page opens (#383), and
        // again whenever the active one is removed, disabled, offline or stopped for its
        // identity (#381). Owner rule, 2026-10-29.
        const usable = g => g && g.enabled !== false && g.link_state !== 'down' && !g.identity_error;
        const pick = this.gateways.find(g => g.is_default && g.enabled !== false)
                  || this.gateways.find(g => g.enabled !== false) || this.gateways[0];
        const prev = this.selectedGateway;
        let next = usable(this.gateways.find(g => g.id === prev)) ? prev : ((pick && pick.id) || '');
        // A real gateway wins over a mock (#924): when one appears while the page is on a
        // mock, move to it.
        const onMock = (this.gateways.find(g => g.id === next) || {}).is_mock;
        const newReal = !hadNone && this.gateways.find(g => !known.has(g.id) && !g.is_mock && usable(g));
        if (onMock && newReal) next = newReal.id;
        this.selectedGateway = next;
        // Selecting a gateway is not just setting a variable — it has to REFETCH. This
        // assignment used to be the whole of it, so when the first gateway appeared (a
        // fresh install, or one added in the wizard) the id changed silently and the
        // dashboard sat on its empty state until something else happened to poll. Picking
        // the same gateway from the switcher worked, because that path calls
        // selectGateway() — which is exactly the difference, and exactly why it looked
        // like "it only works if I touch it".
        if (next && next !== prev && this._booted) this.selectGateway(next);
        // The site zone belongs to the SELECTED gateway (#144). loadSiteTz() first runs at
        // boot, before this list exists, when gwQuery() is '' and the bridge answers with
        // the DEFAULT gateway's zone (a mock's, on the owner's site). Reload it whenever
        // the selection it was read for is no longer the selection.
        if (this._siteTzFor !== this._siteTzKey()) this.loadSiteTz();
        if (hadNone !== !this.gateways.length) this._tuneGatewayPoll();
      } catch (e) {
        console.warn('[Bridge] gateways load failed:', e.message);
      }
    },

    // With NO gateway there is nothing to show and every second of staleness is the whole
    // screen, so look often. Once one exists the roster is near-static again — a 120s
    // cadence is plenty, and the per-gateway polling carries the live data.
    _tuneGatewayPoll() {
      const want = this.gateways.length ? 120000 : 10000;
      if (this._gwIntervalMs === want) return;
      this._gwIntervalMs = want;
      if (this._gwInterval) clearInterval(this._gwInterval);
      this._gwInterval = setInterval(() => { if (!this._hidden) this.loadGateways(); }, want);
    },

    //: Whether the selected gateway's generator feature is on (per-gateway). Cheap 1901 read.
    async _loadGeneratorInstalled() {
      if (!this.selectedGateway) { this.generatorEnabled = false; return; }
      try {
        const r = await (await fetch('api/generator' + this.gwQuery())).json();
        this.generatorEnabled = !!(r && r.enabled);
      } catch (e) { this.generatorEnabled = false; }
    },
    async openAllGateways() {
      this.allGw.open = true;
      await this._loadAllGateways();
      clearInterval(this._allGwTimer);
      this._allGwTimer = setInterval(() => {
        if (!this.allGw.open) { clearInterval(this._allGwTimer); return; }
        if (!this._hidden) this._loadAllGateways();
      }, 10000);
    },
    closeAllGateways() { this.allGw.open = false; clearInterval(this._allGwTimer); },
    async _loadAllGateways() {
      try {
        const [g, s] = await Promise.all([fetch('api/gateways'), fetch('api/site/status')]);
        if (!g.ok || !s.ok) throw new Error(`HTTP ${g.ok ? s.status : g.status}`);
        this.allGw.rows = await g.json();
        this.allGw.totals = await s.json();
        this.allGw.error = '';
      } catch (e) {
        this.allGw.error = 'Could not load the gateways: ' + e.message;   // shown in the modal
      }
    },
    // The site row's SoC from the bridge: weighted by each gateway's capacity (#358).
    get allGwSoc() {
      const v = (this.allGw.totals || {}).soc;
      return typeof v === 'number' ? Math.round(v) : null;
    },
    allGwCount(status) { return (this.allGw.rows || []).filter(r => r.poll_status === status).length; },
    pickFromAll(row) {
      if (!row.enabled) return;            // a disabled gateway is not registered: nothing to show
      this.closeAllGateways();
      if (row.id !== this.selectedGateway) this.selectGateway(row.id);
    },
    //: The gateway menu's SoC (#373): the last value read, not live. When the reading is
    //  older than the poll interval allows (one poll may still be running), its age is
    //  added: "55% · 4 min ago". Empty when the gateway has no SoC yet.
    gwSocText(g) {
      if (typeof g.soc !== 'number') return '';
      const pct = `${Math.round(g.soc)}%`;
      const age = g.last_poll_ts ? Date.now() / 1000 - g.last_poll_ts : null;
      const old = g.stale || age === null || age > 2 * (g.poll_interval || 30);
      return old && g.last_poll_ts ? `${pct} · ${this.agoText(g.last_poll_ts)}` : pct;
    },
    agoText(ts) {
      if (!ts) return '—';
      const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
      return s < 60 ? `${s}s ago` : s < 3600 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`;
    },
    selectGateway(id) {
      this.selectedGateway = id;
      this.linkState = null; this.linkVia = null; this.status.rows = []; this.status.loaded = 0;   // the pill's
      this.poll();
      this._loadGeneratorInstalled();   // generator presence is per-gateway
      this._loadSolarInstalled();       // so is solar
      this.loadSiteTz();                  // the site zone is per-gateway too (#144)
      this.loadHistory(this.histRange);   // history is scoped per-gateway (by serial)
      this.pollBattery();                 // the topbar Release is per-gateway too (#349)
    },

    // Query-string fragment that scopes a device call to the SELECTED gateway — only
    // when there's more than one gateway and one is selected. Single-gateway returns ''
    // so no ?gateway is sent and behaviour is identical to today. ``sep`` is '?' when it
    // starts the query string, '&' when appended after an existing param.
    // Every call that acts on an aGate names it: the bridge has no default gateway (#379).
    // '' only before any gateway exists, and nothing per-gateway is fetched then.
    // #1107: minutes since the mode list was read, when that is longer than one read
    // interval (300 s) plus a poll's slack: a read failed and the last mode is kept.
    modeAgeMin() {
      const a = this.summary && this.summary.mode && this.summary.mode.read_age_s;
      return a != null && a > 360 ? Math.floor(a / 60) : 0;
    },

    gwQuery(sep = '?') {
      return this.selectedGateway ? `${sep}gateway=${encodeURIComponent(this.selectedGateway)}` : '';
    },

    // Selected gateway's model (e.g. "aGate X-01-AU" from devicedb / SyHdVersion) + country.
    get gwModel() {
      const g = this.gateways.find(x => x.id === this.selectedGateway) || this.gateways[0];
      if (!g) return '';
      return (g.model && g.model !== 'aGate') ? g.model : (g.model || '');
    },
    /** "retailer" where the site is in Australia or New Zealand, else "utility" (#930,
     *  owner 2026-12-02): from the gateway model's country or the site's zone. */
    get retailerWord() {
      const zone = this.siteTzLabel || '';
      const anz = ['AU', 'NZ'].includes(this.gwModelCountry)
        || zone.startsWith('Australia/') || zone.includes('Auckland') || zone.includes('Chatham');
      return anz ? 'retailer' : 'utility';
    },
    get RetailerWord() { const w = this.retailerWord; return w[0].toUpperCase() + w.slice(1); },
    get gwModelCountry() {
      const g = this.gateways.find(x => x.id === this.selectedGateway) || this.gateways[0];
      return (g && g.model_country) || '';
    },

    /** Poll the battery force state so the topbar can show a global Release. Cheap
     *  (in-memory active + cached availability): it never opens the aGate's :502 (#223),
     *  so it must not ask for ?refresh=1. */
    async pollBattery() {
      if (!this.selectedGateway) return;
      try {
        const d = await (await fetch('api/battery/command' + this.gwQuery('?'))).json();
        this.batteryHeld = d.held || [];
        this.batteryActive = d.active || 'Not Active';   // the gateway on screen
        this.batteryRemaining = d.remaining_s ?? null;
        this.batteryBackend = this.batteryActive !== 'Not Active' ? (d.backend || 'sunspec') : null;
      } catch (e) { /* leave last value */ }
    },
    //: The force with its path, as people read it: "Force Charge (Modbus extensions)".
    get batteryActiveText() {
      if (!this.batteryActive || this.batteryActive === 'Not Active') return 'Not Active';
      return this.batteryActive + (this.batteryBackend === '17000' ? ' (Modbus extensions)'
                                                                     : ' (Modbus SunSpec)');
    },
    //: The registers that force sits in, for the FORCE pill's hover text.
    get batteryRegsText() {
      return this.batteryBackend === '17000' ? 'registers 17022–17027' : 'Model 704 WSet';
    },
    /** Release the force on the gateway on screen. */
    async releaseBattery() {
      const targets = [{ q: this.gwQuery('?'), what: this.batteryActiveText,
                         backend: this.batteryBackend || 'sunspec' }];
      if (!targets.length) return;
      if (!await this.confirmDialog(
            `Release ${targets.length > 1 ? 'these battery forces' : 'the battery force'} and return to normal operation?\n\n`
            + targets.map(t => '• ' + t.what).join('\n'),
            { title: 'Release force dispatch', danger: true })) return;
      const failed = [];
      for (const t of targets) {
        try {
          const r = await fetch('api/battery/command' + t.q, { method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ slug: 'battery_command', value: 'Release', backend: t.backend }) });
          const d = await r.json();
          if (!(r.ok && d.ok)) failed.push(`${t.what}: ${d.result || d.detail || r.status}`);
        } catch (e) { failed.push(`${t.what}: ${e.message}`); }
      }
      if (failed.length) this.toast('Release failed — ' + failed.join('; '), 'error');
      else { this.batteryActive = 'Not Active'; this.batteryRemaining = null; this.batteryBackend = null; this.toast('Battery released', 'success'); }
      this.pollBattery();
    },

    //: Every fetch in this app had NO timeout. Over a VPN or a flaky link a request
    //  can hang for minutes with no feedback at all — which is why "Probing…" never
    //  finished and why pressing Retry Now looked like it did nothing: the retry fired
    //  a poll that hung exactly like the one before it. A request that cannot complete
    //  must fail loudly rather than wait silently.
    async fetchTimeout(url, ms = 15000, opts = {}) {
      const ctl = new AbortController();
      const t = setTimeout(() => ctl.abort(), ms);
      try {
        return await fetch(url, { ...opts, signal: ctl.signal });
      } catch (e) {
        if (e && e.name === 'AbortError') {
          throw new Error(`timed out after ${Math.round(ms / 1000)}s`);
        }
        throw e;
      } finally { clearTimeout(t); }
    },

    async poll() {
      try {
        // No gateway yet (a fresh install): nothing to read, and nothing is asked (#265).
        if (!this.selectedGateway) {
          this.summary = { ...(this.summary || {}), ok: false, error: 'no gateway configured' };
          this._noteConnOk(this.summary);
          return;
        }
        const r = await this.fetchTimeout(`api/gateways/${encodeURIComponent(this.selectedGateway)}/summary`);
        if (r.status === 401) { this._noteSessionEnded(); return; }
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const d = await r.json();
        // Keep last-good mode/power if a (transient) response lacks them, so the
        // operating-mode section + cards never blank between polls (no flicker).
        const prev = this.summary || {};
        if (!(d.mode && d.mode.modes && d.mode.modes.length) && prev.mode) d.mode = prev.mode;
        if (!(d.power && Object.keys(d.power).length) && prev.power) d.power = prev.power;
        this.summary = d;
        this._noteConnOk(d);
      } catch (e) {
        // Keep the last known summary on error — don't blank the UI — but do say so.
        console.warn('[Bridge] poll failed:', e.message);
        this._noteConnFail(e);
      }
    },

    // ── Connection tracking ────────────────────────────────
    _noteConnOk(summary) {
      const wasOffline = !this.conn.online;
      this.conn.online = true;
      this.conn.attempt = 0;
      this.conn.offlineSince = null;
      this.conn.nextRetryIn = null;
      this.conn.lastError = '';
      this.conn.dismissed = false;     // a fresh outage should show again
      this.conn.sessionEnded = false;
      this._soft401 = false;
      this.conn.checks.web = { label: 'Bridge API', state: 'ok', detail: 'responding' };
      // The bridge answered, so distinguish "bridge up, device down" from a full outage.
      const deviceOk = summary && summary.ok === true;
      this.conn.checks.agate = {
        label: 'aGate · Direct Connect',
        state: deviceOk ? 'ok' : 'fail',
        detail: deviceOk ? `${summary.latency_ms ?? '?'} ms`
                         : (summary && summary.error) || 'not responding',
      };
      this.conn.checks.poller = {
        label: 'Device poller',
        state: summary && summary.stale ? 'warn' : 'ok',
        detail: summary && summary.stale ? 'serving stale data' : 'fresh',
      };
      this._softFail = false;
      if (wasOffline) {
        this._clearRetry();
        this._resumePoll();
        // The connection details panel shows the state itself; no toast behind it (#293).
        if (!this.conn.detailsOpen) this.toast('Reconnected to the bridge', 'success');
      }
    },

    _pausePoll() {
      if (this._interval) { clearInterval(this._interval); this._interval = null; }
    },

    _resumePoll() {
      if (!this._interval) this._interval = setInterval(() => this._dashTick(), 10000);
    },

    _noteConnFail(err) {
      // One slow or failed answer is not a lost connection: just after a start the
      // bridge's first summaries wait on a fresh device read and can pass the 15 s
      // timeout (#113). Only the SECOND consecutive failure declares the bridge offline.
      if (this.conn.online && !this._softFail) {
        this._softFail = true;
        this.conn.lastError = (err && err.message) || String(err);
        return;
      }
      if (this.conn.online) {
        this.conn.online = false;
        this.conn.offlineSince = Date.now();
        this.conn.attempt = 0;
        // Hand pacing to the backoff timer. Leaving the 5s loop running would
        // double-poll alongside it, inflate the attempt count, and make the
        // "next retry in Ns" countdown a lie.
        this._pausePoll();
      }
      this.conn.attempt += 1;
      this.conn.lastError = (err && err.message) || String(err);
      // The bridge itself is unreachable, so nothing behind it can be assessed.
      this.conn.checks.web = { label: 'Bridge API', state: 'fail', detail: this.conn.lastError };
      this.conn.checks.poller = { label: 'Device poller', state: 'unknown', detail: 'waiting…' };
      this.conn.checks.agate = { label: 'aGate · Direct Connect', state: 'unknown', detail: 'waiting…' };
      this._scheduleRetry();
    },

    //: A 401 is a session that ended, not a bridge outage (owner 2026-12-06: "HTTP 401",
    //  Attempt 7, retrying forever). Under Home Assistant ingress it is the Supervisor's
    //  ingress session, which lapses 15 minutes after the last request (polls pause while
    //  the tab is hidden); the Home Assistant page that hosts the panel starts a new one
    //  when it loads, and renews it when shown again. With Security on, the HTTPS port
    //  answers 401 once the sign-in ended. One 401 may be the panel's renewal racing our
    //  poll, so only a second in a row ends the session: no more retries, and the overlay
    //  says why with one button (Reload or Sign in).
    _soft401: false,
    _shownAt: 0,          // when the tab was last shown again (visibilitychange)
    _noteSessionEnded() {
      if (this.conn.online && !this._soft401 && !this.conn.sessionEnded) {
        this._soft401 = true;
        this.conn.lastError = 'HTTP 401';
        return;
      }
      if (this.conn.online) {
        this.conn.online = false;
        this.conn.offlineSince = Date.now();
      }
      this._pausePoll();
      this._clearRetry();
      this.conn.nextRetryIn = null;
      this.conn.lastError = 'HTTP 401';
      this.conn.checks.web = { label: 'Bridge API', state: 'fail', detail: 'HTTP 401 — session ended' };
      this.conn.checks.poller = { label: 'Device poller', state: 'unknown', detail: '—' };
      this.conn.checks.agate = { label: 'aGate · Direct Connect', state: 'unknown', detail: '—' };
      const first = !this.conn.sessionEnded;
      this.conn.sessionEnded = true;
      if (first) { this.conn.dismissed = false; this.conn.detailsOpen = true; }
      // Shown again after the background and still 401 after the panel had its chance:
      // reload the Home Assistant page once (at most once a minute, so never a loop).
      if (this.sessionMode === 'ingress' && this._framed()
          && Date.now() - this._shownAt < 30000) {
        let last = 0;
        try { last = Number(sessionStorage.getItem('fwh-401-reload')) || 0; } catch (e) { /* blocked */ }
        if (Date.now() - last > 60000) {
          try { sessionStorage.setItem('fwh-401-reload', String(Date.now())); } catch (e) { /* blocked */ }
          this.reloadHost();
        }
      }
    },

    get sessionMode() {
      if (location.pathname.includes('/api/hassio_ingress/')) return 'ingress';
      return location.protocol === 'https:' ? 'signin' : 'reload';
    },
    get sessionActionLabel() { return this.sessionMode === 'signin' ? 'Sign in' : 'Reload'; },
    get sessionEndedText() {
      if (this.sessionMode === 'ingress') {
        return this._framed()
          ? "Home Assistant's session for this app ended (it lapses 15 minutes after the last "
            + 'request, for example while the tab or device slept). Reload starts a new one.'
          : "Home Assistant's session for this app ended. Open the app from the Home Assistant "
            + 'sidebar, then reload this tab.';
      }
      if (this.sessionMode === 'signin') return 'Your sign-in ended. Sign in again to carry on.';
      return 'The bridge says this browser is not signed in (HTTP 401). Reload the page.';
    },
    _framed() {
      try { return window.top !== window; } catch (e) { return true; }
    },
    //: Reload the page that hosts the panel (Home Assistant), else this page.
    reloadHost() {
      try {
        if (this._framed() && window.top.location.host === location.host) {
          window.top.location.reload();
          return;
        }
      } catch (e) { /* another origin: reload this page */ }
      location.reload();
    },
    sessionAction() {
      if (this.sessionMode === 'signin') {
        location.href = 'signin?next=' + encodeURIComponent(location.pathname + location.search);
      } else {
        this.reloadHost();
      }
    },

    _retryDelay() {
      const b = this._retryBackoff;
      return b[Math.min(this.conn.attempt - 1, b.length - 1)] ?? b[b.length - 1];
    },

    _scheduleRetry() {
      this._clearRetry();
      this.conn.nextRetryIn = this._retryDelay();
      // Tick the countdown every second so the modal shows real progress rather
      // than a static number.
      this._retryTimer = setInterval(() => {
        if (this.conn.nextRetryIn > 0) this.conn.nextRetryIn -= 1;
        if (this.conn.nextRetryIn <= 0) { this._clearRetry(); this.poll(); }
      }, 1000);
    },

    _clearRetry() {
      if (this._retryTimer) { clearInterval(this._retryTimer); this._retryTimer = null; }
    },

    retryNow() {
      this._clearRetry();
      this.conn.nextRetryIn = 0;
      this.poll();
    },

    dismissConnBanner() {
      this.conn.dismissed = true;
      this.conn.detailsOpen = false;
    },

    get connOfflineFor() {
      if (!this.conn.offlineSince) return '';
      const s = Math.max(0, Math.round((Date.now() - this.conn.offlineSince) / 1000));
      if (s < 60) return `${s}s`;
      const m = Math.floor(s / 60);
      return m < 60 ? `${m}m ${s % 60}s` : `${Math.floor(m / 60)}h ${m % 60}m`;
    },

    get connOfflineSinceLabel() {
      // THIS BROWSER noticed the bridge stop answering (offlineSince is Date.now()),
      // so it is rendered in the viewer's zone. It had been formatted in the HOST
      // zone, which showed "offline since 6:12" on a phone reading 8:12 — the same
      // instant, described in a clock the reader is not holding.
      if (!this.conn.offlineSince) return '';
      return new Date(this.conn.offlineSince).toLocaleTimeString([],
        { hour: 'numeric', minute: '2-digit', second: '2-digit', hour12: true });
    },

    // ── Getters ────────────────────────────────────────────
    get isOnline() {
      return this.summary && this.summary.ok === true;
    },

    // ── Connection pill + Status dialog (owner 2026-12-05) ──────────────────
    //: The pill's state from /api/status (link_state, worked out by the bridge from the
    //  poller), set by the alerts poll. Until it has answered, the summary decides.
    linkState: null,
    linkLabels: { starting: 'Starting up', online: 'Online', reconnecting: 'Reconnecting',
                  offline: 'Offline', paused: 'Paused', rebooting: 'Rebooting' },
    linkLevels: { starting: 'warn', online: 'ok', reconnecting: 'warn', offline: 'error',
                  paused: 'warn', rebooting: 'warn' },
    get linkKey() {
      if (this.linkState) return this.linkState;
      return this.isOnline ? 'online' : (this.summary && this.summary.ok === false ? 'offline' : 'starting');
    },
    get linkLabel() { return this.linkLabels[this.linkKey] || 'Offline'; },
    //: /api/status `link` (#1183): the link the aGate uses and, on Wi-Fi, the network's
    //  name, or the network a join is still being checked for.
    linkVia: null,
    //: "Wi-Fi Home", "Wi-Fi · joining Home", "Ethernet", "4G"; '' when not known.
    get linkViaText() {
      const v = this.linkVia;
      if (!v || !v.via) return '';
      if (v.via !== 'Wi-Fi') return v.via;
      if (v.wifi_joining) return 'Wi-Fi · joining ' + v.wifi_joining;
      return v.wifi_ssid ? 'Wi-Fi ' + v.wifi_ssid : 'Wi-Fi';
    },
    //: The same without the network's name, for the top bar pill: a name can be long, so it
    //  is in the pill's hover text and the Status dialog only (owner, 2026-12-14).
    get linkViaShort() {
      const v = this.linkVia;
      if (!v || !v.via) return '';
      if (v.via !== 'Wi-Fi') return v.via;
      return v.wifi_joining ? 'Wi-Fi · joining' : 'Wi-Fi';
    },
    //: One colour code for events (#1181): 'fail', 'user' (a person stepping in on the
    //  battery), 'resume', or '' for a routine row. ``e`` is an Audit trail row
    //  ({action, ok, source}), a schedule History row ({status, result}) or a Bridge log
    //  line ({level, message}). The classes are ev-fail / ev-user / ev-resume.
    eventKind(e) {
      if (!e) return '';
      const text = String(e.result || e.message || e.detail || '');
      const byHand = /\b(stopped|released|paused) by \S|released when the schedule was deleted|stopped by hand|released from (Home Assistant|a notification)/;
      if ('action' in e) {                                          // Audit trail
        if (e.ok === 0 || e.ok === false) return 'fail';
        if (e.action === 'schedule_resume') return 'resume';
        if (['schedule_stop', 'schedule_delete', 'schedule_pause'].includes(e.action)) return 'user';
        if (['battery_command', 'release'].includes(e.action) && ['ui', 'ha', 'widget'].includes(e.source)) return 'user';
        return '';
      }
      if ('status' in e) {                                          // schedule History
        if (['error', 'orphan'].includes(e.status)) return 'fail';
        if (e.status === 'resumed') return 'resume';
        if (['stopped', 'paused', 'deleted', 'manual'].includes(e.status)) return 'user';
        if (e.status === 'dispatch-end' && byHand.test(text)) return 'user';
        return '';
      }
      const lvl = String(e.level || '').toUpperCase();              // Bridge log
      if (lvl === 'ERROR' || lvl === 'CRITICAL') return 'fail';
      // A control is logged at WARNING only when it failed (_audit), and a refusal alert
      // names COMMAND_REFUSED: both are failures, not a person stepping in.
      if (/COMMAND_REFUSED/.test(text) || (lvl === 'WARNING' && /control: /.test(text))) return 'fail';
      if (/control: schedule_resume\b/.test(text)) return 'resume';
      if (byHand.test(text) || /control: (schedule_stop|schedule_delete|schedule_pause|battery_command|release)\b/.test(text)) return 'user';
      return '';
    },
    evRowClass(e) { const k = this.eventKind(e); return k ? 'ev-row ev-' + k : ''; },
    //: The pill: "Online · Wi-Fi" while online; the state alone otherwise.
    get linkPill() {
      const via = this.linkKey === 'online' ? this.linkViaShort : '';
      return via ? this.linkLabel + ' · ' + via : this.linkLabel;
    },
    //: The pill's text with the network's name: "Online · Wi-Fi Home" (hover and dialog).
    get linkFull() {
      const via = this.linkKey === 'online' ? this.linkViaText : '';
      return via ? this.linkLabel + ' · ' + via : this.linkLabel;
    },
    get linkLevel() { return this.linkLevels[this.linkKey] || 'error'; },
    get linkDot() {
      return { ok: 'bg-emerald-400', warn: 'bg-amber-400', error: 'bg-red-400' }[this.linkLevel] || 'bg-slate-400';
    },
    //: The Status dialog's rows (/api/status/connections): last results only, read when the
    //  pill is hovered or opened, so nothing here starts a probe against the aGate.
    status: { open: false, rows: [], loaded: 0, msg: null },
    async loadStatusRows(force = false) {
      if (!force && Date.now() - this.status.loaded < 5000) return;
      this.status.loaded = Date.now();
      try {
        const r = await fetch('api/status/connections' + this.gwQuery('?'), { cache: 'no-store' });
        if (!r.ok) { this.status.msg = { kind: 'danger', text: `The bridge answered ${r.status}` }; return; }
        const d = await r.json();
        this.status.rows = d.rows || [];
        if (d.link_state !== undefined) this.linkState = d.link_state;
        this.status.msg = null;
      } catch (e) { this.status.msg = { kind: 'danger', text: 'The bridge is not answering' }; }
    },
    async openStatus() {
      this.status.open = true;
      await this.loadStatusRows(true);   // api/status/connections only: read-only
    },
    closeStatus() { this.status.open = false; },
    //: "Connected · last OK 14:02 (2 min ago)", in the site zone.
    statusRowText(r) {
      // The aGate line follows the pill, which the alerts poll keeps current.
      let t = r.key === 'agate' ? this.linkFull : r.state;
      if (r.key === 'agate' && r.latency_ms != null) {
        t += ` · ${r.latency_ms < 10 ? Number(r.latency_ms).toFixed(1) : Math.round(r.latency_ms)} ms`;
      }
      if (r.last_ok_ts) {
        const when = this._fmtSiteTime(r.last_ok_ts, { hour: '2-digit', minute: '2-digit', hour12: false });
        t += ` · ${r.key === 'transport' ? 'read' : 'last OK'} ${when} (${this.agoText(r.last_ok_ts)})`;
      }
      return t;
    },
    //: The pill's hover text: one line per row, or the state alone before the rows load.
    get linkTitle() {
      const rows = this.status.rows || [];
      if (!rows.length) return `aGate: ${this.linkFull}. Click for the status of each connection.`;
      return `aGate: ${this.linkFull}\n` + rows.map(r => `${r.label}: ${this.statusRowText(r)}`).join('\n') + '\nClick for details.';
    },
    //: Open the page that holds a row, and close the dialog.
    statusGo(r) {
      this.closeStatus();
      const [tab, part] = String(r.page || '').split('/');
      if (tab === 'settings') {
        this.setActiveTab('settings');
        setTimeout(() => window.dispatchEvent(new CustomEvent('fwh-open-settings',
          { detail: { sub: 'integrations', card: part } })), 50);
      } else if (part) {
        this.openNavChild(tab, { id: part });
      } else if (tab) {
        this.setActiveTab(tab);
      }
    },
    //: The aGate is offline and the summary is the poller's last-good copy (#615). The
    //  values are kept on screen, greyed, with when they were read; the battery state
    //  becomes "Unknown (offline)" because Charging/Discharging would claim it is live.
    get isLastGood() {
      return !!this.summary && this.summary.ok === false && this.summary.last_good === true;
    },
    //: "Last reading 14:02 (10 min ago)", in the site zone like the dashboard's charts.
    get lastGoodText() {
      if (!this.isLastGood) return '';
      const ts = this.summary.last_good_ts;
      if (!ts) return 'Last reading time unknown';
      const hhmm = this._fmtSiteTime(ts, { hour: '2-digit', minute: '2-digit', hour12: false });
      return `Last reading ${hhmm} (${this.agoText(ts)})`;
    },
    get power() {
      return this.summary.power || {};
    },
    get socPct() {
      // Round at the source: the gateway reports SoC to six decimals
      // (e.g. 99.789474), which is noise on a percentage.
      const v = this.power.soc;
      return (v === null || v === undefined) ? null : Math.round(v * 10) / 10;
    },
    get ringOffset() {
      const soc = this.socPct;
      if (soc == null) return 251.3;
      const pct = Math.min(100, Math.max(0, soc)) / 100;
      return 251.3 * (1 - pct);
    },
    get chargeState() {
      // The battery DIRECTION (Charging / Discharging / Standby) from the run_status enum;
      // falls back to the battery_w power-sign heuristic when no run_status is reported.
      // VPP is shown separately (its own badge + the run-status line) so both read together,
      // exactly like the official app: "Discharging" + "VPP Mode".
      if (this.isLastGood) return 'Unknown (offline)';
      if (this.power.agate_starting === true) return 'Reconnecting';
      const d = this.power.run_status_desc;
      if (d) return d;
      const w = this.power.battery_w;
      if (w == null) return 'Unknown';
      if (w < 0) return 'Charging';
      if (w > 0) return 'Discharging';
      return 'Standby';
    },
    //: Operating-status label for the dashboard SoC card's "Run status". A dispatch wins over
    //  the plain direction: cloud VPP shows its mode label (+ programme), an unattributed force
    //  shows "Force dispatch". The backend sets vpp_label from the authoritative source.
    //  The highest-priority state that is present wins (#313): 1301 run_status reads 0 in
    //  Debug Mode and keeps the battery direction during VPP, so on its own it said
    //  "Standby" for both. runStatusSource names where the shown state came from.
    get runStatusLabel() {
      return this._runStatus[0];
    },
    get runStatusSource() {
      return this._runStatus[1];
    },
    get _runStatus() {
      if (this.isLastGood) return ['Unknown (offline)', 'aGate offline — ' + this.lastGoodText];
      if (this.isDebugMode) return ['Debug Mode', 'Debug Mode — 1301 run_status 8'];
      if (this.isOffGrid) return ['Off-grid', 'Off-grid — 1723 offgridState and the main relays'];
      if (this.isOwnForce) {
        // Short: "Force dispatch" did not fit the row.
        return ['Force',
                'FORCE — this bridge is holding a force (Battery force or a schedule)'];
      }
      if (this.isRemoteForce) {          // another controller's, from the registers (#1216)
        return ['Force', 'FORCE — ' + this.remoteForceText];
      }
      if (this.isForced) {
        // 1707 programme id 9 is VPP (owner, 2026-10-24: a WSet force sets it too). The
        // cloud adds the app's mode label and the programme name when it confirms one.
        if (this.isVpp && this.power.vpp_label) {
          const l = this.vppProgramme ? `${this.power.vpp_label} · ${this.vppProgramme}`
                                      : this.power.vpp_label;
          return [l, 'VPP — FranklinWH cloud, confirmed by 1707 programme id 9'];
        }
        return ['VPP', 'VPP — 1707 programme id 9'];
      }
      if (this.power.agate_starting === true) {
        // Short: the row is narrow, and the dashboard banner says the rest.
        return ['Reconnecting',
                'aGate reconnecting — it answered with all zeros (start-up frame), so there is no reading yet'];
      }
      const d = this.battery.run_status_desc || this.power.run_status_desc;
      return [d || (this.power.run_status ?? '--'), 'Battery run status — 1301 run_status'];
    },
    //: single | split | three, or '' when nobody has established it. Never guessed
    //  from the voltage level — that is how a US 240 V split-phase site gets labelled
    //  single-phase (the mirror of DEF-GRID-VOLTAGE-LEGS-AU, found on the Modbus side).
    get acType() {
      return (this.summary.grid_connection && this.summary.grid_connection.ac_type) || '';
    },
    //: run_status 8 — a FranklinWH remote-support session. Not a fault, but a third
    //  party is connected to the gateway and can change things, so it is shown.
    get isDebugMode() {
      return this.power.debug === true || this.power.run_status === 8;
    },
    //: run_status 5/6/7 — the aGate has islanded (disconnected from the grid, running on
    //  battery). Surfaced as a prominent top-nav badge and drives the on/off-grid button.
    get isOffGrid() {
      return this.power.off_grid === true || [5, 6, 7].includes(this.power.run_status);
    },
    //: A dispatch is holding the battery — this bridge's own force, a cloud-confirmed VPP,
    //  or any other remote controller (1707 programme id 9).
    get isForced() {
      return this.power.vpp === true || this.power.run_status === 9;
    },
    //: FORCE: a force THIS bridge is holding (#333). Another client's force shows as VPP —
    //  the bridge does not poll SunSpec Model 704, so it cannot tell whose it is.
    get isOwnForce() {
      return this.power.vpp_kind === 'force';
    },
    //: Another controller's force, seen in the aGate's registers while Direct Connect shows
    //  programme 9 (#1216). Without the Modbus client (this bridge) it stays VPP, as before.
    get isRemoteForce() {
      return this.power.vpp_kind === 'remote_force' && !!this.power.remote_force;
    },
    get remoteForcePill() {
      const k = (this.power.remote_force || {}).kind;
      return 'FORCE · ' + (k === '17000' ? 'Extensions' : k === 'sunspec' ? 'SunSpec' : 'SunSpec + Extensions');
    },
    //: "Force Charge 5000 W, target 80% (Modbus extensions, registers 17022–17027), sent by
    //  another controller"
    get remoteForceText() {
      const f = this.power.remote_force || {};
      const what = { charge: 'Force Charge', discharge: 'Force Discharge' }[f.mode] || 'A force';
      const w = (typeof f.w === 'number' && f.w) ? ` ${Math.abs(Math.round(f.w))} W` : '';
      const tgt = (f.kind === '17000' && typeof f.target_soc_pct === 'number' && f.mode) ? `, target ${f.target_soc_pct}%` : '';
      const path = f.kind === '17000' ? 'Modbus extensions, registers 17022–17027'
                 : f.kind === 'sunspec' ? 'Modbus SunSpec, Model 704 WSet'
                 : 'Modbus SunSpec and Modbus extensions';
      return `${what}${w}${tgt} (${path}), sent by another controller`;
    },
    //: Release another controller's force: the user's own decision, confirmed first. Release
    //  clears both paths whatever was set (franklinwh-modbus reset_control_state).
    async releaseRemoteForce() {
      const f = this.power.remote_force || {};
      if (!await this.confirmDialog(
            `Release this force and return the battery to normal operation?\n\n• ${this.remoteForceText}\n\n`
            + 'Another controller sent it, and may send it again.',
            { title: 'Release force dispatch', danger: true })) return;
      try {
        const r = await fetch('api/battery/command' + this.gwQuery('?'), { method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ slug: 'battery_command', value: 'Release',
                                 backend: f.kind === '17000' ? '17000' : 'sunspec' }) });
        const d = await r.json();
        if (r.ok && d.ok) this.toast('Battery released', 'success');
        else this.toast('Release failed — ' + (d.result || d.detail || r.status), 'error');
      } catch (e) { this.toast('Release failed — ' + e.message, 'error'); }
    },
    //: Cloud-CONFIRMED VPP (getDeviceCompositeInfo run_status/tou_mode==9). Only the Cloud API
    //  can tell a genuine VPP from a local force; without it we only claim FORCE.
    get isVpp() {
      return this.power.vpp_kind === 'vpp';
    },
    //: Enrolled VPP programme / partner name (e.g. "Virtual Peakers (Ausgrid)"), when known.
    get vppProgramme() {
      return this.power.vpp_programme || '';
    },

    // ── Subsystem capabilities (which controls need Modbus vs Cloud, and are they usable) ──
    get caps() { return this.summary.capabilities || {}; },
    get modbusEnabled() { return !!this.caps.modbus_enabled; },
    get modbusReachable() { return !!this.caps.modbus_reachable; },
    get cloudConfigured() { return !!this.caps.cloud_configured; },
    get cloudAvailable() { return !!this.caps.cloud_available; },
    //: Marker state for a "needs Modbus / needs Cloud" pill. Returns {ok, hint} — ok=true when
    //  the subsystem is configured/enabled/reachable, else a hint on how to enable it.
    capState(kind) {
      if (kind === 'modbus') {
        if (!this.modbusEnabled) return { ok: false, hint: 'Switch the Modbus client on in Settings → Integrations' };
        if (!this.modbusReachable) return { ok: false, hint: 'The Modbus TCP Server is not reachable on this gateway' };
        return { ok: true, hint: 'Uses the Modbus TCP Server (SunSpec) path' };
      }
      if (!this.cloudConfigured) return { ok: false, hint: 'Add FranklinWH Cloud credentials in Settings' };
      if (!this.cloudAvailable) return { ok: false, hint: 'FranklinWH Cloud sign-in is unavailable (check credentials)' };
      return { ok: true, hint: 'Uses the FranklinWH Cloud API' };
    },
    //: Semantic class for the charge-direction chip. Off-grid / VPP have their own
    //  dedicated badges, so this stays a simple charge/discharge colour.
    get chargeStateClass() {
      const s = this.chargeState;
      if (s === 'Charging') return 'ok';
      if (s === 'Discharging') return 'warn';
      return 'muted';
    },
    get activeMode() {
      return this.power.mode || '--';
    },
    get modes() {
      return (this.summary.mode && this.summary.mode.modes) || [];
    },
    //: Mode display-name -> set_mode alias (self/tou/backup).
    //: Radial tick on the SoC ring at the ACTIVE mode's reserved SoC (SVG is CSS-rotated -90deg,
    //  so 0deg here = 3 o'clock and the fill/tick share the same origin). Null when unknown.
    //: The reserved arc, 0 -> reserve, drawn under the fill. A 5% reserve as a bare
    //: tick sits within a few degrees of where the track meets the fill and reads as a
    //: rendering seam; as a shaded band it reads as the floor the charge sits above.
    get socReserveArc() {
      const m = this.modes.find(x => x.active);
      const r = (m && m.reserved_soc != null) ? Number(m.reserved_soc) : null;
      if (r == null || isNaN(r) || r <= 0) return null;
      const C = 251.3;                                  // 2*pi*40, matches the fill
      const pct = Math.max(0, Math.min(100, r));
      return { dash: (pct / 100) * C, gap: C, pct };
    },
    get socReserveTick() {
      const m = this.modes.find(x => x.active);
      const r = (m && m.reserved_soc != null) ? Number(m.reserved_soc) : null;
      if (r == null || isNaN(r)) return null;
      const t = Math.max(0, Math.min(100, r)) / 100 * 2 * Math.PI;
      const c = Math.cos(t), s = Math.sin(t);
      return { x1: 50 + 33 * c, y1: 50 + 33 * s, x2: 50 + 47 * c, y2: 50 + 47 * s, pct: r };
    },
    modeAlias(name) {
      const n = (name || '').toLowerCase();
      if (n.includes('time') || n.includes('tou')) return 'tou';
      if (n.includes('backup') || n.includes('emergency')) return 'backup';
      if (n.includes('self')) return 'self';
      return null;                                      // e.g. Smart Energy Dispatch: not settable here
    },
    //: The mode to send to switch to ``name``: its alias, or 'sed' for Smart Energy Dispatch
    //  when the FranklinWH cloud can switch this gateway (#1145); null when it can't.
    modeSwitchKey(name) {
      const alias = this.modeAlias(name);
      if (alias) return alias;
      if (name === 'Smart Energy Dispatch' && this.summary.sed_switch_refusal === null) return 'sed';
      return null;
    },
    //: Whether ``name`` is switched only through the FranklinWH Cloud API (#1145): it gets
    //  the Cloud marker wherever it is offered (owner 2026-12-10), as Reserve SoC has.
    modeCloudOnly(name) {
      return name === 'Smart Energy Dispatch';
    },
    //: Why ``name`` can't be switched to here (#1015, #1145).
    modeWhyNot(name) {
      if (name === 'Smart Energy Dispatch')
        return 'Needs the FranklinWH Cloud API: Direct Connect has no way to switch to it.';
      return 'Switch to it in the FranklinWH app.';
    },
    get battery() {
      return this.summary.battery || {};
    },
    //: The Battery card's state chip: the 1301 text, or "Unknown (offline)" (#615).
    get batteryChip() {
      return this.isLastGood ? 'Unknown (offline)' : (this.battery.run_status_desc || '--');
    },
    get energyToday() {
      return this.summary.energy_today || {};
    },
    //: Power Flow card: 'now' (live watts) or 'today' (today's kWh), kept in this browser.
    flowView: (() => { try { return localStorage.getItem('fwh-local-flow-view') === 'today' ? 'today' : 'now'; } catch (e) { return 'now'; } })(),
    setFlowView(v) {
      this.flowView = v === 'today' ? 'today' : 'now';
      try { localStorage.setItem('fwh-local-flow-view', this.flowView); } catch (e) { /* private mode */ }
    },
    //: What a flow is doing, in a word, for the Power Flow rows. grid_w > 0 is import and
    //  battery_w > 0 is discharge; no reading says nothing.
    flowText(kind, w) {
      if (w == null) return '';
      // Offline (#615): a last-good watt reading says nothing about what is flowing now.
      if (this.isLastGood) return kind === 'battery' ? 'Unknown (offline)' : '—';
      const words = {
        grid: ['Importing', 'Exporting'],
        battery: ['Discharging', 'Charging'],
        solar: ['Generating', 'Idle'],
        home: ['Consuming', 'Idle'],
        generator: ['Running', 'Idle'],
      };
      const [pos, neg] = words[kind] || ['', ''];
      return w > 0 ? pos : (w < 0 ? neg : (kind === 'battery' ? 'Standby' : 'Idle'));
    },

    // ── Unit formatters (display-only) ─────────────────────
    // Power in raw watts → 'W' or 'kW' per the user's preference.
    fmtPower(watts) {
      if (watts == null) return '--';
      if (this.powerUnit === 'kW') return `${(watts / 1000).toFixed(2)} kW`;
      return `${Math.round(watts).toLocaleString()} W`;
    },
    // Module power arrives already in kW (fhpPower) — render consistently with powerUnit.
    fmtPowerKw(kw) {
      if (kw == null) return '--';
      if (this.powerUnit === 'W') return `${Math.round(kw * 1000).toLocaleString()} W`;
      return `${Number(kw).toFixed(2)} kW`;
    },
    // Ambient temp in °C → °C / °F / both.
    fmtTemp(c) {
      if (c == null) return '--';
      const cs = `${Number(c).toFixed(1)} °C`;
      const fs = `${(Number(c) * 9 / 5 + 32).toFixed(1)} °F`;
      if (this.tempUnit === 'F') return fs;
      if (this.tempUnit === 'both') return `${cs} / ${fs}`;
      return cs;
    },
    fmtKwh(v) {
      return v == null ? '--' : `${Number(v).toFixed(2)}`;
    },

    // ── Field-schema helpers (ONE place — Device tab + Live Points share these) ─
    async loadFieldSchema() {
      try {
        const r = await fetch('api/schema');
        if (r.ok) this.fieldSchema = await r.json();
      } catch (e) { console.warn('[Bridge] schema load failed:', e.message); }
    },
    async loadCatalog() {
      try {
        const r = await fetch('api/catalog');
        if (r.ok) this.catalog = await r.json();
      } catch (e) { console.warn('[Bridge] catalog load failed:', e.message); }
    },
    // Base key = raw key with a trailing array index stripped (pro_load_pwr[0] → pro_load_pwr).
    _baseKey(key) { return String(key).replace(/\[[^\]]*\]$/, ''); },
    // Human label for a raw field key — schema label, else the raw key itself.
    fieldLabel(key) {
      const e = this.fieldSchema[this._baseKey(key)];
      return (e && e.label) || key;
    },
    // Display group for a raw field key — schema group, else 'Other'.
    fieldGroup(key) {
      const e = this.fieldSchema[this._baseKey(key)];
      return (e && e.group) || 'Other';
    },
    // Unit-aware value formatting. The schema `unit` is the CLOUD scale; LOCAL power_flow
    // (1301) values differ (watts vs kW), so we classify by field TYPE, not by schema unit:
    //   p_uti/p_sun/p_gen/p_fhp/p_load → watts → fmtPower (respects W/kW pref)
    //   fhpPower → already kW → fmtPowerKw ·  kwh* → fmtKwh ·  t_amb → fmtTemp
    //   soc/fhpSoc/signal → %  ·  main_sw/pro_load/*Relay* → 0/1 state  ·  else → raw
    fmtField(key, value) {
      if (value === null || value === undefined) return '--';
      const base = this._baseKey(key);
      const low = base.toLowerCase();
      // Enum decode: "1 · Charging" when the schema entry carries an enum map and the
      // (scalar) value is a known code. Keeps the raw field consistent with the topbar.
      const entry = this.fieldSchema[base];
      if (entry && entry.enum && !Array.isArray(value)) {
        const desc = entry.enum[value];
        if (desc != null) return `${value} · ${desc}`;
      }
      const arr = (v, f) => Array.isArray(v) ? v.map(f).join(', ') : f(v);
      const WATTS = ['p_uti', 'p_sun', 'p_gen', 'p_fhp', 'p_load'];
      if (WATTS.includes(base))                       return this.fmtPower(value);
      if (base === 'fhpPower')                         return arr(value, (v) => this.fmtPowerKw(v));
      if (low.startsWith('kwh'))                       return arr(value, (v) => this.fmtKwh(v));
      if (base === 't_amb')                            return this.fmtTemp(value);
      if (['soc', 'fhpSoc', 'signal', 'wifiSignal'].includes(base))
        return arr(value, (v) => (v == null ? '--' : `${Math.round(v)}%`));
      if (base === 'main_sw' || base === 'pro_load' || /relay/i.test(base))
        return arr(value, (v) => String(v));   // 0/1 relay / state — raw with no scaling
      if (Array.isArray(value)) return `[${value.join(', ')}]`;
      if (typeof value === 'object') return JSON.stringify(value);
      return String(value);
    },

    // Per-index schema metadata: the specific entry for `base[i]` (main_sw[0] →
    // "Grid relay1"), else a generic "<base label> [i]" derived from the base key.
    describeIndexed(base, i) {
      const hit = this.fieldSchema[`${base}[${i}]`];
      if (hit) return hit;
      const b = this.fieldSchema[base] || {};
      return { label: `${b.label || base} [${i}]`, group: b.group || 'Other', unit: b.unit || '' };
    },

    // Break-out arrays: relays / smart-circuit switches / per-pack values render as ONE
    // ROW PER ELEMENT (main_sw → Grid relay1 / Generator relay / Solar relay1). Other
    // arrays (TOU buckets sharp/peak/flat/valley) stay a single labelled row.
    _PER_INDEX: ['main_sw', 'pro_load', 'pro_load_pwr', 'fhpSn', 'fhpSoc', 'fhpPower', 'bms_work',
                 'doStatus', 'diStatus'],

    // Expand one raw {key: value} into render rows: [{ key, label, group, value }].
    // Shared by BOTH Live Points and the Device tab so labelling can't drift.
    expandRows(key, value) {
      const base = this._baseKey(key);
      if (Array.isArray(value) && this._PER_INDEX.includes(base)) {
        return value.map((el, i) => {
          const d = this.describeIndexed(base, i);
          return { key: `${base}[${i}]`, label: d.label, group: d.group,
                   value: this.fmtField(`${base}[${i}]`, el) };
        });
      }
      return [{ key, label: this.fieldLabel(key), group: this.fieldGroup(key),
                value: this.fmtField(key, value) }];
    },

    setPowerUnit(u) {
      this.powerUnit = u;
      localStorage.setItem('fwh-power-unit', u);
      this.renderChart(this._lastSeries);   // re-scale the Y-axis + tooltips live
    },
    setTempUnit(u) {
      this.tempUnit = u;
      localStorage.setItem('fwh-temp-unit', u);
    },
    // Show the raw API key / cmdType next to field labels (Modbus-Bridge '</>' style).
    toggleRawKeys() {
      this.showRawKeys = !this.showRawKeys;
      localStorage.setItem('fwh-show-keys', this.showRawKeys ? '1' : '0');
    },
    // Source annotation shown next to a dashboard value when </> is on: "rawkey · cmdType".
    // Most dashboard values come from power_flow (1301); modes from mode_list (1726).
    srcTag(key, cmd) { return cmd ? `${key} · ${cmd}` : key; },
    // Run-status colour for the Battery card (0 Standby / 1 Charging / 2 Discharging).
    runStatusColour() {
      const rs = this.battery.run_status;
      if (rs === 1) return 'var(--ok)';
      if (rs === 2) return 'var(--warn)';
      return 'var(--text-muted)';
    },

    // ── Live Points (on-demand raw power_flow) ─────────────
    async toggleLivePoints() {
      this.livePointsOpen = !this.livePointsOpen;
      if (this.livePointsOpen && !this.livePoints) await this.loadLivePoints();
    },
    // On-demand ONLY (Live Points expand + Refresh). Merges THREE gateway-scoped reads —
    // power_flow (1301) + solar_pv (1903) + relay_status (1709) — so the panel shows all
    // relays and both PV ports even at 0. Merge order: power_flow first, then solar_pv,
    // then relay_status (never overwrite a present key). solar_pv/relay_status are
    // best-effort — if they fail (flaky) the panel still renders power_flow. Never added
    // to the cached /api/summary poll.
    async loadLivePoints() {
      this.livePointsLoading = true;
      const skip = new Set(['opt', 'result', 'reason']);
      const merged = {};
      const mergeIn = (obj) => {
        if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return;
        for (const [k, v] of Object.entries(obj)) {
          if (skip.has(k) || (k in merged)) continue;
          merged[k] = v;
        }
      };
      try {
        const r = await fetch('api/cmd/power_flow' + this.gwQuery('?'));
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        mergeIn(await r.json());
      } catch (e) {
        this.toast(`Live Points load failed: ${e.message}`, 'error');
        this.livePointsLoading = false;
        return;   // no power_flow → nothing to show
      }
      // Extended relays + PV ports live in other cmdTypes — best-effort, graceful degrade.
      for (const extra of ['solar_pv', 'relay_status']) {
        try {
          const r = await fetch('api/cmd/' + extra + this.gwQuery('?'));
          if (r.ok) mergeIn(await r.json());
        } catch (e) {
          console.warn(`[Bridge] Live Points ${extra} read failed:`, e.message);
        }
      }
      this.livePoints = merged;
      this.livePointsLoading = false;
    },
    get livePointRows() {
      const d = this.livePoints || {};
      const skip = new Set(['opt', 'result', 'reason']);
      // Same labelling/formatting as the Device tab (shared expandRows/fmtField). Array
      // fields (relays/switches/packs) break out into one row per element.
      const rows = [];
      for (const [k, v] of Object.entries(d)) {
        if (skip.has(k)) continue;
        for (const r of this.expandRows(k, v)) rows.push({ k: r.key, label: r.label, group: r.group, v: r.value });
      }
      return rows;
    },
    // Live Points grouped by schema group (mirrors the Device tab render). 'Other' last.
    get livePointGroups() {
      const groups = {};
      for (const row of this.livePointRows) (groups[row.group] ||= []).push(row);
      return Object.keys(groups)
        .sort((a, b) => (a === 'Other') - (b === 'Other') || a.localeCompare(b))
        .map((title) => ({ title, rows: groups[title] }));
    },
    get livePointCount() {
      return this.livePointRows.length;
    },

    // ── UI actions ─────────────────────────────────────────
    setTheme(mode) {
      this.theme = mode === 'light' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', this.theme);
      localStorage.setItem('fwh-theme', this.theme);
    },

    // The topbar icon and the terminal chip are shortcuts for the same preference
    // that Settings -> Display owns; all three go through setTheme.
    toggleTheme() { this.setTheme(this.theme === 'dark' ? 'light' : 'dark') },

    //: Scheduler's sub-view ('schedules' | 'timeline' | 'history' | 'tou'), kept here so the
    //  sidebar can mark the open one.
    schedulerView: 'schedules',
    //: Network's sub-tab (#943), kept here for the same reason; network_tab sets it.
    networkView: 'overview',
    healthView: 'overview',             // #1112: set by the Health tab
    //: Solar's sub-tab (#967), kept here for the same reason; solar_tab sets it.
    solarView: 'overview',
    //: Smart Dispatch's sub-tab (#1039), kept here for the sidebar; smart_dispatch_tab sets it.
    smartDispatchView: 'plan',
    //: Prices' and Solar's "Model the next 48 h" (#1039): Smart Dispatch, on Next 48 h.
    openModel() {
      this.setActiveTab('smart_dispatch');
      window.dispatchEvent(new CustomEvent('fwh-open-smart-dispatch', { detail: { view: 'model' } }));
    },
    //: Home Assistant's sub-tab, kept here for the same reason; ha_tab sets it.
    haView: 'instances',
    //: Solar's export value (#967), shared with the forecast chart's hover; solar_tab sets it.
    solarExport: null,
    //: Settings' sub-tab, kept here for the same reason (#926); settings_tab sets it.
    settingsSub: (function () { try { return localStorage.getItem('fwh-settings-sub') || 'general'; } catch (e) { return 'general'; } })(),
    //: Sidebar → FranklinWH TOU (#421): Scheduler, opened on its FranklinWH TOU view.
    openTou() {
      this.setActiveTab('scheduler');
      window.dispatchEvent(new CustomEvent('fwh-open-tou'));
    },

    // ── Sidebar groups (#926, owner 2026-12-02) ─────────────────────────────
    //: A tab's parts, one click each from the sidebar. Settings' list is its subTabs
    //  (settings_tab.js; a test keeps them the same); Control's are its cards' ids.
    navChildren: {
      dashboard: [{ id: 'systemview', label: 'System view' }],
      settings: [{ id: 'setup', label: 'Setup' }, { id: 'general', label: 'General' },
                 { id: 'gateways', label: 'Gateways' }, { id: 'automation', label: 'Automation' },
                 { id: 'sites', label: 'Billing & Utilities' }, { id: 'billing', label: 'Location & Prices' },
                 { id: 'integrations', label: 'Integrations' }, { id: 'admin', label: 'Admin' }],
      scheduler: [{ id: 'schedules', label: 'Schedules' }, { id: 'timeline', label: 'Timeline' },
                  { id: 'history', label: 'History' }, { id: 'tou', label: 'FranklinWH TOU' }],
      network: [{ id: 'overview', label: 'Overview' }, { id: 'interfaces', label: 'Interfaces' },
                { id: 'wifi', label: 'Gateway to cloud' }, { id: 'cloud', label: 'Cloud info' }],   // #1078
      solar: [{ id: 'overview', label: 'Overview' }, { id: 'inputs', label: 'Inputs' },
              { id: 'relays', label: 'Relays & limits' }],
      smart_dispatch: [{ id: 'plan', label: 'Plan' }, { id: 'model', label: 'Next 48 h' }],
      ha: [{ id: 'instances', label: 'Instances' }, { id: 'entities', label: 'Browse entities' },
           { id: 'published', label: 'Published by bridge' }, { id: 'ha-dashboard-card', label: 'Dashboard card' }],
      health: [{ id: 'overview', label: 'Overview' }, { id: 'reports', label: 'Reports' },
               { id: 'connection', label: 'Connection' }, { id: 'firmware', label: 'Firmware' }],   // #1112
      // #1104: Logs' four sub-tabs, as Network's are.
      logs: [{ id: 'log', label: 'Bridge log' }, { id: 'audit', label: 'Audit trail' },
             { id: 'notify', label: 'Notifications' }, { id: 'appmsg', label: 'FranklinWH app messages' }],
      control: [{ id: 'control-mode', label: 'Operating mode' }, { id: 'control-reserve', label: 'Reserve SoC' },
                { id: 'control-battery', label: 'Battery Control' }, { id: 'control-gateway', label: 'Gateway' },
                { id: 'control-offgrid', label: 'Off-grid' }],
    },
    //: Settings → Admin → Security (#1036): the Security section's cards, nested under
    //  Admin's entry. Settings' own list stays its sub-tabs; each entry opens Admin at
    //  its card (the Settings tab scrolls to detail.card).
    navSecurity: [{ id: 'settings-accounts', label: 'Accounts' }, { id: 'settings-roles', label: 'Custom roles' },
                  { id: 'settings-tokens', label: 'API tokens' }, { id: 'settings-trusted-networks', label: 'Trusted networks' },
                  { id: 'settings-https', label: 'HTTPS port' }],
    //: Whether this install has custom roles (standalone); settings_tab sets it.
    securityRolesOn: false,
    navSecurityKids() {
      // As the cards show: Accounts, Custom roles and API tokens to admins (anyone while
      // Security is off), Custom roles on standalone installs only.
      const admin = !this.me || this.me.role === 'admin';
      return this.navSecurity.filter(c => (c.id !== 'settings-roles' || this.securityRolesOn)
        && (admin || !['settings-accounts', 'settings-roles', 'settings-tokens'].includes(c.id)));
    },
    openSecurityCard(c) {
      this.setActiveTab('settings');
      setTimeout(() => window.dispatchEvent(new CustomEvent('fwh-open-settings', { detail: { sub: 'admin', card: c.id } })), 50);
    },
    //: The groups the user has opened, remembered in this browser.
    navOpen: (function () { try { return JSON.parse(localStorage.getItem('fwh-nav-open') || '[]'); } catch (e) { return []; } })(),
    navGroupKids(key) {
      // Gateway (Reboot) is an advanced tool: its card and its link show only with Advanced tools on (#928).
      return (this.navChildren[key] || []).filter(c => (c.id !== 'systemview' || this.tabAllowed('systemview'))
        && (c.id !== 'control-gateway' || this.advancedTools)
        && (c.id !== 'control-battery' || this.modbusEnabled)   // #1167: no Modbus client, no Modbus sub-tab
        && !(key === 'health' && c.id === 'firmware' && !this.advancedTools));   // #931: Advanced tools only
    },
    navGroupOpen(key) { return this.navOpen.includes(key); },
    toggleNavGroup(key) {
      this.navOpen = this.navGroupOpen(key) ? this.navOpen.filter(k => k !== key) : [...this.navOpen, key];
      try { localStorage.setItem('fwh-nav-open', JSON.stringify(this.navOpen)); } catch (e) { /* private mode */ }
    },
    //: The group of the page being opened opens by itself; closing it again is the user's.
    _openNavGroup(key) { if (this.navGroupKids(key).length && !this.navGroupOpen(key)) this.toggleNavGroup(key); },
    navChildActive(group, c) {
      if (group === 'dashboard') return c.id === 'systemview' && this.activeTab === 'systemview';
      if (this.activeTab !== group) return false;
      if (group === 'settings') return this.settingsSub === c.id;
      if (group === 'scheduler') return this.schedulerView === c.id;
      if (group === 'network') return this.networkView === c.id;
      if (group === 'solar') return this.solarView === c.id;
      if (group === 'smart_dispatch') return this.smartDispatchView === c.id;
      if (group === 'ha') return c.id === 'ha-dashboard-card' ? false : this.haView === c.id;
      if (group === 'health') return this.healthView === c.id;
      if (group === 'logs') return this.logsView === c.id;
      return false;
    },
    openNavChild(group, c) {
      if (group === 'dashboard') { this.setActiveTab('systemview'); this._openNavGroup('dashboard'); return; }   // #1084: a page
      this.setActiveTab(group);
      if (group === 'settings') {
        setTimeout(() => window.dispatchEvent(new CustomEvent('fwh-open-settings', { detail: { sub: c.id } })), 50);
      } else if (group === 'scheduler') {
        window.dispatchEvent(new CustomEvent('fwh-open-scheduler', { detail: { view: c.id } }));
      } else if (group === 'network') {
        window.dispatchEvent(new CustomEvent('fwh-open-network', { detail: { view: c.id } }));
      } else if (group === 'solar') {
        window.dispatchEvent(new CustomEvent('fwh-open-solar', { detail: { view: c.id } }));
      } else if (group === 'smart_dispatch') {
        window.dispatchEvent(new CustomEvent('fwh-open-smart-dispatch', { detail: { view: c.id } }));
      } else if (group === 'ha') {
        // Dashboard card is a card on Published by bridge: open that view, then scroll to it.
        const card = c.id === 'ha-dashboard-card';
        window.dispatchEvent(new CustomEvent('fwh-open-ha', { detail: { view: card ? 'published' : c.id } }));
        if (card) setTimeout(() => { const el = document.getElementById(c.id); if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' }); }, 50);
      } else if (group === 'health') {
        window.dispatchEvent(new CustomEvent('fwh-open-health', { detail: { view: c.id } }));
      } else if (group === 'logs') {
        this.logsView = c.id;                         // logs_tab.js loads it when shown
        if (c.id === 'audit') this.loadControlLog();
      } else if (group === 'control') {
        this.setControlView(this.controlViewFor(c.id));   // #1167: the card's sub-tab first
        setTimeout(() => { const el = document.getElementById(c.id); if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' }); }, 50);
      }
    },

    //: Start page (#926): Dashboard, or System view over it. One preference with the
    //  overlay's own "Start on System view" (franklinwh-system-view reads this key when it
    //  mounts), so either place changes it; it takes effect on the next load.
    startPage: (function () { try { return localStorage.getItem('fwh-system-view:start') === '1' ? 'systemview' : 'dashboard'; } catch (e) { return 'dashboard'; } })(),
    setStartPage(v) {
      this.startPage = v === 'systemview' ? 'systemview' : 'dashboard';
      try {
        if (this.startPage === 'systemview') localStorage.setItem('fwh-system-view:start', '1');
        else localStorage.removeItem('fwh-system-view:start');
      } catch (e) { /* private mode */ }
    },

    /** Open what the page's #fragment names, as the alert bar's go() does; then clear it,
     *  so a reload stays where you are. Anything else in the fragment is left alone. */
    openFromHash() {
      const [tab, view] = decodeURIComponent((location.hash || '').slice(1)).split('/');
      if (tab === 'troubleshoot') Alpine.store('troubleshoot').open(view || undefined);
      else if (tab === 'system') this.setActiveTab('systemview');      // #1084: the System view page
      else if (this.tabTitles[tab]) {
        if (tab === 'logs') this.logsView = view || 'log';
        if (tab === 'control' && view) this.setControlView(['mode', 'sunspec', 'ext'].includes(view) ? view : this.controlViewFor(view));
        this.setActiveTab(tab);
      } else return;
      try { history.replaceState(null, '', location.pathname + location.search); } catch (e) { /* sandboxed */ }
    },

    setActiveTab(name) {
      if (!this.tabAllowed(name)) return;
      this._openNavGroup(name);
      const leaving = this.activeTab === 'dashboard' && name !== 'dashboard';
      const entering = this.activeTab !== 'dashboard' && name === 'dashboard';
      // the price source is set on Billing & Utilities (or Settings): the Prices tab follows
      if (['energy_costs', 'settings'].includes(this.activeTab) && name !== this.activeTab) this._loadPriceSource();
      this.activeTab = name;
      this.moreOpen = false;
      localStorage.setItem('fwh-tab', name);
      // Free the Power History canvas while the dashboard is hidden; rebuild on return.
      if (leaving && this._chart) { this._chart.destroy(); this._chart = null; }
      if (entering) setTimeout(() => this.loadHistory(this.histRange), 0);
    },

    // ── Control writes ─────────────────────────────────────
    modeMenuOpen: false,
    gwMenuOpen: false,  // styled gateway selector dropdown
    gwMenuLeft: false,  // open the gateway menu left-aligned (#372)
    // #372: the menu is 18rem wide and right-aligned to the selector. When the selector
    // sits near the content's left edge it would reach under the sidebar, so open it
    // left-aligned when there is no room to its left.
    get anyTopbarMenuOpen() { return this.gwMenuOpen || this.modeMenuOpen || this.topbarPrefsOpen; },
    closeTopbarMenus() {
      this.gwMenuOpen = false;
      this.modeMenuOpen = false;
      this.topbarPrefsOpen = false;
    },
    toggleGwMenu(btn) {
      if (!this.gwMenuOpen && btn) {
        const r = btn.getBoundingClientRect();
        const edge = (btn.closest('header') || document.body).getBoundingClientRect().left;
        const rem = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
        this.gwMenuLeft = r.right - 18 * rem < edge;
      }
      this.gwMenuOpen = !this.gwMenuOpen;
    },
    // All gateways (#383): read-only, every gateway at once. Opened from the gateway
    // picker; a row makes that gateway the one on screen. No controls.
    allGw: { open: false, rows: [], totals: null, error: '' },
    // Short mode tag for the gateway switcher. The three modes are the only ones the
    // hardware has; anything else (a site-specific TOU tariff name, an unknown string) is
    // shown as-is, truncated, rather than being forced into one of the three.
    modeTag(name) {
      const m = String(name || '').toLowerCase();
      if (!m) return '';
      if (m.includes('self')) return 'SELF';
      if (m.includes('time-of-use') || m.includes('tou')) return 'TOU';
      if (m.includes('emergency') || m.includes('backup')) return 'EMGY';
      return String(name).slice(0, 6).toUpperCase();
    },

    // 'charge' | 'discharge' | '' — from the run-status enum (1301), which is the same
    // source the top-bar pill uses. Standby and the off-grid codes have no direction, and
    // an absent reading is not "idle": both return '' so the row shows no arrow at all.
    flowDir(g) {
      const rs = g && g.run_status;
      if (rs === 1) return 'charge';
      if (rs === 2) return 'discharge';
      return '';
    },

    get selectedGatewayLabel() { const g = (this.gateways || []).find(x => x.id === this.selectedGateway); return g ? (g.label || g.host) : 'Gateway'; },
    //: The top bar's mode menu: the aGate's own mode list (1726), in the app's order, as the
    //  Control page and Home Assistant show it (#1138). It was a fixed three, so Smart
    //  Energy Dispatch never appeared and an aGate without Time-of-Use still offered it.
    //  A mode this bridge cannot switch to (Smart Energy Dispatch, #1015) is listed, not
    //  clickable. Empty until the first mode list is read.
    get modeChoices() {
      return this.modes.map(m => {
        const alias = this.modeSwitchKey(m.name);
        return { key: m.name, alias, label: m.name, active: !!m.active, settable: !!alias,
                 cloudOnly: this.modeCloudOnly(m.name),
                 whyNot: alias ? '' : this.modeWhyNot(m.name) };
      });
    },

    async setMode(alias) {
      const labels = { self: 'Self-Consumption', tou: 'Time-of-Use', backup: 'Emergency Backup',
                       sed: 'Smart Energy Dispatch' };
      const label = labels[alias] || alias;
      if (!await this.confirmDialog(`Switch operating mode to ${label}?`,
                                    { title: 'Switch mode' })) return;
      // The dialog stays until the aGate reports the new mode, refuses it or times out (#847).
      await this.trackCommand({
        title: `Switching to ${label} — ${this.selectedGatewayLabel}`,
        waitLabel: `aGate reports ${label}`,
        send: () => fetch('api/mode' + this.gwQuery('?'), {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ mode: alias, confirm: true }),  // dialog above IS the confirm
        }),
        confirmed: () => this.activeMode === label,
        doneText: `Mode is ${label}`,
        limitS: 60,
      });
      this.loadControlLog();
    },

    //: Off-grid (reconnect) SoC: a user-requested off-grid returns to the grid when the
    //  battery reaches it (1723 offgridSoc; settable on the Control tab). Not a floor the
    //  battery holds, and an outage does not use it.
    offgridSoc: 5,

    async setOffgrid(on) {
      const soc = Math.max(0, Math.min(100, Number(this.offgridSoc) || 0));
      // Explicit consequences — off-grid is destructive; be unambiguous about what happens.
      const warn = on
        ? `Disconnect from the grid and run the home entirely on battery.\n\n`
          + `• Grid power is cut until you reconnect.\n`
          + `• The aGate returns to the grid when the battery reaches the ${soc}% reconnect SoC.\n\n`
          + `Go off-grid now?`
        : `Reconnect to the grid and resume normal operation?`;
      const gw = this.selectedGatewayLabel;   // name the aGate: with two, it matters which
      if (!await this.confirmDialog(warn,
            { title: (on ? 'Go off-grid' : 'Reconnect to grid') + ` — ${gw}`, danger: on })) return;
      // The dialog stays until the aGate confirms, refuses or times out (#288).
      await this.trackCommand({
        title: (on ? 'Going off-grid' : 'Reconnecting to grid') + ` — ${gw}`,
        waitLabel: on ? 'aGate reports off-grid' : 'aGate reports on-grid',
        send: () => fetch('api/offgrid' + this.gwQuery('?'), {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ on, soc, confirm: true }),  // dialog above IS the confirm
        }),
        confirmed: () => on ? this.isOffGrid : !this.isOffGrid,
        doneText: on ? `Off-grid (reconnects at ${soc}%)` : 'Back on the grid',
        notifyWhenDone: (await this._offgridStatus())?.notify,
      });
      this.loadControlLog();
    },

    // The Direct Connect and Modbus TCP Server ports, from the settings (never typed into
    // the UI). ports.modbus follows the selected gateway's resolved port once read.
    ports: { ...window.FWH_BOOT.ports },

    // ── Modbus master switch ─────────────────────────────────────────────────
    modbus: { enabled: true, available: true, reason: '', resolved_host: null, resolved_port: window.FWH_BOOT.ports.modbus,
             unit_id: null, unit_id_set: false, unit_id_input: '', host_override: '', port_override: null, auto: true },
    modbusTest: null, modbusTesting: false,
    async loadModbus() {
      try {
        if (!this.selectedGateway) return;
        const d = await (await fetch('api/modbus' + this.gwQuery())).json();
        this.modbus = { enabled: !!d.enabled, available: !!d.available, reason: d.reason || '',
                        resolved_host: d.resolved_host || null, resolved_port: d.resolved_port || this.ports.modbus,
                        unit_id: d.unit_id, unit_id_set: !!d.unit_id_set,
                        unit_id_input: d.unit_id_set ? d.unit_id : '', host_override: d.host_override || '',
                        port_override: d.port_override || null, auto: !!d.auto };
        this.ports.modbus = this.modbus.resolved_port;
      } catch (e) { /* leave defaults */ }
    },
    async toggleModbus() {
      const next = !this.modbus.enabled;
      try {
        const r = await fetch('api/modbus' + this.gwQuery(), {
          method: 'PUT', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ enabled: next }),
        });
        const d = await r.json();
        this.modbus.enabled = !!d.enabled;
        this.toast(`Modbus ${d.enabled ? 'enabled' : 'disabled'}`, 'info');
        this.loadModbus();
        this.loadModbusClient();
        this.loadControlLog();
      } catch (e) { this.toast(`Modbus toggle failed: ${e.message}`, 'error'); }
    },

    async saveModbusOverride() {
      try {
        const r = await fetch('api/modbus' + this.gwQuery(), {
          method: 'PUT', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ host_override: this.modbus.host_override || '',
                                 port_override: Number(this.modbus.port_override) || 0,
                                 // #937: this gateway's unit id; blank or 0 = the default
                                 unit_id: Number(this.modbus.unit_id_input) || 0 }),
        });
        const d = await r.json();
        Object.assign(this.modbus, {
          resolved_host: d.resolved_host || null, resolved_port: d.resolved_port || this.ports.modbus,
          host_override: d.host_override || '', port_override: d.port_override || null,
          unit_id: d.unit_id, unit_id_set: !!d.unit_id_set, unit_id_input: d.unit_id_set ? d.unit_id : '',
          auto: !!d.auto });
        this.ports.modbus = this.modbus.resolved_port;
        this.modbusTest = null;
        this.toast(d.auto ? 'Modbus host: auto (from gateway)' : `Modbus host set: ${d.resolved_host}:${d.resolved_port}`, 'info');
        this.loadControlLog();
      } catch (e) { this.toast(`Modbus host save failed: ${e.message}`, 'error'); }
    },
    async testModbus() {
      this.modbusTesting = true; this.modbusTest = null;
      try {
        this.modbusTest = await (await fetch('api/modbus/test' + this.gwQuery(), { method: 'POST' })).json();
      } catch (e) { this.modbusTest = { ok: false, reason: 'request failed' }; }
      finally { this.modbusTesting = false; }
    },

    // ── Modbus client (this bridge): pause with an expiry, and resume (#1024) ────────
    // State is on / paused / off ({state, until, reason, by}); times on the gateway's
    // clock. The Pause dialog keeps its result until Close; Resume's shows on the card.
    mbClient: { state: 'on', until: null, reason: '', by: '', admin: false, gateways: [] },
    mbClientMsg: null,
    mbPause: { open: false, gw: '', mins: 15, at: '', reason: '', busy: false, msg: null,
               forces: null, done: false },
    _mbTimer: null,
    async loadModbusClient() {
      try {
        const r = await fetch('api/modbus/client');
        if (!r.ok) return;
        this.mbClient = await r.json();
        // It resumes by itself at its time: look again just after.
        clearTimeout(this._mbTimer);
        const ends = [this.mbClient.until, ...(this.mbClient.gateways || []).map(g => g.until)]
          .filter(Boolean);
        if (ends.length) {
          const ms = Math.min(...ends) * 1000 - Date.now() + 2000;
          this._mbTimer = setTimeout(() => this.loadModbusClient(), Math.max(2000, Math.min(ms, 3600e3)));
        }
      } catch (e) { /* leave as is */ }
    },
    /** Gateways paused on their own (not by an all-gateways pause). */
    get mbGatewayPauses() {
      return (this.mbClient.gateways || []).filter(g => g.state === 'paused' && g.scope === 'gateway');
    },
    mbPausedText(s) {
      return 'Paused until ' + s.until_hhmm + (s.reason ? ' (' + s.reason + ')' : '');
    },
    openModbusPause() {
      const many = (this.gateways || []).length > 1;
      this.mbPause = { open: true, gw: many ? (this.selectedGateway || '') : '', mins: 15, at: '',
                       reason: '', busy: false, msg: null, forces: null, done: false };
    },
    closeModbusPause() { this.mbPause.open = false; this.loadModbusClient(); },
    async pauseModbusClient(releaseForce) {
      const p = this.mbPause;
      if (p.mins === 'at' && !p.at) { p.msg = { kind: 'warn', text: 'Choose a time.' }; return; }
      const body = { reason: p.reason || '', release_force: !!releaseForce };
      if (p.mins === 'at') body.until = p.at; else body.minutes = Number(p.mins);
      const url = p.gw ? `api/gateways/${encodeURIComponent(p.gw)}/modbus/client/pause`
                       : 'api/modbus/client/pause';
      p.busy = true; p.msg = null;
      try {
        const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                     body: JSON.stringify(body) });
        const d = await r.json().catch(() => ({}));
        if (r.ok) {
          const rel = (d.released || []).map(x => `Released the force on ${x.label}. `).join('');
          p.msg = { kind: 'ok', text: rel + this.mbPausedText(d) + ' on the gateway\'s clock. '
                    + 'It resumes by itself then.' };
          p.forces = null; p.done = true;
        } else {
          const det = typeof d.detail === 'string' ? d.detail
                    : (Array.isArray(d.detail) ? d.detail.map(x => x.msg).join('; ') : `HTTP ${r.status}`);
          p.msg = { kind: 'danger', text: det };
          p.forces = (d.forces && d.forces.length && !(d.released || []).length) ? d.forces : null;
        }
      } catch (e) { p.msg = { kind: 'danger', text: `Not paused: ${e.message}` }; }
      finally { p.busy = false; this.loadModbusClient(); this.loadControlLog(); }
    },
    async resumeModbusClient(gw) {
      const url = gw ? `api/gateways/${encodeURIComponent(gw)}/modbus/client/resume`
                     : 'api/modbus/client/resume';
      this.mbClientMsg = null;
      try {
        const r = await fetch(url, { method: 'POST' });
        const d = await r.json().catch(() => ({}));
        this.mbClientMsg = r.ok ? { kind: 'ok', text: d.state === 'paused'
                                      ? 'This gateway\'s own pause ended; the all-gateways pause is still on.'
                                      : 'Resumed. The Modbus client (this bridge) is on.' }
                                : { kind: 'danger', text: d.detail || `HTTP ${r.status}` };
      } catch (e) { this.mbClientMsg = { kind: 'danger', text: `Not resumed: ${e.message}` }; }
      this.loadModbusClient(); this.loadControlLog();
    },

    // ── Control audit trail ─────────────────────────────────────────────────
    controlLog: [],
    async loadControlLog() {
      try {
        // 500: Logs → Audit trail pages it, 100 a page (#1104); it loaded 50.
        const d = await (await fetch('api/control-log?limit=500')).json();
        this.controlLog = (d && d.events) || [];
      } catch (e) { this.controlLog = []; }
    },
    controlActionLabel(a) {
      return ({
        go_off_grid: 'Go off-grid', reconnect_grid: 'Reconnect to grid',
        reboot_gateway: 'Reboot gateway', set_mode: 'Set operating mode',
        modbus_toggle: 'Modbus toggle', set_reserve: 'Set reserve SoC',
        modbus_client_pause: 'Pause Modbus client', modbus_client_resume: 'Resume Modbus client',
        wifi_reconnect: 'Reconnect aGate to Wi-Fi', wifi_choose: 'Choose aGate Wi-Fi network',
        wifi_auto: 'Automatic Wi-Fi try', wifi_auto_setting: 'Reconnect automatically', wifi_auto_resume: 'Resume automatic Wi-Fi tries',
      })[a] || a;
    },
    fmtTime(ts) {                                   // control audit trail — HOST zone (system of record)
      if (!ts) return '';
      try { return this._fmtHostTime(ts); } catch (e) { return ''; }
    },

    //: Set by a link elsewhere in the UI; the Device tab picks it up and opens that
    //  reading. Keeps firmware (and anything else) documented in ONE place.
    deviceReadRequest: '',
    //: Logs tab sub-view: 'log' (bridge log lines) or 'audit' (the audit trail).
    logsView: 'log',
    // ── Control sub-tabs (#1167): Operating mode, Modbus SunSpec, Modbus extensions ──
    //  Owner 2026-12-11: no Modbus client (this bridge) → no Modbus sub-tabs; no 17000
    //  dispatch on this aGate's firmware → no Modbus extensions. Remembered in this browser.
    controlView: (function () { try { return localStorage.getItem('fwh-control-sub') || 'mode'; } catch (e) { return 'mode'; } })(),
    //: The selected aGate's firmware is at or above the library's 17000 floor (/api/gateways).
    get controlExtOn() {
      const g = (this.gateways || []).find(x => x.id === this.selectedGateway) || {};
      return this.modbusEnabled && !!g.ext_dispatch;
    },
    get controlTabs() {
      return [{ key: 'mode', label: 'Operating mode' },
              ...(this.modbusEnabled ? [{ key: 'sunspec', label: 'Modbus SunSpec' }] : []),
              ...(this.controlExtOn ? [{ key: 'ext', label: 'Modbus extensions' }] : [])];
    },
    //: The sub-tab shown: the chosen one while it is offered, else Operating mode.
    get controlSub() {
      return this.controlTabs.some(t => t.key === this.controlView) ? this.controlView : 'mode';
    },
    setControlView(v) {
      this.controlView = v;
      try { localStorage.setItem('fwh-control-sub', v); } catch (e) { /* private mode */ }
    },
    //: Which sub-tab holds a Control card (the sidebar's and the status dialog's links).
    controlViewFor(id) { return id === 'control-battery' ? 'sunspec' : 'mode'; },

    openDeviceRead(name) {
      this.deviceReadRequest = name;
      this.setActiveTab('device');
    },

    async rebootGateway() {
      const ok = await this.confirmDialog(
        'The gateway will restart and drop its connection for a minute or two. '
        + 'Battery control and monitoring stop until it comes back, and on some sites '
        + 'the restart triggers a switch to 4G.\n\nReboot the gateway?',
        { title: 'Reboot gateway', danger: true });
      if (!ok) return;
      // The dialog stays until the aGate has gone offline and answered again, or 10 min
      // (#1076, owner 2026-12-06), as Off-grid does (#288): no toast while it is open.
      const gw = this.selectedGatewayLabel;
      let wentDown = false;
      await this.trackCommand({
        title: `Rebooting — ${gw}`,
        waitLabel: 'Reboot complete',
        send: async (signal) => {
          const r = await fetch('api/reboot' + this.gwQuery('?'), {
            method: 'POST', signal,
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ confirm: true }),
          });
          // The link drops as the aGate restarts (the API answers 502): that is the reboot
          // starting, recorded as sent in the Audit trail, not a refusal.
          if (r.status === 502) {
            return new Response(JSON.stringify({ ok: true, detail: 'link dropped as it restarted' }),
                                { status: 200, headers: { 'Content-Type': 'application/json' } });
          }
          return r;
        },
        // Done once the aGate was seen offline and then answered again.
        confirmed: () => {
          if (this.summary.ok === false) wentDown = true;
          return wentDown && this.summary.ok === true;
        },
        doneText: 'The aGate is back online',
        limitS: 600,
        retry: false,                    // Try again would re-send the reboot: never offered
        timeoutText: 'Not back after 10 min. Check Network for its link, or the FranklinWH app.',
      });
      this.loadControlLog();
    },

    // Reserve SoC is CLOUD-OWNED — the local API silently discards the write. Editable only
    // when a cloud reserve provider is configured (fetched from /api/providers).
    reserveEditable: false,
    async loadReserveProvider() {
      try {
        const r = await fetch('api/providers');
        const d = await r.json();
        this.reserveEditable = !!(d && d.reserve && d.reserve.available);
      } catch (e) { this.reserveEditable = false; }
    },
    // Structured reserve write for the modal lifecycle — NO confirm/toast. Returns
    // {ok, status, detail} so the caller can keep its modal open and render the
    // outcome (success / failure / timeout / retry). Bounded by a hard timeout so a
    // hung cloud never leaves the modal spinning forever.
    async applyReserve(mode, soc, timeoutMs = 40000) {
      const pct = parseInt(soc, 10);
      if (isNaN(pct) || pct < 0 || pct > 100) return { ok: false, status: 422, detail: 'Reserve must be 0–100%.' };
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), timeoutMs);
      try {
        const r = await fetch('api/cloud/reserve' + this.gwQuery('?'), {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ mode, soc: pct }), signal: ctrl.signal,
        });
        let d = {}; try { d = await r.json(); } catch (e) { /* non-JSON error body */ }
        if (r.status === 403) return { ok: false, status: 403, detail: 'Control writes are disabled (read-only).' };
        if (r.status === 503) return { ok: false, status: 503, detail: 'No cloud provider configured — set cloud credentials in Settings → Integrations → FranklinWH Cloud API.' };
        // #846: ok = the cloud accepted it; confirmed = the aGate reads the new value back.
        if (r.ok && d.ok) return { ok: true, status: r.status, detail: d.note || 'Accepted by the FranklinWH cloud.',
                                   confirmed: !!d.confirmed, reads: d.reads, confirmed_by: d.confirmed_by, data: d };
        return { ok: false, status: r.status, detail: d.detail || d.error || `Cloud returned HTTP ${r.status}.` };
      } catch (e) {
        if (e.name === 'AbortError') return { ok: false, status: 0, detail: `Timed out after ${Math.round(timeoutMs / 1000)}s waiting for the cloud — it may still have applied; re-check in ~8s.` };
        return { ok: false, status: 0, detail: `Network error: ${e.message}` };
      } finally { clearTimeout(timer); }
    },
    // Show an accepted reserve straight away, instead of leaving the OLD number on screen
    // next to a success message for the ~8s the aGate takes to reflect a cloud write.
    // Optimistic only: the delayed poll re-reads 1726 and overwrites this either way, so a
    // write that silently did not persist corrects itself rather than sticking.
    noteReserveApplied(modeName, pct) {
      const list = (this.summary.mode && this.summary.mode.modes) || [];
      const m = list.find(x => x && x.name === modeName);
      if (m) m.reserved_soc = pct;
    },

    // (setReserve removed — all reserve writes now go through applyReserve(), which the
    //  dashboard modal and the Control-tab editor both drive with a full saving/ok/error
    //  lifecycle + timeout. No fire-and-forget toast path remains.)

    // ── Power History ──────────────────────────────────────
    async loadHistory(range) {
      this.histRange = range;
      this.histLoading = true;               // show the "Loading…" pill until the chart repaints
      try {
        // The gateway on screen; the bridge maps its id to the serial its rows carry.
        if (!this.selectedGateway) return;
        const r = await fetch('api/metrics?range=' + range + this.gwQuery('&') + this._bucketQuery());
        const d = await r.json();
        this.renderChart(d.series || []);
      } catch (e) {
        console.warn('[Bridge] history load failed:', e.message);
      } finally {
        this.histLoading = false;
      }
    },

    // Site timezone (from the aGate) so charts read in aGate-local time, not the browser's.
    // Which selection a zone was read for: the gateway query, or '' for the default.
    _siteTzKey() { return this.gwQuery('?') + '|' + this.gateways.length; },
    async loadSiteTz() {
      const key = this._siteTzKey();
      this._siteTzFor = key;
      if (!this.selectedGateway) { this.siteTzOffsetMin = null; this.siteTzLabel = ''; this.siteTzShort = ''; return; }
      try {
        const r = await (await fetch('api/site/timezone' + this.gwQuery('?'))).json();
        if (this._siteTzFor !== key) return;        // a newer selection's answer wins
        if (r && r.available && r.offset_minutes != null) {
          this.siteTzOffsetMin = r.offset_minutes;
          this.siteTzLabel = r.label + (r.tz_str ? ' \u00b7 ' + r.tz_str : '');
          this.siteTzShort = this._tzShort(r);
        } else {
          // Never keep the PREVIOUS gateway's zone for this one (#144): the browser's zone
          // is the documented fallback.
          this.siteTzOffsetMin = null;
          this.siteTzLabel = '';
          this.siteTzShort = '';
        }
        if (this._lastSeries) this.renderChart(this._lastSeries);   // re-render with correct tz
      } catch (e) { /* falls back to browser tz */ }
    },
    // Integration-host timezone (the bridge's own zone) for the SYSTEM OF RECORD — audit trail,
    // app logs, notification log, scheduler activity, offline-since. See docs/TIMEZONES.md.
    async loadHostTz() {
      try {
        const r = await (await fetch('api/host/timezone')).json();
        if (r && r.available && r.offset_minutes != null) {
          this.hostTzOffsetMin = r.offset_minutes;
          this.hostTzLabel = r.label + (r.tz_name ? ' \u00b7 ' + r.tz_name : '');
        }
      } catch (e) { /* falls back to browser tz */ }
    },
    // Format epoch-seconds ts in the HOST zone (shift epoch, render as UTC). opts = Intl options.
    _fmtHostTime(ts, opts) {
      if (ts == null || ts === '') return '';
      const o = opts || { year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: '2-digit', second: '2-digit', hour12: true };
      if (this.hostTzOffsetMin == null) return new Date(ts * 1000).toLocaleString([], o);
      return new Date((ts + this.hostTzOffsetMin * 60) * 1000).toLocaleString('en-US', { ...o, timeZone: 'UTC' });
    },
    // The site zone's short name: "AEDT" when the aGate names its zone, else "UTC+11".
    _tzShort(r) {
      if (r.tz_str) {
        try {
          const n = new Intl.DateTimeFormat('en-AU', { timeZone: r.tz_str, timeZoneName: 'short' })
            .formatToParts(new Date()).find(p => p.type === 'timeZoneName');
          if (n && !/^(GMT|UTC)/.test(n.value)) return n.value;
        } catch (e) { /* not an IANA name: the offset label below */ }
      }
      return r.label || '';
    },
    // #50, #148: the top bar's clock, as the Modbus Bridge's: the gateway's (site) time with
    // its zone and, when this browser is in another zone, "your time" too. With no site zone
    // known, only this browser's time, said as such.
    get clockText() {
      const now = this.clockNow;
      const hm = (d, tz) => new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit',
        hour12: false, ...(tz ? { timeZone: tz } : {}) }).format(d);
      const mine = new Date(now);
      const yours = 'your time ' + hm(mine) + (this._viewerTzShort() ? ' ' + this._viewerTzShort() : '');
      if (this.siteTzOffsetMin == null) return yours;
      const site = hm(new Date(now + this.siteTzOffsetMin * 60000), 'UTC') + ' ' + (this.siteTzShort || '');
      return -mine.getTimezoneOffset() === this.siteTzOffsetMin ? site : site + ' \u00b7 ' + yours;
    },
    _viewerTzShort() {
      try {
        return new Intl.DateTimeFormat('en-AU', { timeZoneName: 'short' }).formatToParts(new Date())
          .find(p => p.type === 'timeZoneName').value;
      } catch (e) { return ''; }
    },
    // A time axis's title: the zone its labels are in (the site's; this browser's without one).
    timeAxisTitle() {
      return 'Time (' + (this.siteTzOffsetMin != null && this.siteTzShort ? this.siteTzShort
        : 'your time' + (this._viewerTzShort() ? ' ' + this._viewerTzShort() : '')) + ')';
    },
    // #728: " UTC+11" after a SITE-zone time, only when the site's zone differs from the
    // browser's at that moment; '' when they match or no site zone is known.
    siteTzTag(ts) {
      if (this.siteTzOffsetMin == null || !this.siteTzShort) return '';
      const at = ts ? new Date(ts * 1000) : new Date();
      return -at.getTimezoneOffset() === this.siteTzOffsetMin ? '' : ' ' + this.siteTzShort;
    },
    // #770: a value shown to people, in Sentence case ("fired" → "Fired"). Only the first
    // letter changes, so TOU, VPP and SoC keep their capitals; keys and API values don't.
    sentence(v) {
      if (v == null || v === '') return v;
      const s = String(v);
      return s.charAt(0).toUpperCase() + s.slice(1);
    },
    // #748: one short date for list columns, "18 Nov 18:01", in the zone the list already
    // used: 'host' (bridge host), 'site' (aGate) or 'local' (this browser).
    _zoneOffset(zone) {
      return zone === 'host' ? this.hostTzOffsetMin : zone === 'site' ? this.siteTzOffsetMin : null;
    },
    shortWhen(ts, zone) {
      if (ts == null || ts === '') return '';
      const o = { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' };
      const off = this._zoneOffset(zone);
      const s = off == null ? new Date(ts * 1000).toLocaleString('en-GB', o)
        : new Date((ts + off * 60) * 1000).toLocaleString('en-GB', { ...o, timeZone: 'UTC' });
      return s.replace(',', '');
    },
    // The full timestamp behind a short one (its title), with the site's zone label when
    // that zone differs from the browser's (#728).
    fullWhen(ts, zone) {
      if (ts == null || ts === '') return '';
      if (zone === 'host') return this._fmtHostTime(ts);
      if (zone === 'site') {
        const o = { year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: '2-digit', second: '2-digit', hour12: true };
        return this._fmtSiteTime(ts, o) + this.siteTzTag(ts);
      }
      return new Date(ts * 1000).toLocaleString();
    },
    // Format an epoch-seconds ts as HH:MM:SS in the SITE tz (shift epoch, render as UTC).
    _fmtSiteTime(ts, opts) {
      if (ts == null || ts === '') return '';
      if (opts) {   // caller wants a full date/time (e.g. analytics axis) in the SITE zone
        if (this.siteTzOffsetMin == null) return new Date(ts * 1000).toLocaleString([], opts);
        return new Date((ts + this.siteTzOffsetMin * 60) * 1000).toLocaleString('en-US', { ...opts, timeZone: 'UTC' });
      }
      if (this.siteTzOffsetMin == null) return new Date(ts * 1000).toLocaleTimeString();
      const d = new Date((ts + this.siteTzOffsetMin * 60) * 1000);
      return d.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit', second: '2-digit', hour12: true, timeZone: 'UTC' });
    },
    renderChart(series) {
      series = series || [];
      this._lastSeries = series;                 // retain for CSV export / unit re-render
      const el = document.getElementById('histChart');
      if (!el || typeof Chart === 'undefined') return;
      // Category x-axis with formatted labels — no time scale / date adapter needed.
      const labels = series.map(p => this._fmtSiteTime(p.ts));
      // Power axis respects the display unit: W series ÷1000 → kW when selected.
      const kw = this.powerUnit === 'kW';
      const scale = kw ? 0.001 : 1;
      const yLabel = kw ? 'kW' : 'W';
      // Friendly labels + DISTINCT colours per series, aligned to the Modbus Bridge /
      // FWHAI palette (Battery cyan · Grid red · Solar amber · Home violet · SoC green).
      const dsPower = (label, key, color) => ({
        label, data: series.map(p => (p[key] == null ? null : p[key] * scale)),
        borderColor: color, backgroundColor: color + '22',
        yAxisID: 'y', pointRadius: 0, borderWidth: 1.5, tension: 0.25,
      });
      const cfg = {
        type: 'line',
        data: {
          labels,
          datasets: [
            {
              label: 'SoC %', data: series.map(p => p.soc),
              borderColor: '#22c55e', backgroundColor: '#22c55e22',
              yAxisID: 'y1', pointRadius: 0, borderWidth: 1.5, tension: 0.25,
            },
            dsPower('Grid', 'grid_w', '#ef4444'),      // red — import/export
            dsPower('Solar', 'solar_w', '#f59e0b'),    // amber
            dsPower('Battery', 'battery_w', '#06b6d4'), // cyan (was green — clashed with SoC)
            dsPower('Home', 'load_w', '#a78bfa'),      // violet (was grey — clashed w/ grid)
          ],
        },
        options: {
          responsive: true, maintainAspectRatio: false,
          // No animation: we destroy()+recreate on every range switch, and an animated
          // redraw schedules a requestAnimationFrame that fires AFTER the next destroy —
          // drawing on a nulled canvas ctx ("null is not an object (evaluating 't.save')").
          // Disabling it also makes range switches repaint instantly.
          animation: false,
          interaction: { mode: 'index', intersect: false },
          scales: {
            x: { ticks: { maxTicksLimit: 8, autoSkip: true },
                 title: { display: true, text: this.timeAxisTitle(), color: '#64748b' } },
            y: {
              position: 'left', title: { display: true, text: yLabel },
              ticks: { callback: (v) => (kw ? v : Math.round(v)) },
            },
            y1: {
              position: 'right', min: 0, max: 100,
              grid: { drawOnChartArea: false },
              title: { display: true, text: 'SoC %' },
            },
          },
          plugins: {
            legend: { labels: { boxWidth: 10 } },
            tooltip: {
              callbacks: {
                label: (ctx) => {
                  const v = ctx.parsed.y;
                  if (v == null) return `${ctx.dataset.label}: --`;
                  if (ctx.dataset.yAxisID === 'y1') return `${ctx.dataset.label}: ${v.toFixed(0)}%`;
                  return `${ctx.dataset.label}: ${kw ? v.toFixed(2) : Math.round(v)} ${yLabel}`;
                },
              },
            },
          },
        },
      };
      // Destroy + recreate on each render. This is safe ONLY because `animation: false` (above)
      // makes the draw synchronous — so there is never a pending requestAnimationFrame that would
      // fire after destroy() nulls the canvas ctx (the "null is not an object (evaluating
      // 't.save')" crash). We avoid the two alternatives that DON'T work with this build:
      // reassigning `options` (drops the normalised events array -> hover crash) and reassigning
      // `data` in place (corrupts scale/layout state -> "fullSize"/"y" undefined, stack overflow).
      if (this._chart) {
        this._chart.destroy();
        this._chart = null;
      }
      this._chart = new Chart(el, cfg);
    },

    // Grow / shrink the chart height (near-fullscreen for detail inspection).
    toggleExpand() {
      this.histExpanded = !this.histExpanded;
      setTimeout(() => { if (this._chart) this._chart.resize(); }, 60);
    },

    // Download the currently-loaded series as CSV (client-side; no backend).
    exportHistoryCsv() {
      const series = this._lastSeries || [];
      const header = 'ts,soc,grid_w,solar_w,battery_w,load_w';
      const rows = series.map(p => [p.ts, p.soc, p.grid_w, p.solar_w, p.battery_w, p.load_w]
        .map(x => (x == null ? '' : x)).join(','));
      const csv = [header, ...rows].join('\n');
      const blob = new Blob([csv], { type: 'text/csv' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `fwh-history-${this.histRange}-${Date.now()}.csv`;
      a.click();
      URL.revokeObjectURL(url);
    },

    // ── Copy to the clipboard ──────────────────────────────
    //: True when the text reached the clipboard. HA ingress is often plain http, where
    //  navigator.clipboard does not exist (#327), so fall back to execCommand on a
    //  temporary text box, the same path as ha_tab.js copyDash() and terminal.js copyAll().
    async copyText(text) {
      try {
        if (navigator.clipboard && window.isSecureContext) {
          await navigator.clipboard.writeText(text); return true;
        }
      } catch (e) { /* fall through to the selection path */ }
      const box = document.createElement('textarea');
      box.value = text; box.setAttribute('readonly', '');
      box.style.cssText = 'position:fixed;top:0;left:0;opacity:0';
      document.body.appendChild(box);
      try { box.select(); return document.execCommand('copy'); }
      catch (e) { return false; }
      finally { box.remove(); }
    },

    // ── Toasts ─────────────────────────────────────────────
    toast(message, level = 'info') {
      const id = ++this._toastId;
      this.toasts.push({ id, message, level });
      setTimeout(() => {
        this.toasts = this.toasts.filter(t => t.id !== id);
      }, 4000);
    },

    // ── Command progress (#288) ─────────────────────────────────────────────
    // A long command's dialog stays open: sent → the aGate confirms (read back from the
    // poll), or it refuses, or the time limit passes. Closing early only hides it; the
    // result then comes as a toast. Without a `confirmed` check the reply's own read-back
    // ({ok, confirmed, detail}, #847) is the result: the generator and smart circuits.
    cmdProgress: { open: false, title: '', steps: [], result: '', level: '', elapsed: 0, done: false, limit: 0 },
    CMD_POLL_MS: 3000,
    async trackCommand({ title, waitLabel, send, confirmed, doneText, limitS = 120,
                         notifyWhenDone = false, retry = true, timeoutText = '' }) {
      const args = { title, waitLabel, send, confirmed, doneText, limitS, notifyWhenDone,
                     retry, timeoutText };
      this.cmdProgress = { open: true, title, result: '', level: '', elapsed: 0, done: false,
                           note: '', limit: limitS,
                           // Try again (#847): only the user's press re-sends it. Never for
                           // a command that must not be repeated (a reboot, #1076).
                           retry: retry === false ? null : args,
                           steps: [{ label: 'Sent to the aGate', state: 'wait' },
                                   { label: waitLabel, state: 'pending' }] };
      const p = this.cmdProgress;
      const t0 = Date.now();
      const tick = setInterval(() => { p.elapsed = Math.round((Date.now() - t0) / 1000); }, 1000);
      const finish = (level, result) => {
        clearInterval(tick);
        p.elapsed = Math.round((Date.now() - t0) / 1000);
        Object.assign(p, { level, result, done: true });
        if (!p.open) this.toast(`${title}: ${result}`, level === 'ok' ? 'info' : 'error');
      };
      // The send has the same time limit: a write that reads back waits on the aGate.
      const abort = new AbortController();
      const cut = setTimeout(() => abort.abort(), limitS * 1000);
      let d = {};
      try {
        const r = await send(abort.signal);
        d = await r.json().catch(() => ({}));
        if (!r.ok || d.ok === false) {
          p.steps[0].state = 'fail';
          const why = r.status === 403 ? 'control writes are disabled (read-only)'
            : (d.detail || (d.result !== undefined ? `result ${d.result}` : `HTTP ${r.status}`));
          return finish('fail', `The aGate refused it: ${why}.`);
        }
      } catch (e) {
        p.steps[0].state = 'fail';
        return finish(abort.signal.aborted ? 'warn' : 'fail', abort.signal.aborted
          ? `No answer after ${limitS} s. The aGate may still apply it: check before trying again.`
          : `Not sent: ${e.message}.`);
      } finally { clearTimeout(cut); }
      p.steps[0].state = 'done';
      if (!confirmed) {
        p.steps[1].state = d.confirmed === false ? 'fail' : 'done';
        return finish(d.confirmed === false ? 'warn' : 'ok', d.detail || doneText);
      }
      p.steps[1].state = 'wait';
      // The aGate can take over a minute and may drop off the network while it switches:
      // say it is waiting, show it going offline and coming back, and (when the push for
      // it is on) that a notification follows, so the dialog can be closed.
      p.note = 'Waiting for the aGate to respond…'
        + (notifyWhenDone ? ' You can close this: a notification is sent when it confirms.' : '');
      let offline = null;
      while (Date.now() - t0 < limitS * 1000) {
        await new Promise(res => setTimeout(res, this.CMD_POLL_MS));
        await this.poll();
        const back = () => Object.assign(offline, { state: 'done', label: 'aGate online again' });
        if (this.summary.ok === false && !offline) {
          p.steps.splice(p.steps.length - 1, 0,
                         { label: 'aGate offline — waiting for it to come back', state: 'wait' });
          offline = p.steps[p.steps.length - 2];   // the reactive copy, so edits show
        } else if (this.summary.ok && offline && offline.state === 'wait') {
          back();
        }
        if (confirmed()) {
          if (offline && offline.state === 'wait') back();
          p.note = '';
          p.steps[p.steps.length - 1].state = 'done';
          return finish('ok', `${doneText} — done in ${Math.round((Date.now() - t0) / 1000)} s.`);
        }
      }
      p.note = '';
      p.steps[p.steps.length - 1].state = 'fail';
      finish('warn', timeoutText || (`No confirmation after ${Math.round(limitS / 60)} min. `
        + `The aGate may still switch: watch the top bar.`));
    },
    closeCmdProgress() { this.cmdProgress.open = false; },
    retryCommand() {
      const args = this.cmdProgress.retry;
      if (args) this.trackCommand(args);
    },

    // ── OFF-GRID pill → modal: every off-grid gateway, why, for how long, the battery
    //    and time left (same line as the push); Reconnect for a user-requested one.
    offgridModal: { open: false, rows: [], notify: false, now: Date.now(), details: {} },
    async _offgridStatus() {
      try { return await (await fetch('api/offgrid/status')).json(); } catch (e) { return null; }
    },
    async openOffgridModal() {
      const m = this.offgridModal;
      Object.assign(m, { open: true, now: Date.now(), details: {} });
      const d = await this._offgridStatus();
      Object.assign(m, { rows: d?.gateways || [], notify: !!d?.notify });
      clearInterval(this._ogTick);
      this._ogTick = setInterval(() => { if (m.open) m.now = Date.now(); else clearInterval(this._ogTick); }, 30000);
    },
    offgridFor(row) {
      if (!row.since) return 'Off-grid (start not seen by this bridge)';
      const min = Math.max(0, Math.floor((this.offgridModal.now / 1000 - row.since) / 60));
      const h = Math.floor(min / 60);
      return 'Off-grid for ' + (h ? `${h} h ${min % 60} min` : `${min} min`);
    },
    // Details (expandable): read when first opened, per gateway — a live read of the
    // circuits (and generator), so not on every open of the dialog.
    async toggleOffgridDetails(row) {
      const d = this.offgridModal.details;
      if (d[row.id]) { d[row.id] = { ...d[row.id], open: !d[row.id].open }; return; }
      d[row.id] = { open: true, loading: true, rows: [], errors: {} };
      try {
        const r = await (await fetch(`api/offgrid/details?gateway=${encodeURIComponent(row.id)}`)).json();
        d[row.id] = { open: true, loading: false, rows: r.rows || [], errors: r.errors || {} };
      } catch (e) {
        d[row.id] = { open: true, loading: false, rows: [], errors: { read: e.message } };
      }
    },
    async reconnectFrom(row) {
      this.offgridModal.open = false;
      if (row.id !== this.selectedGateway) { this.selectGateway(row.id); await this.poll(); }
      await this.setOffgrid(false);
    },

    // ── Styled confirm dialog (replaces native confirm()) ──────────────────
    confirmState: { open: false, title: '', message: '', danger: false, expect: '', typed: '' },
    _confirmResolve: null,
    // Await a themed yes/no modal; resolves true (OK) / false (Cancel). ``expect``: OK stays
    // disabled until exactly that text is typed (confirmTyped).
    confirmDialog(message, { title = 'Please confirm', danger = false, expect = '' } = {}) {
      this.confirmState = { open: true, title, message, danger, expect, typed: '' };
      return new Promise((resolve) => { this._confirmResolve = resolve; });
    },
    confirmTyped(message, expect, opts = {}) { return this.confirmDialog(message, { ...opts, expect }); },
    confirmResolve(ok) {
      this.confirmState.open = false;
      const r = this._confirmResolve; this._confirmResolve = null;
      if (r) r(ok);
    },
  });

  // x-data="dialogSize('<key>')" on a dialog panel: Default / Medium / Full snap it to a
  // size, and its corner drags to any size in between (#337). The choice is remembered per
  // browser; a drag lasts until the next snap. Same sizes as the Modbus Bridge.
  const DIALOG_SIZES = {
    default: { width: '36rem', height: '' },
    medium: { width: '64rem', height: '80dvh' },
    full: { width: 'calc(100vw - 2rem)', height: 'calc(100dvh - 2rem)' },
  };
  Alpine.data('dialogSize', (key) => {
    // The element stays out of the reactive data: Alpine's proxy breaks style writes.
    let panel = null;
    return {
      size: (() => {
        try { return DIALOG_SIZES[localStorage.getItem(key)] ? localStorage.getItem(key) : 'default'; }
        catch { return 'default'; }
      })(),
      init() { panel = this.$el; this.applySize(); },
      setSize(s) {
        this.size = s;
        try { localStorage.setItem(key, s); } catch { /* private mode */ }
        this.applySize();
      },
      applySize() {
        Object.assign(panel.style, DIALOG_SIZES[this.size], {
          // 90dvh as before, and never taller than the backdrop it sits in (less the
          // panel's margins), so the footer stays on screen on a phone (#734).
          maxWidth: 'calc(100vw - 1rem)', maxHeight: 'min(90dvh, calc(100% - 1rem))',
          resize: 'both', overflow: 'hidden',
        });
      },
      // A text box in the dialog grows with what's typed (it can still be dragged).
      fitTextarea(el) {
        if (!el.offsetParent) return;    // hidden (x-show): no height to measure yet
        el.style.height = 'auto';
        el.style.height = `${el.scrollHeight + 2}px`;
      },
    };
  });

});
