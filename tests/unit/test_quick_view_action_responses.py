"""A rejected Quick View action does not swap a page into a gift card."""

import pytest

from models import Item, db


@pytest.mark.parametrize("context", ["dashboard", "items"])
def test_quick_view_refuses_another_viewers_claim_without_returning_a_card(
    client, app, login, other_user, context
):
    with app.app_context():
        item = Item(description="Already claimed", user_id=other_user, status="Claimed",
                    last_updated_by_id=other_user)
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    response = client.post(
        f"/claim_item/{item_id}?context={context}&source=quick-view",
        headers={"HX-Request": "true"},
    )
    assert response.status_code == 409
    assert "HX-Redirect" not in response.headers
    assert response.headers["X-Wishlist-Quick-View-Result"] == "rejected"
    assert response.mimetype == "text/plain"
    assert response.data == b"This item is no longer available to claim."
    with app.app_context():
        item = db.session.get(Item, item_id)
        assert item.status == "Claimed"
        assert item.last_updated_by_id == other_user
