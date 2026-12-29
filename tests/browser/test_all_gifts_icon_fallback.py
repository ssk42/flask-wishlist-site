"""All Gifts controls remain discoverable when the icon font is unavailable."""
from urllib.parse import parse_qs, urlencode, urlparse

import pytest
from playwright.sync_api import expect


# @spec VW-RSP-010
@pytest.mark.parametrize("width", [390, 1280], ids=["phone", "desktop"])
def test_all_gifts_controls_work_without_the_icon_stylesheet(browser, live_server, browser_app, monkeypatch, width):
    from models import Item, User, db
    from services import price_service

    product_url = "https://example.invalid/cabin-gift"
    lookups = []

    def fake_fetch_price(url):
        lookups.append(url)
        return 21.50

    monkeypatch.setattr(price_service, "fetch_price", fake_fetch_price)
    with browser_app.app_context():
        owner = User(name="Gift owner fixture", email="owner-icons@example.invalid")
        viewer = User(name="Gift viewer fixture", email="viewer-icons@example.invalid")
        db.session.add_all([owner, viewer])
        db.session.flush()
        gift = Item(description="Gift with reliable shortcuts", user_id=owner.id, link=product_url, price=14)
        db.session.add(gift)
        db.session.commit()
        viewer_id, gift_id = viewer.id, gift.id

    client = browser_app.test_client()
    with client.session_transaction() as session:
        session["_user_id"] = str(viewer_id)
        session["_fresh"] = True

    context = browser.new_context(
        viewport={"width": width, "height": 844}, has_touch=width < 500, service_workers="block",
    )
    context.add_cookies([{"name": "session", "value": client.get_cookie("session").value, "url": live_server}])
    context.route("**/static/vendor/bootstrap-icons/**", lambda route: route.abort())
    context.route(product_url, lambda route: route.fulfill(body="<title>Gift store fixture</title>", content_type="text/html"))
    try:
        page = context.new_page()
        filters = {
            "status_filter": "Available", "q": "reliable shortcuts",
            "sort_by": "price", "sort_order": "desc",
        }
        page.goto(live_server + "/items?" + urlencode(filters))
        card = page.locator(f"#item-card-{gift_id}")
        quick_view = card.get_by_role("button", name="Quick View", exact=True)
        visit_link = card.get_by_role("link", name="Visit Link", exact=True)
        refresh_price = card.get_by_role("button", name="Refresh Price", exact=True)
        for control in (quick_view, visit_link, refresh_price):
            expect(control).to_be_visible()
            size = control.bounding_box()
            assert size and size["width"] >= 14 and size["height"] >= 14

        quick_view.click()
        dialog = page.get_by_role("dialog")
        expect(dialog.get_by_role("heading", name="Gift with reliable shortcuts")).to_be_visible()
        dialog.get_by_role("button", name="Close", exact=True).click()
        expect(dialog).to_have_count(0)

        with page.expect_popup() as opened:
            visit_link.click()
        popup = opened.value
        expect(popup).to_have_title("Gift store fixture")
        popup.close()

        # The separate stretched card link remains labelled and scoped.
        expect(card.get_by_role("link", name="Visit link for Gift with reliable shortcuts", exact=True)).to_have_count(1)
        expect(refresh_price).to_have_attribute("type", "submit")

        # A real CSRF-protected form request must win over the stretched link
        # and come back to exactly the same filtered list. Stub only the store.
        endpoint = f"{live_server}/item/{gift_id}/refresh-price"
        with page.expect_response(lambda response: response.url == endpoint) as submitted:
            if width < 500:
                refresh_price.tap()
            else:
                refresh_price.press("Enter")
        assert submitted.value.request.method == "POST"
        assert submitted.value.status == 302
        expect(card.get_by_text("$21.50", exact=True)).to_be_visible()
        assert lookups == [product_url]
        assert parse_qs(urlparse(page.url).query) == {key: [value] for key, value in filters.items()}
        assert len(context.pages) == 1
    finally:
        context.close()


# @spec VW-RSP-010
def test_floating_add_shortcut_has_the_action_as_its_accessible_name(page, live_server, browser_app):
    from models import User, db

    with browser_app.app_context():
        db.session.add(User(name="Add shortcut tester", email="add-shortcut@example.invalid"))
        db.session.commit()

    page.goto(live_server + "/login")
    name = page.get_by_label("Your name")
    name.fill("Add shortcut tester")
    name.press("Enter")
    fab = page.locator("a.fab")
    expect(fab).to_have_accessible_name("Add new item")
    fab.click()
    expect(page.get_by_role("heading", name="Add a new wishlist item")).to_be_visible()
