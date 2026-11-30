/**
 * FranklinWH Local Bridge — MQTT tab
 * Lists the HA MQTT-discovery entities, shows broker connection state, and lets you
 * re-publish or clear the discovery config. Each action opens a dialog that explains it and
 * shows its result there (#880); the server writes every one to the app log.
 */

// #880: what each MQTT action does, when you need it, its impact and its downsides.
const MQTT_ACTIONS = {
  detect: {
    title: 'Detect broker', hint: "Find Home Assistant's MQTT broker", run: 'Detect',
    guide: 'home-assistant/#the-entities',
    what: "Asks Home Assistant's Supervisor for its MQTT broker (Mosquitto): host, port and login.",
    why: 'Setting up, or the tab says Disconnected after Mosquitto was installed, moved or reinstalled.',
    impact: 'Read-only: nothing changes. In the Home Assistant add-on the login is applied at the next start.',
    warnings: ['Works only in the Home Assistant add-on; anywhere else it finds nothing.'],
  },
  conflicts: {
    title: 'Scan conflicts', hint: 'Other FranklinWH software on this broker', run: 'Scan',
    guide: 'home-assistant/#sharing-a-broker-with-other-franklinwh-software',
    what: 'Listens to the broker for about 3 seconds and lists every FranklinWH producer on it: this bridge, a Modbus bridge, FWHAI or another Direct Connect bridge.',
    why: 'The same aGate shows up twice in Home Assistant, or entities change values on their own.',
    impact: 'Read-only: nothing changes. The producers are listed on the tab below.',
    warnings: ['Two producers for one aGate give duplicate devices in Home Assistant.',
               "Two producers using the same identifier overwrite each other's entities."],
  },
  republish: {
    title: 'Republish', hint: 'Send this gateway to Home Assistant again', run: 'Republish',
    guide: 'home-assistant/#republish-and-unpublish',
    what: "Sends this gateway's Home Assistant discovery again: every entity in the published groups. If the gateway was unpublished, publishing is turned back on.",
    why: 'Entities are missing or show old names or units after an update, the broker lost its retained messages, or after Unpublish.',
    impact: 'The entities are sent again within one poll, with the same ids: their history and the names and settings you gave them in Home Assistant are kept.',
    warnings: ['Entities can be unavailable for a moment; automations that trigger on "unavailable" may run.'],
  },
  unpublish: {
    title: 'Unpublish', hint: 'Remove this gateway from Home Assistant', run: 'Unpublish', danger: true,
    guide: 'home-assistant/#republish-and-unpublish',
    what: "Removes this gateway from Home Assistant and keeps it removed: turns its publishing off, stops its poller briefly and clears every retained topic for it on the broker.",
    why: 'The aGate is moving to another bridge, or you no longer want it in Home Assistant.',
    impact: "Its device and entities disappear from Home Assistant. History already recorded stays. Other gateways and other FranklinWH software are not touched. Republish brings it back.",
    warnings: ['Dashboards, automations and scripts that use these entities stop working until you Republish.',
               'Home Assistant controls (mode, reserve, circuits) stop working.',
               'The Energy dashboard gets no new data from this gateway.'],
  },
  qos: {
    title: 'QoS', hint: 'MQTT delivery level', run: 'Switch',
    guide: 'home-assistant/#qos',
    what: "The MQTT delivery level for everything this bridge publishes (values, discovery, availability, alerts, heartbeat) and the Home Assistant commands it receives, on every gateway. Home Assistant is told the level in each entity's discovery.",
    why: 'Commands from Home Assistant (mode, reserve, circuits) or values get lost, for example on Wi-Fi or a broker on another network.',
    impact: "Switching saves it, then each gateway's publisher reconnects and sends everything again at the new level.",
    warnings: ['Entities are unavailable for a few seconds while each gateway reconnects.',
               'A broker set to a lower maximum QoS delivers at its own maximum.',
               'A higher level means more broker traffic on every poll.'],
    levels: {
      0: { name: '0 — at most once',
           pros: 'The lightest: one packet per message. Fine with the broker on the same machine or a wired network; values are retained and sent again every poll, so a lost one is replaced at the next poll.',
           cons: 'A message can be lost, including a command from Home Assistant (the switch flips back).' },
      1: { name: '1 — at least once',
           pros: 'Every message is acknowledged and sent again until it arrives, so commands are not lost.',
           cons: 'A message can arrive twice (a command then sets the same value twice). About twice the packets.' },
      2: { name: '2 — exactly once',
           pros: 'Never lost and never duplicated.',
           cons: 'Four packets per message: the slowest and the most broker load. Rarely needed, because values are retained and commands set a value.' },
    },
  },
};
function mqttTab() {
  return {
    entities: [],
    loading: false,
    connected: false,
    identity: null,
    detecting: false,
    detectMsg: '',
    detectFound: false,
    publishing: false, node: '', enabledGroups: [], groupCatalogue: {},
    filter: 'all', search: '', groupSaving: false,
    conflicts: null, scanning: false,
    groupMsg: null,
    // #880: the actions menu and its dialog.
    actions: MQTT_ACTIONS,
    actionOrder: ['detect', 'conflicts', 'republish', 'unpublish', 'qos'],
    dlg: null, dlgBusy: false, dlgResult: null, unpubCount: null,
    qos: 0, qosPick: 0,

    async loadQos() {
      try {
        const r = await fetch('api/mqtt/qos');
        if (r.ok) this.qos = (await r.json()).qos;
      } catch (e) { /* the chip keeps its last value */ }
    },
    async openAction(k) {
      this.dlg = k; this.dlgResult = null; this.dlgBusy = false;
      this.qosPick = this.qos; this.unpubCount = null;
      if (k === 'unpublish') {
        try {
          const d = await (await fetch('api/mqtt/unpublish?dry_run=true' + Alpine.store('app').gwQuery('&'),
                                       { method: 'POST' })).json();
          this.unpubCount = d.would_remove ? d.would_remove.length : null;
        } catch (e) { /* the count is a nicety */ }
      }
    },
    closeAction() { if (!this.dlgBusy) this.dlg = null; },
    runLabel() {
      return this.dlg === 'qos' ? `Switch to QoS ${this.qosPick}` : this.actions[this.dlg].run;
    },
    async runAction() {
      this.dlgBusy = true; this.dlgResult = null;
      try {
        this.dlgResult = await ({ detect: () => this.detect(), conflicts: () => this.scanConflicts(),
                                  republish: () => this.republish(), unpublish: () => this.unpublish(),
                                  qos: () => this.setQos(this.qosPick) })[this.dlg]();
      } catch (e) {
        this.dlgResult = { ok: false, text: e.message };
      } finally { this.dlgBusy = false; }
    },
    async setQos(level) {
      const r = await fetch('api/mqtt/qos', { method: 'PUT', headers: { 'Content-Type': 'application/json' },
                                              body: JSON.stringify({ qos: level }) });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) return { ok: false, text: 'Not switched: ' + (d.detail ? JSON.stringify(d.detail) : r.statusText) };
      this.qos = d.qos;
      return { ok: true, text: `QoS ${d.was} → ${d.qos}. Each gateway reconnects and sends everything again at QoS ${d.qos} within one poll.` };
    },

    // The Supervisor's broker, when this is an add-on. Offered in the UI; adopting it is
    // an explicit click, because publishing creates entities in the user's Home Assistant.
    sup: { available: false, publishing: false, host: '', port: '' },
    supBusy: false,
    supMsg: '',

    async loadSupervisorMqtt() {
      try {
        const r = await fetch('api/mqtt/supervisor');
        if (r.ok) this.sup = await r.json();
      } catch (e) { /* the banner simply stays hidden */ }
    },

    async adoptSupervisorBroker() {
      this.supBusy = true; this.supMsg = '';
      try {
        const r = await fetch('api/mqtt/supervisor/enable', { method: 'POST' });
        const d = await r.json().catch(() => ({}));
        this.supMsg = r.ok ? (d.note || 'Publishing enabled.')
                           : (d.detail || `Could not enable it (HTTP ${r.status}).`);
        if (r.ok) await this.loadSupervisorMqtt();
      } catch (e) { this.supMsg = String(e); } finally { this.supBusy = false; }
    },

    init() {
      this.loadSupervisorMqtt();
      this.loadQos();
      // Loads on first SHOW, not on page load — see lazyTab().
      const t = lazyTab(this, 'mqtt', () => this.load());
      // Re-fetch when the topbar gateway selection changes, so the entity list + values
      // follow the selected gateway (mocks included) instead of showing the first one.
      this.$watch('$store.app.selectedGateway', () => t.reload());
    },

    get filteredEntities() {
      const q = (this.search || '').trim().toLowerCase();
      return (this.entities || []).filter(e => {
        if (this.filter === 'writable' && !e.writable) return false;
        if (this.filter === 'sensors' && (e.writable || e.diagnostic)) return false;
        if (this.filter === 'diagnostic' && !e.diagnostic) return false;
        if (q && !((e.name || '').toLowerCase().includes(q) || (e.slug || '').toLowerCase().includes(q))) return false;
        return true;
      });
    },
    groupEnabled(g) { return this.enabledGroups.includes(g); },
    async toggleGroup(g) {
      const set = new Set(this.enabledGroups);
      set.has(g) ? set.delete(g) : set.add(g);
      this.groupSaving = true;
      try {
        const r = await fetch('api/mqtt/groups', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ groups: [...set] }) });
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
        this.enabledGroups = (await r.json()).enabled || [...set];
        await this.load();
        this.groupMsg = { ok: true, text: 'Groups saved: re-publishing every gateway.' };
      } catch (e) { this.groupMsg = { ok: false, text: 'Not saved: ' + e.message }; }
      finally { this.groupSaving = false; }
    },

    // Each action returns { ok, text } for the dialog (#880).
    async detect() {
      this.detecting = true;
      this.detectMsg = '';
      try {
        const r = await fetch('api/mqtt/discover');
        const d = await r.json();
        this.detectFound = !!d.found;
        if (d.found) {
          this.detectMsg = `Broker found: ${d.host}:${d.port} (${d.source || 'supervisor'})`
            + '. Credentials are auto-applied at startup in add-on mode.';
        } else {
          this.detectMsg = d.error || 'No broker found.';
        }
      } catch (e) {
        this.detectFound = false;
        this.detectMsg = 'Detect failed: ' + e.message;
      } finally {
        this.detecting = false;
      }
      return { ok: this.detectFound, text: this.detectMsg };
    },

    // Sniff the shared broker for OTHER FranklinWH producers — the same aGate under a Modbus
    // bridge / FWHAI / second Local bridge shows as duplicate HA devices (not a topic clash).
    async scanConflicts() {
      this.scanning = true;
      try {
        const r = await fetch('api/mqtt/conflicts' + Alpine.store('app').gwQuery('?'));
        this.conflicts = await r.json();
      } catch (e) {
        this.conflicts = { ok: false, error: 'Scan failed: ' + e.message };
      } finally { this.scanning = false; }
      const c = this.conflicts;
      if (!c.ok) return { ok: false, text: c.error || 'Scan failed' };
      const n = (c.producers || []).length;
      return { ok: !c.collision, text: c.collision
        ? 'Another producer uses this bridge\'s identifier: a real collision. Details are on the tab.'
        : c.foreign_count ? `${n} producer(s), ${c.foreign_count} of them other FranklinWH software: duplicate devices in Home Assistant. Details are on the tab.`
        : `${n} producer(s): no other FranklinWH software on this broker.` };
    },

    async load() {
      this.loading = true;
      try {
        // Scope to the selected gateway (multi-gateway); '' when single-gateway.
        const gwq = Alpine.store('app').gwQuery('?');
        const [entR, cfgR] = await Promise.all([
          fetch('api/mqtt/entities' + gwq),
          fetch('api/mqtt/config' + gwq),
        ]);
        if (entR.ok) { const d = await entR.json(); this.entities = d.entities || d; this.publishing = !!d.publishing; this.node = d.node || ''; this.enabledGroups = d.enabled_groups || []; this.groupCatalogue = d.groups || {}; }
        if (cfgR.ok) {
          const cfg = await cfgR.json();
          this.connected = !!cfg.connected;
          this.identity = cfg.identity || null;
        }
      } catch (e) {
        console.warn('[Bridge] mqtt load failed:', e.message);
      } finally {
        this.loading = false;
      }
    },

    fmtValue(v) {
      if (v === null || v === undefined || v === '') return '—';
      if (typeof v === 'number') return Math.round(v * 100) / 100;
      return v;
    },

    async republish() {
      const r = await fetch('api/mqtt/republish' + Alpine.store('app').gwQuery('?'),
                            { method: 'POST' });
      const d = await r.json();
      return { ok: !!d.ok, text: d.detail || (d.ok ? 'Re-publishing.' : 'Not done.') };
    },

    async unpublish() {
      const r = await fetch('api/mqtt/unpublish' + Alpine.store('app').gwQuery('?'), { method: 'POST' });
      const d = await r.json();
      await this.load();
      return { ok: !!d.ok, text: d.detail || (d.ok ? 'Unpublished.' : 'Unpublish incomplete.') };
    },
  };
}
