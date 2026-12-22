"""Quick View responses must not close or put errors in a newer gift dialog."""

from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

from models import Item, User, db


@pytest.mark.parametrize(("path", "prefix"), [("/", "dashboard-item"), ("/items", "item-card")])
@pytest.mark.parametrize("rejected", [False, True], ids=["updated", "already-claimed"])
# @spec GIV-CLM-027
def test_earlier_claim_does_not_disturb_second_dialog(
    page, controlled_server, browser_app, path, prefix, rejected
):
    with browser_app.app_context():
        owner = User(name="Pending claim owner", email="pending-owner@example.invalid")
        viewer = User(name="Pending claim viewer", email="pending-viewer@example.invalid")
        other = User(name="Competing giver", email="pending-other@example.invalid")
        db.session.add_all([owner, viewer, other])
        db.session.flush()
        first = Item(description="Earlier gift", price=15, user_id=owner.id)
        second = Item(description="Current gift", price=25, user_id=owner.id)
        db.session.add_all([first, second])
        db.session.commit()
        first_id, second_id, viewer_id, other_id = first.id, second.id, viewer.id, other.id

    page.goto(f"{controlled_server.url}/login?next={path}")
    name = page.get_by_label("Your name")
    name.fill("Pending claim viewer")
    name.press("Enter")
    expect(page).to_have_url(controlled_server.url + path)

    first_card = page.locator(f"#{prefix}-{first_id}")
    second_card = page.locator(f"#{prefix}-{second_id}")
    dialog = page.get_by_role("dialog", name="Gift quick view")
    first_card.get_by_title("Quick View").click()
    expect(dialog.get_by_role("heading", name="Earlier gift")).to_be_visible()
    # Bootstrap moves focus only after the opening transition finishes. It
    # ignores dismissals during that transition, even when content has arrived.
    expect(dialog).to_be_focused()
    post = f"/claim_item/{first_id}"
    # The original button detaches when the next gift loads. Track its
    # XHR completion even though events from the old button may not bubble.
    page.evaluate("""path => {
        document.addEventListener('htmx:beforeRequest', event => {
            if (new URL(event.detail.pathInfo.requestPath, location.href).pathname !== path) return;
            const xhr = event.detail.xhr;
            xhr.addEventListener('loadend', () => {
                document.body.dataset.testFinishedEarlierClaim = String(xhr.status);
            }, {once: true});
        });
    }""", post)
    with page.expect_response(
        lambda response: urlsplit(response.url).path == post and response.request.method == "POST",
        timeout=12000,
    ) as claim_response:
        with controlled_server.control("POST", post, pause=True) as received:
            dialog.get_by_text("Claim This Item", exact=True).click()
            assert received.wait(timeout=6)
            page.keyboard.press("Escape")
            expect(dialog).to_have_count(0)
            second_card.get_by_title("Quick View").click()
            expect(dialog.get_by_role("heading", name="Current gift")).to_be_visible()
            if rejected:
                with browser_app.app_context():
                    first = db.session.get(Item, first_id)
                    first.status = "Claimed"
                    first.last_updated_by_id = other_id
                    db.session.commit()

    expected_status = 409 if rejected else 200
    assert claim_response.value.status == expected_status
    expect(page.locator("body")).to_have_attribute("data-test-finished-earlier-claim", str(expected_status))
    expect(dialog.get_by_role("heading", name="Current gift")).to_be_visible()
    expect(dialog.get_by_text("Claim This Item", exact=True)).to_be_visible()
    expect(dialog.locator("[data-quick-view-error]")).to_be_hidden()
    expect(first_card.get_by_title("Quick View")).not_to_be_focused()
    if not rejected:
        expect(first_card.get_by_text("Unclaim", exact=True)).to_be_visible()
    with browser_app.app_context():
        assert db.session.get(Item, first_id).status == "Claimed"
        assert db.session.get(Item, first_id).last_updated_by_id == (other_id if rejected else viewer_id)
        assert db.session.get(Item, second_id).status == "Available"
