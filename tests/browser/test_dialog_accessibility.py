"""Gift dialogs have accessible names before and after their contents load."""

import pytest
from playwright.sync_api import expect


@pytest.mark.parametrize(
    ("path", "card_prefix", "modal_id", "endpoint", "dialog_name", "heading"),
    [
        ("/", "dashboard-item", "quickViewModal", "modal", "Gift quick view", "Fixture gift"),
        ("/items", "item-card", "quickViewModal", "modal", "Gift quick view", "Fixture gift"),
        ("/items", "item-card", "splitModal", "split-modal", "Split gift", "Split This Gift"),
    ],
)
def test_gift_dialog_named_during_and_after_loading(
    page, controlled_server, browser_app, tab_to, path, card_prefix, modal_id, endpoint, dialog_name, heading
):
    from models import Item, User, db

    with browser_app.app_context():
        owner = User(name="Fixture owner", email="dialog-owner@example.invalid")
        viewer = User(name="Fixture viewer", email="dialog-viewer@example.invalid")
        db.session.add_all([owner, viewer])
        db.session.flush()
        item = Item(description="Fixture gift", price=50, user_id=owner.id)
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    live_server = controlled_server.url
    page.goto(f"{live_server}/login?next={path}")
    name = page.get_by_label("Your name")
    name.fill("Fixture viewer")
    name.press("Enter")
    expect(page).to_have_url(live_server + path)

    partial_path = f"/items/{item_id}/{endpoint}"
    card = page.locator(f"#{card_prefix}-{item_id}")
    trigger = card.locator(f'button[data-bs-target="#{modal_id}"]')
    expect(trigger).to_be_visible()
    tab_to(trigger)
    dialog = page.get_by_role("dialog")
    with controlled_server.control("GET", partial_path, pause=True) as received:
        page.keyboard.press("Enter")
        assert received.wait(timeout=8)
        expect(dialog).to_be_visible()
        expect(dialog).to_have_accessible_name(dialog_name)
        expect(dialog.get_by_role("status")).to_have_text("Loading...")
        expect(dialog).to_be_focused()

    expect(dialog.get_by_role("heading", name=heading, exact=True)).to_be_visible()
    expect(dialog.get_by_role("button", name="Close", exact=True)).to_be_visible()
    expect(dialog).to_be_focused()

    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    expect(trigger).to_be_focused()
