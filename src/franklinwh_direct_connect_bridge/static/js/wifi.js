/**
 * aGate Wi-Fi over the LAN (#999): the progress dialog for Reconnect to the saved network,
 * and Choose another network (an aGate scan, a password, the library's check). Opened from
 * Network → Gateway to cloud and from Troubleshoot. Every step and the result stay in the dialog until
 * it is closed; nothing is resent unless Try again is pressed. A typed password lives only in
 * the open dialog: it is sent once and then cleared, never stored in the browser.
 */
document.addEventListener('alpine:init', () => {
  const LABEL = { '4g': '4G', wifi: 'Wi-Fi', eth0: 'Ethernet', eth1: 'Ethernet' };
  Alpine.store('wifi', {
    gw: '',
    // ── progress ─────────────────────────────────────────────────────────────
    progOpen: false,
    kind: 'reconnect',      // reconnect (the saved network) | choose (another network)
    ssid: '',
    signal: null,           // the last scan's signal for it, for the result card
    job: { state: 'idle', result: null, steps: {} },
    msg: null,              // the request itself was refused: {kind, text}
    now: Date.now(),
    _timer: null,
    _tick: null,
    // ── choose ──────────────────────────────────────────────────────────────
    chooseOpen: false,
    scan: null,
    scanning: false,
    scanMsg: null,
    sel: null,              // the chosen scan row
    hidden: false,
    hiddenName: '',
    pw: '',
    showPw: false,
    pre: null,
    preBusy: false,
    preMsg: null,

    _q() { return this.gw ? `?gateway=${encodeURIComponent(this.gw)}` : ''; },
    label(k) { return LABEL[k] || k || ''; },
    get running() { return this.job.state === 'running'; },

    // ── Reconnect to the saved network ──────────────────────────────────────
    reconnect(gw, ssid, signal) {
      this.gw = gw || Alpine.store('app').selectedGateway || '';
      this.kind = 'reconnect'; this.ssid = ssid || ''; this.signal = signal == null ? null : signal;
      this.progOpen = true;
      this._post('api/network/wifi/reconnect', { ssid: this.ssid, confirm: true });
    },
    /** Pressed by the user only: the saved network is sent again; another network goes back
     *  to Choose, where the password is typed again. */
    tryAgain() {
      if (this.kind === 'reconnect') { this.reconnect(this.gw, this.ssid, this.signal); return; }
      const name = this.ssid;
      this.closeProgress();
      this.openChoose(this.gw, name);
    },
    async _post(url, body) {
      this.msg = null;
      this.job = { state: 'running', result: null, steps: {} };
      this.now = Date.now();
      try {
        const r = await fetch(url + this._q(), {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
        });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) {
          this.msg = { kind: 'danger', text: j.detail || r.statusText };
          this.job = { state: 'idle', result: null, steps: {} };
          if (r.status === 409) this._follow();     // another attempt runs: show it
          return;
        }
        this.job = j;
      } catch (e) {
        this.msg = { kind: 'danger', text: 'The bridge did not answer: ' + e.message };
        this.job = { state: 'idle', result: null, steps: {} };
        return;
      }
      this._follow();
    },
    /** Follow the attempt until it is done. Reads only: it never sends anything again. */
    async _follow() {
      if (this._timer) { clearTimeout(this._timer); this._timer = null; }
      if (!this._tick) this._tick = setInterval(() => { this.now = Date.now(); }, 1000);
      try {
        const r = await fetch('api/network/wifi/reconnect' + this._q(), { cache: 'no-store' });
        if (r.ok) this.job = await r.json();
      } catch (e) { /* asked again below while running */ }
      if (this.job.state === 'running') {
        if (this.progOpen) this._timer = setTimeout(() => this._follow(), 2000);
        return;
      }
      if (this._tick) { clearInterval(this._tick); this._tick = null; }
      if (this.job.result && this.job.result.ok) window.dispatchEvent(new CustomEvent('fwh-wifi-done'));
    },
    closeProgress() {
      this.progOpen = false;
      if (this._timer) { clearTimeout(this._timer); this._timer = null; }
      if (this._tick) { clearInterval(this._tick); this._tick = null; }
    },

    // ── what the progress dialog shows ─────────────────────────────────────
    get steps() { return this.job.steps || {}; },
    get result() { return this.job.state === 'done' ? this.job.result : null; },
    hm(ts, sec) {
      if (!ts) return '';
      const o = { hour: '2-digit', minute: '2-digit', hour12: false };
      if (sec) o.second = '2-digit';
      return Alpine.store('app')._fmtSiteTime(ts, o);
    },
    clock(s) { s = Math.max(0, Math.floor(s)); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); },
    get checkText() {
      const st = this.steps;
      if (!st.checked_ts) return 'Checking that another link stays as a backup';
      return st.passed ? 'Checked: ' + (this.label(st.fallback) || 'another link') + ' stays as a backup'
        : 'Checked: no other link would take over';
    },
    get sentText() {
      const st = this.steps;
      const what = this.kind === 'reconnect' ? 'the saved network' : this.ssid;
      if (st.sent_unconfirmed) return 'Sent ' + what + " to the aGate; it didn't reply (not resent)";
      return 'Sent ' + what + ' to the aGate';
    },
    get joinedAfter() {
      const st = this.steps;
      return st.joined_ts && st.sent_ts ? '+' + Math.round(st.joined_ts - st.sent_ts) + ' s' : '';
    },
    /** "0:48 / 3:00" while waiting, from when the network was sent. */
    get waitClock() {
      const st = this.steps;
      if (!st.sent_ts) return '';
      const end = this.result ? ((this.job.ended_ts || st.sent_ts) * 1000) : this.now;
      return this.clock(Math.min(180, (end - st.sent_ts * 1000) / 1000)) + ' / 3:00';
    },
    get resultTitle() {
      const r = this.result;
      if (!r) return '';
      if (r.ok) return 'Back on Wi-Fi';
      return { refused: 'Not sent', ssid_changed: 'Not sent', timeout: 'Not confirmed',
               unconfirmed: 'Not confirmed' }[r.outcome] || "Didn't complete";
    },
    get resultDetail() {
      const r = this.result;
      if (!r) return '';
      if (r.ok) {
        return ['Using Wi-Fi since ' + this.hm(this.job.ended_ts),
                this.signal != null ? 'signal ' + this.signal + ' %' : '', r.ip || '']
          .filter(Boolean).join(' · ');
      }
      return r.message + ((r.reasons || []).length ? ' ' + r.reasons.join('; ') : '');
    },

    // ── Choose another network ──────────────────────────────────────────────
    openChoose(gw, preselect) {
      this.gw = gw || Alpine.store('app').selectedGateway || '';
      this.chooseOpen = true;
      this.sel = null; this.hidden = false; this.hiddenName = ''; this.pw = ''; this.showPw = false;
      this.pre = null; this.preMsg = null; this.scanMsg = null;
      this.doScan(preselect);
    },
    closeChoose() {
      this.chooseOpen = false;
      this.pw = '';
    },
    async doScan(preselect) {
      this.scanning = true; this.scanMsg = null;
      try {
        const r = await fetch('api/network/wifi/scan' + this._q(), { method: 'POST' });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) { this.scanMsg = { kind: 'danger', text: d.detail || r.statusText }; return; }
        this.scan = d;
        const keep = preselect || (this.sel && this.sel.ssid);
        const again = keep && (d.networks || []).find((n) => n.ssid === keep);
        if (again && again.usable) this.pick(again);
        else if (this.target && !this.hidden) { this.sel = null; this.pre = null; }
        else if (this.hidden && this.hiddenName) this.check();
      } catch (e) {
        this.scanMsg = { kind: 'danger', text: 'The bridge did not answer: ' + e.message };
      } finally { this.scanning = false; }
    },
    pick(n) {
      if (!n.usable) return;
      this.sel = n; this.hidden = false; this.pw = ''; this.showPw = false;
      this.check();
    },
    typeName() { this.hidden = true; this.sel = null; this.pre = null; this.pw = ''; },
    get target() { return this.hidden ? this.hiddenName.trim() : (this.sel ? this.sel.ssid : ''); },
    get secured() { return this.hidden || !this.sel || this.sel.secured; },
    async check() {
      const ssid = this.target;
      this.pre = null; this.preMsg = null;
      if (!ssid) return;
      this.preBusy = true;
      try {
        const r = await fetch('api/network/wifi/preflight' + this._q() + (this._q() ? '&' : '?')
          + 'ssid=' + encodeURIComponent(ssid), { cache: 'no-store' });
        const d = await r.json().catch(() => ({}));
        if (ssid !== this.target) return;          // chosen again meanwhile
        if (!r.ok) { this.preMsg = { kind: 'danger', text: d.detail || r.statusText }; return; }
        this.pre = d;
      } catch (e) {
        this.preMsg = { kind: 'danger', text: 'The bridge did not answer: ' + e.message };
      } finally { this.preBusy = false; }
    },
    sigBars(pct) { return [10, 30, 55, 80].map((t) => pct >= t); },
    /** Why this password can never join a WPA/WPA2-Personal network, or '' (#1106, owner
     *  2026-12-06): 8-63 ASCII characters, or a 64-digit hex key, the rule the library checks
     *  before any write (franklinwh-direct-connect-api 0.10.3, IEEE Std 802.11-2020 per its
     *  docs). Never shows the password itself. */
    pwProblem() {
      if (!this.secured || !this.pw) return '';
      const p = this.pw;
      if (/[^\x20-\x7e]/.test(p)) return 'Wi-Fi passwords use plain letters, numbers and symbols only.';
      if (p.length === 64) return /^[0-9a-fA-F]{64}$/.test(p) ? '' : 'A 64-character password must be a hex key (0-9, a-f).';
      if (p.length < 8 || p.length > 63) return 'Wi-Fi passwords are 8 to 63 characters (this one has ' + p.length + ').';
      return '';
    },
    get canConnect() {
      return !!(this.target && this.pre && this.pre.passed && !this.preBusy && !this.running
        && (!this.secured || (this.pw.length > 0 && !this.pwProblem())));
    },
    /** Pressed by the user: sent once; the password is cleared from the dialog at once. */
    connect() {
      if (!this.canConnect) return;
      const body = { ssid: this.target, password: this.pw, confirm: true };
      this.pw = '';
      this.kind = 'choose'; this.ssid = body.ssid;
      this.signal = this.pre && this.pre.target_signal_pct;
      this.chooseOpen = false;
      this.progOpen = true;
      this._post('api/network/wifi/connect', body);
    },
  });
});
