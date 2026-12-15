/**
 * Alerts (#271) — the shared alert spec v1 (franklinwh-modbus-bridge#324 §5).
 *
 * The bridge stores every alert; this only shows them. On every page load it fetches the
 * open set, so a fault raised while no browser was open is shown on the next visit. After
 * that it polls the small /api/status summary on the dashboard's 10 s cycle and refetches
 * the list only when `open`, `latest_id` or `changed_ts` changes. No SSE or WebSocket.
 *
 *  - critical + unacknowledged  → the modal, which stays until acknowledged;
 *  - an active condition that has been acknowledged → the red bar under the top bar,
 *    until it resolves or someone dismisses it (#727);
 *  - the summary → the top-bar badge, which opens the list (time first, then what
 *    happened, then where it was delivered).
 * Routine results stay as toasts.
 */
document.addEventListener('alpine:init', () => {
  Alpine.store('alerts', {
    summary: { level: 'ok', open: 0, latest_id: null, changed_ts: null },
    list: [],            // GET /api/alerts?open=1, newest first
    understood: {},      // alert id -> "I understand" ticked (per alert)
    listOpen: false,     // the badge's panel
    ackMsg: null,        // an acknowledge that failed, shown in the dialog (#293)
    recent: [],          // GET /api/notify/recent: the last 24 h of sends, newest first
    recentLoaded: false,
    busy: false,
    // #1230: the Open alerts dialog's severity filter (ticked = shown) and selection.
    sevShown: { critical: true, warning: true },
    selected: {},        // alert id -> ticked
    _sig: '',
    _timer: null,

    init() {
      this.poll();                 // every page load fetches the open set (spec §5)
      this._timer = setInterval(() => {
        const app = Alpine.store('app');
        if (!(app && app._hidden)) this.poll();
      }, 10000);
    },

    async poll(force = false) {
      try {
        // The active gateway's connection pill state rides along (link_state, 2026-12-05).
        const app = Alpine.store('app');
        const gwq = app && app.gwQuery ? app.gwQuery('?') : '';
        let r = await fetch('api/status' + gwq, { cache: 'no-store' });
        const mine = r.ok;            // not the default gateway's state for another one
        if (!r.ok && gwq) r = await fetch('api/status', { cache: 'no-store' });
        if (!r.ok) return;
        const body = await r.json();
        if (app && mine && body.link_state !== undefined) app.linkState = body.link_state;
        if (app && mine && body.link !== undefined) app.linkVia = body.link;   // #1183
        const s = body.alerts || {};
        this.summary = s;
        const sig = `${s.open}|${s.latest_id}|${s.changed_ts}`;
        // While a condition is open its recovery moves without changing the summary
        // (#614: "confirming, resolves in N s"), so the list is re-read every poll then.
        if ((force || sig !== this._sig || this.openConditions) && await this.load()) this._sig = sig;
      } catch (e) { /* bridge restarting — the connection banner covers it */ }
    },

    /** The open set. True when it was read, so a failed read is retried next poll. */
    async load() {
      try {
        const r = await fetch('api/alerts?open=1', { cache: 'no-store' });
        if (!r.ok) return false;
        this.list = (await r.json()).alerts || [];
        // An alert that left the list leaves the selection too (#1230).
        const ids = new Set(this.list.map(a => a.id));
        for (const id of Object.keys(this.selected)) if (!ids.has(Number(id))) delete this.selected[id];
        return true;
      } catch (e) { return false; }
    },

    /** Recent notifications (owner 2026-12-05): read when the dialog opens. Read-only,
     *  and not part of the badge, which counts open alerts only. */
    async loadRecent() {
      try {
        const r = await fetch('api/notify/recent', { cache: 'no-store' });
        if (r.ok) this.recent = (await r.json()).sends || [];
      } catch (e) { /* kept as it was */ }
      this.recentLoaded = true;
    },
    /** The full delivery log: Logs → Notifications. */
    openNotifyLog() {
      this.listOpen = false;
      Alpine.store('app').logsView = 'notify';
      Alpine.store('app').setActiveTab('logs');
    },
    /** A send's state: sent, failed (naming the devices it missed), or not sent. */
    sendState(n) {
      if (n.ok === 1) return 'sent';
      if (n.ok === 0) return n.failed.length < n.devices.length ? 'failed on ' + n.failed.join(', ') : 'failed';
      return 'not sent';
    },

    // ── what each part of the UI shows ──────────────────────────────────────
    /** The modal's queue: critical, not yet acknowledged, newest first. */
    get pending() {
      return this.list.filter(a => a.severity === 'critical' && !a.acked_ts);
    },
    /** The red bar: conditions still active that someone has already acknowledged and
     *  nobody has dismissed (#727). */
    get activeAcked() {
      return this.list.filter(a => a.kind === 'condition' && !a.resolved_ts && a.acked_ts && !a.dismissed_ts);
    },
    get openConditions() {
      return this.list.some(a => a.kind === 'condition' && !a.resolved_ts);
    },
    get allUnderstood() {
      return this.pending.length > 0 && this.pending.every(a => this.understood[a.id]);
    },

    /** How many "I understand" boxes are still unticked (#919): shown next to OK. */
    get leftToTick() {
      return this.pending.filter(a => !this.understood[a.id]).length;
    },
    /** Scroll to the first alert still unticked, which may be out of view (#919). */
    showFirstUnticked() {
      const a = this.pending.find(x => !this.understood[x.id]);
      const el = a && document.getElementById('alert-' + a.id);
      if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' });
    },

    async ackPending() {
      if (!this.allUnderstood || this.busy) return;
      await this._ack(this.pending.map(a => a.id));
    },
    async ackOne(id) { await this._ack([id]); },
    /** An active condition whose bar is not dismissed yet (#727). */
    canDismiss(a) { return a.kind === 'condition' && !a.resolved_ts && !a.dismissed_ts; },
    /** Hide its bar for everyone until it clears (#727); this also acknowledges it. */
    async dismiss(id) {
      if (this.busy) return;
      this.busy = true; this.ackMsg = null;
      try {
        const r = await fetch(`api/alerts/${id}/dismiss`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ source: 'ui' }),
        });
        if (!r.ok) {
          const d = await r.json().catch(() => ({}));
          this.ackMsg = { kind: 'danger', text: `Could not dismiss alert ${id}: ${d.detail || r.statusText}` };
          if (!this.listOpen) this.listOpen = true;          // the message shows in the list
        }
      } finally {
        this.busy = false;
        await this.poll(true);
      }
    },

    async _ack(ids) {
      this.busy = true; this.ackMsg = null;
      try {
        for (const id of ids) {
          const r = await fetch(`api/alerts/${id}/ack`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ source: 'ui' }),
          });
          if (!r.ok) {
            const d = await r.json().catch(() => ({}));
            this.ackMsg = { kind: 'danger', text: `Could not acknowledge alert ${id}: ${d.detail || r.statusText}` };
          }
          delete this.understood[id];
        }
      } finally {
        this.busy = false;
        // Re-read now rather than on the next 10 s poll.
        await this.poll(true);
      }
    },

    // ── Open alerts: counts, severity filter, several at once (#1230) ──────────
    severities: ['critical', 'warning'],
    /** How many open alerts have this severity (all of them, whatever the filter). */
    count(sev) { return this.list.filter(a => a.severity === sev).length; },
    /** The rows the dialog shows: the ticked severities. */
    get shown() { return this.list.filter(a => this.sevShown[a.severity] !== false); },
    /** The filter's button text: "All", or the ticked severities. */
    get sevSummary() {
      const on = this.severities.filter(s => this.sevShown[s] !== false);
      if (on.length === this.severities.length) return 'All';
      return on.length ? on.map(s => Alpine.store('app').sentence(s)).join(', ') : 'None';
    },
    /** Selected and showing: a row hidden by the filter is not acted on. */
    get picked() { return this.shown.filter(a => this.selected[a.id]); },
    get allPicked() { return this.shown.length > 0 && this.shown.every(a => this.selected[a.id]); },
    pickAll(on) { for (const a of this.shown) this.selected[a.id] = on; },
    /** The selected rows that each action applies to, by the single-alert rules. */
    canAck(a) { return !a.acked_ts && a.severity !== 'critical'; },
    get pickedAck() { return this.picked.filter(a => this.canAck(a)); },
    get pickedDismiss() { return this.picked.filter(a => this.canDismiss(a)); },
    /** Acknowledge or dismiss the selected rows in one call; the result stays in the dialog. */
    async bulk(action) {
      const ids = this.picked.map(a => a.id);
      if (!ids.length || this.busy) return;
      this.busy = true; this.ackMsg = null;
      try {
        const r = await fetch('api/alerts/bulk', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ids, action, source: 'ui' }),
        });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) {
          const what = action === 'ack' ? 'acknowledge' : 'dismiss';
          this.ackMsg = { kind: 'danger', text: `Could not ${what} the selected alerts: ${d.detail || r.statusText}` };
          return;
        }
        this.ackMsg = { kind: d.done.length ? 'ok' : 'warn', text: this.bulkText(d) };
        for (const id of d.done) this.selected[id] = false;   // unticks its checkbox too
      } finally {
        this.busy = false;
        await this.poll(true);
      }
    },
    /** "Acknowledged 20. Skipped 4: critical: acknowledge it in its own dialog (4)." */
    bulkText(d) {
      const verb = d.action === 'ack' ? 'Acknowledged' : 'Dismissed';
      let t = `${verb} ${d.done.length}.`;
      if (d.skipped.length) {
        const why = {};
        for (const s of d.skipped) why[s.reason] = (why[s.reason] || 0) + 1;
        t += ` Skipped ${d.skipped.length}: ` + Object.entries(why).map(([r, n]) => `${r} (${n})`).join(', ') + '.';
      }
      return t;
    },

    // ── formatting (SITE time, spec §5/§8) ──────────────────────────────────
    _opts: { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', hour12: true },
    at(ts) { return ts ? Alpine.store('app')._fmtSiteTime(ts, this._opts) : ''; },
    hm(ts) {
      return ts ? Alpine.store('app')._fmtSiteTime(ts, { hour: 'numeric', minute: '2-digit', hour12: true }) : '';
    },
    /** " UTC+11" when the site's zone is not the browser's (#728); added once per time shown. */
    tzTag(ts) { return ts ? Alpine.store('app').siteTzTag(ts) : ''; },
    /** "since 09:54", or "09:54–13:27, resolved" for a condition that came and went. */
    when(a) {
      const z = this.tzTag(a.opened_ts);
      if (a.kind === 'condition') {
        return a.resolved_ts ? `${this.at(a.opened_ts)}–${this.hm(a.resolved_ts)}${z}, resolved`
                             : `since ${this.at(a.opened_ts)}${z}`;
      }
      return this.at(a.opened_ts) + z + (a.count > 1 ? ` · ${a.count}×, last ${this.hm(a.last_ts)}` : '');
    },
    /** The list's short time (owner, 2026-11-15): "15 Nov 2:34–3:36 pm", the date once,
     *  am/pm once when both ends share it; a range over two days names both days. */
    short(a) {
      const day = ts => Alpine.store('app')._fmtSiteTime(ts, { month: 'short', day: 'numeric' });
      const s = a.opened_ts;
      const e = a.resolved_ts || (a.count > 1 ? a.last_ts : null);
      const z = this.tzTag(s);
      if (!e) return `${day(s)} ${this.hm(s)}${z}`;
      const t1 = this.hm(s), t2 = this.hm(e);
      if (day(s) !== day(e)) return `${day(s)} ${t1} – ${day(e)} ${t2}${z}`;
      const m1 = t1.match(/^(.*?)\s*([ap]\.?\s?m\.?)$/i), m2 = t2.match(/^(.*?)\s*([ap]\.?\s?m\.?)$/i);
      const same = m1 && m2 && m1[2].toLowerCase() === m2[2].toLowerCase();
      return `${day(s)} ${same ? m1[1] : t1}–${t2}${z}`;
    },
    /** Its state beside the time: resolved, ongoing, or how many times it fired. */
    state(a) {
      if (a.resolved_ts) return 'resolved';
      if (a.kind === 'condition') return 'ongoing';
      return a.count > 1 ? `${a.count}×` : '';
    },
    /** Where it went. Every alert is in the bridge's log; critical ones also go to HA. */
    delivery(a) {
      const d = (a.deliveries || []).find(x => x.channel === 'ha_persistent');
      if (!d) return 'Bridge log';
      if (d.delivered_ts) return 'Bridge log · HA notification';
      if ((d.last_error || '').startsWith('skipped:')) return 'Bridge log · HA ' + d.last_error;
      if (d.attempts) return `Bridge log · HA not reached (${d.attempts} tries)`;
      return 'Bridge log · HA pending';
    },
    /** The gateway's name, as the rest of the UI shows it (#727); its id if unknown. */
    gwName(id) {
      if (!id) return '';
      const g = ((Alpine.store('app') || {}).gateways || []).find(x => x.id === id);
      return (g && (g.label || g.host)) || id;               // as the gateway picker shows it
    },
    barText(a) {
      const gw = a.gateway_id ? ` (${this.gwName(a.gateway_id)})` : '';
      if (a.recovering) return this.recoveryText(a) + gw;
      return `${a.title} since ${this.hm(a.opened_ts)}${this.tzTag(a.opened_ts)}` + gw + this.dropText(a);
    },
    /** #614: the link is back but the condition has not held good for its resolve time,
     *  so the bar says so rather than "unreachable" beside an Online pill. */
    recoveryText(a) {
      if (!a.recovering) return '';
      const what = a.code === 'GATEWAY_UNREACHABLE' ? 'Reconnecting' : 'Clearing';
      return `${what} — confirming (resolves in ${a.recovering.resolves_in_s} s)` + this.dropText(a);
    },
    /** "· dropped 2× in 25 min" when the link went more than once during this alert. */
    dropText(a) {
      const d = a.drops;
      if (!d || d.count < 2) return '';
      return ` · dropped ${d.count}× in ${Math.max(1, Math.round(d.window_s / 60))} min`;
    },
    /** A recovering or warning condition is amber; a fault still on is red. */
    barColor(a) {
      return (a.recovering || a.severity !== 'critical') ? 'var(--warn, #f59e0b)' : 'var(--danger, #dc2626)';
    },
    /** The bar opens Troubleshoot for the aGate's link; anything else opens the list. */
    barClick(a) {
      if (this.help(a).tab === 'troubleshoot') this.go(a);
      else this.listOpen = true;
    },

    // ── what it means and what to do, per code ──────────────────────────────
    HELP: {
      GATEWAY_UNREACHABLE: {
        means: 'The bridge cannot reach the aGate on your network. Live readings, schedules and controls sent through the bridge cannot run until it is back.',
        todo: 'Troubleshoot asks the FranklinWH cloud whether the aGate left Wi-Fi for 4G or is offline, and runs a health check.',
        tab: 'troubleshoot', link: 'Troubleshoot' },
      AGATE_ON_4G: {
        means: 'The aGate still answers on your network, but its internet goes over 4G, with Wi-Fi on standby (the aGate does not say why). It may not return to Wi-Fi by itself.',
        todo: 'Check the router, then reconnect it to Wi-Fi from Troubleshoot or the FranklinWH app.',
        tab: 'troubleshoot', link: 'Troubleshoot' },
      AGATE_STILL_ON_4G: {
        means: 'The aGate has stayed on 4G longer than its threshold (#944). The FranklinWH app keeps no retry history, so this is the sign it is not coming back by itself.',
        todo: 'Reconnect it to Wi-Fi in the FranklinWH app. A site with only 4G: turn on "This site uses 4G only" in Network.',
        tab: 'network', link: 'Open Network' },
      AGATE_4G_DOWN: {
        means: 'This aGate is set as 4G only, and its 4G is not active: it has no way to the internet or the FranklinWH cloud.',
        todo: 'Check the SIM and the 4G signal in the FranklinWH app.',
        tab: 'network', link: 'Open Network' },
      LIVE_DATA_MISSING: {
        means: 'No live readings have arrived from the aGate. Values on the Dashboard and in Home Assistant are stale.',
        todo: 'The Logs show why each read failed. The bridge keeps retrying.',
        tab: 'logs', link: 'Open Logs' },
      DATA_MISSING_PARTIAL: {
        means: 'Some live readings are missing; the rest are arriving.',
        todo: 'The Logs show which read failed.', tab: 'logs', link: 'Open Logs' },
      MQTT_DOWN: {
        means: 'The bridge is not connected to the MQTT broker, so Home Assistant entities are not updating.',
        todo: 'Check the broker is running, and the MQTT settings.', tab: 'mqtt', link: 'Open MQTT' },
      HA_UNREACHABLE: {
        means: 'Home Assistant did not answer, so its notifications are waiting. They are retried.',
        todo: 'Check Home Assistant is running and reachable from the bridge.',
        tab: 'settings', link: 'Open Settings' },
      WORKER_STALLED: {
        means: 'A background part of the bridge stopped responding or crashed. Whatever it does (polling, scheduling, publishing) may have stopped.',
        todo: 'Health lists each worker and whether it can be restarted; otherwise restart the bridge.',
        tab: 'health', link: 'Open Health' },
      COMMAND_REFUSED: {
        means: 'The bridge recorded this command as refused or failed. Check the current state before trying again.',
        todo: 'The Audit trail under Logs has the detail.', tab: 'logs', view: 'audit',
        link: 'Open Audit trail' },
      COMMAND_UNCONFIRMED: {
        means: 'The command was sent but its result could not be confirmed.',
        todo: 'Check the current state before trying again.', tab: 'control', link: 'Open Control' },
      WRITE_IGNORED: {
        means: 'The aGate accepted the write but the value did not change.',
        todo: 'Check the current state before trying again.', tab: 'control', link: 'Open Control' },
      SCHEDULE_FAILED: {
        means: 'A scheduled action did not complete. It is retried while its window is open.',
        todo: 'The schedule\'s activity shows each attempt.', tab: 'scheduler', link: 'Open Scheduler' },
      SCHEDULE_MISSED: {
        means: 'A schedule\'s window closed without a successful run, so it did not run this time.',
        todo: 'The schedule\'s activity shows why each attempt did not run.', tab: 'scheduler', link: 'Open Scheduler' },
      FIRMWARE_CHANGED: {
        means: 'The aGate\'s firmware version changed; the message gives the old and new versions.',
        todo: 'Behaviour can differ after an update: check that Battery Control, modes and schedules still work.', tab: 'health', link: 'Open Health' },
      RESTART_DURING_COMMAND: {
        means: 'The bridge restarted while a command was in progress.',
        todo: 'Check the current state.', tab: 'control', link: 'Open Control' },
      EXTERNAL_SETPOINT: {
        means: 'A setting was changed outside this bridge (the app, the cloud or another tool).',
        todo: 'Check the current state.', tab: 'control', link: 'Open Control' },
      INTERNAL_ERROR: {
        means: 'The bridge hit an unexpected error.', todo: 'The Logs have the detail.',
        tab: 'logs', link: 'Open Logs' },
      GRID_CHARGE_SELF_CONSUMPTION: {
        means: 'The battery has charged from the grid for 10 minutes in Self-Consumption, and no TOU charge window, force, VPP or bridge schedule explains it. Storm Hedge or a remote command can do this.',
        todo: 'Check the FranklinWH app for a storm event or a remote command. With the FranklinWH cloud signed in, its messages are in Logs.',
        tab: 'logs', view: 'appmsg', link: 'Open FranklinWH app messages' },
      OFF_GRID_OUTAGE: {
        means: 'The aGate is off-grid and no off-grid was requested: the grid is out. The home runs from the battery until the grid returns. An off-grid you asked for is not an alert; it is a notification only.',
        todo: 'Watch the battery on the Dashboard and keep the home load low. It clears 2 minutes after the grid is back.',
        tab: 'dashboard', link: 'Open Dashboard' },
    },
    help(a) { return this.HELP[a.code] || { means: '', todo: '', tab: 'logs', link: 'Open Logs' }; },
    go(a) {
      this.listOpen = false;
      const h = this.help(a);
      if (h.tab === 'troubleshoot') { Alpine.store('troubleshoot').open(a.gateway_id); return; }
      if (h.tab === 'logs') Alpine.store('app').logsView = h.view || 'log';
      Alpine.store('app').setActiveTab(h.tab);
    },
  });
});
