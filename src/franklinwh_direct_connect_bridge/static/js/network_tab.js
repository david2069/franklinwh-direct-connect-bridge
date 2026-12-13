/**
 * FranklinWH Local Bridge — Network tab.
 * On-LAN network diagnostics for the selected aGate (GET /api/network): the
 * router→internet→cloud connectivity chain (1113), bridge-side reachability the cloud can't
 * see (ping/:9000/:502), interfaces + signal (1118), interface switches (1119), and the
 * AWS-IoT endpoint/region (1121, credentials redacted server-side).
 */
// #1183: the open Network tab probes again on its own every 2 minutes, a minute after a
// Wi-Fi change, and at once after any network change the bridge notes. Results older
// than STALE_AFTER_MIN, or from before a change, are marked out of date.
const AUTO_PROBE_MS = 120000;
const AFTER_CHANGE_MS = 60000;
const STALE_AFTER_MIN = 5;

function networkTab() {
  // The Leaflet map stays out of the reactive data: Alpine's proxy breaks Leaflet objects.
  let leafletP = null, map = null, layer = null;
  return {
    net: null,
    loading: false,
    pingResult: null,
    pinging: false,
    pop: null,
    // CloudFront edge period (Today / 7 days / 30 days / All kept) — the tables and the map.
    popPeriod: '30d',
    // PoP map dialog (Leaflet, vendored; online tiles). Offline = the tiles or Leaflet
    // couldn't load: the dialog says so and the tables still work.
    mapOpen: false,
    mapOffline: false,
    mapTransOpen: true,
    // Watch: a live ping until Stop (#730), one round-trip a second into a rolling strip;
    // drop-outs marked with their start and length; stops by itself after 15 min or when
    // the page is left; one run at a time per gateway (the server refuses a second).
    watching: false,
    latHistory: [],
    watchTick: 0,
    watchRun: '',
    watchStarted: 0,
    watchSent: 0,
    watchLost: 0,
    watchMinMs: null,
    watchMaxMs: null,
    watchSumMs: 0,
    watchDrops: [],
    watchStopped: '',
    // Drop-outs in the last 24 h, from the link history (no extra aGate traffic).
    dropouts: null,
    // Sub-tab (#943, Wi-Fi #999): overview | interfaces | wifi | cloud, remembered in this browser.
    view: (function () { try { const v = localStorage.getItem('fwh-network-view'); return ['overview', 'interfaces', 'wifi', 'cloud'].includes(v) ? v : 'overview'; } catch (e) { return 'overview'; } })(),

    setView(v) {
      this.view = ['overview', 'interfaces', 'wifi', 'cloud'].includes(v) ? v : 'overview';
      try { localStorage.setItem('fwh-network-view', this.view); } catch (e) { /* private mode */ }
    },

    init() {
      // The sidebar's Network children open a sub-tab, and mark the open one (#943).
      this.$store.app.networkView = this.view;
      this.$watch('view', (v) => { this.$store.app.networkView = v; if (v === 'wifi') this.loadWifi(); });
      window.addEventListener('fwh-open-network', (e) => this.setView(e.detail && e.detail.view));
      // A reconnect finished (#999): the tab shows the link it left the aGate on. Probed
      // again a minute later (#1183): the internet and the aGate's cloud link take a while
      // to come up after a join, and the first probe can land before they do.
      window.addEventListener('fwh-wifi-done', () => {
        if (this.$store.app.activeTab === 'network') this.load();
        setTimeout(() => { if (this._onScreen()) this.load(); }, AFTER_CHANGE_MS);
      });
      // Back on screen (laptop woke, phone unlocked, tab switched back): probe again if
      // the results are more than half a minute old (#1183).
      document.addEventListener('visibilitychange', () => {
        if (this._onScreen() && this.ranAt && Date.now() - this.ranAt > 30000) this.load();
      });
      // Loads on first SHOW, not on page load — see lazyTab(). load() pulls the link
      // history in too, so the card arrives with the probes rather than separately.
      const t = lazyTab(this, 'network', () => this.load());
      this.$watch('$store.app.selectedGateway', () => { this.wifi = null; t.reload(); });
      // The history is a local DB read, not a device probe, so it can refresh on a
      // timer — but only while the tab is on screen.
      setInterval(() => { if (this.$store.app.activeTab === 'network') this.loadLink(); }, 15000);
      // The age and the automatic probe (#1183): "probed just now" stayed on screen for
      // minutes, over results from before a Wi-Fi change (owner, 2026-12-12).
      setInterval(() => {
        this.now = Date.now();
        if (this._onScreen() && this.ranAt && this.now - this.ranAt >= AUTO_PROBE_MS) this.load();
      }, 5000);
    },

    // Re-render clock for the age and the stale mark (#1183).
    now: Date.now(),
    // The change this tab last re-probed for, so one change probes once.
    _probedFor: null,

    _onScreen() {
      return this.$store.app.activeTab === 'network' && document.visibilityState === 'visible'
        && !this.loading;
    },

    /** The last network change the bridge noted, when it is newer than these results. */
    _newerChange() {
      const c = this.link && this.link.network_changed;
      const at = this.net && this.net.probe_ts;
      return (c && at && c.ts > at) ? c : null;
    },

    /** Why the results on screen are out of date, or '' when they are current (#1183). */
    staleText() {
      if (!this.net || !this.ranAt) return '';
      const c = this._newerChange();
      if (c) return 'Out of date: these results are from before ' + c.reason + ' at '
        + new Date(c.ts * 1000).toLocaleTimeString() + '. Probing again…';
      const min = Math.floor((this.now - this.ranAt) / 60000);
      if (min >= STALE_AFTER_MIN) return 'Out of date: probed ' + min + ' min ago.';
      return '';
    },

    // When the probes last actually ran. A panel of numbers with nothing saying when
    // they were read cannot be told apart from the same panel five minutes stale —
    // which is why pressing the button looked like it did nothing.
    ranAt: null,
    ranMs: null,

    error: '',

    async loadPop() {
      try {
        const pr = await this.$store.app.fetchTimeout('api/cloud/pop?period=' + this.popPeriod, 10000);
        this.pop = await pr.json();
        if (this.mapOpen) this.drawMap();
      } catch (e) { /* optional */ }
    },

    setPopPeriod(p) { this.popPeriod = p; this.loadPop(); },

    // "1.5m", "3.2h", "2.1d": how long the edge stayed on a PoP.
    stayText(s) {
      if (s == null) return '—';
      if (s < 3600) return (s / 60).toFixed(1) + 'm';
      if (s < 86400) return (s / 3600).toFixed(1) + 'h';
      return (s / 86400).toFixed(1) + 'd';
    },

    // Errors & retries rows: each library error category, then refreshes / retries / logins.
    errorRows() {
      const a = (this.pop && this.pop.api) || null;
      if (!a) return [];
      const rows = Object.entries(a.errors_by_type || {}).map(([k, v]) => ({ k, label: k, n: v, err: true }));
      rows.push({ k: 'refresh', label: 'Token refreshes', n: a.token_refresh_count, err: false });
      rows.push({ k: 'retry', label: 'Retries (401 → refresh)', n: a.retry_count, err: false });
      rows.push({ k: 'login', label: 'Logins', n: a.login_count, err: false });
      return rows;
    },

    homePop() {
      const d = (this.pop && this.pop.distribution) || {};
      return Object.keys(d)[0] || null;        // distribution is sorted, most requests first
    },

    // Leaflet is loaded on first use only (it's ~150 kB), from the bridge itself.
    _ensureLeaflet() {
      if (window.L) return Promise.resolve(window.L);
      if (leafletP) return leafletP;
      leafletP = new Promise((resolve, reject) => {
        const css = document.createElement('link');
        css.rel = 'stylesheet'; css.href = 'static/css/leaflet-1.9.4.css';
        document.head.appendChild(css);
        const s = document.createElement('script');
        s.src = 'static/js/leaflet-1.9.4.min.js';
        s.onload = () => resolve(window.L);
        s.onerror = () => { leafletP = null; reject(new Error('Leaflet did not load')); };
        document.head.appendChild(s);
      });
      return leafletP;
    },

    async openMap() {
      this.mapOpen = true;
      this.mapTransOpen = window.innerWidth >= 640;     // folded on a phone: the map first
      this.mapOffline = false;
      await this.$nextTick();
      try {
        const L = await this._ensureLeaflet();
        const el = document.getElementById('pop-map');
        if (!map) {
          map = L.map(el, { worldCopyJump: true }).setView([0, 150], 2);
          // OpenStreetMap's tile usage policy: a Referer is required (Home Assistant's
          // pages send none, Referrer-Policy: no-referrer, so tiles came back "Access
          // blocked"), and the a/b/c subdomains are retired.
          const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
            maxZoom: 8,
            referrerPolicy: 'strict-origin-when-cross-origin',
            attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
          });
          let bad = 0;
          tiles.on('tileerror', () => { if (++bad >= 4) this.mapOffline = true; });
          tiles.on('tileload', () => { bad = 0; this.mapOffline = false; });
          tiles.addTo(map);
        }
        setTimeout(() => map && map.invalidateSize(), 50);
        this.drawMap();
      } catch (e) {
        this.mapOffline = true;
      }
    },

    closeMap() { this.mapOpen = false; },

    drawMap() {
      const L = window.L;
      if (!L || !map || !this.pop) return;
      if (layer) layer.remove();
      layer = L.layerGroup().addTo(map);
      const dist = this.pop.distribution || {};
      const locs = this.pop.locations || {};
      const max = Math.max(1, ...Object.values(dist));
      const home = this.homePop();
      const pts = [];
      for (const [pp, n] of Object.entries(dist)) {
        const g = locs[pp];
        if (!g) continue;                       // unknown code: in the table, not on the map
        const isHome = pp === home;
        L.circleMarker([g.lat, g.lon], {
          radius: 6 + 22 * Math.sqrt(n / max),
          color: isHome ? '#f59e0b' : '#3b82f6', weight: 2,
          fillColor: isHome ? '#f59e0b' : '#3b82f6', fillOpacity: isHome ? 0.45 : 0.35,
        }).bindTooltip(pp + ' · ' + g.city + ' · ' + n + ' requests' + (isHome ? ' · home' : ''))
          .addTo(layer);
        pts.push([g.lat, g.lon]);
      }
      if (pts.length) map.fitBounds(pts, { padding: [40, 40], maxZoom: 5 });
    },

    async load() {
      this.loading = true;
      this.error = '';
      const t0 = Date.now();
      try {
        // Generous, because this probe is genuinely slow — an aGate session plus
        // ping, :502 and four reads. But BOUNDED: with no timeout the button sat on
        // "Probing…" indefinitely, and the tab gave no way to tell slow from hung.
        const r = await this.$store.app.fetchTimeout(
          'api/network' + this.$store.app.gwQuery('?'), 45000);
        if (!r.ok) throw new Error('HTTP ' + r.status);
        this.net = await r.json();
        if (this.view === 'wifi') this.loadWifi();
        await this.loadPop();
        this.ranAt = Date.now();
        this.ranMs = this.ranAt - t0;
      } catch (e) {
        // fetchErrorText arrived on main with #19; use it rather than keeping a
        // second copy of the same browser-error translation.
        this.error = fetchErrorText(e, 'api/network');
        this.$store.app.toast('Network probe failed: ' + this.error, 'error');
      } finally { this.loading = false; }
      this.loadLink();                   // the probes just ran, pass or fail
    },

    // ── link history (RUNTIME_DESIGN §6.9) ────────────────────────────────
    // The topology above draws the links; this says how each has BEHAVED. Only the
    // legs the poll cycle actually measures are here — the rest are named as gaps by
    // the endpoint rather than quietly omitted.
    link: null,
    linkError: '',
    openLeg: null,

    async loadLink() {
      try {
        const url = 'api/health/link' + this.$store.app.gwQuery();
        const r = await fetch(url);
        if (!r.ok) throw new Error(r.statusText);
        this.link = await r.json();
        this.linkError = '';
        // The network changed after these results (#1183): probe again, once per change.
        const c = this._newerChange();
        if (c && this._probedFor !== c.ts && this._onScreen()) {
          this._probedFor = c.ts;
          this.load();
        }
        this.loadDropouts();
        this.loadFourG();
      } catch (e) {
        const m = (e && e.message) || String(e);
        this.linkError = /load failed|failed to fetch|networkerror/i.test(m)
          ? 'could not reach api/health/link — the request never completed'
          : 'api/health/link: ' + m;
      }
    },

    /** A duration in words. '4920 s' is a number; '1h 22m' is an answer. */
    dur(s) {
      if (s == null) return '--';
      s = Math.max(0, Math.round(s));
      if (s < 60) return s + 's';
      if (s < 3600) return Math.floor(s / 60) + 'm ' + (s % 60) + 's';
      if (s < 86400) return Math.floor(s / 3600) + 'h ' + Math.floor((s % 3600) / 60) + 'm';
      return Math.floor(s / 86400) + 'd ' + Math.floor((s % 86400) / 3600) + 'h';
    },
    when(ts) { return ts ? new Date(ts * 1000).toLocaleString() : 'never'; },

    ranText() {
      if (!this.ranAt) return '';
      const age = Math.round((this.now - this.ranAt) / 1000);
      const when = age < 60 ? (age < 5 ? 'just now' : age + 's ago')
                            : Math.floor(age / 60) + ' min ago (' + new Date(this.ranAt).toLocaleTimeString() + ')';
      return `probed ${when} · took ${(this.ranMs / 1000).toFixed(1)}s`;
    },

    // aGate payloads nest under result / commSetPara — dig for a key wherever it lives.
    dig(o, key) {
      if (!o || typeof o !== 'object') return undefined;
      if (key in o) return o[key];
      for (const w of ['result', 'commSetPara']) {
        if (o[w] && typeof o[w] === 'object') { const v = this.dig(o[w], key); if (v !== undefined) return v; }
      }
      return undefined;
    },
    statusOk(v) { return v === 1 || v === true || v === '1' || v === 'online' || v === 'connected' || v === 'ok'; },

    // The connectivity chain: LAN router → internet → FranklinWH cloud (AWS).
    // NB: the 1113 top-level routerStatus/netStatus/awsStatus read 0 on observed firmware
    // (a field-position quirk, like 1801) — derive from the RELIABLE per-link fields + 1118.
    tri(vals) {  // true if any is ok; null if none reported; else false
      if (vals.some(v => this.statusOk(v))) return true;
      return vals.every(v => v == null) ? null : false;
    },
    get chain() {
      const c = this.net && this.net.connectivity;
      const g = (k) => this.dig(c, k);
      const ifAws = this.net && this.net.interfaces && this.net.interfaces.awsStatus;
      const router = this.tri([g('wifiConnectRouterStatus'), g('EthConnectRouterStatus'), g('4GConnectBSStatus')]);
      // 1118 decides (#981): on the reference aGate 1114 awsStatus read 0 while 1118 read 1 and
      // the cloud worked (B30D06 and B65D00), so a 1114 0 alone is no evidence of a down link.
      const cloud = ifAws == null ? null : this.statusOk(ifAws);
      // No dedicated reliable "internet" flag — cloud-reachable implies internet, else netStatus.
      const inet = cloud === true ? true : this.tri([g('netStatus')]);
      return [
        { label: 'Router / LAN', v: router },
        { label: 'Internet', v: inet },
        { label: 'FranklinWH cloud (AWS IoT)', v: cloud },
      ];
    },
    get reach() { return (this.net && this.net.reachability) || {}; },
    get ifaces() {
      const n = (this.net && this.net.interfaces) || {};
      const c = this.net && this.net.connectivity;
      const wifiSig = this.dig(c, 'WifiSignalStrength');
      const cellSig = this.dig(c, '4GSignalStrength');
      return [
        { name: 'Wi-Fi', d: n.wifi, extra: wifiSig != null ? ('signal ' + wifiSig) : null },
        { name: 'Ethernet 0', d: n.eth0, extra: null },
        { name: 'Ethernet 1', d: n.eth1, extra: null },
        { name: 'Cellular / 4G', d: n.operator, extra: (cellSig != null ? ('signal ' + cellSig)
            : ((n.operator && n.operator.rssi != null) ? ('RSSI ' + n.operator.rssi) : null)) },
      ].filter(x => x.d && Object.values(x.d).some(v => v !== null && v !== undefined && v !== ''));
    },
    get cloudRows() {
      const c = (this.net && this.net.cloud) || null;
      if (!c) return null;
      const noise = new Set(['opt', 'result', 'reason', 'code', 'message', 'sno', 'pointId', 'pointMax']);
      return Object.entries(c).filter(([k, v]) => typeof v !== 'object' && v !== null && v !== '' && !noise.has(k));
    },
    get switchRows() {
      const s = (this.net && this.net.switches) || {};
      const src = (s.result && typeof s.result === 'object') ? (s.result.commSetPara || s.result) : s;
      const noise = new Set(['opt', 'result', 'reason', 'code', 'message']);
      return Object.entries(src || {}).filter(([k, v]) => typeof v !== 'object' && !noise.has(k));
    },

    val(v) { return (v === null || v === undefined || v === '') ? '–' : v; },
    onoff(v) { return this.statusOk(v) ? 'on' : (v === 0 || v === '0' || v === false ? 'off' : this.val(v)); },

    // ── Topology diagram + ping ──────────────────────────────────────────
    get topo() { return (this.net && this.net.topology) || {}; },

    // Uplinks to the FranklinWH cloud — which physical link is ACTIVE (carrying traffic),
    // which are available (switched on AND link up or an address; 4G: switched on), which
    // are down (switched on, no link) or off. Same rule as the interface rows (#997): a
    // switch alone is not a link. + signal where reported.
    get links() {
      const c = this.net && this.net.connectivity;
      const rows = this.diag.rows;
      // A field the aGate didn't send is not evidence that a link is off (#302).
      const mk = (name, sigKey, ifNames = [name]) => {
        const rs = rows.filter((r) => ifNames.includes(r.name));
        const conn = this.tri(rs.map((r) => r.link));
        const enabled = this.tri(rs.map((r) => r.enabled));
        return { name, state: conn ? 'active' : (rs.some((r) => r.available) ? 'available'
                 : (conn === null && enabled === null ? 'not reported' : (enabled ? 'down' : 'off'))),
                 signal: sigKey ? this.dig(c, sigKey) : null };
      };
      return [
        mk('Wi-Fi', 'WifiSignalStrength'),
        mk('Ethernet', null, ['eth0', 'eth1']),
        mk('4G', '4GSignalStrength'),
      ];
    },
    linkColor(state) { return state === 'active' ? '#34d399' : (state === 'available' ? '#60a5fa' : '#64748b'); },

    // ── Topology link states (#941) ──────────────────────────────────────
    // The server's verdict per link: up / down (set up, not connected) / lost (was
    // connected, isn't now) / off (not set up) / unknown (not measured).
    get tlinks() { return (this.topo && this.topo.links) || {}; },
    stateColor(s) { return s === 'up' ? '#34d399' : s === 'down' ? '#ef4444' : s === 'lost' ? '#f59e0b' : '#475569'; },
    stateDash(s) { return (s === 'off' || s === 'unknown') ? '4 3' : ''; },
    stateText(s) {
      return { up: 'connected', down: 'not connected', lost: 'connection lost', off: 'not configured', unknown: 'not measured' }[s] || 'not measured';
    },
    //: How Home Assistant and the bridge reach each other on this install.
    haVia() {
      const h = this.topo && this.topo.home_assistant;
      return (h && h.install === 'addon') ? 'via Supervisor' : 'over the network';
    },
    mqttSub() {
      const m = this.topo && this.topo.mqtt;
      if (!m || !m.enabled) return '[Not configured]';
      return (m.host || '–') + (m.port ? ':' + m.port : '');
    },

    // One Status card (#943): the connectivity chain and the bridge's own reachability,
    // the same rows the two cards had.
    get statusRows() {
      const r = this.reach;
      const dot = (v) => (v === true ? 'up' : (v === false ? 'down' : 'unknown'));
      const c = this.chain;
      const mbState = r.modbus_502_state;
      return [
        { label: 'Router / LAN', state: dot(c[0].v), text: c[0].v == null ? 'unknown' : (c[0].v ? 'connected' : 'down') },
        { label: 'Internet', state: dot(c[1].v), text: c[1].v == null ? 'unknown' : (c[1].v ? 'connected' : 'down') },
        { label: 'FranklinWH cloud (AWS IoT)', state: dot(c[2].v), text: c[2].v == null ? 'unknown' : (c[2].v ? 'connected' : 'down') },
        { label: 'Ping', state: r.ping === true ? 'up' : (r.ping === false ? 'down' : 'unknown'),
          text: r.ping === true ? 'reply' : (r.ping === false ? 'no reply' : 'n/a') },
        { label: 'Direct Connect', state: r.sendmqtt_9000 ? 'up' : 'down',
          text: (r.sendmqtt_9000 ? 'OK' : 'FAILED') + (r.latency_ms != null ? ' · ' + r.latency_ms + ' ms' : '') },
        { label: 'Modbus TCP Server', state: mbState === 'up' ? 'up' : (mbState === 'down' ? 'down' : 'unknown'),
          text: this.mb502Label(r), title: this.mb502Title(r) },
      ];
    },
    mb502Title(r) {
      if (r.modbus_502 == null) return 'Not measured: the Modbus client of this bridge is off, this is a mock gateway, or it has not connected yet. The bridge does not probe the Modbus TCP Server of the aGate to show this; it reports its last real connection (a force, release, ratings read or Test). This is not a statement about the gateway — its own SunSpec Modbus setting is on the SunSpec Modbus card.';
      if (r.modbus_502_state === 'unknown') return 'Unknown: the last real connection of the Modbus client (this bridge) was before the aGate link last came up, or the link is down now. The bridge does not probe the Modbus TCP Server of the aGate; a force, release, ratings read or Test updates this.';
      return '';
    },
    yesNo(v, yes, no) { return v === null ? 'not reported' : (v ? yes : no); },

    // Cloud-CLI-parity interface model: enabled / link / active (carrying) / available
    // (would carry if the active one stopped) / signal — with the reliable-vs-self-report
    // cloud distinction (317 authoritative, 339 self-report has been seen contradicting reality).
    get diag() {
      const c = (this.net && this.net.connectivity) || {};
      const ifc = (this.net && this.net.interfaces) || {};
      const s = (this.net && this.net.switches) || {};
      const sw = (s.result && typeof s.result === 'object') ? (s.result.commSetPara || s.result) : (s || {});
      const g = (k) => this.dig(c, k);
      const ok = (v) => this.statusOk(v);
      const specs = [
        { name: 'eth0', en: ['ethernet0NetSwitch'], link: 'EthConnectRouterStatus', o: ifc.eth0, sig: null, unit: '' },
        { name: 'eth1', en: ['ethernet1NetSwitch'], link: 'EthConnectRouterStatus', o: ifc.eth1, sig: null, unit: '' },
        { name: 'Wi-Fi', en: ['wifiNetSwitch'], link: 'wifiConnectRouterStatus', o: ifc.wifi, sig: g('WifiSignalStrength'), unit: '%' },
        { name: '4G', en: ['4GNetSwitch'], link: '4GConnectBSStatus', o: ifc.operator, sig: g('4GSignalStrength'), unit: '/52' },
      ];
      // enabled / link are true, false, or null = not reported (#302).
      const rows = specs.map((r) => {
        const enabled = this.tri(r.en.map((k) => sw[k]));
        const link = this.tri([g(r.link)]);
        const ip = r.o && r.o.ip;
        const hasAddr = !!(ip && ip !== '0.0.0.0');
        // 4G holds no IP while idle + SIM status isn't exposed locally → enabled ≈ available.
        const available = r.name === '4G' ? enabled === true : (enabled === true && (link === true || hasAddr));
        return { name: r.name, enabled, link, active: link === true, available,
                 reported: enabled !== null || link !== null || hasAddr,
                 ip: hasAddr ? ip : null, mac: (r.o && r.o.mac) || null,
                 dhcp: r.o ? r.o.dhcp : null, signal: r.sig, unit: r.unit };
      });
      const carrying = rows.filter((x) => x.active).map((x) => x.name);
      const available = rows.filter((x) => x.available).map((x) => x.name);
      return {
        rows, carrying, available, redundant: available.length > 1,
        reported: rows.some((x) => x.reported),
        fallback: available.filter((n) => !carrying.includes(n)),
        awsReliable: ok(ifc.awsStatus),        // 317 — authoritative
        awsSelfReport: ok(g('awsStatus')),     // 339 — self-report, unreliable
        routerRaw: g('routerStatus'),
      };
    },
    sigText(r) { return r.signal == null ? '–' : (r.signal + r.unit); },
    exportJson() {
      try {
        const blob = new Blob([JSON.stringify(this.net, null, 2)], { type: 'application/json' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url; a.download = 'fwh-network.json'; a.click();
        URL.revokeObjectURL(url);
      } catch (e) { this.$store.app.toast('Export failed: ' + e.message, 'error'); }
    },
    edgeColor(ok) { return ok === true ? '#34d399' : (ok === false ? '#ef4444' : '#475569'); },
    // :502 from the last REAL result, judged by the server against the link's uptime (#617):
    // 'up' green, 'down' red, 'unknown' grey + dashed, null not probed. Never probed (#221).
    mb502Color(p) {
      const s = p && p.modbus_502_state;
      return this.edgeColor(s === 'up' ? true : (s === 'down' ? false : null));
    },
    mb502Dash(p) { return (p && p.modbus_502_state === 'unknown') ? '4 3' : ''; },
    mb502Label(p) {
      const s = p && p.modbus_502_state;
      if (s === 'up') return 'open';
      if (s === 'down') return 'closed';
      if (s !== 'unknown') return 'not probed';
      if (!p.modbus_502_at) return 'unknown';
      const hm = new Date(p.modbus_502_at * 1000)
        .toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
      return 'unknown · last ' + (p.modbus_502 ? 'OK ' : 'failed ') + hm;
    },
    linkLabel(l) { return { wifi: 'Wi-Fi', eth: 'Ethernet', '4g': '4G' }[l] || '—'; },

    // Home Assistant node in the topology diagram. HA gets aGate entities via MQTT discovery
    // (broker → HA) and receives notifications/service calls over REST (bridge → HA).
    haTitle() {
      const h = this.topo && this.topo.home_assistant;
      if (!h || !h.configured) return "Home Assistant — not linked (add an HA instance in Settings)";
      const names = (h.instances || []).map((i) => i.name || i.host).filter(Boolean).join(", ");
      const ent = (h.published_entities != null) ? (h.published_entities + " published") : "nothing published now";
      return "Home Assistant · " + h.count + " instance" + (h.count === 1 ? "" : "s")
        + (names ? " · " + names : "") + " · " + this.haVia()
        + " · " + ent + " " + (h.via_mqtt ? "via MQTT discovery" : "(MQTT publishing off)")
        + " · bridge → HA: notifications and service calls (REST) · HA → bridge: button taps (WebSocket the bridge opens)";
    },
    haSub() {
      const h = this.topo && this.topo.home_assistant;
      if (!h || !h.configured) return "[Not configured]";
      const first = (h.instances && h.instances[0]) || {};
      const host = (first.host || "linked") + (h.count > 1 ? (" +" + (h.count - 1)) : "");
      return (h.exposed_entities != null ? (h.exposed_entities + " entities \u00b7 ") : "") + host;
    },
    fmtUptime(s) {
      if (s == null) return '–';
      s = Math.floor(s);
      const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
      if (d) return `${d}d ${h}h`;
      if (h) return `${h}h ${m}m`;
      return `${m}m ${s % 60}s`;
    },
    async runPing() {
      this.pinging = true;
      try {
        this.pingResult = await (await fetch('api/network/ping?count=5' + this.$store.app.gwQuery('&'))).json();
      } catch (e) {
        this.$store.app.toast('Ping failed: ' + e.message, 'error');
      } finally { this.pinging = false; }
    },

    // Live ping (#730): Watch runs until Stop, one round-trip a second to the Local API.
    toggleWatch() {
      if (this.watching) { this._stopWatch(''); return; }
      this.watching = true; this.watchStopped = '';
      this.latHistory = []; this.watchTick = 0; this.watchDrops = [];
      this.watchSent = 0; this.watchLost = 0; this.watchMinMs = null; this.watchMaxMs = null; this.watchSumMs = 0;
      this.watchStarted = Date.now();
      this.watchRun = Math.random().toString(36).slice(2, 12);
      this._watchLoop(this.watchRun);
    },
    _stopWatch(why) {
      if (!this.watching) return;
      this.watching = false; this.watchStopped = why;
      const open = this.watchDrops.find((d) => d.end == null);
      if (open) open.end = Date.now();
      fetch('api/network/ping/stop?run=' + this.watchRun + this.$store.app.gwQuery('&'),
            { method: 'POST' }).catch(() => {});
    },
    async _watchLoop(run) {
      while (this.watching && this.watchRun === run) {
        if (this.$store.app.activeTab !== 'network' || document.hidden) {
          this._stopWatch('Stopped: you left the page.'); break;
        }
        if (Date.now() - this.watchStarted > 15 * 60 * 1000) {
          this._stopWatch('Stopped by itself after 15 minutes.'); break;
        }
        const t0 = Date.now();
        let ms = null;
        try {
          const r = await fetch('api/network/ping?count=1&run=' + run + this.$store.app.gwQuery('&'));
          if (r.status === 409 || r.status === 410) {
            const j = await r.json().catch(() => ({}));
            this._stopWatch('Stopped: ' + (j.detail || r.statusText) + '.'); break;
          }
          const j = await r.json();
          ms = j.samples ? j.samples[0] : null;
        } catch (e) { ms = null; }
        if (!this.watching || this.watchRun !== run) break;
        this._watchSample(ms, t0);
        if (++this.watchTick % 30 === 0) { await this.loadPop(); }
        const wait = Math.max(0, 1000 - (Date.now() - t0));
        for (let i = 0; i < 10 && this.watching; i++) await new Promise((res) => setTimeout(res, wait / 10));
      }
    },
    _watchSample(ms, at) {
      this.watchSent++;
      this.latHistory.push(ms);
      if (this.latHistory.length > 120) this.latHistory.shift();
      const open = this.watchDrops.find((d) => d.end == null);
      if (ms == null) {
        this.watchLost++;
        if (!open) this.watchDrops.unshift({ start: at, end: null });
      } else {
        this.watchSumMs += ms;
        this.watchMinMs = this.watchMinMs == null ? ms : Math.min(this.watchMinMs, ms);
        this.watchMaxMs = this.watchMaxMs == null ? ms : Math.max(this.watchMaxMs, ms);
        if (open) open.end = at;
      }
    },
    dropLen(d) { return this.dur(((d.end || Date.now()) - d.start) / 1000); },
    get watchLoss() { return this.watchSent ? Math.round(1000 * this.watchLost / this.watchSent) / 10 : 0; },
    get watchElapsed() { return this.dur((Date.now() - this.watchStarted) / 1000); },
    // ── Wi-Fi (#999) ───────────────────────────────────────────────────────
    // The saved network, whether another link takes over if Wi-Fi fails (the library's
    // check), and the last scan's signal. Its buttons open the dialogs in wifi.js.
    wifi: null,
    wifiLoading: false,
    async loadWifi() {
      this.wifiLoading = true;
      try {
        const r = await this.$store.app.fetchTimeout('api/network/wifi' + this.$store.app.gwQuery(), 30000);
        const d = await r.json().catch(() => ({}));
        this.wifi = r.ok ? d : { error: d.detail || r.statusText };
        this.loadAuto();
      } catch (e) {
        this.wifi = { error: fetchErrorText(e, 'api/network/wifi') };
      } finally { this.wifiLoading = false; }
    },
    // Ethernet / Wi-Fi / 4G as the mock lists them, each in the state the Topology pills,
    // the Interfaces table and the HA net_if_* entities use (links → mk → diag.rows).
    //: The Wi-Fi network's name for the Active rows (#1183), from /api/status, which the
    //  top bar polls every 10 s: the network a join is being checked for, or the name.
    get wifiNameText() {
      const v = this.$store.app.linkVia || {};
      if (v.wifi_joining) return 'joining ' + v.wifi_joining;
      return v.wifi_ssid || '';
    },
    //: Saved network: the newest name the bridge holds (a confirmed join updates it with no
    //  page refresh), "Joining <name>" while a join is being checked.
    get savedNetworkText() {
      const v = this.$store.app.linkVia || {};
      if (v.wifi_joining) return 'Joining ' + v.wifi_joining;
      return v.wifi_ssid || (this.wifi && this.wifi.ssid) || 'None saved';
    },
    get wifiLinks() {
      const by = {};
      this.links.forEach((l) => { by[l.name === 'Ethernet' || l.name === '4G' ? l.name : 'wifi'] = l; });
      const unit = { wifi: '%', '4G': '/52', Ethernet: '' };
      return [['Ethernet', 'Ethernet'], ['wifi', 'Wi-Fi'], ['4G', '4G']].filter(([k]) => by[k]).map(([k, label]) => {
        const l = by[k];
        const name = k === 'wifi' && l.state === 'active' ? this.wifiNameText : '';
        return { key: k, label, state: l.state,
                 text: ({ active: 'Active', available: 'Available, standby', down: 'Down', off: 'Off' }[l.state] || 'Not reported')
                       + (name ? ' · ' + name : ''),
                 signal: l.signal != null ? (l.signal + unit[k]) : null };
      });
    },
    wifiStateColor(state) {
      return { active: '#34d399', available: '#60a5fa', down: '#f87171' }[state] || '#64748b';
    },
    // The link's icon (#999), drawn in currentColor so it takes the state colour: an Ethernet
    // port, Wi-Fi arcs, 4G signal bars.
    wifiIcon(key) {
      const svg = (body, fill) => '<svg class="w-4 h-4" viewBox="0 0 24 24" aria-hidden="true" '
        + (fill ? 'fill="currentColor"' : 'fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"')
        + '>' + body + '</svg>';
      if (key === 'wifi') return svg('<path d="M2 8.5a15 15 0 0 1 20 0M5.5 12a10 10 0 0 1 13 0M9 15.5a5 5 0 0 1 6 0"/><circle cx="12" cy="19" r="1.2" fill="currentColor"/>');
      if (key === '4G') return svg('<rect x="3" y="15" width="3.2" height="6" rx=".6"/><rect x="8.6" y="11" width="3.2" height="10" rx=".6"/><rect x="14.2" y="7" width="3.2" height="14" rx=".6"/><rect x="19.8" y="3" width="3.2" height="18" rx=".6"/>', true);
      return svg('<rect x="3" y="6" width="18" height="13" rx="2"/><path d="M8 19v-3h8v3M8 10v2M11 10v2M13 10v2M16 10v2"/>');
    },
    wifiMark(state) { return state === 'active' || state === 'available' ? '✓' : (state === 'down' ? '✕' : '–'); },
    // The link the aGate is using now: 1118 currentNetType, as AGATE_ON_4G and Troubleshoot
    // read it; the per-link flags only when the aGate didn't send it.
    get inUse() {
      const t = Number(this.net && this.net.interfaces && this.net.interfaces.currentNetType);
      const k = t === 1 || t === 2 ? 'Ethernet' : (t === 3 ? 'wifi' : (t === 4 ? '4G' : null));
      const fb = { wifi: 'wifi', eth: 'Ethernet', '4g': '4G' }[this.topo.agate && this.topo.agate.link] || null;
      const key = k || fb;
      return key ? this.wifiLinks.find((l) => l.key === key) || null : null;
    },
    // The strip's two sides: the aGate's own link (left), the internet past it (right).
    get stripLeft() { const u = this.inUse; return u ? u.state === 'active' : null; },
    get stripRight() { return this.chain[1].v; },
    get stripText() {
      const u = this.inUse;
      if (!u) return "The aGate didn't say which link it is using.";
      if (this.stripLeft === false) return u.label + " is the link in use, but it isn't linked.";
      if (this.stripRight === false) return u.label + " is linked, but the internet past it isn't reachable.";
      const since = u.key === '4G' && this.fourG && this.fourG.on_4g_since;
      return 'Connected over ' + u.label + (since ? ' since ' + this.$store.app._fmtSiteTime(since,
        { hour: '2-digit', minute: '2-digit', hour12: false }) + this.$store.app.siteTzTag(since) : '') + '.';
    },
    wifiScanTime(ts) {
      return ts ? this.$store.app._fmtSiteTime(ts, { hour: '2-digit', minute: '2-digit', hour12: false }) : '';
    },
    // ── Reconnect automatically (#999 Phase 2) ─────────────────────────────
    auto: null, autoSaving: false, autoMsg: '',
    async loadAuto() {
      try {
        const r = await fetch('api/network/wifi/auto' + this.$store.app.gwQuery());
        if (r.ok) this.auto = await r.json();
      } catch (e) { /* the card waits for the next load */ }
    },
    async _autoWrite(url, opts) {
      this.autoSaving = true; this.autoMsg = '';
      try {
        const r = await fetch(url + this.$store.app.gwQuery(), opts);
        const d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(d.detail || r.statusText);
        this.auto = d;
      } catch (e) { this.autoMsg = 'Not saved: ' + e.message; } finally { this.autoSaving = false; }
    },
    setAuto(on) {
      this._autoWrite('api/network/wifi/auto', { method: 'PUT', headers: { 'Content-Type': 'application/json' },
                                                 body: JSON.stringify({ enabled: on }) });
    },
    resumeAuto() { this._autoWrite('api/network/wifi/auto/resume', { method: 'POST' }); },
    autoWhen(ts) {
      if (!ts) return '';
      const sameDay = new Date(ts * 1000).toDateString() === new Date().toDateString();
      return sameDay ? this.wifiScanTime(ts)
        : new Date(ts * 1000).toLocaleDateString('en-GB', { weekday: 'short' });
    },
    autoNext() {
      const a = this.auto || {};
      const count = ' (' + Math.min(a.tries_today + 1, a.max_per_day) + ' of ' + a.max_per_day + ' today)';
      if (a.state === 'trying') return 'Trying now';
      if (a.state === 'checking') return a.text;          // #1079: the hold after a connected try
      if (a.state === 'limit') return a.text;
      if (a.state === 'waiting') return 'When still on 4G';
      if (!a.next_ts || a.next_ts * 1000 <= Date.now()) return 'Now' + count;
      return this.wifiScanTime(a.next_ts) + count;
    },
    reconnectWifi() {
      const w = this.wifi || {};
      this.$store.wifi.reconnect(this.$store.app.selectedGateway, w.ssid, w.scan && w.scan.saved_signal_pct);
    },
    chooseWifi() { this.$store.wifi.openChoose(this.$store.app.selectedGateway); },

    // 4G settings and the current run on 4G (#944)
    fourG: null, fourGMsg: '',
    async loadFourG() {
      try {
        const r = await fetch('api/network/4g' + this.$store.app.gwQuery());
        if (r.ok) this.fourG = await r.json();
      } catch (e) { /* optional */ }
    },
    async saveFourG(change) {
      this.fourGMsg = '';
      try {
        const r = await fetch('api/network/4g' + this.$store.app.gwQuery(), {
          method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(change) });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(Array.isArray(d.detail) ? 'between 5 and 1440 min' : (d.detail || r.statusText));
        this.fourG = d; this.fourGMsg = 'Saved.';
      } catch (e) { this.fourGMsg = 'Not saved: ' + e.message; await this.loadFourG(); }
    },
    async loadDropouts() {
      try {
        const r = await fetch('api/network/dropouts' + this.$store.app.gwQuery());
        if (r.ok) this.dropouts = await r.json();
      } catch (e) { /* optional */ }
    },
    get watchMax() { const v = this.latHistory.filter((x) => x != null); return v.length ? Math.max(...v) : 1; },
    get watchLast() { for (let i = this.latHistory.length - 1; i >= 0; i--) if (this.latHistory[i] != null) return this.latHistory[i]; return null; },
    get watchAvg() { const n = this.watchSent - this.watchLost; return n ? Math.round(10 * this.watchSumMs / n) / 10 : null; },
  };
}
