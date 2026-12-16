// Keep the public fallback in the worker itself: a blocked or unavailable
// HTML asset must not prevent installation, and no cache storage is needed.
const OFFLINE_HTML = `<!doctype html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Offline | Family Wishlist</title>
    <style>
        body { margin: 0; min-height: 100vh; display: grid; place-items: center;
               font: 1rem system-ui, sans-serif; color: #212529; background: #f8f9fa; }
        main { text-align: center; padding: 1.5rem; }
        h1 { font-size: 1.5rem; }
        a { display: inline-block; padding: .6rem 1rem; border-radius: .4rem;
            color: #fff; background: #0b5ed7; }
        a:focus-visible { outline: 2px solid currentColor; outline-offset: -4px; }
    </style>
</head>
<body>
    <main>
        <h1>You are offline</h1>
        <p>Check your connection, then try again.</p>
        <a href="">Try again</a>
    </main>
</body>
</html>`;

self.addEventListener('activate', (event) => {
    // Later versions still follow normal worker activation timing.
    event.waitUntil(self.clients.claim());
});

self.addEventListener('fetch', (event) => {
    const request = event.request;
    const url = new URL(request.url);
    // Never intercept writes or API requests, and never cache private pages.
    if (request.mode !== 'navigate' || request.method !== 'GET' ||
        url.origin !== self.location.origin || url.pathname === '/api' || url.pathname.startsWith('/api/')) {
        return;
    }
    // A live HTTP error remains an error. Only a network failure falls back.
    event.respondWith(fetch(request).catch(() => new Response(OFFLINE_HTML, {
        headers: {
            'Content-Type': 'text/html; charset=utf-8',
            'Cache-Control': 'no-store',
            'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'",
        },
    })));
});
