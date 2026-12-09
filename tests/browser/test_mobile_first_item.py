"""Mobile gift entry should keep the floating shortcut off gift forms."""
import re

import pytest
from playwright.sync_api import expect


# @spec OWN-ITEM-022
@pytest.mark.parametrize("width,height", [(320, 568), (390, 844), (430, 932)])
def test_first_gift_can_be_added_and_edited_without_a_floating_shortcut(
    browser, live_server, width, height
):
    context = browser.new_context(
        viewport={"width": width, "height": height},
        is_mobile=True,
        has_touch=True,
        service_workers="block",  # Keep this form regression separate from PWA caching.
    )
    try:
        page = context.new_page()
        page.goto(f"{live_server}/register")
        page.get_by_label("Name", exact=True).fill("First gift tester")
        page.locator('input[name="email"]').fill("first-gift@example.invalid")
        page.locator('button[type="submit"]').tap()

        expect(page.get_by_role("heading", name="Welcome back", exact=True)).to_be_visible()
        page.get_by_label("Your name").fill("First gift tester")
        page.get_by_role("button", name="Log in").tap()

        stats = page.locator(".dashboard-container > .row").first
        expect(page.locator("a.fab")).to_be_visible()
        stats.get_by_role("link", name=re.compile(r"\bAdd Item\b")).tap()
        expect(page.get_by_role("heading", name="Add a new wishlist item")).to_be_visible()

        page.get_by_label("Description").fill("A book for the test list")
        expect(page.locator("a.fab")).to_have_count(0)
        page.get_by_role("button", name="Save item").tap()
        expect(page.get_by_text("Item added to your wishlist!")).to_be_visible()
        expect(page.get_by_text("A book for the test list", exact=True)).to_be_visible()

        page.get_by_role("link", name="Edit", exact=True).tap()
        expect(page.get_by_role("heading", name="Edit item")).to_be_visible()
        page.get_by_label("Description").fill("An updated test book")
        expect(page.locator("a.fab")).to_have_count(0)
        page.get_by_role("button", name="Save changes").tap()
        expect(page.get_by_text("An updated test book", exact=True)).to_be_visible()
    finally:
        context.close()
