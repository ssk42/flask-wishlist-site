"""Exercise the real gift flow while the installed app's root worker controls it."""
from threading import Event

import pytest
from playwright.sync_api import expect

GIFT_URL = "https://example.invalid/gift-with-delayed-metadata"
IMAGE_URL = "https://example.invalid/metadata-gift.png"


@pytest.mark.parametrize("form_kind", ["add", "edit"])
@pytest.mark.parametrize("response_first", [False, True], ids=["save-while-pending", "save-after-response"])
def test_installed_wishlist_preserves_the_typed_gift_draft(
    browser, browser_app, live_server, monkeypatch, form_kind, response_first,
):
    from models import Item, User, db
    from services import price_service

    started, release = Event(), Event()
    received = []

    def delayed_metadata(url):
        received.append(url)
        started.set()
        if not release.wait(20):
            raise RuntimeError("Browser fixture failed to release the metadata response")
        return {"title": "Metadata title", "price": 49.99, "image_url": IMAGE_URL, "category": "Metadata category"}

    # Replace external fetching only. The app still handles the real browser
    # request, session, CSRF checks and form submission on the local HTTP server.
    monkeypatch.setattr(price_service, "fetch_metadata", delayed_metadata)
    with browser_app.app_context():
        owner = User(name="Installed app editor", email="installed-editor@example.invalid")
        db.session.add(owner)
        db.session.flush()
        existing = Item(description="Original fixture gift", user_id=owner.id)
        db.session.add(existing)
        db.session.commit()
        owner_id, existing_id = owner.id, existing.id

    client = browser_app.test_client()
    with client.session_transaction() as session:
        session["_user_id"] = str(owner_id)
        session["_fresh"] = True

    context = browser.new_context(service_workers="allow", viewport={"width": 390, "height": 844})
    context.add_cookies([{"name": "session", "value": client.get_cookie("session").value, "url": live_server}])
    context.route("https://**/*", lambda route: route.abort())
    try:
        page = context.new_page()
        path = "/submit_item" if form_kind == "add" else f"/edit_item/{existing_id}"
        page.goto(live_server + path)
        page.wait_for_function(
            "() => navigator.serviceWorker.controller?.scriptURL.endsWith('/wishlist-offline-worker.js')",
            timeout=15000,
        )
        page.locator("#link").fill(GIFT_URL)
        autofill = page.locator("#autofill-btn")
        autofill.click()
        assert started.wait(10), "The real HTTP endpoint never received the browser request"
        assert received == [GIFT_URL]
        expect(autofill).to_be_disabled()

        description = "Typed draft in the installed app"
        page.locator("#description").fill(description)
        page.locator("#price").fill("19.75")
        page.locator("#category").fill("My installed-app category")
        if response_first:
            with page.expect_response(lambda response: response.url == live_server + "/api/fetch-metadata") as meta:
                release.set()
            assert meta.value.ok
            expect(autofill).to_be_enabled()
            expect(page.locator("#image_url")).to_have_value(IMAGE_URL)

        notice = "Item added to your wishlist" if form_kind == "add" else "Item updated successfully"
        page.locator("form[data-item-form] button[type=submit]").click()
        expect(page.get_by_role("alert").filter(has_text=notice)).to_be_visible()
        release.set()
        assert page.evaluate("caches.keys()") == []
        with browser_app.app_context():
            gift = Item.query.filter_by(user_id=owner_id, description=description).one()
            assert (gift.price, gift.category, gift.link) == (19.75, "My installed-app category", GIFT_URL)
            assert (gift.image_url or "") == (IMAGE_URL if response_first else "")
            assert (gift.id == existing_id) == (form_kind == "edit")
    finally:
        release.set()
        context.close()
