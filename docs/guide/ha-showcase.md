---
hide:
  - toc
---

# Home Assistant showcase

[Back to the guide index](index.md) · [Home Assistant and MQTT](home-assistant.md) ·
[Home Assistant setup and notifications](ha-setup-and-notifications.md) ·
[Home Assistant entities](ha-entities.md) · [Energy dashboard](ha-energy-dashboard.md) ·
[Dashboard card](ha-dashboard-card.md)

What the bridge does with Home Assistant, on one page. Each card links to the guide page
with the details.

<figure class="fwh-hero">
<svg class="fwh-defs" width="0" height="0" aria-hidden="true" focusable="false"><defs><symbol id="fwh-c-access-point-network" viewBox="0 0 24 24"><path fill="currentColor" d="M4.93 3.93A9.97 9.97 0 0 0 2 11c0 2.76 1.12 5.26 2.93 7.07l1.41-1.41A7.94 7.94 0 0 1 4 11c0-2.21.89-4.22 2.34-5.66zm14.14 0-1.41 1.41A7.96 7.96 0 0 1 20 11c0 2.22-.89 4.22-2.34 5.66l1.41 1.41A9.97 9.97 0 0 0 22 11c0-2.76-1.12-5.26-2.93-7.07M7.76 6.76A5.98 5.98 0 0 0 6 11c0 1.65.67 3.15 1.76 4.24l1.41-1.41A4 4 0 0 1 8 11c0-1.11.45-2.11 1.17-2.83zm8.48 0-1.41 1.41A4 4 0 0 1 16 11c0 1.11-.45 2.11-1.17 2.83l1.41 1.41A5.98 5.98 0 0 0 18 11c0-1.65-.67-3.15-1.76-4.24M12 9a2 2 0 0 0-2 2 2 2 0 0 0 2 2 2 2 0 0 0 2-2 2 2 0 0 0-2-2m-1 6v4h-1a1 1 0 0 0-1 1H2v2h7a1 1 0 0 0 1 1h4a1 1 0 0 0 1-1h7v-2h-7a1 1 0 0 0-1-1h-1v-4z"/></symbol><symbol id="fwh-c-account-clock-outline" viewBox="0 0 24 24"><path fill="currentColor" d="M16 14h1.5v2.82l2.44 1.41-.75 1.3L16 17.69zm1-2a5 5 0 0 0-5 5 5 5 0 0 0 5 5 5 5 0 0 0 5-5 5 5 0 0 0-5-5m0-2a7 7 0 0 1 7 7 7 7 0 0 1-7 7c-2.79 0-5.2-1.64-6.33-4H1v-3c0-2.66 5.33-4 8-4 .6 0 1.34.07 2.12.2A6.99 6.99 0 0 1 17 10m-7 7c0-.7.1-1.38.29-2-.42-.07-.86-.1-1.29-.1-2.97 0-6.1 1.46-6.1 2.1v1.1h7.19A7 7 0 0 1 10 17M9 4a4 4 0 0 1 4 4 4 4 0 0 1-4 4 4 4 0 0 1-4-4 4 4 0 0 1 4-4m0 1.9A2.1 2.1 0 0 0 6.9 8 2.1 2.1 0 0 0 9 10.1 2.1 2.1 0 0 0 11.1 8 2.1 2.1 0 0 0 9 5.9"/></symbol><symbol id="fwh-c-arrow" viewBox="0 0 24 24"><path fill="currentColor" d="M13.22 19.03a.75.75 0 0 1 0-1.06L18.19 13H3.75a.75.75 0 0 1 0-1.5h14.44l-4.97-4.97a.749.749 0 0 1 .326-1.275.75.75 0 0 1 .734.215l6.25 6.25a.75.75 0 0 1 0 1.06l-6.25 6.25a.75.75 0 0 1-1.06 0"/></symbol><symbol id="fwh-c-bell-ring-outline" viewBox="0 0 24 24"><path fill="currentColor" d="M10 21h4a2 2 0 0 1-2 2 2 2 0 0 1-2-2m11-2v1H3v-1l2-2v-6c0-3.1 2.03-5.83 5-6.71V4a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.29c2.97.88 5 3.61 5 6.71v6zm-4-8a5 5 0 0 0-5-5 5 5 0 0 0-5 5v7h10zm2.75-7.81-1.42 1.42A8.98 8.98 0 0 1 21 11h2c0-2.93-1.16-5.75-3.25-7.81M1 11h2c0-2.4.96-4.7 2.67-6.39L4.25 3.19A10.96 10.96 0 0 0 1 11"/></symbol><symbol id="fwh-c-calendar-clock" viewBox="0 0 24 24"><path fill="currentColor" d="M15 13h1.5v2.82l2.44 1.41-.75 1.3L15 16.69zm4-5H5v11h4.67c-.43-.91-.67-1.93-.67-3a7 7 0 0 1 7-7c1.07 0 2.09.24 3 .67zM5 21a2 2 0 0 1-2-2V5c0-1.11.89-2 2-2h1V1h2v2h8V1h2v2h1a2 2 0 0 1 2 2v6.1c1.24 1.26 2 2.99 2 4.9a7 7 0 0 1-7 7c-1.91 0-3.64-.76-4.9-2zm11-9.85A4.85 4.85 0 0 0 11.15 16c0 2.68 2.17 4.85 4.85 4.85A4.85 4.85 0 0 0 20.85 16c0-2.68-2.17-4.85-4.85-4.85"/></symbol><symbol id="fwh-c-card-text-outline" viewBox="0 0 24 24"><path fill="currentColor" d="M20 20H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2M4 6v12h16V6zm2 3h12v2H6zm0 4h10v2H6z"/></symbol><symbol id="fwh-c-cash-multiple" viewBox="0 0 24 24"><path fill="currentColor" d="M5 6h18v12H5zm9 3a3 3 0 0 1 3 3 3 3 0 0 1-3 3 3 3 0 0 1-3-3 3 3 0 0 1 3-3M9 8a2 2 0 0 1-2 2v4a2 2 0 0 1 2 2h10a2 2 0 0 1 2-2v-4a2 2 0 0 1-2-2zm-8 2h2v10h16v2H1z"/></symbol><symbol id="fwh-c-chart-bell-curve-cumulative" viewBox="0 0 24 24"><path fill="currentColor" d="M4 19v1h18v2H2V2h2v15c3 0 6-2 8.1-5.6 3-5 6.3-7.4 9.9-7.4v2c-2.8 0-5.5 2.1-8.1 6.5C11.3 16.6 7.7 19 4 19"/></symbol><symbol id="fwh-c-cloud-lock-outline" viewBox="0 0 24 24"><path fill="currentColor" d="M6.5 18H13v2H6.5c-1.5 0-2.81-.5-3.89-1.57C1.54 17.38 1 16.09 1 14.58q0-1.95 1.17-3.48C3.34 9.57 4 9.43 5.25 9.15c.42-1.53 1.25-2.77 2.5-3.72S10.42 4 12 4c1.95 0 3.6.68 4.96 2.04 1.12 1.12 1.77 2.46 1.97 3.96-.7 0-1.37.19-1.98.46a4.8 4.8 0 0 0-1.41-3C14.56 6.5 13.38 6 12 6s-2.56.5-3.54 1.46C7.5 8.44 7 9.62 7 11h-.5c-.97 0-1.79.34-2.47 1.03-.69.68-1.03 1.5-1.03 2.47s.34 1.79 1.03 2.5c.68.66 1.5 1 2.47 1m16.5-.7v3.5c0 .6-.6 1.2-1.3 1.2h-5.5c-.6 0-1.2-.6-1.2-1.3v-3.5c0-.6.6-1.2 1.2-1.2v-1.5c0-1.4 1.4-2.5 2.8-2.5s2.8 1.1 2.8 2.5V16c.6 0 1.2.6 1.2 1.3m-2.5-2.8c0-.8-.7-1.3-1.5-1.3s-1.5.5-1.5 1.3V16h3z"/></symbol><symbol id="fwh-c-eye-check-outline" viewBox="0 0 24 24"><path fill="currentColor" d="m23.5 17-5 5-3.5-3.5 1.5-1.5 2 2 3.5-3.5zM12 9a3 3 0 0 1 3 3 3 3 0 0 1-3 3 3 3 0 0 1-3-3 3 3 0 0 1 3-3m0-4.5c5 0 9.27 3.11 11 7.5-.25.65-.56 1.26-.92 1.85a5.8 5.8 0 0 0-1.9-.73l.64-1.12a9.821 9.821 0 0 0-17.64 0A9.82 9.82 0 0 0 12 17.5l1.21-.07c-.14.5-.21 1.03-.21 1.57v.46l-1 .04c-5 0-9.27-3.11-11-7.5 1.73-4.39 6-7.5 11-7.5"/></symbol><symbol id="fwh-c-filter-check-outline" viewBox="0 0 24 24"><path fill="currentColor" d="M13 19.88c.04.3-.06.62-.28.83-.4.39-1.03.39-1.42 0L7.29 16.7a.99.99 0 0 1-.29-.83v-5.12L2.21 4.62a1 1 0 0 1 .17-1.4c.19-.14.4-.22.62-.22h14c.22 0 .43.08.62.22a1 1 0 0 1 .17 1.4L13 10.75zM5.04 5 9 10.07v5.51l2 2v-7.53L14.96 5zm12.71 16L15 18l1.16-1.16 1.59 1.59 3.59-3.59 1.16 1.41z"/></symbol><symbol id="fwh-c-form-select" viewBox="0 0 24 24"><path fill="currentColor" d="M15 5h3l-1.5 2zM5 2h14a2 2 0 0 1 2 2v16c0 1.11-.89 2-2 2H5a2 2 0 0 1-2-2V4c0-1.1.9-2 2-2m0 2v4h14V4zm0 16h14V10H5zm2-8h10v2H7zm0 4h10v2H7z"/></symbol><symbol id="fwh-c-gauge" viewBox="0 0 24 24"><path fill="currentColor" d="M12 2A10 10 0 0 0 2 12a10 10 0 0 0 10 10 10 10 0 0 0 10-10A10 10 0 0 0 12 2m0 2a8 8 0 0 1 8 8c0 2.4-1 4.5-2.7 6-1.4-1.3-3.3-2-5.3-2s-3.8.7-5.3 2C5 16.5 4 14.4 4 12a8 8 0 0 1 8-8m2 1.89c-.38.01-.74.26-.9.65l-1.29 3.23-.1.23c-.71.13-1.3.6-1.57 1.26-.41 1.03.09 2.19 1.12 2.6s2.19-.09 2.6-1.12c.26-.66.14-1.42-.29-1.98l.1-.26 1.29-3.21.01-.03c.2-.51-.05-1.09-.56-1.3-.13-.05-.26-.07-.41-.07M10 6a1 1 0 0 0-1 1 1 1 0 0 0 1 1 1 1 0 0 0 1-1 1 1 0 0 0-1-1M7 9a1 1 0 0 0-1 1 1 1 0 0 0 1 1 1 1 0 0 0 1-1 1 1 0 0 0-1-1m10 0a1 1 0 0 0-1 1 1 1 0 0 0 1 1 1 1 0 0 0 1-1 1 1 0 0 0-1-1"/></symbol><symbol id="fwh-c-gesture-tap-button" viewBox="0 0 24 24"><path fill="currentColor" d="M13 5c2.21 0 4 1.79 4 4 0 1.5-.8 2.77-2 3.46v-1.22c.61-.55 1-1.35 1-2.24 0-1.66-1.34-3-3-3s-3 1.34-3 3c0 .89.39 1.69 1 2.24v1.22C9.8 11.77 9 10.5 9 9c0-2.21 1.79-4 4-4m7 15.5c-.03.82-.68 1.47-1.5 1.5H13c-.38 0-.74-.15-1-.43l-4-4.2.74-.77c.19-.21.46-.32.76-.32h.2L12 18V9c0-.55.45-1 1-1s1 .45 1 1v4.47l1.21.13 3.94 2.19c.53.24.85.77.85 1.35zM20 2H4c-1.1 0-2 .9-2 2v8a2 2 0 0 0 2 2h4v-2H4V4h16v8h-2v2h2v-.04l.04.04c1.09 0 1.96-.91 1.96-2V4a2 2 0 0 0-2-2"/></symbol><symbol id="fwh-c-home-account" viewBox="0 0 24 24"><path fill="currentColor" d="M12 3 2 12h3v8h14v-8h3zm0 5.75A2.25 2.25 0 0 1 14.25 11 2.25 2.25 0 0 1 12 13.25 2.25 2.25 0 0 1 9.75 11 2.25 2.25 0 0 1 12 8.75M12 15c1.5 0 4.5.75 4.5 2.25V18h-9v-.75c0-1.5 3-2.25 4.5-2.25"/></symbol><symbol id="fwh-c-home-group" viewBox="0 0 24 24"><path fill="currentColor" d="M17 16h-2v6h-3v-5H8v5H5v-6H3l7-6zM6 2l4 4H9v3H7V6H5v3H3V6H2zm12 1 5 5h-1v4h-3V9h-2v3h-1.66L14 10.87V8h-1z"/></symbol><symbol id="fwh-c-home-import-outline" viewBox="0 0 24 24"><path fill="currentColor" d="m15 13-4 4v-3H2v-2h9V9zM5 20v-4h2v2h10v-7.81l-5-4.5L7.21 10H4.22L12 3l10 9h-3v8z"/></symbol><symbol id="fwh-c-lightning-bolt-outline" viewBox="0 0 24 24"><path fill="currentColor" d="M11 9.47V11h3.76L13 14.53V13H9.24zM13 1 6 15h5v8l7-14h-5z"/></symbol><symbol id="fwh-c-link-variant" viewBox="0 0 24 24"><path fill="currentColor" d="M10.59 13.41c.41.39.41 1.03 0 1.42-.39.39-1.03.39-1.42 0a5.003 5.003 0 0 1 0-7.07l3.54-3.54a5.003 5.003 0 0 1 7.07 0 5.003 5.003 0 0 1 0 7.07l-1.49 1.49c.01-.82-.12-1.64-.4-2.42l.47-.48a2.98 2.98 0 0 0 0-4.24 2.98 2.98 0 0 0-4.24 0l-3.53 3.53a2.98 2.98 0 0 0 0 4.24m2.82-4.24c.39-.39 1.03-.39 1.42 0a5.003 5.003 0 0 1 0 7.07l-3.54 3.54a5.003 5.003 0 0 1-7.07 0 5.003 5.003 0 0 1 0-7.07l1.49-1.49c-.01.82.12 1.64.4 2.43l-.47.47a2.98 2.98 0 0 0 0 4.24 2.98 2.98 0 0 0 4.24 0l3.53-3.53a2.98 2.98 0 0 0 0-4.24.973.973 0 0 1 0-1.42"/></symbol><symbol id="fwh-c-message-arrow-right-outline" viewBox="0 0 24 24"><path fill="currentColor" d="M20 2H4c-1.1 0-2 .9-2 2v18l4-4h14c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2m0 14H5.2L4 17.2V4h16zM8 9v2h4.5l-1.8 1.8L12 14l4-4-4-4-1.2 1.2L12.5 9z"/></symbol><symbol id="fwh-c-message-text-clock-outline" viewBox="0 0 24 24"><path fill="currentColor" d="M22 12.41V4a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v18l4-4h3.29A7.001 7.001 0 0 0 23 16c0-1.31-.37-2.54-1-3.59M5.17 16 4 17.17V4h16v6.26A6.96 6.96 0 0 0 16 9c-1.9 0-3.63.77-4.89 2H6v2h3.69c-.44.91-.69 1.93-.69 3zM16 20.85c-2.68 0-4.85-2.17-4.85-4.85s2.17-4.85 4.85-4.85c2.67 0 4.85 2.17 4.85 4.85s-2.18 4.85-4.85 4.85M18 9H6V7h12zm-1.5 6.82 2.44 1.41-.75 1.3L15 16.69V13h1.5z"/></symbol><symbol id="fwh-c-package-variant-closed" viewBox="0 0 24 24"><path fill="currentColor" d="M21 16.5c0 .38-.21.71-.53.88l-7.9 4.44c-.16.12-.36.18-.57.18s-.41-.06-.57-.18l-7.9-4.44A.99.99 0 0 1 3 16.5v-9c0-.38.21-.71.53-.88l7.9-4.44c.16-.12.36-.18.57-.18s.41.06.57.18l7.9 4.44c.32.17.53.5.53.88zM12 4.15l-1.89 1.07L16 8.61l1.96-1.11zM6.04 7.5 12 10.85l1.96-1.1-5.88-3.4zM5 15.91l6 3.38v-6.71L5 9.21zm14 0v-6.7l-6 3.37v6.71z"/></symbol><symbol id="fwh-c-play-circle-outline" viewBox="0 0 24 24"><path fill="currentColor" d="M12 20c-4.41 0-8-3.59-8-8s3.59-8 8-8 8 3.59 8 8-3.59 8-8 8m0-18A10 10 0 0 0 2 12a10 10 0 0 0 10 10 10 10 0 0 0 10-10A10 10 0 0 0 12 2m-2 14.5 6-4.5-6-4.5z"/></symbol><symbol id="fwh-c-puzzle-outline" viewBox="0 0 24 24"><path fill="currentColor" d="M22 13.5c0 1.76-1.3 3.22-3 3.46V20a2 2 0 0 1-2 2h-3.8v-.3a2.7 2.7 0 0 0-2.7-2.7c-1.5 0-2.7 1.21-2.7 2.7v.3H4a2 2 0 0 1-2-2v-3.8h.3C3.79 16.2 5 15 5 13.5s-1.21-2.7-2.7-2.7H2V7a2 2 0 0 1 2-2h3.04c.24-1.7 1.7-3 3.46-3s3.22 1.3 3.46 3H17a2 2 0 0 1 2 2v3.04c1.7.24 3 1.7 3 3.46M17 15h1.5a1.5 1.5 0 0 0 1.5-1.5 1.5 1.5 0 0 0-1.5-1.5H17V7h-5V5.5A1.5 1.5 0 0 0 10.5 4 1.5 1.5 0 0 0 9 5.5V7H4v2.12c1.76.68 3 2.38 3 4.38s-1.25 3.7-3 4.38V20h2.12a4.7 4.7 0 0 1 4.38-3c2 0 3.7 1.25 4.38 3H17z"/></symbol><symbol id="fwh-c-robot-outline" viewBox="0 0 24 24"><path fill="currentColor" d="M17.5 15.5c0 1.11-.89 2-2 2s-2-.89-2-2 .9-2 2-2 2 .9 2 2m-9-2c-1.1 0-2 .9-2 2s.9 2 2 2 2-.89 2-2-.89-2-2-2M23 15v3c0 .55-.45 1-1 1h-1v1c0 1.11-.89 2-2 2H5a2 2 0 0 1-2-2v-1H2c-.55 0-1-.45-1-1v-3c0-.55.45-1 1-1h1c0-3.87 3.13-7 7-7h1V5.73c-.6-.34-1-.99-1-1.73 0-1.1.9-2 2-2s2 .9 2 2c0 .74-.4 1.39-1 1.73V7h1c3.87 0 7 3.13 7 7h1c.55 0 1 .45 1 1m-2 1h-2v-2c0-2.76-2.24-5-5-5h-4c-2.76 0-5 2.24-5 5v2H3v1h2v3h14v-3h2z"/></symbol><symbol id="fwh-c-server-network" viewBox="0 0 24 24"><path fill="currentColor" d="M13 19h1a1 1 0 0 1 1 1h7v2h-7a1 1 0 0 1-1 1h-4a1 1 0 0 1-1-1H2v-2h7a1 1 0 0 1 1-1h1v-2H4a1 1 0 0 1-1-1v-4a1 1 0 0 1 1-1h16a1 1 0 0 1 1 1v4a1 1 0 0 1-1 1h-7zM4 3h16a1 1 0 0 1 1 1v4a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1m5 4h1V5H9zm0 8h1v-2H9zM5 5v2h2V5zm0 8v2h2v-2z"/></symbol><symbol id="fwh-c-speaker-message" viewBox="0 0 24 24"><path fill="currentColor" d="M16.5 3h5c.8 0 1.5.7 1.5 1.5v3c0 .8-.7 1.5-1.5 1.5H18l-3 3V4.5c0-.8.7-1.5 1.5-1.5M3 3c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h8c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm4 2c1.1 0 2 .9 2 2s-.9 2-2 2-2-.9-2-2 .9-2 2-2m0 6c2.2 0 4 1.8 4 4s-1.8 4-4 4-4-1.8-4-4 1.8-4 4-4m0 2c-1.1 0-2 .9-2 2s.9 2 2 2 2-.9 2-2-.9-2-2-2"/></symbol><symbol id="fwh-c-toggle-switch-outline" viewBox="0 0 24 24"><path fill="currentColor" d="M17 6H7c-3.31 0-6 2.69-6 6s2.69 6 6 6h10c3.31 0 6-2.69 6-6s-2.69-6-6-6m0 10H7c-2.21 0-4-1.79-4-4s1.79-4 4-4h10c2.21 0 4 1.79 4 4s-1.79 4-4 4m0-7c-1.66 0-3 1.34-3 3s1.34 3 3 3 3-1.34 3-3-1.34-3-3-3"/></symbol><symbol id="fwh-c-tune-variant" viewBox="0 0 24 24"><path fill="currentColor" d="M8 13c-1.86 0-3.41 1.28-3.86 3H2v2h2.14c.45 1.72 2 3 3.86 3s3.41-1.28 3.86-3H22v-2H11.86c-.45-1.72-2-3-3.86-3m0 6c-1.1 0-2-.9-2-2s.9-2 2-2 2 .9 2 2-.9 2-2 2M19.86 6c-.45-1.72-2-3-3.86-3s-3.41 1.28-3.86 3H2v2h10.14c.45 1.72 2 3 3.86 3s3.41-1.28 3.86-3H22V6zM16 9c-1.1 0-2-.9-2-2s.9-2 2-2 2 .9 2 2-.9 2-2 2"/></symbol><symbol id="fwh-c-view-dashboard-outline" viewBox="0 0 24 24"><path fill="currentColor" d="M19 5v2h-4V5zM9 5v6H5V5zm10 8v6h-4v-6zM9 17v2H5v-2zM21 3h-8v6h8zM11 3H3v10h8zm10 8h-8v10h8zm-10 4H3v6h8z"/></symbol><symbol id="fwh-c-vpn" viewBox="0 0 24 24"><path fill="currentColor" d="M9 5h6l-3 3zm1.5 9.66c-.3.34-.5.84-.5 1.34a2 2 0 0 0 2 2 2 2 0 0 0 2-2c0-.55-.22-1.05-.59-1.41l1.42-1.42C15.55 13.9 16 14.9 16 16a4 4 0 0 1-4 4 4 4 0 0 1-4-4c0-1.07.42-2.04 1.1-2.75l-.01-.01 7.08-7.07A4 4 0 0 1 19 5a4 4 0 0 1 4 4 4 4 0 0 1-4 4c-1.1 0-2.1-.45-2.83-1.17l1.42-1.42c.36.37.86.59 1.41.59a2 2 0 0 0 2-2 2 2 0 0 0-2-2c-.55 0-1.05.22-1.41.59zM6.41 7.59C6.05 7.22 5.55 7 5 7a2 2 0 0 0-2 2 2 2 0 0 0 2 2c.55 0 1.05-.22 1.41-.59l1.42 1.42C7.1 12.55 6.1 13 5 13a4 4 0 0 1-4-4 4 4 0 0 1 4-4c1.11 0 2.11.45 2.83 1.17l2.76 2.76-1.42 1.42z"/></symbol><symbol id="fwh-i-agate" viewBox="0 0 24 24"><path fill="currentColor" d="M12 20H5v-8H2l10-9 2.78 2.5H14v1.67c-1.16.41-2 1.53-2 2.83zm3-11h1V7.5h4V9h1c.55 0 1 .45 1 1v11c0 .55-.45 1-1 1h-6c-.55 0-1-.45-1-1V10c0-.55.45-1 1-1m1 2v3h4v-3z"/></symbol><symbol id="fwh-i-bridge" viewBox="0 0 24 24"><path fill="currentColor" d="M7 14v-3.09c-.72-.33-1.39-.73-2-1.2V14zm-2 4H3v-2H1v-2h2V7h2v1.43C6.8 10 9.27 11 12 11s5.2-1 7-2.57V7h2v7h2v2h-2v2h-2v-2H5zm12-7.09V14h2V9.71c-.61.47-1.28.87-2 1.2M16 14v-2.68c-.64.23-1.31.4-2 .52V14zm-3 0v-2.04L12 12l-1-.04V14zm-3 0v-2.16c-.69-.12-1.36-.29-2-.52V14z"/></symbol><symbol id="fwh-i-broker" viewBox="0 0 24 24"><path fill="currentColor" d="M4.93 3.93A9.97 9.97 0 0 0 2 11c0 2.76 1.12 5.26 2.93 7.07l1.41-1.41A7.94 7.94 0 0 1 4 11c0-2.21.89-4.22 2.34-5.66zm14.14 0-1.41 1.41A7.96 7.96 0 0 1 20 11c0 2.22-.89 4.22-2.34 5.66l1.41 1.41A9.97 9.97 0 0 0 22 11c0-2.76-1.12-5.26-2.93-7.07M7.76 6.76A5.98 5.98 0 0 0 6 11c0 1.65.67 3.15 1.76 4.24l1.41-1.41A4 4 0 0 1 8 11c0-1.11.45-2.11 1.17-2.83zm8.48 0-1.41 1.41A4 4 0 0 1 16 11c0 1.11-.45 2.11-1.17 2.83l1.41 1.41A5.98 5.98 0 0 0 18 11c0-1.65-.67-3.15-1.76-4.24M12 9a2 2 0 0 0-2 2 2 2 0 0 0 2 2 2 2 0 0 0 2-2 2 2 0 0 0-2-2m-1 6v4h-1a1 1 0 0 0-1 1H2v2h7a1 1 0 0 0 1 1h4a1 1 0 0 0 1-1h7v-2h-7a1 1 0 0 0-1-1h-1v-4z"/></symbol><symbol id="fwh-i-phone" viewBox="0 0 24 24"><path fill="currentColor" d="M17 19H7V5h10m0-4H7c-1.11 0-2 .89-2 2v18a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V3a2 2 0 0 0-2-2"/></symbol><symbol id="fwh-i-tablet" viewBox="0 0 24 24"><path fill="currentColor" d="M19 18H5V6h14m2-2H3c-1.11 0-2 .89-2 2v12a2 2 0 0 0 2 2h18a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2"/></symbol><symbol id="fwh-i-desktop" viewBox="0 0 24 24"><path fill="currentColor" d="M21 16H3V4h18m0-2H3c-1.11 0-2 .89-2 2v12a2 2 0 0 0 2 2h7v2H8v2h8v-2h-2v-2h7a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2"/></symbol><symbol id="fwh-i-speaker" viewBox="0 0 24 24"><path fill="currentColor" d="M12 12a3 3 0 0 0-3 3 3 3 0 0 0 3 3 3 3 0 0 0 3-3 3 3 0 0 0-3-3m0 8a5 5 0 0 1-5-5 5 5 0 0 1 5-5 5 5 0 0 1 5 5 5 5 0 0 1-5 5m0-16a2 2 0 0 1 2 2 2 2 0 0 1-2 2 2 2 0 0 1-2-2c0-1.11.89-2 2-2m5-2H7c-1.11 0-2 .89-2 2v16a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2"/></symbol><symbol id="fwh-i-cloud" viewBox="0 0 24 24"><path fill="currentColor" d="M6.5 20q-2.28 0-3.89-1.57Q1 16.85 1 14.58q0-1.95 1.17-3.48 1.18-1.53 3.08-1.95.63-2.3 2.5-3.72Q9.63 4 12 4q2.93 0 4.96 2.04Q19 8.07 19 11q1.73.2 2.86 1.5 1.14 1.28 1.14 3 0 1.88-1.31 3.19T18.5 20m-12-2h12q1.05 0 1.77-.73.73-.72.73-1.77t-.73-1.77Q19.55 13 18.5 13H17v-2q0-2.07-1.46-3.54Q14.08 6 12 6 9.93 6 8.46 7.46 7 8.93 7 11h-.5q-1.45 0-2.47 1.03Q3 13.05 3 14.5T4.03 17q1.02 1 2.47 1m5.5-6"/></symbol><symbol id="fwh-i-weather" viewBox="0 0 24 24"><path fill="currentColor" d="M12.74 5.47c2.36 1.03 3.61 3.56 3.18 5.99A6 6 0 0 1 18 16v.17a3 3 0 0 1 1-.17 3 3 0 0 1 3 3 3 3 0 0 1-3 3H6a4 4 0 0 1-4-4 4 4 0 0 1 4-4h.27C5 12.45 4.6 10.24 5.5 8.26a5.49 5.49 0 0 1 7.24-2.79m-.81 1.83c-1.77-.8-3.84.01-4.62 1.77-.46 1.02-.38 2.15.1 3.06A5.99 5.99 0 0 1 12 10c.7 0 1.38.12 2 .34a3.51 3.51 0 0 0-2.07-3.04m1.62-3.66c-.55-.24-1.1-.41-1.67-.52l2.49-1.3.9 2.89a7.7 7.7 0 0 0-1.72-1.07m-7.46.8c-.49.35-.92.75-1.29 1.19l.11-2.81 2.96.68c-.62.21-1.22.53-1.78.94M18 9.71c-.09-.59-.22-1.16-.41-1.71l2.38 1.5-2.05 2.23c.11-.65.13-1.33.08-2.02M3.04 11.3c.07.6.2 1.17.39 1.7l-2.37-1.5L3.1 9.28c-.1.65-.13 1.33-.06 2.02M19 18h-3v-2a4 4 0 0 0-4-4 4 4 0 0 0-4 4H6a2 2 0 0 0-2 2 2 2 0 0 0 2 2h13a1 1 0 0 0 1-1 1 1 0 0 0-1-1"/></symbol><symbol id="fwh-i-price" viewBox="0 0 24 24"><path fill="currentColor" d="M5 6h18v12H5zm9 3a3 3 0 0 1 3 3 3 3 0 0 1-3 3 3 3 0 0 1-3-3 3 3 0 0 1 3-3M9 8a2 2 0 0 1-2 2v4a2 2 0 0 1 2 2h10a2 2 0 0 1 2-2v-4a2 2 0 0 1-2-2zm-8 2h2v10h16v2H1z"/></symbol><symbol id="fwh-i-inbound" viewBox="0 0 24 24"><path fill="currentColor" d="M22 13.5c0 1.76-1.3 3.22-3 3.46V20a2 2 0 0 1-2 2h-3.8v-.3a2.7 2.7 0 0 0-2.7-2.7c-1.5 0-2.7 1.21-2.7 2.7v.3H4a2 2 0 0 1-2-2v-3.8h.3C3.79 16.2 5 15 5 13.5s-1.21-2.7-2.7-2.7H2V7a2 2 0 0 1 2-2h3.04c.24-1.7 1.7-3 3.46-3s3.22 1.3 3.46 3H17a2 2 0 0 1 2 2v3.04c1.7.24 3 1.7 3 3.46M17 15h1.5a1.5 1.5 0 0 0 1.5-1.5 1.5 1.5 0 0 0-1.5-1.5H17V7h-5V5.5A1.5 1.5 0 0 0 10.5 4 1.5 1.5 0 0 0 9 5.5V7H4v2.12c1.76.68 3 2.38 3 4.38s-1.25 3.7-3 4.38V20h2.12a4.7 4.7 0 0 1 4.38-3c2 0 3.7 1.25 4.38 3H17z"/></symbol><symbol id="fwh-i-outbound" viewBox="0 0 24 24"><path fill="currentColor" d="M17.5 15.5c0 1.11-.89 2-2 2s-2-.89-2-2 .9-2 2-2 2 .9 2 2m-9-2c-1.1 0-2 .9-2 2s.9 2 2 2 2-.89 2-2-.89-2-2-2M23 15v3c0 .55-.45 1-1 1h-1v1c0 1.11-.89 2-2 2H5a2 2 0 0 1-2-2v-1H2c-.55 0-1-.45-1-1v-3c0-.55.45-1 1-1h1c0-3.87 3.13-7 7-7h1V5.73c-.6-.34-1-.99-1-1.73 0-1.1.9-2 2-2s2 .9 2 2c0 .74-.4 1.39-1 1.73V7h1c3.87 0 7 3.13 7 7h1c.55 0 1 .45 1 1m-2 1h-2v-2c0-2.76-2.24-5-5-5h-4c-2.76 0-5 2.24-5 5v2H3v1h2v3h14v-3h2z"/></symbol><symbol id="fwh-i-remote" viewBox="0 0 24 24"><path fill="currentColor" d="M16.36 14c.08-.66.14-1.32.14-2s-.06-1.34-.14-2h3.38c.16.64.26 1.31.26 2s-.1 1.36-.26 2m-5.15 5.56c.6-1.11 1.06-2.31 1.38-3.56h2.95a8.03 8.03 0 0 1-4.33 3.56M14.34 14H9.66c-.1-.66-.16-1.32-.16-2s.06-1.35.16-2h4.68c.09.65.16 1.32.16 2s-.07 1.34-.16 2M12 19.96c-.83-1.2-1.5-2.53-1.91-3.96h3.82c-.41 1.43-1.08 2.76-1.91 3.96M8 8H5.08A7.92 7.92 0 0 1 9.4 4.44C8.8 5.55 8.35 6.75 8 8m-2.92 8H8c.35 1.25.8 2.45 1.4 3.56A8 8 0 0 1 5.08 16m-.82-2C4.1 13.36 4 12.69 4 12s.1-1.36.26-2h3.38c-.08.66-.14 1.32-.14 2s.06 1.34.14 2M12 4.03c.83 1.2 1.5 2.54 1.91 3.97h-3.82c.41-1.43 1.08-2.77 1.91-3.97M18.92 8h-2.95a15.7 15.7 0 0 0-1.38-3.56c1.84.63 3.37 1.9 4.33 3.56M12 2C6.47 2 2 6.5 2 12a10 10 0 0 0 10 10 10 10 0 0 0 10-10A10 10 0 0 0 12 2"/></symbol><symbol id="fwh-ha-logo" viewBox="0 0 240 361"><path d="M240 225.171C240 233.421 233.25 240.171 225 240.171H15C6.75 240.171 0 233.421 0 225.171V135.171C0 126.921 4.77 115.401 10.61 109.561L109.39 10.7805C115.22 4.95052 124.77 4.95052 130.6 10.7805L229.39 109.571C235.22 115.401 240 126.931 240 135.181V225.181V225.171Z" fill="#F2F4F9"/><path d="M229.39 109.561L130.61 10.7805C124.78 4.95052 115.23 4.95052 109.4 10.7805L10.61 109.561C4.78 115.391 0 126.921 0 135.171V225.171C0 233.421 6.75 240.171 15 240.171H107.27L66.64 199.541C64.55 200.261 62.32 200.671 60 200.671C48.7 200.671 39.5 191.471 39.5 180.171C39.5 168.871 48.7 159.671 60 159.671C71.3 159.671 80.5 168.871 80.5 180.171C80.5 182.501 80.09 184.731 79.37 186.821L111 218.451V102.571C104.2 99.2305 99.5 92.2505 99.5 84.1805C99.5 72.8805 108.7 63.6805 120 63.6805C131.3 63.6805 140.5 72.8805 140.5 84.1805C140.5 92.2505 135.8 99.2305 129 102.571V183.841L160.46 152.381C159.84 150.421 159.5 148.341 159.5 146.181C159.5 134.881 168.7 125.681 180 125.681C191.3 125.681 200.5 134.881 200.5 146.181C200.5 157.481 191.3 166.681 180 166.681C177.5 166.681 175.12 166.211 172.91 165.391L129 209.301V240.181H225C233.25 240.181 240 233.431 240 225.181V135.181C240 126.931 235.23 115.411 229.39 109.571V109.561Z" fill="#18BCF2"/><path d="M4.08002 260.408H11.224V277.984L29.76 278.04V260.408H36.96V302.456H29.76V284.368L11.224 284.312V302.456H4.08002V260.408Z" fill="currentColor"/><path d="M57.864 273.264C62.216 273.264 65.76 274.664 68.496 277.456C71.232 280.248 72.6 283.84 72.6 288.224C72.6 292.608 71.232 296.176 68.496 298.968C65.76 301.76 62.216 303.16 57.864 303.16C53.512 303.16 49.912 301.76 47.176 298.968C44.44 296.176 43.072 292.592 43.072 288.224C43.072 283.856 44.44 280.224 47.176 277.44C49.912 274.656 53.48 273.264 57.864 273.264ZM57.864 297.032C60.192 297.032 62.08 296.208 63.528 294.568C64.984 292.928 65.704 290.792 65.704 288.168C65.704 285.544 64.976 283.416 63.528 281.8C62.072 280.176 60.184 279.368 57.864 279.368C55.544 279.368 53.56 280.176 52.096 281.8C50.632 283.424 49.904 285.544 49.904 288.168C49.904 290.792 50.632 292.928 52.096 294.568C53.56 296.208 55.48 297.032 57.864 297.032Z" fill="currentColor"/><path d="M121.192 284.368V302.456H114.584V285.416C114.584 283.448 114.08 281.912 113.064 280.8C112.048 279.688 110.672 279.144 108.928 279.144C107.072 279.144 105.592 279.752 104.488 280.96C103.384 282.168 102.832 283.864 102.832 286.04V302.464H96.136V285.424C96.136 283.456 95.64 281.92 94.656 280.808C93.672 279.696 92.304 279.152 90.56 279.152C88.704 279.152 87.216 279.76 86.088 280.968C84.96 282.176 84.4 283.872 84.4 286.048V302.472H77.592V274.064H83.92L84.144 276.792C85.792 274.376 88.488 273.16 92.216 273.16C94.392 273.16 96.272 273.608 97.872 274.512C99.464 275.408 100.672 276.728 101.504 278.448C102.2 276.8 103.344 275.504 104.952 274.568C106.56 273.632 108.464 273.16 110.672 273.16C113.896 273.16 116.456 274.152 118.352 276.144C120.248 278.128 121.192 280.88 121.192 284.384V284.368Z" fill="currentColor"/><path d="M154.2 290.752H132.432C132.656 292.888 133.464 294.52 134.848 295.648C136.232 296.776 138 297.336 140.136 297.336C143.608 297.336 146.032 295.896 147.424 293.008L153.104 295.256C152.032 297.752 150.352 299.696 148.056 301.104C145.76 302.512 143.12 303.216 140.136 303.216C135.936 303.216 132.528 301.84 129.912 299.096C127.296 296.352 125.992 292.744 125.992 288.28C125.992 283.816 127.312 280.192 129.944 277.392C132.576 274.6 136.024 273.2 140.28 273.2C144.536 273.2 147.824 274.576 150.376 277.336C152.928 280.096 154.2 283.72 154.2 288.224V290.752ZM132.544 285.968H147.28C147.152 283.664 146.448 281.904 145.184 280.696C143.92 279.488 142.216 278.88 140.08 278.88C137.944 278.88 136.24 279.496 134.904 280.72C133.576 281.952 132.784 283.696 132.544 285.968Z" fill="currentColor"/><path d="M26.832 350.264H10.832L7.37603 360.048H3.05176e-05L15.184 318H22.552L37.768 360.048H30.232L26.832 350.264ZM24.752 344.216L18.872 327.4L12.936 344.216H24.752Z" fill="currentColor"/><path d="M51.12 355.328C52.528 355.328 53.64 355.048 54.456 354.496C55.272 353.944 55.68 353.12 55.68 352.032C55.68 350.512 54.656 349.504 52.616 348.992L48.704 347.952C43.32 346.488 40.632 343.72 40.632 339.656C40.632 337.048 41.576 334.92 43.472 333.272C45.368 331.624 47.912 330.8 51.12 330.8C53.992 330.8 56.392 331.456 58.336 332.768C60.28 334.08 61.464 335.88 61.896 338.168L55.792 339.6C55.664 338.568 55.184 337.752 54.368 337.152C53.552 336.552 52.544 336.256 51.344 336.256C50.144 336.256 49.144 336.56 48.392 337.168C47.64 337.776 47.264 338.568 47.264 339.544C47.264 340.328 47.544 340.984 48.104 341.512C48.664 342.04 49.536 342.456 50.72 342.776L54.576 343.736C57.144 344.432 59.104 345.48 60.456 346.888C61.808 348.296 62.48 350.032 62.48 352.088C62.48 354.752 61.48 356.872 59.472 358.448C57.464 360.024 54.704 360.808 51.176 360.808C47.912 360.808 45.296 360.088 43.328 358.656C41.36 357.224 40.2 355.288 39.84 352.848L46.056 351.752C46.168 352.88 46.672 353.752 47.56 354.384C48.448 355.016 49.64 355.328 51.12 355.328Z" fill="currentColor"/><path d="M76.92 355.328C78.328 355.328 79.44 355.048 80.256 354.496C81.072 353.944 81.48 353.12 81.48 352.032C81.48 350.512 80.456 349.504 78.416 348.992L74.504 347.952C69.12 346.488 66.432 343.72 66.432 339.656C66.432 337.048 67.376 334.92 69.272 333.272C71.168 331.624 73.712 330.8 76.92 330.8C79.792 330.8 82.192 331.456 84.136 332.768C86.08 334.08 87.2641 335.88 87.6961 338.168L81.592 339.6C81.464 338.568 80.984 337.752 80.168 337.152C79.352 336.552 78.344 336.256 77.144 336.256C75.944 336.256 74.944 336.56 74.192 337.168C73.44 337.776 73.064 338.568 73.064 339.544C73.064 340.328 73.344 340.984 73.904 341.512C74.464 342.04 75.336 342.456 76.52 342.776L80.376 343.736C82.944 344.432 84.904 345.48 86.256 346.888C87.608 348.296 88.28 350.032 88.28 352.088C88.28 354.752 87.28 356.872 85.272 358.448C83.264 360.024 80.504 360.808 76.976 360.808C73.712 360.808 71.096 360.088 69.128 358.656C67.16 357.224 66 355.288 65.64 352.848L71.856 351.752C71.968 352.88 72.472 353.752 73.36 354.384C74.248 355.016 75.44 355.328 76.92 355.328Z" fill="currentColor"/><path d="M92.6 321.808C92.6 320.592 93.016 319.568 93.848 318.744C94.68 317.92 95.696 317.504 96.896 317.504C98.096 317.504 99.088 317.928 99.92 318.768C100.752 319.608 101.168 320.624 101.168 321.808C101.168 322.992 100.752 324.008 99.92 324.856C99.088 325.712 98.08 326.136 96.896 326.136C95.712 326.136 94.704 325.712 93.856 324.856C93.008 324 92.592 322.984 92.592 321.808H92.6ZM100.304 331.648V360.056H93.496V331.648H100.304Z" fill="currentColor"/><path d="M116.776 355.328C118.184 355.328 119.296 355.048 120.112 354.496C120.928 353.944 121.336 353.12 121.336 352.032C121.336 350.512 120.312 349.504 118.272 348.992L114.36 347.952C108.976 346.488 106.288 343.72 106.288 339.656C106.288 337.048 107.232 334.92 109.128 333.272C111.024 331.624 113.568 330.8 116.776 330.8C119.648 330.8 122.048 331.456 123.992 332.768C125.936 334.08 127.12 335.88 127.552 338.168L121.448 339.6C121.32 338.568 120.84 337.752 120.024 337.152C119.208 336.552 118.2 336.256 117 336.256C115.8 336.256 114.8 336.56 114.048 337.168C113.296 337.776 112.92 338.568 112.92 339.544C112.92 340.328 113.2 340.984 113.76 341.512C114.32 342.04 115.192 342.456 116.376 342.776L120.232 343.736C122.8 344.432 124.76 345.48 126.112 346.888C127.464 348.296 128.136 350.032 128.136 352.088C128.136 354.752 127.136 356.872 125.128 358.448C123.12 360.024 120.36 360.808 116.832 360.808C113.568 360.808 110.952 360.088 108.984 358.656C107.016 357.224 105.856 355.288 105.496 352.848L111.712 351.752C111.824 352.88 112.328 353.752 113.216 354.384C114.104 355.016 115.296 355.328 116.776 355.328Z" fill="currentColor"/><path d="M148.464 360.056C146.512 360.488 144.864 360.704 143.512 360.704C140.64 360.704 138.408 359.92 136.808 358.344C135.208 356.768 134.4 354.424 134.4 351.312V337.416H130.04V331.648H134.4V322.792H141.152V331.648H147.704V337.416H141.152V350.104C141.152 353.176 142.344 354.72 144.72 354.72C145.488 354.72 146.448 354.52 147.592 354.128L148.464 360.064V360.056Z" fill="currentColor"/><path d="M171.256 360.056C171.032 359.136 170.872 358.056 170.776 356.824C169.952 358.04 168.784 359.016 167.272 359.736C165.76 360.456 164.016 360.816 162.024 360.816C158.912 360.816 156.416 359.984 154.544 358.328C152.672 356.672 151.728 354.424 151.728 351.592C151.728 348.76 152.648 346.648 154.496 345.08C156.344 343.512 158.872 342.728 162.072 342.728H170.592V341.632C170.592 339.848 170.072 338.52 169.032 337.64C167.992 336.76 166.536 336.32 164.656 336.32C161.336 336.32 158.96 337.704 157.512 340.48L152.56 337.584C154.96 333.064 159.112 330.808 165.016 330.808C168.6 330.808 171.528 331.728 173.816 333.568C176.12 335.424 177.272 338.416 177.272 342.536V353.84C177.272 357.048 177.44 359.12 177.776 360.056H171.224H171.256ZM170.664 347.424H163.664C162.072 347.424 160.832 347.792 159.952 348.52C159.072 349.248 158.632 350.256 158.632 351.528C158.632 352.8 159.08 353.872 159.984 354.568C160.888 355.264 162.168 355.608 163.84 355.608C165.848 355.608 167.488 354.976 168.76 353.712C170.032 352.448 170.672 350.568 170.672 348.072V347.424H170.664Z" fill="currentColor"/><path d="M210 342.536V360.056H203.224V344C203.224 341.296 202.584 339.456 201.312 338.456C200.096 337.464 198.672 336.968 197.04 336.968C195.072 336.968 193.432 337.6 192.12 338.856C190.808 340.112 190.152 341.904 190.152 344.224V360.056H183.344V331.648H189.728L189.952 334.712C190.76 333.512 191.928 332.56 193.464 331.856C195 331.152 196.68 330.8 198.496 330.8C202.168 330.8 205.008 331.816 207 333.848C208.992 335.88 209.992 338.776 209.992 342.528L210 342.536Z" fill="currentColor"/><path d="M231.728 360.056C229.776 360.488 228.128 360.704 226.776 360.704C223.904 360.704 221.672 359.92 220.072 358.344C218.472 356.768 217.664 354.424 217.664 351.312V337.416H213.304V331.648H217.664V322.792H224.416V331.648H230.968V337.416H224.416V350.104C224.416 353.176 225.608 354.72 227.984 354.72C228.752 354.72 229.712 354.52 230.856 354.128L231.728 360.064V360.056Z" fill="currentColor"/></symbol><marker id="fwh-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path class="ah" d="M0 0L10 5L0 10z"/></marker></defs></svg><svg class="fwh-wide" viewBox="0 0 1100 560" role="img" aria-labelledby="fwh-hw-t fwh-hw-d"><title id="fwh-hw-t">The bridge and Home Assistant</title><desc id="fwh-hw-d">The aGate talks to the Direct Connect Bridge over the Direct Connect API, and optionally Modbus TCP. The bridge publishes to an MQTT broker, which Home Assistant reads by MQTT discovery, and calls Home Assistant over REST and WebSocket. Your Home Assistant integrations (solar, weather, prices) give entities the bridge can use; Home Assistant automations and energy optimisers use the bridge's entities and controls. Away from home, phones and tablets reach Home Assistant through Home Assistant Link, Tailscale or a Cloudflare Tunnel. Home Assistant reaches desktops over HTTP(S) in a web browser, and smart speakers through notify services. The bridge reads the FranklinWH cloud (optional), Open-Meteo weather and solar forecasts, and AEMO NEM prices over HTTPS.</desc><path class="l local" d="M140 256H220"/><text class="lb" x="180" y="248" text-anchor="middle">Direct Connect</text><path class="l local opt" d="M140 276H220"/><text class="lb" x="180" y="300" text-anchor="middle">Modbus TCP</text><path class="l net" d="M262 236L115 82"/><text class="lb" x="180" y="150" text-anchor="middle">HTTPS</text><path class="l net" d="M318 236L310 82"/><text class="lb" x="314" y="150" text-anchor="middle">HTTPS</text><path class="l net" d="M362 236L480 82"/><text class="lb" x="428" y="150" text-anchor="middle">HTTPS</text><path class="l local" d="M390 264H500"/><text class="lb" x="445" y="256" text-anchor="middle">REST + WebSocket</text><path class="l mqtt" d="M300 292L355 404"/><text class="lb" x="318" y="352" text-anchor="end">MQTT</text><path class="l mqtt" d="M470 420L548 352"/><text class="lb" x="520" y="400" text-anchor="start">MQTT discovery</text><path class="l local arrow" d="M680 104L624 172"/><text class="lb" x="655.9" y="141.2" text-anchor="middle" transform="rotate(129.5 655.9 141.2)">entities</text><path class="l local arrow" d="M612 350L690 448"/><text class="lb" x="654.9" y="395.9" text-anchor="middle" transform="rotate(51.5 654.9 395.9)">entities + controls</text><path class="l local dev" d="M632 246L670 214"/><text class="lb" x="647.8" y="226.2" text-anchor="middle" transform="rotate(-40.1 647.8 226.2)">HTTPS</text><path class="l local dev" d="M830 176L912 173"/><text class="lb" x="871" y="168" text-anchor="middle">Companion app</text><path class="l local dev" d="M830 236L912 243"/><text class="lb" x="871" y="232" text-anchor="middle">Companion app</text><path class="l local dev" d="M632 268L912 313"/><text class="lb" x="828.8" y="294.6" text-anchor="middle" transform="rotate(9.1 828.8 294.6)">HTTP(S)</text><path class="l local dev" d="M632 276L912 383"/><text class="lb" x="829.8" y="346.2" text-anchor="middle" transform="rotate(20.9 829.8 346.2)">notify (spoken)</text><g class="n ext"><rect x="30" y="26" width="170" height="56" rx="10"/><use href="#fwh-i-cloud" class="ic" x="40" y="42.0" width="24" height="24"/><text class="t" x="72" y="51.0">FranklinWH cloud</text><text class="s" x="72" y="66.0">optional</text></g><g class="n ext"><rect x="225" y="26" width="170" height="56" rx="10"/><use href="#fwh-i-weather" class="ic" x="235" y="42.0" width="24" height="24"/><text class="t" x="267" y="51.0">Weather &amp; solar</text><text class="s" x="267" y="66.0">Open-Meteo forecast</text></g><g class="n ext"><rect x="420" y="26" width="160" height="56" rx="10"/><use href="#fwh-i-price" class="ic" x="430" y="42.0" width="24" height="24"/><text class="t" x="462" y="51.0">Wholesale price</text><text class="s" x="462" y="66.0">AEMO NEM</text></g><g class="n grp"><rect x="640" y="20" width="300" height="84" rx="10"/><use href="#fwh-i-inbound" class="ic" x="650" y="50.0" width="24" height="24"/><text class="t" x="682" y="51.5">Your Home Assistant integrations</text><text class="s" x="682" y="66.5">Solar: Enphase, SolarEdge · weather</text><text class="s" x="682" y="81.5">Prices: Amber, Opower, PG&amp;E</text></g><g class="n hw"><rect x="10" y="236" width="130" height="56" rx="10"/><use href="#fwh-i-agate" class="ic" x="20" y="252.0" width="24" height="24"/><text class="t" x="52" y="261.0">aGate</text><text class="s" x="52" y="276.0">FranklinWH</text></g><g class="n br"><rect x="220" y="236" width="170" height="56" rx="10"/><use href="#fwh-i-bridge" class="ic" x="230" y="252.0" width="24" height="24"/><text class="t" x="262" y="261.0">Direct Connect</text><text class="t" x="262" y="276.0">Bridge</text></g><g class="n mq"><rect x="300" y="404" width="170" height="56" rx="10"/><use href="#fwh-i-broker" class="ic" x="310" y="420.0" width="24" height="24"/><text class="t" x="342" y="429.0">MQTT broker</text><text class="s" x="342" y="444.0">Mosquitto or your own</text></g><use href="#fwh-ha-logo" class="ha" x="521.8" y="196" width="86.4" height="130.0"/><g class="n lane"><rect x="670" y="136" width="160" height="120" rx="10"/><use href="#fwh-i-remote" class="ic" x="680" y="184.0" width="24" height="24"/><text class="t" x="712" y="178.0">Remote access</text><text class="s" x="712" y="193.0">Home Assistant Link</text><text class="s" x="712" y="208.0">Tailscale</text><text class="s" x="712" y="223.0">Cloudflare Tunnel</text></g><g class="n dv"><rect x="912" y="148" width="176" height="50" rx="10"/><use href="#fwh-i-phone" class="ic" x="922" y="161.0" width="24" height="24"/><text class="t" x="954" y="170.0">Phone</text><text class="s" x="954" y="185.0">buttons, alerts</text></g><g class="n dv"><rect x="912" y="218" width="176" height="50" rx="10"/><use href="#fwh-i-tablet" class="ic" x="922" y="231.0" width="24" height="24"/><text class="t" x="954" y="240.0">Tablet</text><text class="s" x="954" y="255.0">buttons, alerts</text></g><g class="n dv"><rect x="912" y="288" width="176" height="50" rx="10"/><use href="#fwh-i-desktop" class="ic" x="922" y="301.0" width="24" height="24"/><text class="t" x="954" y="310.0">Desktop</text><text class="s" x="954" y="325.0">dashboards, sidebar</text></g><g class="n dv"><rect x="912" y="358" width="176" height="50" rx="10"/><use href="#fwh-i-speaker" class="ic" x="922" y="371.0" width="24" height="24"/><text class="t" x="954" y="380.0">Smart speaker</text><text class="s" x="954" y="395.0">spoken alerts</text></g><g class="n grp"><rect x="640" y="448" width="300" height="84" rx="10"/><use href="#fwh-i-outbound" class="ic" x="650" y="478.0" width="24" height="24"/><text class="t" x="682" y="479.5">Automations &amp; optimisers</text><text class="s" x="682" y="494.5">Home Assistant automations</text><text class="s" x="682" y="509.5">EMHASS, HAEO</text></g><g class="lg"><path class="l local" d="M30 540h26"/><text class="lb" x="62" y="544">Home network</text><path class="l net" d="M160 540h26"/><text class="lb" x="192" y="544">Internet</text><path class="l local opt" d="M260 540h26"/><text class="lb" x="292" y="544">Optional</text></g></svg><svg class="fwh-tall" viewBox="0 0 360 840" role="img" aria-labelledby="fwh-ht-t fwh-ht-d"><title id="fwh-ht-t">The bridge and Home Assistant</title><desc id="fwh-ht-d">The same diagram, arranged for a narrow screen.</desc><path class="l net" d="M61 62L226 120"/><text class="lb" x="128" y="84" text-anchor="middle">HTTPS</text><path class="l net" d="M180 62L268 120"/><text class="lb" x="213" y="84" text-anchor="middle">HTTPS</text><path class="l net" d="M299 62L318 120"/><text class="lb" x="304" y="96" text-anchor="end">HTTPS</text><path class="l local" d="M100 138H196"/><text class="lb" x="148" y="131" text-anchor="middle">Direct Connect</text><path class="l local opt" d="M100 158H196"/><text class="lb" x="148" y="175" text-anchor="middle">Modbus TCP</text><path class="l local" d="M270 172V228"/><text class="lb" x="280" y="198" text-anchor="start">REST +</text><text class="lb" x="280" y="211" text-anchor="start">WebSocket</text><path class="l mqtt" d="M240 172L120 280"/><text class="lb" x="150" y="234" text-anchor="end">MQTT</text><path class="l mqtt" d="M150 306H205"/><text class="lb" x="178" y="298" text-anchor="middle">MQTT</text><path class="l local arrow" d="M110 440L203 404"/><text class="lb" x="128" y="412" text-anchor="end">entities</text><path class="l local arrow" d="M300 404V438"/><text class="lb" x="292" y="420" text-anchor="end">entities +</text><text class="lb" x="292" y="433" text-anchor="end">controls</text><path class="l local dev" d="M335 315H350V747"/><path class="l local dev" d="M350 573H150"/><path class="l local dev" d="M350 631H150"/><path class="l local dev" d="M350 689H150"/><text class="lb" x="250" y="682" text-anchor="middle">HTTP(S)</text><path class="l local dev" d="M350 747H150"/><text class="lb" x="250" y="740" text-anchor="middle">notify (spoken)</text><g class="n ext"><rect x="4" y="10" width="114" height="52" rx="10"/><use href="#fwh-i-cloud" class="ic" x="14" y="24.0" width="24" height="24"/><text class="t" x="46" y="33.0">FranklinWH</text><text class="t" x="46" y="48.0">cloud</text></g><g class="n ext"><rect x="123" y="10" width="114" height="52" rx="10"/><use href="#fwh-i-weather" class="ic" x="133" y="24.0" width="24" height="24"/><text class="t" x="165" y="33.0">Weather &amp;</text><text class="t" x="165" y="48.0">solar</text></g><g class="n ext"><rect x="242" y="10" width="114" height="52" rx="10"/><use href="#fwh-i-price" class="ic" x="252" y="24.0" width="24" height="24"/><text class="t" x="284" y="33.0">Wholesale</text><text class="t" x="284" y="48.0">price</text></g><g class="n hw"><rect x="8" y="120" width="92" height="52" rx="10"/><use href="#fwh-i-agate" class="ic" x="18" y="134.0" width="24" height="24"/><text class="t" x="50" y="150.5">aGate</text></g><g class="n br"><rect x="196" y="120" width="156" height="52" rx="10"/><use href="#fwh-i-bridge" class="ic" x="206" y="134.0" width="24" height="24"/><text class="t" x="238" y="143.0">Direct Connect</text><text class="t" x="238" y="158.0">Bridge</text></g><g class="n mq"><rect x="8" y="280" width="142" height="52" rx="10"/><use href="#fwh-i-broker" class="ic" x="18" y="294.0" width="24" height="24"/><text class="t" x="50" y="303.0">MQTT broker</text><text class="s" x="50" y="318.0">Mosquitto or own</text></g><use href="#fwh-ha-logo" class="ha" x="226.8" y="250" width="86.4" height="130.0"/><g class="n grp"><rect x="8" y="440" width="164" height="76" rx="10"/><use href="#fwh-i-inbound" class="ic" x="18" y="466.0" width="24" height="24"/><text class="t" x="50" y="467.5">Your</text><text class="t" x="50" y="482.5">integrations</text><text class="s" x="50" y="497.5">solar, weather, prices</text></g><g class="n grp"><rect x="184" y="440" width="156" height="76" rx="10"/><use href="#fwh-i-outbound" class="ic" x="194" y="466.0" width="24" height="24"/><text class="t" x="226" y="467.5">Automations</text><text class="t" x="226" y="482.5">&amp; optimisers</text><text class="s" x="226" y="497.5">EMHASS, HAEO</text></g><g class="n lane"><rect x="186" y="546" width="158" height="112" rx="10"/><use href="#fwh-i-remote" class="ic" x="196" y="590.0" width="24" height="24"/><text class="t" x="228" y="584.0">Remote access</text><text class="s" x="228" y="599.0">Home Assistant Link</text><text class="s" x="228" y="614.0">Tailscale</text><text class="s" x="228" y="629.0">Cloudflare Tunnel</text></g><g class="n dv"><rect x="8" y="550" width="142" height="46" rx="10"/><use href="#fwh-i-phone" class="ic" x="18" y="561.0" width="24" height="24"/><text class="t" x="50" y="577.5">Phone</text></g><g class="n dv"><rect x="8" y="608" width="142" height="46" rx="10"/><use href="#fwh-i-tablet" class="ic" x="18" y="619.0" width="24" height="24"/><text class="t" x="50" y="635.5">Tablet</text></g><g class="n dv"><rect x="8" y="666" width="142" height="46" rx="10"/><use href="#fwh-i-desktop" class="ic" x="18" y="677.0" width="24" height="24"/><text class="t" x="50" y="693.5">Desktop</text></g><g class="n dv"><rect x="8" y="724" width="142" height="46" rx="10"/><use href="#fwh-i-speaker" class="ic" x="18" y="735.0" width="24" height="24"/><text class="t" x="50" y="751.5">Smart speaker</text></g><g class="lg"><path class="l local" d="M14 812h26"/><text class="lb" x="46" y="816">Home network</text><path class="l net" d="M144 812h26"/><text class="lb" x="176" y="816">Internet</text><path class="l local opt" d="M244 812h26"/><text class="lb" x="276" y="816">Optional</text></g></svg>
<figcaption>
Lines are labelled with the protocol they use. Modbus TCP and the FranklinWH cloud are
optional. Every connection between the bridge and Home Assistant starts at the bridge:
Home Assistant never needs to reach it.
The Home Assistant logo is a trademark of the Open Home Foundation, shown as published in
the <a href="https://github.com/home-assistant/assets/tree/master/logo">Home Assistant assets repository</a>
under its <a href="https://contributors.home-assistant.io/brand/name-and-logo/">logo guidelines</a>
(CC BY-NC-SA 4.0). This project is not affiliated with Home Assistant or the Open Home Foundation.
Icons: <a href="https://pictogrammers.com/library/mdi/">Material Design Icons</a>.
</figcaption>
</figure>

## Works with your Home Assistant integrations

The bridge reads entities from your other Home Assistant integrations, and your
automations and optimisers use the bridge's entities. Only Amber Electric is recognised by
name (**Fill from the same integration**). The others work like any other entity, and are
not tested here.

<div class="grid cards" markdown>

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-puzzle-outline"/></svg></span> **Inbound: into the bridge**

    ---

    Expose an integration's entities on the bridge's **Home Assistant** tab. The bridge
    can then use them in Scheduler conditions and in message values
    (`%ha:<instance>:<entity>%`). A price entity also prices a **Dynamic (live)** plan on
    Billing & Utilities.

    - Solar (PV): [Enphase Envoy](https://www.home-assistant.io/integrations/enphase_envoy/),
      [SolarEdge](https://www.home-assistant.io/integrations/solaredge/)
    - [Weather](https://www.home-assistant.io/integrations/weather/): any weather
      integration's entities
    - Prices: [Amber Electric](https://www.home-assistant.io/integrations/amberelectric/)
      (official), [Amber Express](https://github.com/hass-energy/amber-express)
      (community, HACS), [Opower](https://www.home-assistant.io/integrations/opower/),
      and utility-specific ones such as [PG&E](https://www.home-assistant.io/integrations/pge/)

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Home Assistant entities in the Scheduler](scheduler/conditions.md#home-assistant-entities) ·
    [Prices](energy-and-costs.md#prices)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-robot-outline"/></svg></span> **Outbound: from the bridge**

    ---

    The bridge's MQTT entities are ordinary Home Assistant entities: sensors, binary
    sensors, selects, switches and numbers. It publishes no buttons.

    - [Home Assistant automations](https://www.home-assistant.io/docs/automation/):
      trigger on the sensors, and set Operating Mode, the smart circuits, Go Off-Grid, the
      reserve SoC, or a Battery Command.
    - Energy optimisers [EMHASS](https://github.com/davidusb-geek/emhass) and
      [HAEO](https://haeo.io/latest/) can drive the bridge through its Home Assistant
      entities: Battery Command with its power, duration and target SoC. The Load Forecast
      sensor carries the next 48 hours in the format HAEO reads. Not tested here.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Controls](ha-entities.md#controls) ·
    [Load forecast](hems/load-forecast.md)

</div>

---

## The Home Assistant app (add-on)

The bridge runs as a Home Assistant app (Home Assistant 2026.10 and later call add-ons
*apps*), or on its own in Docker or with pip.
[Installing, in pictures](installing.md)

<div class="grid cards" markdown>

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-view-dashboard-outline"/></svg></span> **In the sidebar**

    ---

    The bridge opens as **Direct Connect** in the Home Assistant sidebar. Every Home
    Assistant user can open it, and their Home Assistant group sets their role: admin,
    user or viewer.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Security](security/sign-in-by-install.md#home-assistant-add-on-or-standalone-two-separate-ways)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-link-variant"/></svg></span> **Linked for you**

    ---

    The app adds its own Home Assistant to the bridge, with a token from the Supervisor.
    Notifications work without creating a long-lived token.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Link the bridge](ha-setup-and-notifications.md#1-link-the-bridge-to-home-assistant)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-access-point-network"/></svg></span> **Broker found for you**

    ---

    The Supervisor gives the bridge the Mosquitto broker's address and credentials.
    MQTT publishing is on in the app's default options.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> The broker](home-assistant.md#setting-up-the-broker)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-package-variant-closed"/></svg></span> **Ready to run**

    ---

    A prebuilt image for aarch64 or amd64: nothing is compiled on your machine. The
    timezone comes from the Supervisor. A watchdog restarts the bridge if its web app
    stops (turn on **Watchdog** on the app's Info page).

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Install the app](installing.md#home-assistant-add-on)

</div>

### App or standalone?

|  | Home Assistant app (add-on) | Standalone (Docker or pip) |
|---|---|---|
| Runs on | The Home Assistant machine (aarch64 or amd64) | Any machine with Docker, or Python 3.11 or newer |
| Opening it | The Home Assistant sidebar | A web browser, at the bridge's own address |
| Accounts | Home Assistant users, with the role of their Home Assistant group, and the bridge's own accounts | The bridge's own accounts, with custom roles |
| MQTT broker | From the Supervisor | You enter the host, port and credentials |
| Link to Home Assistant | Added for you | You add an instance with a long-lived token |
| Restarts after a fault | The Supervisor's watchdog (turn it on) | Docker's restart policy, or your service manager |
| When the Home Assistant machine restarts | The bridge restarts with it | On another machine, the bridge keeps running |

- **The app: fewer steps.** No broker settings and no token to type.
- **Standalone: independent of the Home Assistant machine.** On another machine, it keeps
  polling and recording while the Home Assistant machine restarts or updates.
- **The same either way:** the entities, notifications with buttons, and the Scheduler's
  Home Assistant entities and actions.

---

## Notifications

The bridge sends through Home Assistant's `notify` services. One switch, **Push
notifications**, turns them all on or off.
[Home Assistant setup and notifications](ha-setup-and-notifications.md)

<div class="grid cards" markdown>

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-bell-ring-outline"/></svg></span> **Built-in alerts**

    ---

    Switch on the ones you want: aGate offline, off-grid started and ended, a reminder
    while still off-grid, battery dispatch, SoC thresholds, bridge restarts, the daily
    health report, solar that won't fill the battery, the operating mode changing (on by
    default), the aGate on 4G mobile, and schedules that fail or miss their window. Critical alerts also
    appear in Home Assistant's notification panel.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> What the bridge notifies you about](ha-setup-and-notifications.md#4-what-the-bridge-notifies-you-about)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-calendar-clock"/></svg></span> **From your schedules**

    ---

    A schedule sends a message on entry, on exit, or both, with live values such as
    `%battery.soc_pct%`. A guard sends it only when a condition holds, for example
    **Battery SoC < 50**.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Notifications from a schedule](ha-setup-and-notifications.md#5-notifications-from-a-schedule)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-message-arrow-right-outline"/></svg></span> **One-way, to any device**

    ---

    Any `notify` service in Home Assistant: a phone, an email, a TV. Send to all devices,
    to chosen devices, or to the devices of one role (admins, users or viewers).

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Add a notification device](ha-setup-and-notifications.md#3-add-a-notification-device)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-gesture-tap-button"/></svg></span> **Two-way, with buttons**

    ---

    On a phone or tablet with the Home Assistant Companion app. A schedule can ask before
    it acts: **Yes** / **No**, or 2 to 4 buttons of your own, with a wait and what to do
    if nobody answers. Alerts carry **Acknowledge**, and a running force asks **Release**
    or **Keep**. Taps come back over the bridge's own connection: no port to open.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Actionable notifications](ha-setup-and-notifications.md#actionable-notifications)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-speaker-message"/></svg></span> **Spoken on smart speakers**

    ---

    Alexa Media, Sonos, Google / Nest and HomePod are **Audio (spoken)** devices. They
    receive the alerts you choose for them, as written. They are never sent a question
    with buttons.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Audio devices](ha-setup-and-notifications.md#3-add-a-notification-device)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-account-clock-outline"/></svg></span> **Presence and Do Not Disturb** <span class="fwh-badge">coming</span>

    ---

    Routing by who is home and by each phone's Do Not Disturb, with priorities and
    escalation, is in franklinwh-ha-notify 0.2.0. Its settings in the bridge are coming
    ([#942](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/942)), and
    so is shorter text for speakers
    ([franklinwh-ha-notify#12](https://github.com/david2069/franklinwh-ha-notify/issues/12)).

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Not yet available](ha-setup-and-notifications.md#not-yet-available)

</div>

---

## Away from home

At home, the Companion app reaches Home Assistant directly. Away from home it needs a safe
way in: one of these three. Never forward a port on your router to the bridge or to Home
Assistant. Installing two gives you a backup.
[Your phone, notifications and access from away](phone-and-remote-access.md#3-reaching-it-away-from-home)

<div class="grid cards" markdown>

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-home-account"/></svg></span> **Home Assistant Link (Nabu Casa)**

    ---

    - **Install:** the simplest. Built in to Home Assistant (formerly Home Assistant
      Cloud): sign in, with no app to install and no router changes.
    - **Updates:** it is part of Home Assistant, so it updates with Home Assistant.
    - **Cost:** US$6.50 a month or US$65 a year, with a 31-day free trial. It funds Home
      Assistant's development.
    - **Exposed:** yes. Anyone with your address reaches Home Assistant's login.

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-vpn"/></svg></span> **Tailscale (VPN)**

    ---

    - **Install:** a Tailscale account, the Tailscale app in Home Assistant, and the
      Tailscale app on every phone and computer.
    - **Updates:** the app in Home Assistant, and the Tailscale app on each device.
    - **Cost:** free for personal use, up to 6 users.
    - **Exposed:** no. Only your own devices on your Tailscale network can reach it
      (unless you turn on Funnel).

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-cloud-lock-outline"/></svg></span> **Cloudflare Tunnel**

    ---

    - **Install:** the most set-up. You need your own domain on Cloudflare, the
      cloudflared app in Home Assistant, and Home Assistant's reverse-proxy settings.
    - **Updates:** the cloudflared app in Home Assistant. Cloudflare runs the tunnel.
    - **Cost:** the tunnel is free. You pay for the domain each year.
    - **Exposed:** yes. The whole internet reaches Home Assistant's login at your domain,
      so use multi-factor authentication. Cloudflare Access can add a second login.

</div>

[<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Comparison and install links](phone-and-remote-access.md#comparison)

---

## Entities, set up by MQTT discovery

The aGate arrives in Home Assistant as a device, with no custom integration to install.
Each gateway is its own device.
A separate **FranklinWH Direct Connect Bridge** device holds the bridge's own entities:
its heartbeat, **Bridge problem** and **Bridge Version**, whose attributes say how the
bridge runs ([The bridge's own device](ha-entities.md#the-bridges-own-device)).
[Home Assistant and MQTT](home-assistant.md) · [Home Assistant entities](ha-entities.md)

<div class="grid cards" markdown>

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-gauge"/></svg></span> **Sensors**

    ---

    Power for the grid, solar, battery, home and generator. State of charge, operating
    mode, grid status, and the TOU tariff and dispatch now and next. Smart circuits, V2L,
    and diagnostics such as network links, relays and alarms.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Sensors](ha-entities.md#sensors)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-lightning-bolt-outline"/></svg></span> **Energy dashboard**

    ---

    Six daily kWh counters (solar, grid import and export, battery charged and discharged,
    home) in the form Home Assistant's Energy dashboard needs, and which one goes in which
    slot.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Energy dashboard](ha-energy-dashboard.md)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-form-select"/></svg></span> **Selects**

    ---

    **Operating Mode**: Time-of-Use, Self-Consumption or Emergency Backup.
    **Battery Command**: Force Charge, Force Discharge, Force Standby or Release.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Controls](ha-entities.md#controls)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-toggle-switch-outline"/></svg></span> **Switches and numbers**

    ---

    Smart Circuits 1 to 3 and Go Off-Grid. The TOU and Self-Consumption reserve, through
    the FranklinWH cloud when you are signed in. Command power, duration and target SoC,
    with the Modbus client on.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Controls](ha-entities.md#controls)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-eye-check-outline"/></svg></span> **You choose what is published**

    ---

    Five groups: Core, Power flows, Energy, Diagnostic and Controls. When a source turns
    off (the cloud, the Modbus client), its entities leave Home Assistant instead of
    showing *unavailable*.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Entity groups](home-assistant.md#entity-groups)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-card-text-outline"/></svg></span> **Dashboard card**

    ---

    The bridge builds a card from the entity ids Home Assistant gave them. Copy it, and
    paste it into a dashboard as a **Manual** card.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Dashboard card](ha-dashboard-card.md)

</div>

---

## The MQTT broker

The entities need an MQTT broker that both the bridge and Home Assistant use.
[Setting up the broker](home-assistant.md#setting-up-the-broker)

<div class="grid cards" markdown>

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-home-import-outline"/></svg></span> **The Mosquitto broker app**

    ---

    On the app, the bridge asks the Supervisor for the broker's address and credentials.
    No broker yet? The setup wizard has **Install Mosquitto**: press **Install**, then
    **Start**. The bridge connects on its own, without a restart, and confirms Home
    Assistant's MQTT integration for that broker when Home Assistant has none.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> The setup checks](ha-setup-and-notifications.md#2-check-the-connection)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-server-network"/></svg></span> **Your own broker**

    ---

    Set the host, port, username and password: in the app's configuration, or with
    `MQTT_HOST` and the other `MQTT_*` settings in Docker and pip. Credentials you set are
    never replaced by the Supervisor's. TLS to the broker, with your own certificate
    authority or a client certificate, is one setting away ([MQTT over TLS](home-assistant.md#mqtt-over-tls)).

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Broker settings](home-assistant.md#setting-up-the-broker)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-tune-variant"/></svg></span> **Broker tools**

    ---

    QoS 0, 1 or 2. **Republish** and **Unpublish** for one gateway. **Scan conflicts**
    finds other FranklinWH software (the Modbus Bridge, FWHAI) on the same broker.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> MQTT actions](home-assistant.md#mqtt-actions)

</div>

---

## Your Home Assistant instances

The bridge reads from, and acts in, one Home Assistant or several.
[The Home Assistant tab](home-assistant.md#the-home-assistant-tab)

<div class="grid cards" markdown>

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-home-group"/></svg></span> **One or several**

    ---

    Add each one with its URL and a long-lived token. Mark one as the default, **Test**
    the connection, or disable one and keep it. The app adds its own Home Assistant for
    you. Another instance reaches the phones signed in to it.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Instances](home-assistant.md#instances)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-filter-check-outline"/></svg></span> **Scheduler conditions**

    ---

    Expose the entities you want. They appear in the condition picker as
    `ha:<instance>:<entity_id>`, in one group per instance. An entity that is
    *unavailable* has no value, so a condition on it is false.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Home Assistant entities](scheduler/conditions.md#home-assistant-entities)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-play-circle-outline"/></svg></span> **Scheduler actions**

    ---

    On entry, on exit, or both: turn a switch or light on or off, choose an option, set a
    number, press a button, run a scene or script, or call any service with JSON data.
    Each can have its own guard.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Home Assistant actions](scheduler/actions.md#home-assistant-actions)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-message-text-clock-outline"/></svg></span> **Scheduler messages**

    ---

    Send to notification devices on any instance, with live values filled in. Ask a
    question first, and let the answer decide whether the action runs.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Actionable notifications](ha-setup-and-notifications.md#actionable-notifications)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-cash-multiple"/></svg></span> **Prices and billing**

    ---

    A Home Assistant price entity for buying, and optionally one for selling, feeds the
    Scheduler's `tariff.spot_price` and `tariff.feed_in_price`, and bills a **Dynamic
    (live)** plan. Forecast, descriptor and renewables entities too. **Fill from the same
    integration** knows Amber Electric.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Prices](energy-and-costs.md#prices)

-   <span class="twemoji lg middle"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-chart-bell-curve-cumulative"/></svg></span> **Price events**

    ---

    A spike sensor and a demand-window entity (binary sensor, calendar or switch) feed
    `tariff.price_spike` and `tariff.demand_window_active`. Templates such as **Price
    spike — ask to export** use them.

    [<span class="twemoji"><svg viewBox="0 0 24 24" aria-hidden="true"><use href="#fwh-c-arrow"/></svg></span> Ask templates](ha-setup-and-notifications.md#ask-templates)

</div>
