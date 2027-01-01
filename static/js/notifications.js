// Notification mark-read: submit the session's CSRF token with a beacon.
// If the browser rejects the beacon, give the keepalive POST a bounded chance
// to finish before ordinary navigation (WebKit may cancel an unloading fetch).
// @spec GIV-SEC-006, GIV-CLM-021
document.querySelectorAll('[data-mark-read-url]').forEach(function (el) {
    el.addEventListener('click', function (event) {
        const markReadUrl = el.dataset.markReadUrl;
        const token = document.querySelector('meta[name="csrf-token"]')?.content;
        if (!token) return;
        const body = new FormData();
        body.append('csrf_token', token);
        try {
            if (navigator.sendBeacon && navigator.sendBeacon(markReadUrl, body)) return;
        } catch (_) { /* fall back to a keepalive POST */ }
        const receipt = fetch(markReadUrl, {
            method: 'POST', keepalive: true,
            headers: { 'X-CSRFToken': token, 'X-Requested-With': 'XMLHttpRequest' }
        }).catch(function () { /* navigation must still proceed */ });
        // Modified clicks keep their normal new-tab/window behavior.
        if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        let navigated = false;
        const navigate = function () {
            if (navigated) return;
            navigated = true;
            window.location.assign(el.href);
        };
        const timeout = setTimeout(navigate, 1500);
        receipt.finally(function () { clearTimeout(timeout); navigate(); });
    });
});
