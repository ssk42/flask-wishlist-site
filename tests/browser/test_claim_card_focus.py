"""Keyboard focus stays with the action when HTMX replaces a card."""
import re

import pytest
from playwright.sync_api import expect

from models import Item, User, db


@pytest.fixture
def claimable_gift(page, browser_app, live_server):
    with browser_app.app_context():
        owner = User(name="Focus gift owner", email="claim-focus-owner@example.invalid")
        viewer = User(name="Focus gift viewer", email="claim-focus-viewer@example.invalid")
        db.session.add_all([owner, viewer])
        db.session.flush()
        gift = Item(description="Gift with a focused action", user_id=owner.id, price=27)
        db.session.add(gift)
        db.session.commit()
        id_, viewer_id = gift.id, viewer.id
    client = browser_app.test_client()
    with client.session_transaction() as session:
        session["_user_id"], session["_fresh"] = str(viewer_id), True
    page.context.add_cookies([
        {"name": "session", "value": client.get_cookie("session").value, "url": live_server}
    ])
    page.on("dialog", lambda dialog: dialog.accept())
    return id_


# @spec GIV-CLM-028
@pytest.mark.parametrize("path,card_prefix", [("/", "dashboard-item"), ("/items", "item-card")])
def test_claim_and_unclaim_keep_the_keyboard_on_the_same_card(
    page, live_server, tab_to, claimable_gift, path, card_prefix,
):
    page.goto(live_server + path)
    card = page.locator(f"#{card_prefix}-{claimable_gift}")
    claim = card.get_by_role("button", name=re.compile(r"\bClaim$"))
    unclaim = card.get_by_role("button", name=re.compile(r"\bUnclaim$"))
    page.evaluate("""cardId => {
        window.fixtureCardSettled = 0;
        document.addEventListener("htmx:afterSettle", event => {
            if (event.target.id === cardId || event.target.querySelector?.("#" + cardId)) {
                window.fixtureCardSettled += 1;
            }
        });
    }""", f"{card_prefix}-{claimable_gift}")

    tab_to(claim)
    expect(claim).to_be_focused()
    page.keyboard.press("Enter")
    expect(unclaim).to_be_visible()
    expect(unclaim).to_be_focused(timeout=2000)
    # The swapped control is focusable immediately; HTMX wires its next
    # request after settling. Wait for that event rather than sleeping.
    page.wait_for_function("window.fixtureCardSettled >= 1")
    page.keyboard.press("Enter")
    expect(claim).to_be_visible()
    expect(claim).to_be_focused(timeout=2000)
    expect(page).to_have_url(live_server + path)


# @spec GIV-CLM-028
@pytest.mark.parametrize("path,card_prefix", [("/", "dashboard-item"), ("/items", "item-card")])
def test_claim_does_not_steal_focus_that_moved_while_waiting(
    page, live_server, tab_to, claimable_gift, path, card_prefix,
):
    page.goto(live_server + path)
    card = page.locator(f"#{card_prefix}-{claimable_gift}")
    claim = card.get_by_role("button", name=re.compile(r"\bClaim$"))
    outstanding = []
    page.route(f"**/claim_item/{claimable_gift}*", lambda route: outstanding.append(route))
    tab_to(claim)
    with page.expect_request(lambda request: request.method == "POST" and "/claim_item/" in request.url):
        page.keyboard.press("Enter")
    other = page.locator(".skip-link")
    other.focus()
    expect(other).to_be_focused()
    assert len(outstanding) == 1
    outstanding.pop().continue_()
    expect(card.get_by_role("button", name=re.compile(r"\bUnclaim$"))).to_be_visible()
    expect(other).to_be_focused()
