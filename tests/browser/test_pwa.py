import socket
from threading import Event, Thread

import pytest
from playwright.sync_api import Page, expect
from werkzeug.serving import WSGIRequestHandler, make_server


def test_manifest_reachable(page: Page, live_server):
    response = page.request.get(f"{live_server}/static/manifest.json")
    expect(response).to_be_ok()
    data = response.json()
    assert data["name"] == "Family Wishlist"
    assert len(data["icons"]) >= 2


@pytest.fixture
def disconnectable_server(browser_app):
    """Drop the network connection without WebKit's browser-emulation error."""
    disconnected = Event()

    class RequestHandler(WSGIRequestHandler):
        def handle_one_request(self):
            if disconnected.is_set():
                self.close_connection = True
                try:
                    self.connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                return None
            return super().handle_one_request()

    server = make_server("127.0.0.1", 0, browser_app, request_handler=RequestHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", disconnected
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_offline_navigation_serves_public_fallback_not_cached_wishlist(browser, browser_app, disconnectable_server):
    from models import Item, User, db

    with browser_app.app_context():
        user = User(name="Offline fixture viewer", email="offline@example.invalid")
        db.session.add(user)
        db.session.flush()
        db.session.add(Item(description="Private fixture gift", user_id=user.id))
        db.session.commit()

    live_server, disconnected = disconnectable_server
    context = browser.new_context(service_workers="allow")
    context.route("https://**/*", lambda route: route.abort())
    try:
        page = context.new_page()
        page.goto(f"{live_server}/login")
        page.wait_for_function("async () => (await navigator.serviceWorker.getRegistrations()).length > 0")
        scopes = page.evaluate("async () => (await navigator.serviceWorker.getRegistrations()).map(r => r.scope)")
        assert f"{live_server}/" in scopes, scopes
        page.wait_for_function(
            "async () => (await navigator.serviceWorker.getRegistration())?.active?.state === 'activated'",
            timeout=15000,
        )
        page.goto(f"{live_server}/login?pwa-activated=1")
        page.wait_for_function("() => Boolean(navigator.serviceWorker.controller)", timeout=15000)
        page.get_by_label("Your name").fill("Offline fixture viewer")
        page.get_by_role("button", name="Log in").click()
        page.goto(f"{live_server}/items")
        expect(page.get_by_text("Private fixture gift", exact=True)).to_be_visible()

        cache_paths = page.evaluate("""async () => {
            const names = await caches.keys();
            const keys = await Promise.all(names.map(async name => (await caches.open(name)).keys()));
            return keys.flat().map(request => new URL(request.url).pathname);
        }""")
        assert sorted(cache_paths) == [
            "/static/images/icons/icon-192x192.png",
            "/static/images/icons/icon-512x512.png",
            "/static/offline.html",
        ]

        disconnected.set()
        page.goto(f"{live_server}/items", wait_until="domcontentloaded")
        expect(page.get_by_role("heading", name="You are offline")).to_be_visible()
        expect(page.get_by_role("link", name="Try again")).to_have_attribute("href", "")
        expect(page.get_by_text("Private fixture gift", exact=True)).to_have_count(0)

        disconnected.clear()
        page.get_by_role("link", name="Try again").click()
        expect(page).to_have_url(f"{live_server}/items")
        expect(page.get_by_text("Private fixture gift", exact=True)).to_be_visible()
    finally:
        context.close()
