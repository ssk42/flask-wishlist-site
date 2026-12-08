"""Keyboard dismissal of the existing desktop sidebar overlay."""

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
def test_expand_and_dismiss_sidebar_without_moving_focus(page, live_server, browser_app):
    _open_dashboard_with_linked_gift(page, live_server, browser_app)
    page.mouse.move(10, 100)
    sidebar = page.locator(".sidebar")
    link = page.get_by_role("link", name="Visit link for First card link", exact=True)
    for _ in range(80):
        page.keyboard.press("Tab")
        if link.evaluate("(el) => el === document.activeElement"):
            break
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
