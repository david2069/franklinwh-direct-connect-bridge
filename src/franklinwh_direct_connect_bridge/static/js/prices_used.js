/**
 * Prices used (owner approved 2026-12-05): the strip at the top of Smart Dispatch → Next 48 h,
 * Plan and the Prices tab. The server sends its words (``prices_used.parts``, times already in
 * the site zone); the last update gets how long ago. Change opens Billing & Utilities at the
 * meter's plan, or at Dynamic tariff when that is the source.
 */
function pricesUsed() {
  return {
    partText(p) {
      return p.key === 'updated' && p.ts ? p.text + ' (' + this.$store.app.agoText(p.ts) + ')' : p.text;
    },
    change(pu) {
      const link = (pu && pu.link) || { tab: 'energy_costs', sub: 'plans' };
      this.$store.app.setActiveTab(link.tab || 'energy_costs');
      setTimeout(() => window.dispatchEvent(new CustomEvent('fwh-open-billing',
        { detail: { sub: link.sub, meter: link.meter } })), 50);
    },
  };
}
