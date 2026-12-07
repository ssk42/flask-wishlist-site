"""Browser tests for the clickable card link region (GIV-CLM-022)."""
import re
import uuid

import pytest
from playwright.sync_api import expect


def _register_and_login(page, live_server, name, email):
    page.goto(f"{live_server}/register")
    page.fill('input[name="name"]', name)
    page.fill('input[name="email"]', email)
    page.click('button[type="submit"]')
    page.goto(f"{live_server}/login")
    page.fill('input[name="name"]', name)
    page.click('button[type="submit"]')


def test_card_image_and_title_open_item_link(page, live_server):
    """Clicking the region above Claim opens the item link in a new tab,
    while the Claim button itself still claims."""
    suffix = uuid.uuid4().hex[:8]
    link = f"https://example.com/gift-{suffix}"
    item_desc = f"Linked Gift {suffix}"

    _register_and_login(page, live_server, "Owner", f"owner+{suffix}@example.com")
    page.goto(f"{live_server}/submit_item")
    page.fill('input[name="description"]', item_desc)
    page.fill('input[name="link"]', link)
    page.click('button[type="submit"]')
    page.goto(f"{live_server}/logout")

    _register_and_login(page, live_server, "Claimer", f"claimer+{suffix}@example.com")

    # Full card on /items: clicking the image opens the link in a new tab.
    # force=True because the stretched link's overlay is the real hit
    # target — Playwright's hit-target check would wait on the img forever.
    page.goto(f"{live_server}/items")
    card = page.locator(f'.glass-card:has-text("{item_desc}")')
    expect(card).to_be_visible()
    with page.expect_popup() as popup_info:
        card.locator("img").first.click(force=True)
    popup = popup_info.value
    popup.wait_for_load_state()
    assert "example.com" in popup.url
    popup.close()

    # Dashboard card: clicking the title opens the link too.
    page.goto(f"{live_server}/")
    dash_card = page.locator(f'.glass-card:has-text("{item_desc}")')
    expect(dash_card).to_be_visible()
    with page.expect_popup() as popup_info:
        dash_card.locator("h3").first.click(force=True)
    popup = popup_info.value
    popup.wait_for_load_state()
    assert "example.com" in popup.url
    popup.close()

    # The Claim button in the footer still claims (no navigation).
    claim_button = dash_card.locator('button.btn-outline-primary:has-text("Claim")')
    claim_button.click()
    unclaim_button = dash_card.locator('button.btn-outline-warning:has-text("Unclaim")')
    expect(unclaim_button).to_be_visible()


def _tab_to(page, locator):
    expect(locator).to_have_count(1)
    for _ in range(80):
        page.keyboard.press("Tab")
        if locator.evaluate("el => el === document.activeElement"):
            return
    pytest.fail("Could not reach the gift card control with Tab")


# @spec GIV-CLM-022
@pytest.mark.parametrize("path,card_prefix", [("/items", "item-card"), ("/", "dashboard-item")])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_card_link_shows_keyboard_focus_and_opens_gift(page, live_server, browser_app, path, card_prefix, theme):
    from models import Item, User, db

    link = "https://example.invalid/keyboard-test-gift"
    with browser_app.app_context():
        owner = User(name="Test gift owner", email="focus-owner@example.invalid")
        viewer = User(name="Test gift viewer", email="focus-viewer@example.invalid")
        db.session.add_all([owner, viewer])
        db.session.flush()
        linked = Item(description="Linked test mug", link=link, price=18, user_id=owner.id)
        unlinked = Item(description="Unlinked test coaster", price=8, user_id=owner.id)
        db.session.add_all([linked, unlinked])
        db.session.commit()
        linked_id, unlinked_id, viewer_id = linked.id, unlinked.id, viewer.id

    client = browser_app.test_client()
    with client.session_transaction() as session:
        session["_user_id"] = str(viewer_id)
        session["_fresh"] = True
    page.context.add_cookies([{
        "name": "session",
        "value": client.get_cookie("session").value,
        "url": live_server,
    }])
    page.context.route(link, lambda route: route.fulfill(body="<title>Test gift</title>", content_type="text/html"))

    page.goto(f"{live_server}{path}")
    page.evaluate("(theme) => document.documentElement.setAttribute('data-theme', theme)", theme)
    linked_card = page.locator(f"#{card_prefix}-{linked_id}")
    unlinked_card = page.locator(f"#{card_prefix}-{unlinked_id}")
    gift_link = linked_card.get_by_role("link", name="Visit link for Linked test mug", exact=True)
    expect(unlinked_card).to_be_visible()
    expect(unlinked_card.locator(".stretched-link")).to_have_count(0)

    _tab_to(page, gift_link)
    expect(gift_link).to_be_focused()
    focus = gift_link.evaluate("""el => {
        const overlay = getComputedStyle(el, "::after");
        return {
            keyboard: el.matches(":focus-visible"),
            outline: overlay.outlineStyle,
            width: parseFloat(overlay.outlineWidth),
            fillsRegion: [overlay.top, overlay.right, overlay.bottom, overlay.left].every(v => v === "0px"),
        };
    }""")
    assert focus["keyboard"] and focus["fillsRegion"], focus
    assert focus["outline"] != "none" and focus["width"] >= 2, focus

    with page.expect_popup() as popup_info:
        page.keyboard.press("Enter")
    popup = popup_info.value
    popup.wait_for_url(link)
    popup.close()

    # The next action outside of the stretched link is independently reachable.
    # Icon fonts can add a glyph to the computed name in some browsers.
    claim = linked_card.get_by_role("button", name=re.compile(r"\bClaim\b"))
    _tab_to(page, claim)
    expect(claim).to_be_focused()
