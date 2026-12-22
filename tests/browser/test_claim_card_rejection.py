"""A stale card should show the warning, not swap in a full wishlist."""
import re

import pytest
from playwright.sync_api import expect

from models import Item, User, db


# @spec GIV-CLM-029
@pytest.mark.parametrize("path,card_prefix", [("/", "dashboard-item"), ("/items", "item-card")])
@pytest.mark.parametrize("action,initial,later,warning", [
    ("Claim", "Available", "Claimed", "This item is no longer available to claim."),
    ("Unclaim", "Claimed", "Purchased", "You cannot unclaim this item."),
], ids=["stale-claim", "stale-unclaim"])
def test_rejected_card_action_keeps_the_page_and_focus(
    page, live_server, browser_app, tab_to, path, card_prefix, action, initial, later, warning,
):
    with browser_app.app_context():
        owner = User(name="Stale gift owner", email="stale-gift-owner@example.invalid")
        viewer = User(name="Stale card giver", email="stale-card-giver@example.invalid")
        other = User(name="Other gift giver", email="other-gift-giver@example.invalid")
        db.session.add_all([owner, viewer, other])
        db.session.flush()
        gift = Item(description="Gift in another tab", user_id=owner.id, status=initial,
                    last_updated_by_id=viewer.id if initial == "Claimed" else None, price=27)
        db.session.add(gift)
        db.session.commit()
        id_, viewer_id, other_id = gift.id, viewer.id, other.id
    client = browser_app.test_client()
    with client.session_transaction() as session:
        session["_user_id"], session["_fresh"] = str(viewer_id), True
    page.context.add_cookies([
        {"name": "session", "value": client.get_cookie("session").value, "url": live_server}
    ])
    page.on("dialog", lambda dialog: dialog.accept())
    page.goto(live_server + path)
    card = page.locator(f"#{card_prefix}-{id_}")
    action_button = card.get_by_role("button", name=re.compile(rf"\b{action}$"))
    tab_to(action_button)

    # The displayed card is stale because another normal gift update happened
    # after the page loaded. No external network or production data is involved.
    with browser_app.app_context():
        current = db.session.get(Item, id_)
        current.status = later
        current.last_updated_by_id = other_id if action == "Claim" else viewer_id
        db.session.commit()

    page.keyboard.press("Enter")
    expect(page.locator("#flash-messages").get_by_role("alert")).to_contain_text(warning)
    expect(page.locator("main")).to_have_count(1, timeout=2000)
    expect(card).to_be_visible()
    expect(action_button).to_be_focused(timeout=2000)
    expect(page).to_have_url(live_server + path)
    with browser_app.app_context():
        assert db.session.get(Item, id_).status == later
