// Service worker for the installed app (#888). Pip, container and standalone installs only:
// the Home Assistant add-on never serves this file (404), so a browser drops any copy there.
// The bridge is a live view of the aGate, so nothing is served from a cache except the page
// that says the bridge can't be reached: API calls and assets always go to the network, and
// no value is ever shown stale (#615).
const CACHE = 'fwh-dc-__VERSION__';
const OFFLINE = 'static/offline.html';

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.add(new URL(OFFLINE, self.registration.scope))));
  self.skipWaiting();
});

self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k.startsWith('fwh-dc-') && k !== CACHE)
                                    .map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener('fetch', (e) => {
  const r = e.request;
  // Only a page load gets the offline page; api/ calls and everything else go straight to
  // the network, untouched.
  if (r.method !== 'GET' || r.mode !== 'navigate') return;
  e.respondWith(fetch(r).catch(() =>
    caches.match(new URL(OFFLINE, self.registration.scope))));
});
