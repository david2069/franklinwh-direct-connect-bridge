/**
 * The Prices card (#870): the Dynamic tariff source's buy and sell price now, under the
 * retailer's names, and the forecast's low and high. Billing & Utilities → Summary and
 * Smart Dispatch. Data from GET /api/prices/summary.
 */
function pricesCard(tab) {   // the tab it refreshes on
  return {
    d: null, _t: null,
    async init() {
      await this.load();
      // Amber's prices change every 5 minutes; refresh while the tab is open.
      this._t = setInterval(() => { if (this.$store.app.activeTab === tab) this.load(); }, 5 * 60 * 1000);
    },
    destroy() { clearInterval(this._t); },
    async load() {
      try {
        const r = await fetch('api/prices/summary');
        if (r.ok) this.d = await r.json();
      } catch (e) { /* the card stays hidden */ }
    },
    // The retailer's name, with buy/sell when it isn't already that word ("General · buy", "Buy").
    sideLabel(side) {
      const word = side === 'buy' ? 'Buy' : 'Sell';
      const name = (this.d && this.d.names[side]) || word;
      return name.toLowerCase() === word.toLowerCase() ? word : name + ' · ' + word.toLowerCase();
    },
    // In the site's zone, as the other times on these tabs.
    hhmm(ts) { return this.$store.app._fmtSiteTime(ts, { hour: '2-digit', minute: '2-digit', hour12: false }); },
    lastEnd() {
      const all = [...((this.d && this.d.forecast.buy) || []), ...((this.d && this.d.forecast.sell) || [])];
      return all.length ? Math.max(...all.map(i => i.end)) : null;
    },
  };
}
