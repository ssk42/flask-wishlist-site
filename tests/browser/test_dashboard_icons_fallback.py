"""Dashboard Quick View must work when icon-font assets cannot load."""

from playwright.sync_api import expect


def test_dashboard_shortcuts_work_without_the_icons_stylesheet(page, live_server, browser_app):
    from models import Item, User, db

    with browser_app.app_context():
        owner = User(name="Offline fixture owner", email="offline-owner@example.invalid")
        viewer = User(name="Offline fixture viewer", email="offline-viewer@example.invalid")
        db.session.add_all((owner, viewer))
        db.session.flush()
        item = Item(description="Resilient fixture gift", user_id=owner.id, link="https://example.invalid/resilient-gift")
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    page.route("**/static/vendor/bootstrap-icons/**", lambda route: route.abort())
    page.context.route("https://example.invalid/resilient-gift",
                       lambda route: route.fulfill(body="<title>Gift fixture</title>", content_type="text/html"))
    page.goto(f"{live_server}/login?next=/")
    name = page.get_by_label("Your name")
    name.fill("Offline fixture viewer")
    name.press("Enter")
    expect(page).to_have_url(live_server + "/")
    card = page.locator(f"#dashboard-item-{item_id}")
    trigger = card.get_by_role("button", name="Quick View", exact=True)
    expect(trigger).to_be_visible()
    size = trigger.bounding_box()
    assert size and size["width"] >= 16 and size["height"] >= 16
    trigger.click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_role("heading", name="Resilient fixture gift")).to_be_visible()
    dialog.get_by_role("button", name="Close", exact=True).click()
    expect(dialog).to_have_count(0)
    external = card.get_by_role("link", name="Visit Link", exact=True)
    expect(external).to_be_visible()
    size = external.bounding_box()
    assert size and size["width"] >= 16 and size["height"] >= 16
    with page.expect_popup() as opened:
        external.click()
    popup = opened.value
    popup.wait_for_url("https://example.invalid/resilient-gift")
    expect(popup).to_have_title("Gift fixture")
    popup.close()
