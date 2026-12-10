"""A rejected Quick View action does not swap a page into a gift card."""

import pytest

from models import Item, db


@pytest.mark.parametrize(("context", "destination"), [("dashboard", "/"), ("items", "/items")])
def test_quick_view_refuses_another_viewers_claim_without_returning_a_card(
    client, app, login, other_user, context, destination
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
    assert response.status_code == 200
    assert response.headers["HX-Redirect"] == destination
    assert "X-Wishlist-Quick-View-Result" not in response.headers
    assert response.data == b""
    with app.app_context():
        item = db.session.get(Item, item_id)
        assert item.status == "Claimed"
        assert item.last_updated_by_id == other_user
