/**
 * The value picker: one list shared by the scheduler's {x} "Insert a value" dialog, the
 * condition sensor fields (entry, exit and guard rows) and the Home Assistant entity action.
 *
 * One Filter drop-down (Show: Favourites, used in this schedule; source, kind, group; OR
 * within a section, AND across), Recent and Favourites first (per browser), search on label,
 * id and current value, and only the rows near the screen drawn, so a few thousand exposed
 * Home Assistant values stay smooth.
 *
 * The logic is plain functions on `FwhPicker` (tested on their own); `valuePicker` is the
 * Alpine component each place wraps around the shared markup (partials/value_picker.html).
 */
(function (root) {
  const ONOFF = ['binary_sensor', 'switch', 'light', 'input_boolean'];
  const NUMBER = ['number', 'input_number'];
  // Controls in the action list that are not on-off (#values phase 2).
  const CONTROL = ['number', 'input_number', 'select', 'input_select', 'button', 'scene', 'script'];
  const KIND_LABEL = { number: 'Number', onoff: 'On-off', text: 'Text', control: 'Control' };
  // The kinds each place offers: the action list has no Text, the values no Control.
  const PLACE_KINDS = { message: ['number', 'onoff', 'text'], condition: ['number', 'onoff', 'text'],
                        action: ['onoff', 'control'] };
  const RECENT_MAX = 10;

  function isNum(v) {
    if (typeof v === 'number') return isFinite(v);
    if (typeof v !== 'string' || v.trim() === '') return false;
    return isFinite(Number(v));
  }

  /** 'number' | 'onoff' | 'text' | 'control', or '' when the data doesn't say (All only). */
  function kindOf(row, place, live) {
    if (row.text) return 'text';
    const v = live !== undefined && live !== null ? live : row.state;
    if (row.source === 'ha') {
      const d = row.domain || '';
      if (ONOFF.includes(d)) return 'onoff';
      if (place === 'action') return CONTROL.includes(d) ? 'control' : '';
      if (NUMBER.includes(d)) return 'number';
      if (d === 'sensor') return isNum(v) ? 'number' : '';
      return '';
    }
    // A bridge value: what its current value is, when the editor has read it.
    if (typeof v === 'boolean') return 'onoff';
    if (typeof v === 'number') return 'number';
    if (typeof v === 'string' && v !== '') return 'text';
    return '';
  }

  /** The source key: 'bridge', or 'ha:<instance id>'. */
  function sourceOf(row) {
    return row.source === 'ha' ? 'ha:' + (row.instance_id || row.group || '') : 'bridge';
  }

  function readList(key) {
    try {
      const v = JSON.parse(root.localStorage.getItem(key) || '[]');
      return Array.isArray(v) ? v.filter(x => typeof x === 'string') : [];
    } catch { return []; }
  }
  function writeList(key, list) {
    try { root.localStorage.setItem(key, JSON.stringify(list)); } catch { /* this browser only */ }
  }
  /** Storage keys: the values (conditions and messages share ids) and the entity actions. */
  function storeKeys(place) {
    const s = place === 'action' ? '-ha' : '';
    return { recent: 'fwh-pick-recent' + s, fav: 'fwh-pick-fav' + s };
  }
  function recent(place) { return readList(storeKeys(place).recent); }
  function favourites(place) { return readList(storeKeys(place).fav); }
  /** Note a pick: most recent first, no repeats, the last 10. Returns the new list. */
  function pushRecent(place, id) {
    const out = [id, ...recent(place).filter(x => x !== id)].slice(0, RECENT_MAX);
    writeList(storeKeys(place).recent, out);
    return out;
  }
  function toggleFavourite(place, id) {
    const cur = favourites(place);
    const out = cur.includes(id) ? cur.filter(x => x !== id) : [...cur, id];
    writeList(storeKeys(place).fav, out);
    return out;
  }

  /** Every value id and entity a schedule entry refers to: condition and guard sensors and
   *  lookups (any depth), %id% / %id|fmt% in its text, and its Home Assistant actions'
   *  entities (as "instance::entity", and as the matching "ha:instance:entity" value). */
  function usedIds(form) {
    const out = new Set();
    const tok = /%([A-Za-z0-9_.:-]+)(?:\|[^%\s]*)?%/g;
    const walk = (v, key) => {
      if (v === null || v === undefined) return;
      if (typeof v === 'string') {
        if ((key === 'sensor' || key === 'value_sensor') && v) out.add(v);
        let m; tok.lastIndex = 0;
        while ((m = tok.exec(v))) out.add(m[1]);
        return;
      }
      if (Array.isArray(v)) { v.forEach(x => walk(x, '')); return; }
      if (typeof v === 'object') for (const k of Object.keys(v)) walk(v[k], k);
    };
    walk(form || {}, '');
    for (const h of (form && form.ha_actions) || []) {
      if (h && h.instance_id && h.entity_id) {
        out.add(h.instance_id + '::' + h.entity_id);
        out.add('ha:' + h.instance_id + ':' + h.entity_id);
      }
    }
    for (const id of [...out]) {          // a condition on an HA value is that entity too
      const m = /^ha:([^:]+):(.+)$/.exec(id);
      if (m) out.add(m[1] + '::' + m[2]);
    }
    return out;
  }

  /** The filter options a place shows, from its rows. HA sources only when there are HA rows. */
  function chips(rows, place) {
    const srcs = new Map();
    const groups = [];
    let bridge = false;
    for (const r of rows) {
      if (r.source === 'ha') {
        const k = sourceOf(r);
        if (!srcs.has(k)) srcs.set(k, r.instance || r.group || 'Home Assistant');
      } else {
        bridge = true;
        if (r.group && !groups.includes(r.group)) groups.push(r.group);
      }
    }
    return {
      sources: [...(place !== 'action' && bridge ? [{ key: 'bridge', label: 'Bridge' }] : []),
                ...[...srcs].map(([key, label]) => ({ key, label }))],
      hasHa: srcs.size > 0,
      kinds: (PLACE_KINDS[place] || []).map(k => ({ key: k, label: KIND_LABEL[k] })),
      groups: place === 'action' ? [] : groups,
    };
  }

  /** A filter as a list: `sources: [...]`, or the single `source: 'x'` (both accepted). */
  function list(many, one) { return Array.isArray(many) ? many : (one ? [one] : []); }

  /** The Filter button's text: "All", up to two choices by name ("Bridge · Number"),
   *  else how many ("3 filters"). sel: {fav, used, sources, kinds, groups}. */
  function summary(sel, ch) {
    const names = [];
    if (sel.fav) names.push('Favourites');
    if (sel.used) names.push('Used in this schedule');
    for (const k of sel.sources || []) {
      const c = ((ch && ch.sources) || []).find(x => x.key === k);
      names.push(c ? c.label : k);
    }
    for (const k of sel.kinds || []) names.push(KIND_LABEL[k] || k);
    for (const g of sel.groups || []) names.push(g);
    if (!names.length) return 'All';
    return names.length <= 2 ? names.join(' · ') : names.length + ' filters';
  }

  /**
   * The flat list to draw: section headings and rows, each with its pixel `top` and `h`.
   * rows: [{id, label, group, source, instance_id, instance, domain, text, state, use, inactive}]
   * o: {place, use, q, sources:[], kinds:[], groups:[], usedOnly, used:Set, favOnly,
   *     recent:[], favs:[], live:{}, fmt(id, v) -> string, inactive(row) -> string, rowH, headH}
   * Filters: any of the choices within a section (OR), every section (AND). Show is one
   * section: Favourites or Used in this schedule. Favourites lists only the starred rows,
   * without the Recent and Favourites sections.
   */
  function build(rows, o) {
    const q = String(o.q || '').trim().toLowerCase();
    const live = o.live || {};
    const fmt = o.fmt || ((id, v) => String(v));
    const srcs = list(o.sources, o.source), kinds = list(o.kinds, o.kind), groups = list(o.groups, o.group);
    const favs = new Set(o.favs || []);
    const show = o.usedOnly || o.favOnly;
    const keep = [];
    for (const r of rows) {
      if (o.use && r.use && r.use !== o.use) continue;
      if (srcs.length && !srcs.includes(sourceOf(r))) continue;
      if (groups.length && !groups.includes(r.group)) continue;
      if (show && !((o.usedOnly && o.used && o.used.has(r.id)) || (o.favOnly && favs.has(r.id)))) continue;
      const lv = live[r.id];
      if (kinds.length && !kinds.includes(kindOf(r, o.place, lv))) continue;
      const has = lv !== undefined && lv !== null;
      const val = has ? fmt(r.id, lv)
        : (r.state !== undefined && r.state !== null && r.state !== '' ? String(r.state)
          : (o.noValue && r.id in live ? o.noValue : ''));
      if (q && !((r.label || '').toLowerCase().includes(q) || (r.id || '').toLowerCase().includes(q)
                 || val.toLowerCase().includes(q))) continue;
      keep.push({ r, val });
    }
    const rowH = o.rowH || 44, headH = o.headH || 24;
    const items = [];
    let top = 0;
    const head = (name, key) => { items.push({ kind: 'group', name, key, top, h: headH }); top += headH; };
    const row = (x, pre, fav) => {
      items.push({ kind: 'sensor', id: x.r.id, label: x.r.label, value: x.val,
                   inactive: o.inactive ? o.inactive(x.r) : (x.r.inactive || ''),
                   fav, key: pre + x.r.id, top, h: rowH });
      top += rowH;
    };
    const byId = new Map(keep.map(x => [x.r.id, x]));
    if (!o.favOnly) {
      const rec = (o.recent || []).map(id => byId.get(id)).filter(Boolean);
      if (rec.length) { head('Recent', 'h:recent'); rec.forEach(x => row(x, 'r:', favs.has(x.r.id))); }
      const fv = (o.favs || []).map(id => byId.get(id)).filter(Boolean);
      if (fv.length) { head('Favourites', 'h:fav'); fv.forEach(x => row(x, 'f:', true)); }
    }
    let g = null;
    for (const x of keep) {
      const name = x.r.group || 'Gateway';
      if (name !== g) { g = name; head(name, 'g:' + name); }
      row(x, 's:', favs.has(x.r.id));
    }
    items.total = top;
    return items;
  }

  /** The items to draw for a scroll position: those within `over` px of the view, and the
   *  space above and below them. */
  function slice(items, scrollTop, viewH, over) {
    over = over === undefined ? 300 : over;
    const total = items.total || 0;
    const lo = Math.max(0, scrollTop - over), hi = scrollTop + viewH + over;
    let a = 0, b = items.length;
    while (a < b) { const m = (a + b) >> 1; if (items[m].top + items[m].h <= lo) a = m + 1; else b = m; }
    let e = a;
    while (e < items.length && items[e].top < hi) e++;
    const first = items[a], last = items[e - 1];
    return { rows: items.slice(a, e), top: first ? first.top : 0,
             bottom: last ? Math.max(0, total - last.top - last.h) : 0 };
  }

  root.FwhPicker = { kindOf, sourceOf, usedIds, chips, summary, build, slice, recent, favourites,
                     pushRecent, toggleFavourite, KIND_LABEL, PLACE_KINDS, RECENT_MAX };

  if (!root.document || !root.document.addEventListener) return;
  root.document.addEventListener('alpine:init', () => {
    /**
     * cfg: {place: 'message' | 'condition' | 'action', obj, key (condition: the field it
     * sets), ha (action: the row it sets)}. Methods run with the scheduler tab's scope
     * merged in, so `this.sensors`, `this.form`, `this.fmtLive` … are the editor's own.
     */
    root.Alpine.data('valuePicker', (cfg) => {
      let memo = null;                       // per instance, outside Alpine's reactivity
      let ro = null, roEl = null;            // follows the list's height (ResizeObserver)
      return {
        place: cfg.place,
        // Only what this place sets: an unused `ha` would hide the action row's own.
        ...(cfg.obj ? { obj: cfg.obj, key: cfg.key } : {}),
        ...(cfg.ha ? { ha: cfg.ha } : {}),
        open: false, q: '',
        fSources: [], fKinds: [], fGroups: [], fUsed: false, fFav: false, pkFOpen: false,
        pkTop: 0, pkView: 480,
        pkRecent: recent(cfg.place), pkFav: favourites(cfg.place),
        _raf: 0,

        init() {
          for (const k of ['q', 'fSources', 'fKinds', 'fGroups', 'fUsed', 'fFav']) this.$watch(k, () => this.pkReset());
          if (this.place === 'message') {
            this.$nextTick(() => {
              this.pkMeasure();
              this.pkObserve();
              if (root.matchMedia && root.matchMedia('(min-width: 640px)').matches && this.$refs.pkQ) this.$refs.pkQ.focus();
            });
          } else {
            this.$watch('open', (v) => {
              if (!v) return;
              this.pkRecent = recent(this.place); this.pkFav = favourites(this.place);
              this.pkClear(); this.pkFOpen = false;
              this.pkReset();
              this.$nextTick(() => { this.pkMeasure(); this.pkObserve(); });
              if (this.place === 'condition') this.loadPickLive();
            });
          }
        },
        get pkRows() { return this.place === 'action' ? this.haPickRows : this.valuePickRows; },
        get pkLive() {
          if (this.place === 'action') return null;
          return this.varPick.liveOk ? this.varPick.live : null;
        },
        get pkChips() { return chips(this.pkRows, this.place); },
        get pkUsed() { return this.form ? usedIds(this.form) : new Set(); },
        get pkItems() {
          const rows = this.pkRows, live = this.pkLive;
          const used = this.fUsed ? this.pkUsed : null;
          const usedKey = used ? [...used].sort().join('|') : '';
          const gw = this.form ? (this.form.gateway_scope || '') + '/' + (this.form.gateway_id || '') : '';
          const args = [rows, live, this.q, this.fSources.join('\n'), this.fKinds.join('\n'),
                        this.fGroups.join('\n'), usedKey, this.fFav, this.pkRecent, this.pkFav, gw];
          if (memo && memo.args.every((a, i) => a === args[i])) return memo.items;
          const items = build(rows, {
            place: this.place, use: this.place === 'message' ? 'message' : (this.place === 'condition' ? 'condition' : ''),
            q: this.q, sources: this.fSources, kinds: this.fKinds, groups: this.fGroups,
            usedOnly: this.fUsed, used, favOnly: this.fFav,
            recent: this.pkRecent, favs: this.pkFav, live: live || {},
            noValue: live ? 'no value' : '',
            fmt: (id, v) => this.fmtLive(id, v),
            inactive: this.place === 'action' ? null : (x) => this.sensorInactive(x),
            rowH: this.place === 'message' ? 52 : 44, headH: 24,
          });
          memo = { args, items };
          return items;
        },
        get pkSlice() { return slice(this.pkItems, this.pkTop, this.pkView); },
        pkOnScroll(el) {
          if (this._raf) return;
          this._raf = (root.requestAnimationFrame || ((f) => setTimeout(f, 16)))(() => {
            this._raf = 0; this.pkTop = el.scrollTop; this.pkView = el.clientHeight || this.pkView;
          });
        },
        /** Keep a drop list inside the dialog (and the screen): shift it left when it would
         *  run past the right edge, so a phone never scrolls the editor sideways. */
        pkFit(el) {
          if (!el) return;
          el.style.marginLeft = '';
          const r = el.getBoundingClientRect();
          const box = (el.closest('[x-data^="dialogSize"]') || root.document.documentElement).getBoundingClientRect();
          const right = Math.min(box.right, root.innerWidth) - 8, left = Math.max(box.left, 0) + 8;
          const over = r.right - right;
          if (over > 0) el.style.marginLeft = -Math.min(over, Math.max(0, r.left - left)) + 'px';
        },
        pkMeasure() { const el = this.$refs.pkScroll; if (el && el.clientHeight) this.pkView = el.clientHeight; },
        /** Draw for the list's real height whenever it changes: measured once at opening it
         *  could be the 8 px of padding before the list had its height, which left all but
         *  the first rows blank until a scroll. Also a taller window or a resized list. */
        pkObserve() {
          const el = this.$refs.pkScroll;
          if (!el || el === roEl || !root.ResizeObserver) return;
          if (!ro) ro = new root.ResizeObserver(() => this.pkMeasure());
          if (roEl) ro.unobserve(roEl);
          roEl = el; ro.observe(el);
        },
        destroy() { if (ro) ro.disconnect(); ro = null; roEl = null; },
        pkReset() { this.pkTop = 0; const el = this.$refs.pkScroll; if (el) el.scrollTop = 0; },
        /** Is this filter choice ticked? kind: 'fav' | 'used' | 'source' | 'kind' | 'group'. */
        pkOn(kind, k) {
          if (kind === 'fav') return this.fFav;
          if (kind === 'used') return this.fUsed;
          return this[{ source: 'fSources', kind: 'fKinds', group: 'fGroups' }[kind]].includes(k);
        },
        /** Tick or untick it (a new array, so the watchers hear it). */
        pkToggle(kind, k) {
          if (kind === 'fav') { this.fFav = !this.fFav; return; }
          if (kind === 'used') { this.fUsed = !this.fUsed; return; }
          const f = { source: 'fSources', kind: 'fKinds', group: 'fGroups' }[kind];
          this[f] = this[f].includes(k) ? this[f].filter(x => x !== k) : [...this[f], k];
        },
        /** Clear: every filter off, the whole list (All). */
        pkClear() { this.fSources = []; this.fKinds = []; this.fGroups = []; this.fUsed = false; this.fFav = false; },
        get pkAll() { return !this.fSources.length && !this.fKinds.length && !this.fGroups.length && !this.fUsed && !this.fFav; },
        get pkSummary() {
          return summary({ fav: this.fFav, used: this.fUsed, sources: this.fSources,
                           kinds: this.fKinds, groups: this.fGroups }, this.pkChips);
        },
        /** Open or close the Filter panel; open, it stays inside the dialog and the first
         *  choice takes focus. */
        pkFilter(panel) {
          this.pkFOpen = !this.pkFOpen;
          if (this.pkFOpen) this.$nextTick(() => {
            this.pkFit(panel);
            const first = panel && panel.querySelector('input');
            if (first) first.focus();
          });
        },
        pkSelected(id) {
          if (this.place === 'action') return !!this.ha && (this.ha.instance_id + '::' + this.ha.entity_id) === id;
          if (this.place === 'condition') return !!this.obj && this.obj[this.key] === id;
          return false;
        },
        /** The small code under a row's name: %id% to insert, the id, or the entity id. */
        pkCode(id) {
          if (this.place === 'message') return '%' + id + '%';
          if (this.place === 'action') return String(id).split('::').slice(1).join('::');
          return id;
        },
        pkStar(id) {
          if (this.pkFOpen) { this.pkFOpen = false; return; }   // a tap beside the open panel
          this.pkFav = toggleFavourite(this.place, id);
        },
        pkPick(id) {
          if (this.pkFOpen) { this.pkFOpen = false; return; }
          this.pkRecent = pushRecent(this.place, id);
          if (this.place === 'message') { this.insertVar(id); return; }
          if (this.place === 'action') this.onHaEntityPick(this.ha, id);
          else this.obj[this.key] = id;
          this.open = false; this.q = '';
        },
        /** The Home Assistant tab, where entities are exposed. */
        pkOpenHa() {
          if (this.place === 'message') this.closeVarPicker();
          this.open = false;
          this.$store.app.setActiveTab('ha');
        },
      };
    });
  });
})(typeof window !== 'undefined' ? window : globalThis);
