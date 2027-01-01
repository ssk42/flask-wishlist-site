"""Quick View claim actions work on both pages with the production CSP."""

from threading import Event, Thread
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect
from werkzeug.serving import make_server
from werkzeug.wrappers import Response

from config import ProductionConfig


@pytest.fixture
def csp_wishlist_server(live_server, browser_app):
    failing_posts = set()
    held_posts = {}

    def hold_post(path):
        received, release = Event(), Event()
        held_posts[path] = received, release
        return received, release

    def with_production_csp(environ, start_response):
        def start(status, headers, exc_info=None):
            headers = [(key, value) for key, value in headers if key.lower() != "content-security-policy"]
            headers.append(("Content-Security-Policy", ProductionConfig.SECURITY_HEADERS["Content-Security-Policy"]))
            return start_response(status, headers, exc_info)

        if environ["REQUEST_METHOD"] == "POST":
            path = environ["PATH_INFO"]
            if path in held_posts:
                received, release = held_posts[path]
                received.set()
                if not release.wait(timeout=15):
                    return Response("Test request gate timed out", status=504)(environ, start)
            if path in failing_posts:
                return Response("Test service unavailable", status=503)(environ, start)
        return browser_app(environ, start)

    server = make_server("127.0.0.1", 0, with_production_csp, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield SimpleNamespace(origin=f"http://127.0.0.1:{server.server_port}", failing_posts=failing_posts, hold_post=hold_post)
    finally:
        for _, release in held_posts.values():
            release.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


# @spec GIV-CLM-032: a reachable first-party origin must work without third-party assets.
@pytest.mark.parametrize("block_external", [False, True], ids=["normal", "first-party-only"])
@pytest.mark.parametrize(("path", "prefix"), [("/", "dashboard-item"), ("/items", "item-card")])
@pytest.mark.parametrize(
    ("action", "server_failure"),
    [("claim", False), ("unclaim", False), ("claim", True)],
)
def test_quick_view_action_updates_the_current_card_and_closes(
    page, csp_wishlist_server, browser_app, path, prefix, action, server_failure, block_external
):
    from models import Item, User, db

    with browser_app.app_context():
        owner = User(name="CSP gift owner", email="csp-owner@example.invalid")
        viewer = User(name="CSP gift viewer", email="csp-viewer@example.invalid")
        db.session.add_all([owner, viewer])
        db.session.flush()
        item = Item(description="CSP fixture gift", price=30, user_id=owner.id)
        if action == "unclaim":
            item.status = "Claimed"
            item.last_updated_by_id = viewer.id
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    origin = csp_wishlist_server.origin
    if block_external:
        page.route(
            lambda url: urlsplit(url).scheme in ("http", "https")
            and urlsplit(url).netloc != urlsplit(origin).netloc,
            lambda route: route.abort(),
        )
    page.goto(f"{origin}/login?next={path}")
    name = page.get_by_label("Your name")
    name.fill("CSP gift viewer")
    name.press("Enter")
    expect(page).to_have_url(origin + path)

    card = page.locator(f"#{prefix}-{item_id}")
    card.get_by_title("Quick View").click()
    dialog = page.locator("#quickViewModal")
    button = dialog.get_by_text(f"{action.capitalize()} This Item", exact=True)
    expect(button).to_be_visible()
    if server_failure:
        csp_wishlist_server.failing_posts.add(f"/{action}_item/{item_id}")
    with page.expect_response(
        lambda response: urlsplit(response.url).path == f"/{action}_item/{item_id}"
        and response.request.method == "POST",
        timeout=6000,
    ) as result:
        button.click()
    if server_failure:
        assert result.value.status == 503
        expect(dialog.get_by_role("alert")).to_contain_text("Couldn't confirm the update")
        expect(card.get_by_text("Claim", exact=True)).to_be_visible()
        expect(page).to_have_url(origin + path)
        with browser_app.app_context():
            assert db.session.get(Item, item_id).status == "Available"
        return

    assert result.value.ok
    assert result.value.header_value("X-Wishlist-Quick-View-Result") == "updated"

    expect(dialog).not_to_be_visible()
    opposite = "Unclaim" if action == "claim" else "Claim"
    expect(card.get_by_text(opposite, exact=True)).to_be_visible()
    expect(card.get_by_title("Quick View")).to_be_focused()
    expect(page).to_have_url(origin + path)
    with browser_app.app_context():
        assert db.session.get(Item, item_id).status == ("Claimed" if action == "claim" else "Available")


@pytest.mark.parametrize(("path", "prefix"), [("/", "dashboard-item"), ("/items", "item-card")])
def test_quick_view_explains_a_gift_that_someone_else_just_claimed(page, csp_wishlist_server, browser_app, path, prefix):
    from models import Item, User, db

    with browser_app.app_context():
        owner = User(name="Conflict owner", email="conflict-owner@example.invalid")
        viewer = User(name="Conflict viewer", email="conflict-viewer@example.invalid")
        other = User(name="Other giver", email="conflict-other@example.invalid")
        db.session.add_all([owner, viewer, other])
        db.session.flush()
        gift = Item(description="Gift claimed during review", price=30, user_id=owner.id)
        db.session.add(gift)
        db.session.commit()
        gift_id, other_id = gift.id, other.id

    url = csp_wishlist_server.origin
    page.goto(f"{url}/login?next={path}")
    name = page.get_by_label("Your name")
    name.fill("Conflict viewer")
    name.press("Enter")
    expect(page).to_have_url(url + path)
    card = page.locator(f"#{prefix}-{gift_id}")
    card.get_by_title("Quick View").click()
    dialog = page.locator("#quickViewModal")
    claim = dialog.get_by_text("Claim This Item", exact=True)
    expect(claim).to_be_visible()

    with browser_app.app_context():
        gift = db.session.get(Item, gift_id)
        gift.status = "Claimed"
        gift.last_updated_by_id = other_id
        db.session.commit()

    claim.click()
    expect(dialog.get_by_role("alert")).to_contain_text("This item is no longer available to claim.")
    expect(page).to_have_url(url + path)
    expect(card).to_have_count(1)
    with browser_app.app_context():
        gift = db.session.get(Item, gift_id)
        assert gift.status == "Claimed"
        assert gift.last_updated_by_id == other_id


# @spec GIV-CLM-031
@pytest.mark.parametrize(("path", "prefix"), [("/", "dashboard-item"), ("/items", "item-card")])
def test_quick_claim_closes_after_the_opening_animation(page, csp_wishlist_server, browser_app, path, prefix):
    from models import Item, User, db

    with browser_app.app_context():
        owner = User(name="Transition owner", email="transition-owner@example.invalid")
        viewer = User(name="Transition viewer", email="transition-viewer@example.invalid")
        db.session.add_all([owner, viewer])
        db.session.flush()
        gift = Item(description="Gift with a quick response", price=30, user_id=owner.id)
        db.session.add(gift)
        db.session.commit()
        gift_id = gift.id

    origin = csp_wishlist_server.origin
    page.goto(f"{origin}/login?next={path}")
    name = page.get_by_label("Your name")
    name.fill("Transition viewer")
    name.press("Enter")
    expect(page).to_have_url(origin + path)
    dialog = page.locator("#quickViewModal")
    page.add_style_tag(content="#quickViewModal.fade .modal-dialog { transition-duration: 2s !important; }")
    dialog.evaluate("""modal => {
        let modalShown = false;
        modal.addEventListener("shown.bs.modal", () => {
            modalShown = true;
        }, {once: true});
        document.addEventListener("htmx:afterRequest", event => {
            if (event.detail.elt?.hasAttribute("data-quick-view-action")) {
                modal.dataset.fixtureCompletedWhileOpening = String(!modalShown);
            }
        });
    }""")
    card = page.locator(f"#{prefix}-{gift_id}")
    trigger = card.get_by_title("Quick View")
    trigger.click()
    button = dialog.get_by_role("button", name="Claim This Item")
    expect(button).to_be_visible()
    with page.expect_response(
        lambda response: urlsplit(response.url).path == f"/claim_item/{gift_id}"
        and response.request.method == "POST",
    ) as result:
        button.press("Enter")
    assert result.value.ok
    # Poll a fixture marker without evaluating strings under the production CSP.
    expect(dialog).to_have_attribute("data-fixture-completed-while-opening", "true")
    expect(card.get_by_text("Unclaim", exact=True)).to_be_visible()
    expect(dialog).not_to_be_visible(timeout=6000)
    expect(trigger).to_be_focused()


# @spec GIV-CLM-027
@pytest.mark.parametrize(("path", "prefix"), [("/", "dashboard-item"), ("/items", "item-card")])
@pytest.mark.parametrize("first_succeeds", [True, False], ids=["updated", "failed"])
def test_late_quick_view_action_does_not_take_over_the_new_gift(
    page, csp_wishlist_server, browser_app, path, prefix, first_succeeds
):
    from models import Item, User, db

    with browser_app.app_context():
        owner = User(name="Overlap owner", email="overlap-owner@example.invalid")
        viewer = User(name="Overlap viewer", email="overlap-viewer@example.invalid")
        db.session.add_all([owner, viewer])
        db.session.flush()
        earlier = Item(description="Earlier gift fixture", user_id=owner.id, price=30)
        later = Item(description="Newer gift fixture", user_id=owner.id, price=20)
        db.session.add_all([earlier, later])
        db.session.commit()
        earlier_id, later_id = earlier.id, later.id
    origin = csp_wishlist_server.origin
    page.goto(f"{origin}/login?next={path}")
    name = page.get_by_label("Your name")
    name.fill("Overlap viewer")
    name.press("Enter")
    expect(page).to_have_url(origin + path)

    earlier_card = page.locator(f"#{prefix}-{earlier_id}")
    later_card = page.locator(f"#{prefix}-{later_id}")
    dialog = page.locator("#quickViewModal")
    submitted = f"{origin}/claim_item/{earlier_id}"
    if not first_succeeds:
        csp_wishlist_server.failing_posts.add(f"/claim_item/{earlier_id}")
    # Pause the real server request, not Playwright routing: a controlling
    # service worker can bypass page.route on WebKit even for pass-through POSTs.
    post_arrived, release_post = csp_wishlist_server.hold_post(f"/claim_item/{earlier_id}")
    # A matching URL can be observed before the dashboard HTML is parsed.
    dialog.evaluate("""modal => {
        let shown = 0;
        modal.addEventListener("shown.bs.modal", () => {
            modal.dataset.fixtureShownCount = String(++shown);
        });
    }""")
    earlier_card.get_by_title("Quick View").click()
    earlier_claim = dialog.get_by_role("button", name="Claim This Item")
    expect(earlier_claim).to_be_visible()
    expect(dialog).to_have_attribute("data-fixture-shown-count", "1")
    earlier_claim.evaluate("""button => {
        const modal = document.getElementById("quickViewModal");
        button.addEventListener("htmx:afterRequest", () => {
            modal.dataset.fixtureEarlierRequestFinished = "true";
        }, {once: true});
    }""")
    with page.expect_request(lambda request: request.url.startswith(submitted) and request.method == "POST"):
        earlier_claim.click()
    assert post_arrived.wait(timeout=5), "the real POST did not reach the server gate"
    dialog.get_by_role("button", name="Close", exact=True).first.click()
    expect(dialog).not_to_be_visible()
    later_card.get_by_title("Quick View").click()
    expect(dialog.get_by_role("heading", name="Newer gift fixture")).to_be_visible()
    expect(dialog).to_have_attribute("data-fixture-shown-count", "2")
    later_claim = dialog.get_by_role("button", name="Claim This Item")
    later_claim.focus()
    expect(later_claim).to_be_focused()

    with page.expect_response(
        lambda response: response.url.startswith(submitted) and response.request.method == "POST"
    ) as completed:
        release_post.set()
    assert completed.value.status == (200 if first_succeeds else 503)
    assert completed.value.finished() is None
    expect(dialog).to_have_attribute("data-fixture-earlier-request-finished", "true")
    expect(earlier_card.get_by_text("Unclaim" if first_succeeds else "Claim", exact=True)).to_be_visible()
    expect(later_card.get_by_text("Claim", exact=True)).to_be_visible()
    expect(dialog.get_by_role("heading", name="Newer gift fixture")).to_be_visible()
    expect(dialog.get_by_role("alert")).to_have_count(0)
    expect(later_claim).to_be_focused()
    expect(page).to_have_url(origin + path)
    with browser_app.app_context():
        assert db.session.get(Item, earlier_id).status == ("Claimed" if first_succeeds else "Available")
        assert db.session.get(Item, later_id).status == "Available"


# @spec GIV-CLM-032
@pytest.mark.parametrize('width', [390, 1280], ids=['phone', 'desktop'])
def test_first_party_icon_font_is_actually_loaded_without_external_hosts(page, csp_wishlist_server, width):
    origin = csp_wishlist_server.origin
    page.set_viewport_size({'width': width, 'height': 844})
    page.route(
        lambda url: urlsplit(url).scheme in ('http', 'https') and urlsplit(url).netloc != urlsplit(origin).netloc,
        lambda route: route.abort(),
    )
    # The visible login smile has a private-use glyph from the bundled icon font.
    # Waiting for the actual font response prevents a false pass from fallback text.
    def icon_response(response):
        path = urlsplit(response.url).path
        return path.startswith('/static/vendor/bootstrap-icons/1.11.3/font/fonts/') and path.endswith(('.woff', '.woff2'))

    with page.expect_response(icon_response, timeout=10000) as received:
        page.goto(origin + '/login')
        faces = page.locator('.bi-emoji-smile').evaluate('''async icon => {
            const pseudo = getComputedStyle(icon, '::before');
            const glyph = pseudo.content.slice(1, -1);
            const faces = await document.fonts.load('16px bootstrap-icons', glyph);
            return faces.map(face => ({family: face.family, status: face.status}));
        }''')
    response = received.value
    suffix = urlsplit(response.url).path.rsplit('.', 1)[-1]
    assert response.ok
    assert response.header_value('content-type') == 'font/' + suffix
    assert faces and all(face['status'] == 'loaded' and face['family'].strip('"\'') == 'bootstrap-icons' for face in faces)
