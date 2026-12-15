"""Keyboard dismissal of the existing desktop sidebar overlay."""

import sys

import pytest
from playwright.sync_api import expect


def _open_dashboard_with_linked_gift(page, live_server, browser_app):
    from models import Item, User, db

    with browser_app.app_context():
        user = User(name="Fixture giver", email="gesture@example.invalid")
        owner = User(name="Fixture owner", email="example@example.invalid")
        db.session.add_all([user, owner])
        db.session.flush()
        item = Item(description="First card link", link="https://example.invalid/gift", user_id=owner.id)
        db.session.add(item)
        db.session.commit()
        uid = user.id
    client = browser_app.test_client()
    with client.session_transaction() as session:
        session["_user_id"] = str(uid)
        session["_fresh"] = True
    page.context.add_cookies([{"name": "session", "url": live_server, "value": client.get_cookie("session").value}])

    page.set_viewport_size({"width": 1280, "height": 900})
    page.goto(live_server + "/")


# @spec VW-RSP-007
def test_expand_and_dismiss_sidebar_without_moving_focus(page, live_server, browser_app, tab_to):
    _open_dashboard_with_linked_gift(page, live_server, browser_app)
    page.mouse.move(10, 100)
    sidebar = page.locator(".sidebar")
    link = page.get_by_role("link", name="Visit link for First card link", exact=True)
    tab_to(link)
    expect(link).to_be_focused()
    expect(sidebar).to_have_css("width", "240px")
    gift_left = link.evaluate("(el) => el.parentElement.getBoundingClientRect().left")
    assert sidebar.bounding_box()["width"] > gift_left
    page.keyboard.press("Escape")
    expect(sidebar).to_have_css("width", "72px")
    expect(link).to_be_focused()
    page.mouse.move(500, 20)
    page.mouse.move(10, 100)
    expect(sidebar).to_have_css("width", "240px")
    expect(link).to_be_focused()


# @spec VW-RSP-007
def test_escape_still_closes_quick_view(page, live_server, browser_app):
    _open_dashboard_with_linked_gift(page, live_server, browser_app)
    quick_view = page.get_by_title("Quick View", exact=True)
    quick_view.click()
    dialog = page.locator("#quickViewModal")
    expect(dialog).to_be_visible()
    expect(dialog).to_contain_text("First card link")
    expect(dialog).to_be_focused()  # Bootstrap activates its focus trap after the show transition.
    page.mouse.move(10, 100)

    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    sidebar = page.locator(".sidebar")
    expect(page.locator(".sidebar.is-hover-dismissed")).to_have_count(0)
    page.mouse.move(500, 20)
    page.mouse.move(10, 100)
    expect(sidebar).to_have_css("width", "240px")


@pytest.mark.parametrize("reduced_motion", ["no-preference", "reduce"])
def test_keyboard_focus_reveals_sidebar_labels_until_dismissed(
    page, browser_name, live_server, browser_app, tab_to, reduced_motion
):
    page.emulate_media(reduced_motion=reduced_motion)
    _open_dashboard_with_linked_gift(page, live_server, browser_app)
    page.mouse.move(500, 20)
    sidebar = page.locator(".sidebar")
    home = sidebar.get_by_role("link", name="Home", exact=True)
    gifts = sidebar.get_by_role("link", name="All Gifts", exact=True)
    gift_link = page.get_by_role("link", name="Visit link for First card link", exact=True)

    expect(sidebar).to_have_css("width", "72px")
    tab_to(home)
    expect(home).to_be_focused()
    expect(sidebar).to_have_css("width", "240px")
    expect(home.locator(".sidebar-link-text")).to_have_css("opacity", "1")
    if reduced_motion == "reduce":
        expect(sidebar).to_have_css("transition-duration", "0s")
        expect(home.locator(".sidebar-link-text")).to_have_css("transition-duration", "0s")

    page.keyboard.press("Escape")
    expect(home).to_be_focused()
    expect(sidebar).to_have_css("width", "72px")
    # Go directly to the next link. A full Tab sweep can leave the sidebar
    # first on macOS WebKit, which correctly clears the dismissal.
    link_navigation_key = "Alt+Tab" if browser_name == "webkit" and sys.platform == "darwin" else "Tab"
    page.keyboard.press(link_navigation_key)
    expect(gifts).to_be_focused()
    expect(sidebar).to_have_css("width", "72px")

    tab_to(gift_link)
    expect(sidebar).to_have_css("width", "72px")
    tab_to(home)
    expect(sidebar).to_have_css("width", "240px")
