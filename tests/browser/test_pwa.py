import socket
from threading import Event, Thread

import pytest
from playwright.sync_api import Page, expect
from werkzeug.serving import WSGIRequestHandler, make_server
from werkzeug.wrappers import Response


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
    offline_asset_denied = Event()

    def app(environ, start_response):
        if offline_asset_denied.is_set() and environ["PATH_INFO"] == "/static/offline.html":
            return Response("Fixture: public asset refused", status=403)(environ, start_response)
        return browser_app(environ, start_response)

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

    server = make_server("127.0.0.1", 0, app, request_handler=RequestHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", disconnected, offline_asset_denied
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

    live_server, disconnected, offline_asset_denied = disconnectable_server
    offline_asset_denied.set()
    context = browser.new_context(service_workers="allow")
    context.route("https://**/*", lambda route: route.abort())
    try:
        page = context.new_page()
        page.goto(f"{live_server}/login?next=/items")
        page.wait_for_function("async () => (await navigator.serviceWorker.getRegistrations()).length > 0")
        scopes = page.evaluate("async () => (await navigator.serviceWorker.getRegistrations()).map(r => r.scope)")
        assert f"{live_server}/" in scopes, scopes
        page.wait_for_function(
            "() => navigator.serviceWorker.controller?.scriptURL.endsWith('/wishlist-offline-worker.js')",
            timeout=15000,
        )
        # Use the form's keyboard path so the desktop hover sidebar cannot
        # intercept a fixture login click while testing offline navigation.
        name_field = page.get_by_label("Your name")
        name_field.fill("Offline fixture viewer")
        name_field.press("Enter")
        expect(page).to_have_url(f"{live_server}/items")
        expect(page.get_by_text("Private fixture gift", exact=True)).to_be_visible()

        # A denied live fetch must stay denied; it is not an offline signal.
        denied = page.goto(f"{live_server}/static/offline.html", wait_until="domcontentloaded")
        assert denied.status == 403
        expect(page.get_by_text("Fixture: public asset refused")).to_be_visible()
        assert page.evaluate("caches.keys()") == []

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


def test_existing_static_only_worker_cannot_supply_the_new_offline_page(browser, disconnectable_server):
    live_server, disconnected, _ = disconnectable_server
    context = browser.new_context(service_workers="allow")
    context.route("https://**/*", lambda route: route.abort())
    registration_script = f"{live_server}/static/js/sw-register.js"
    context.route(registration_script, lambda route: route.abort())
    try:
        page = context.new_page()
        page.goto(f"{live_server}/login")
        page.evaluate("() => navigator.serviceWorker.register('/static/sw.js').then(registration => registration.scope)")
        page.wait_for_function(
            """async () => (await navigator.serviceWorker.getRegistrations())
                .some(r => r.scope.endsWith('/static/') && r.active?.state === 'activated')""",
            timeout=15000,
        )
        page.evaluate("""async () => {
            const legacy = await caches.open('wishlist-v1');
            await legacy.put('/static/offline.html', new Response('Legacy static worker fixture'));
        }""")
        context.unroute(registration_script)
        page.goto(f"{live_server}/login?activate-root=1")
        page.wait_for_function(
            "() => navigator.serviceWorker.controller?.scriptURL.endsWith('/wishlist-offline-worker.js')",
            timeout=15000,
        )
        disconnected.set()
        page.goto(f"{live_server}/items", wait_until="domcontentloaded")
        expect(page.get_by_role("heading", name="You are offline")).to_be_visible()
        expect(page.get_by_text("Legacy static worker fixture")).to_have_count(0)
    finally:
        context.close()


def test_offline_worker_does_not_serve_the_offline_page_for_api_or_forms(browser, disconnectable_server):
    from playwright.sync_api import Error

    origin, disconnected, _ = disconnectable_server
    context = browser.new_context(service_workers="allow")
    context.route("https://**/*", lambda route: route.abort())
    try:
        page = context.new_page()
        page.goto(f"{origin}/login")
        page.wait_for_function(
            "() => navigator.serviceWorker.controller?.scriptURL.endsWith('/wishlist-offline-worker.js')",
            timeout=15000,
        )
        # The worker must pass through an online API navigation as well.
        api_page = context.new_page()
        response = api_page.goto(f"{origin}/api/v1/me")
        assert response.status == 401
        assert "text/html" not in response.headers["content-type"]

        # An API URL typed into the address bar has navigation mode. It must
        # still fail as an API request, rather than serving a public HTML page.
        disconnected.set()
        with pytest.raises(Error):
            api_page.goto(f"{origin}/api/v1/me", timeout=5000)
        # A programmatic form remains a real browser POST navigation, not a
        # JS fetch, so it reaches the worker's method-filtering path.
        with page.expect_event(
            "requestfailed", lambda request: request.method == "POST" and request.url == f"{origin}/login",
            timeout=5000,
        ) as failed:
            page.evaluate("""() => {
                const form = document.createElement('form');
                form.method = 'POST';
                form.action = '/login';
                document.body.appendChild(form);
                form.submit();
            }""")
        assert failed.value.is_navigation_request()
    finally:
        context.close()


def test_retry_reopens_the_same_filtered_list_after_the_connection_returns(
    browser, browser_app, disconnectable_server,
):
    from models import Item, User, db

    with browser_app.app_context():
        user = User(name="Filtered retry viewer", email="filtered-retry@example.invalid")
        db.session.add(user)
        db.session.flush()
        db.session.add_all([
            Item(description="Holiday puzzle gift", user_id=user.id),
            Item(description="Unrelated fixture gift", user_id=user.id),
        ])
        db.session.commit()
        user_id = user.id

    origin, disconnected, _ = disconnectable_server
    client = browser_app.test_client()
    with client.session_transaction() as session:
        session["_user_id"] = str(user_id)
        session["_fresh"] = True
    context = browser.new_context(service_workers="allow")
    context.add_cookies([{"name": "session", "value": client.get_cookie("session").value, "url": origin}])
    context.route("https://**/*", lambda route: route.abort())
    try:
        page = context.new_page()
        target = f"{origin}/items?q=Holiday%20puzzle"
        page.goto(target)
        expect(page.get_by_text("Holiday puzzle gift", exact=True)).to_be_visible()
        expect(page.get_by_text("Unrelated fixture gift", exact=True)).to_have_count(0)
        page.wait_for_function(
            "() => navigator.serviceWorker.controller?.scriptURL.endsWith('/wishlist-offline-worker.js')",
            timeout=15000,
        )

        disconnected.set()
        page.goto(target, wait_until="domcontentloaded")
        expect(page.get_by_role("heading", name="You are offline")).to_be_visible()
        expect(page.get_by_text("Holiday puzzle gift", exact=True)).to_have_count(0)
        expect(page.get_by_text("Unrelated fixture gift", exact=True)).to_have_count(0)

        disconnected.clear()
        page.get_by_role("link", name="Try again").click()
        expect(page).to_have_url(target)
        expect(page.get_by_role("searchbox", name="Search items by description")).to_have_value("Holiday puzzle")
        expect(page.get_by_text("Holiday puzzle gift", exact=True)).to_be_visible()
        expect(page.get_by_text("Unrelated fixture gift", exact=True)).to_have_count(0)
        assert page.evaluate("caches.keys()") == []
    finally:
        disconnected.clear()
        context.close()
