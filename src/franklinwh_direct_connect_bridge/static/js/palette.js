/* One palette for plans and tariffs (owner 2026-12-02): Smart Dispatch's colours, shared
   with the Scheduler's FranklinWH TOU view so the two pages read the same. */
window.FWHPalette = {
  /** A plan action: self, charge, discharge (export), hold (standby). */
  action(a) {
    return { charge: 'rgba(56,189,248,.55)', discharge: 'rgba(251,191,36,.6)', hold: 'rgba(167,139,250,.55)' }[a]
      || 'rgba(148,163,184,.3)';
  },
  actionLabel(a) { return { self: 'Self', charge: 'Charge', discharge: 'Export', hold: 'Hold' }[a] || a; },
  /** A tariff band by name: off-peak green, shoulder / mid-peak amber, peak red. */
  band(b) {
    const n = String(b || '').toLowerCase();
    if (!n) return 'rgba(148,163,184,.25)';
    if (n.includes('off')) return 'rgba(74,222,128,.55)';
    if (n.includes('shoulder') || n.includes('mid')) return 'rgba(251,191,36,.55)';
    if (n.includes('peak')) return 'rgba(248,113,113,.6)';
    return 'rgba(148,163,184,.4)';
  },
  bandLabel(b) { return String(b || '—').replace(/_/g, '-').replace(/\b\w/g, c => c.toUpperCase()); },
};
