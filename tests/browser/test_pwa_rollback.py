"""A previously installed root worker must be retireable by the rollback image."""
from threading import Event

from playwright.sync_api import expect
from werkzeug.wrappers import Response

ROOT_WORKER = "/wishlist-offline-worker.js"
ACTIVE_WORKER = """
self.addEventListener('install', event => event.waitUntil(self.skipWaiting()));
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
"""


def test_rollback_retires_the_old_root_worker_without_wiping_browser_storage(
    browser, browser_app, live_server, monkeypatch,
):
    """Serve an active version first, then let the real app serve retirement bytes."""
    retiring = Event()
    app_wsgi = browser_app.wsgi_app
    controller_script = f"{live_server}{ROOT_WORKER}"

    def choose_image(environ, start_response):
        if not retiring.is_set() and environ["PATH_INFO"] == ROOT_WORKER:
            return Response(ACTIVE_WORKER, mimetype="application/javascript")(environ, start_response)
        return app_wsgi(environ, start_response)

    monkeypatch.setattr(browser_app, "wsgi_app", choose_image)
    context = browser.new_context(service_workers="allow")
    context.route("https://**/*", lambda route: route.abort())
    try:
        page = context.new_page()
        page.goto(live_server + "/login")
        expect(page.get_by_label("Your name")).to_be_visible()
        page.evaluate("localStorage.setItem('wishlist-test-preference', 'keep')")
        page.evaluate("(script) => navigator.serviceWorker.register(script, {updateViaCache: 'none'})", ROOT_WORKER)
        page.wait_for_function(
            "(script) => navigator.serviceWorker.controller?.scriptURL === script",
            arg=controller_script, timeout=15000,
        )
        retiring.set()
        retirement = page.request.get(controller_script)
        assert retirement.ok
        assert "javascript" in retirement.headers["content-type"]
        assert "registration.unregister()" in retirement.text()
        assert "no-store" in retirement.headers["cache-control"]
        assert retirement.headers["cdn-cache-control"] == "no-store"
        assert retirement.headers["etag"].startswith('W/"sha256-')
        page.evaluate("async () => (await navigator.serviceWorker.getRegistration('/')).update()")
        page.wait_for_function(
            """async () => !(await navigator.serviceWorker.getRegistrations())
                .some(registration => registration.scope === location.origin + '/')""",
            timeout=15000,
        )
        # A controlled document can retain a controller until it is unloaded.
        page.close()
        page = context.new_page()
        page.goto(live_server + "/login")
        expect(page.get_by_label("Your name")).to_be_visible()
        assert page.evaluate("navigator.serviceWorker.controller === null")
        assert page.evaluate("localStorage.getItem('wishlist-test-preference')") == "keep"
    finally:
        context.close()
