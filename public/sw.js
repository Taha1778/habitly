// Never cache authenticated pages, glucose records, API responses or photos.
const CACHE = 'habitly-public-v2';
const PUBLIC_ASSETS = ['/offline.html', '/icon-192.png', '/icon-512.png'];
self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(PUBLIC_ASSETS)));
  self.skipWaiting();
});
self.addEventListener('activate', event => {
  event.waitUntil(Promise.all([
    caches.keys().then(keys => Promise.all(keys.filter(key => key !== CACHE).map(key => caches.delete(key)))),
    self.clients.claim()
  ]));
});
self.addEventListener('fetch', event => {
  if (event.request.method !== 'GET') return;
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;
  if (event.request.mode === 'navigate') {
    event.respondWith(fetch(event.request).catch(() => caches.match('/offline.html')));
  } else if (PUBLIC_ASSETS.includes(url.pathname)) {
    event.respondWith(caches.match(event.request).then(cached => cached || fetch(event.request)));
  }
});

function notificationUrl(raw) {
  try { const url = new URL(raw || '/', self.location.origin); if (url.origin === self.location.origin && ['https:', 'http:'].includes(url.protocol)) return url.href; } catch (_) {}
  return self.location.origin + '/';
}
self.addEventListener('push', event => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (_) {}
  event.waitUntil(Promise.all([
    self.registration.showNotification(typeof data.title === 'string' ? data.title : 'Habitly', {
      body: typeof data.body === 'string' ? data.body : 'You have a new reminder.',
      icon: '/icon-192.png', badge: '/icon-192.png',
      tag: typeof data.tag === 'string' ? data.tag : 'habitly-' + (data.id || 'reminder'),
      data: { id: data.id, url: notificationUrl(data.url) }
    }),
    self.clients.matchAll({type: 'window', includeUncontrolled: true}).then(clients => {
      for (const client of clients) client.postMessage({type: 'habitly-notification-received'});
    })
  ]));
});
self.addEventListener('notificationclick', event => {
  event.notification.close();
  const data = event.notification.data || {}, url = notificationUrl(data.url);
  event.waitUntil(self.clients.matchAll({type: 'window', includeUncontrolled: true}).then(async clients => {
    for (const client of clients) {
      if (new URL(client.url).origin === self.location.origin && 'focus' in client) {
        await client.focus(); client.postMessage({type: 'habitly-notification-open', id: data.id, url}); return;
      }
    }
    await self.clients.openWindow(url);
  }));
});
