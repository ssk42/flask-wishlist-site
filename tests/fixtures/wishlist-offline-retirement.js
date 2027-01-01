// Dormant rollback worker. The current app does not register this URL.
// If a later release enabled a root worker here, serving this same URL
// again retires it without clearing sign-in, preferences, or other workers.
self.addEventListener('install', (event) => {
    event.waitUntil(self.skipWaiting());
});

self.addEventListener('activate', (event) => {
    event.waitUntil(self.registration.unregister());
});
