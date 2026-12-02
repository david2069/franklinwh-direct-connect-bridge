/**
 * Your plan (#912): the meter's plan in force, its rate type, and that type's details. One
 * component for Billing & Utilities → Summary and Smart Dispatch (owner 2026-12-02); the plan
 * summary comes from the tab (``page.plan`` / ``v.plan_card``). Open/closed remembered per tab
 * on this device.
 */
function planCard(tab) {
  const key = tab === 'energy_costs' ? 'fwh-billing-plan-open' : 'fwh-' + tab + '-plan-open';
  return {
    planOpen: (function () { try { return localStorage.getItem(key) === '1'; } catch (e) { return false; } })(),
    togglePlan() {
      this.planOpen = !this.planOpen;
      try { localStorage.setItem(key, this.planOpen ? '1' : '0'); } catch (e) { /* per-viewer only */ }
    },
    planLine(p) {
      const who = [p.retailer, p.network].filter(Boolean).join(' · ');
      let kind = { dynamic: 'Dynamic (live)', tou: 'Time-of-Use', tiered: 'Tiered', flat: 'Flat rate' }[p.kind] || p.kind;
      if (p.kind === 'dynamic') kind += p.source === 'nem' ? ' · AusNEM (AEMO spot) — demo' : p.source === 'ha' ? ' · Home Assistant' : '';
      if (p.kind === 'tou' && p.now) kind += ' · now ' + this.bandName(p.now.band) + ' $' + Number(p.now.rate).toFixed(4);
      if (p.kind === 'flat' && p.now) kind += ' · $' + Number(p.now.rate).toFixed(4) + '/kWh';
      return (who ? who + ' · ' : '') + kind;
    },
    isNowBand(b) { const t = Date.now() / 1000; return b.start <= t && t < b.end; },
    siteHm(ts) { return this.$store.app._fmtSiteTime(ts, { hour: '2-digit', minute: '2-digit', hour12: false }); },
    bandName(b) { return ({ super_off_peak: 'Super off-peak', off_peak: 'Off-peak', mid_peak: 'Mid-peak', on_peak: 'On-peak' })[b] || this.$store.app.sentence(String(b || '').replace(/_/g, ' ')); },
    openPlans() {
      this.$store.app.setActiveTab('energy_costs');
      setTimeout(() => window.dispatchEvent(new CustomEvent('fwh-open-billing', { detail: { sub: 'plans' } })), 50);
    },
  };
}
