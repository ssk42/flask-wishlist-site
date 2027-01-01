"""The real root worker can be retired by the previously shipped script."""
import hashlib
from pathlib import Path
from threading import Event

from playwright.sync_api import expect
from werkzeug.wrappers import Response
from whitenoise import WhiteNoise

from app import _worker_cache_headers

ROOT_WORKER = "/wishlist-offline-worker.js"
RETIREMENT_BYTES = (Path(__file__).resolve().parents[1] / "fixtures/wishlist-offline-retirement.js").read_bytes()


def test_rollback_retires_the_old_root_worker_without_wiping_browser_storage(
    browser, browser_app, live_server, monkeypatch, tmp_path,
):
    missing, rollback, stale_worker = Event(), Event(), Event()
    app_wsgi = browser_app.wsgi_app
    retirement_root = tmp_path / "retirement"
    retirement_root.mkdir()
    (retirement_root / "wishlist-offline-worker.js").write_bytes(RETIREMENT_BYTES)
    retirement_app = WhiteNoise(
        app_wsgi, root=str(retirement_root), add_headers_function=_worker_cache_headers,
    )

    def choose_image(environ, start_response):
        path = environ["PATH_INFO"]
        if missing.is_set() and path == ROOT_WORKER:
            return Response("Missing worker", status=404)(environ, start_response)
        if rollback.is_set():
            if path == ROOT_WORKER and not stale_worker.is_set():
                return retirement_app(environ, start_response)
            if path == "/login":
                # The retirement release registers the legacy static-scoped worker,
                # using the same external registrar with the previous data attribute.
                response = Response.from_app(app_wsgi, {**environ, "HTTP_ACCEPT_ENCODING": "identity"})
                body = response.get_data()
                assert b'data-sw-url="/wishlist-offline-worker.js"' in body
                response.set_data(body.replace(
                    b'data-sw-url="/wishlist-offline-worker.js"', b'data-sw-url="/static/sw.js"'
                ))
                return response(environ, start_response)
        return app_wsgi(environ, start_response)

    monkeypatch.setattr(browser_app, "wsgi_app", choose_image)
    context = browser.new_context(service_workers="allow")
    context.route("https://**/*", lambda route: route.abort())
    try:
        page = context.new_page()
        page.goto(live_server + "/login")
        expect(page.get_by_label("Your name")).to_be_visible()
        page.evaluate("localStorage.setItem('wishlist-test-preference', 'keep')")
        root_url = live_server + ROOT_WORKER
        page.wait_for_function(
            "(script) => navigator.serviceWorker.controller?.scriptURL === script",
            arg=root_url, timeout=15000,
        )

        another = context.new_page()
        another.goto(live_server + "/login")
        another.wait_for_function(
            "(script) => navigator.serviceWorker.controller?.scriptURL === script",
            arg=root_url, timeout=15000,
        )
        await_legacy = """async () => (await navigator.serviceWorker.getRegistrations())
            .some(r => r.scope === location.origin + '/static/' && r.active?.state === 'activated')"""
        page.evaluate("() => navigator.serviceWorker.register('/static/sw.js')")
        page.wait_for_function(await_legacy, timeout=15000)
        page.evaluate("""async () => {
            const cache = await caches.open('wishlist-retirement-fixture');
            await cache.put('/retirement-fixture', new Response('keep'));
        }""")

        missing.set()
        assert not page.evaluate("""async () => {
            try {
                await (await navigator.serviceWorker.getRegistration('/')).update();
                return true;
            } catch { return false; }
        }""")
        assert page.evaluate("navigator.serviceWorker.controller?.scriptURL") == root_url
        missing.clear()

        # Rolling back the page shell does not retire a cached active worker.
        active_response = page.request.get(root_url)
        active_bytes = active_response.body()
        active_etag = active_response.headers["etag"]
        assert active_bytes and active_bytes != RETIREMENT_BYTES
        stale_worker.set()
        rollback.set()
        stale_response = page.request.get(root_url)
        assert stale_response.ok
        assert stale_response.body() == active_bytes
        page.evaluate("async () => (await navigator.serviceWorker.getRegistration('/')).update()")
        assert page.evaluate("navigator.serviceWorker.controller?.scriptURL") == root_url
        assert page.evaluate("async () => Boolean((await navigator.serviceWorker.getRegistration('/'))?.active)")
        stale_worker.clear()

        retirement = page.request.get(root_url)
        assert retirement.ok
        assert "javascript" in retirement.headers["content-type"]
        assert retirement.body() == RETIREMENT_BYTES
        assert "registration.unregister()" in retirement.text()
        assert "no-store" in retirement.headers["cache-control"]
        assert retirement.headers["cdn-cache-control"] == "no-store"
        retirement_tag = 'W/"sha256-' + hashlib.sha256(RETIREMENT_BYTES).hexdigest() + '"'
        assert retirement.headers["etag"] == retirement_tag != active_etag
        old_validator = page.request.get(root_url, headers={"If-None-Match": active_etag})
        assert old_validator.status == 200 and old_validator.body() == RETIREMENT_BYTES
        new_validator = page.request.get(root_url, headers={"If-None-Match": retirement_tag})
        assert new_validator.status == 304 and not new_validator.body()
        assert "no-store" in new_validator.headers["cache-control"]
        page.evaluate("async () => (await navigator.serviceWorker.getRegistration('/')).update()")
        page.wait_for_function(
            """async () => !(await navigator.serviceWorker.getRegistrations())
                .some(registration => registration.scope === location.origin + '/')""",
            timeout=15000,
        )
        # Leave both formerly controlled tabs open while a fresh page loads
        # from the rolled-back shell; it must not re-register the root.
        fresh = context.new_page()
        fresh.goto(live_server + "/login")
        expect(fresh.get_by_label("Your name")).to_be_visible()
        expect(fresh.locator("script[data-sw-url]")).to_have_attribute("data-sw-url", "/static/sw.js")
        fresh.wait_for_function(await_legacy, timeout=15000)
        assert fresh.evaluate("""async () => !(await navigator.serviceWorker.getRegistrations())
            .some(registration => registration.scope === location.origin + '/')""")
        assert fresh.evaluate("""async () => {
            const cache = await caches.open('wishlist-retirement-fixture');
            return (await cache.match('/retirement-fixture')).text();
        }""") == "keep"
        # Chromium may continue assigning the retiring controller while other
        # tabs still use it. Discard all old clients before checking the next one.
        page.close()
        another.close()
        fresh.close()
        page = context.new_page()
        page.goto(live_server + "/login")
        expect(page.get_by_label("Your name")).to_be_visible()
        assert page.evaluate("navigator.serviceWorker.controller === null")
        assert page.evaluate("localStorage.getItem('wishlist-test-preference')") == "keep"
        page.wait_for_function(await_legacy, timeout=15000)
    finally:
        context.close()
