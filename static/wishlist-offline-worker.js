const CACHE_NAME = 'wishlist-offline-v2';
const OFFLINE_URL = '/static/offline.html';

const ASSETS_TO_CACHE = [
    OFFLINE_URL,
    '/static/images/icons/icon-192x192.png',
    '/static/images/icons/icon-512x512.png'
];

self.addEventListener('install', (event) => {
    event.waitUntil(
        caches.open(CACHE_NAME).then((cache) => {
            return cache.addAll(ASSETS_TO_CACHE.map((url) => new Request(url, { cache: 'reload' })));
        })
    );
});

self.addEventListener('activate', (event) => {
    // Once the offline assets are installed, the open page can use them
    // as well. Later versions still follow normal worker activation timing.
    event.waitUntil(self.clients.claim());
});

self.addEventListener('fetch', (event) => {
    const request = event.request;
    const url = new URL(request.url);
    // Never intercept writes or API requests, and never cache private pages.
    if (request.mode !== 'navigate' || request.method !== 'GET' ||
        url.origin !== self.location.origin || url.pathname.startsWith('/api/')) {
        return;
    }
    event.respondWith(fetch(request).catch(async () => {
        const cache = await caches.open(CACHE_NAME);
        return (await cache.match(OFFLINE_URL)) || Response.error();
    }));
});
