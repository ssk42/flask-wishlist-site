from io import BytesIO

import pytest

from models import db, User, Item
from config import STATUS_CHOICES, PRIORITY_CHOICES


def _name_for_email(client, email):
    """Resolve a fixture user's name by email (web login is name-only)."""
    from models import User
    with client.application.app_context():
        user = User.query.filter_by(email=email).first()
        return user.name


def login_via_post(client, email):
    return client.post("/login", data={"name": _name_for_email(client, email)}, follow_redirects=True)


def test_register_creates_user(client, app):
    response = client.post(
        "/register",
        data={"name": "Alice", "email": "alice@example.com"},
        follow_redirects=True,
    )

    assert response.status_code == 200
    with app.app_context():
        created_user = User.query.filter_by(email="alice@example.com").one()
        assert created_user.name == "Alice"


def test_register_get_renders_form(client):
    response = client.get("/register")

    assert response.status_code == 200
    assert b"Create your account" in response.data


def test_submit_item_requires_description(client, login):
    response = client.post(
        "/submit_item",
        data={"description": "", "status": STATUS_CHOICES[0], "priority": PRIORITY_CHOICES[0]},
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"A description is required" in response.data


def test_submit_item_get_returns_blank_form(client, login):
    response = client.get("/submit_item")

    assert response.status_code == 200
    assert b"Add a new wishlist item" in response.data


def test_items_filtered_by_status(client, app, login, other_user):
    # @spec VW-FEED-005
    with app.app_context():
        user_obj = db.session.get(User, other_user)
        available = Item(
            description="Board Game",
            status="Available",
            priority=PRIORITY_CHOICES[0],
            user_id=user_obj.id,
        )
        claimed = Item(
            description="Book",
            status="Claimed",
            priority=PRIORITY_CHOICES[1],
            user_id=user_obj.id,
        )
        db.session.add_all([available, claimed])
        db.session.commit()

    response = client.get("/items", query_string={"status_filter": "Available"})

    assert response.status_code == 200
    # only the available item should be present
    assert b"Board Game" in response.data
    assert b"Book" not in response.data


def test_items_filtered_by_user_priority_and_search(client, app, login, user, other_user):
    # @spec VW-FEED-005
    with app.app_context():
        db.session.add_all(
            [
                Item(
                    description="Laptop Sleeve",
                    status="Available",
                    priority="High",
                    user_id=user,
                ),
                Item(
                    description="Laptop Bag",
                    status="Available",
                    priority="Medium",
                    user_id=user,
                ),
                Item(
                    description="Laptop Stand",
                    status="Available",
                    priority="High",
                    user_id=other_user,
                ),
                Item(
                    description="Phone Charger",
                    status="Available",
                    priority="High",
                    user_id=user,
                ),
            ]
        )
        db.session.commit()

    response = client.get(
        "/items",
        query_string={
            "user_filter": user,
            "priority_filter": "High",
            "q": "Laptop",
        },
    )

    assert response.status_code == 200
    body = response.data
    assert b"Laptop Sleeve" in body
    assert b"Laptop Bag" not in body
    assert b"Laptop Stand" not in body
    assert b"Phone Charger" not in body


def test_register_duplicate_email_shows_warning(client, app):
    with app.app_context():
        db.session.add(User(name="Existing", email="duplicate@example.com"))
        db.session.commit()

    response = client.post(
        "/register",
        data={"name": "Someone", "email": "duplicate@example.com"},
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"already exists" in response.data


def test_login_success_redirects_home(client, app, user):
    # @spec AUTH-FLOW-005, AUTH-FLOW-006
    response = client.post(
        "/login",
        data={"name": "Test User"},
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/")


def test_login_failure_renders_error(client):
    # @spec AUTH-FLOW-003
    response = client.post(
        "/login",
        data={"name": "Missing User"},
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"could not find an account" in response.data


def test_logout_clears_session(client, app, user):
    login_via_post(client, "test@example.com")

    response = client.get("/logout", follow_redirects=True)

    assert response.status_code == 200
    assert b"You have been logged out" in response.data


def test_submit_item_success(client, app, user):
    login_via_post(client, "test@example.com")

    response = client.post(
        "/submit_item",
        data={
            "description": "New Bike",
            "status": "Available",
            "priority": "High",
            "price": "199.99",
        },
        follow_redirects=False,
    )

    assert response.status_code == 302
    with app.app_context():
        item = Item.query.filter_by(description="New Bike").one()
        assert item.price == pytest.approx(199.99)


def test_submit_item_invalid_price_shows_error(client, user):
    login_via_post(client, "test@example.com")

    response = client.post(
        "/submit_item",
        data={
            "description": "Gadget",
            "status": "Available",
            "priority": "High",
            "price": "not-a-number",
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Price must be a valid number" in response.data


def test_edit_item_owner_updates_fields(client, app, user):
    login_via_post(client, "test@example.com")
    with app.app_context():
        item = Item(
            description="Old Description",
            status="Available",
            priority="High",
            user_id=user,
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    response = client.post(
        f"/edit_item/{item_id}",
        data={
            "description": "Updated Description",
            "status": "Claimed",
            "priority": "Medium",
            "price": "10.50",
        },
        follow_redirects=False,
    )

    assert response.status_code == 302
    with app.app_context():
        updated = db.session.get(Item, item_id)
        assert updated.description == "Updated Description"
        assert updated.priority == "Medium"
        assert updated.price == pytest.approx(10.50)


def test_edit_item_missing_returns_not_found(client, app, user):
    login_via_post(client, "test@example.com")

    response = client.post("/edit_item/9999", data={"description": "Nope"})

    assert response.status_code == 404


def test_edit_item_invalid_price_keeps_form(client, app, user):
    login_via_post(client, "test@example.com")
    with app.app_context():
        item = Item(
            description="Needs Validation",
            status="Available",
            priority="High",
            user_id=user,
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    response = client.post(
        f"/edit_item/{item_id}",
        data={
            "description": "Needs Validation",
            "status": "Available",
            "priority": "High",
            "price": "oops",
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Price must be a valid number" in response.data


def test_edit_item_owner_blank_description_keeps_form(client, app, user):
    login_via_post(client, "test@example.com")
    with app.app_context():
        item = Item(
            description="Keep Me",
            status="Available",
            priority="High",
            user_id=user,
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    response = client.post(
        f"/edit_item/{item_id}",
        data={"description": "   "},
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Description cannot be empty" in response.data


def test_edit_item_other_user_invalid_status_shows_error(client, app, user, other_user):
    with app.app_context():
        item = Item(
            description="Shared Item",
            status="Available",
            priority="High",
            user_id=user,
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    login_via_post(client, "other@example.com")

    response = client.post(
        f"/edit_item/{item_id}",
        data={"status": "Invalid"},
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Please choose a valid status" in response.data


def test_edit_item_status_update_by_other_user(client, app, user, other_user):
    with app.app_context():
        owner_item = Item(
            description="Shared Item",
            status="Available",
            priority="High",
            user_id=user,
        )
        db.session.add(owner_item)
        db.session.commit()
        item_id = owner_item.id

    login_via_post(client, "other@example.com")

    response = client.post(
        f"/edit_item/{item_id}",
        data={"status": "Claimed"},
        follow_redirects=False,
    )

    assert response.status_code == 302
    with app.app_context():
        updated = db.session.get(Item, item_id)
        assert updated.status == "Claimed"
        assert updated.last_updated_by.email == "other@example.com"


def test_claim_item_by_other_user(client, app, user, other_user):
    with app.app_context():
        item = Item(
            description="Claimable",
            status="Available",
            priority="Medium",
            user_id=user,
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    login_via_post(client, "other@example.com")

    response = client.post(f"/claim_item/{item_id}", follow_redirects=False)

    assert response.status_code == 302
    with app.app_context():
        updated = db.session.get(Item, item_id)
        assert updated.status == "Claimed"
        assert updated.last_updated_by.email == "other@example.com"


def test_claim_item_self_shows_warning(client, app, user):
    login_via_post(client, "test@example.com")
    with app.app_context():
        item = Item(
            description="Self Claim",
            status="Available",
            priority="Low",
            user_id=user,
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    response = client.post(f"/claim_item/{item_id}", follow_redirects=True)

    assert response.status_code == 200
    assert b"cannot claim your own item" in response.data


def test_delete_item_owner_success(client, app, user):
    login_via_post(client, "test@example.com")
    with app.app_context():
        item = Item(
            description="Delete Me",
            status="Available",
            priority="Low",
            user_id=user,
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    response = client.post(f"/delete_item/{item_id}", follow_redirects=False)

    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(Item, item_id) is None


def test_delete_item_not_owner(client, app, user, other_user):
    with app.app_context():
        item = Item(
            description="Unauthorized",
            status="Available",
            priority="Low",
            user_id=user,
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    login_via_post(client, "other@example.com")

    response = client.post(f"/delete_item/{item_id}", follow_redirects=True)

    assert response.status_code == 200
    assert b"do not have permission" in response.data


# @spec VW-FEED-011, VW-FEED-016
def test_export_items_streams_excel(client, app, user, monkeypatch, tmp_path):
    from openpyxl import load_workbook

    login_via_post(client, "test@example.com")
    with app.app_context():
        db.session.add(Item(description="Exported", status="Available", priority="High", user_id=user))
        db.session.commit()

    monkeypatch.chdir(tmp_path)
    response = client.get("/export_items")

    assert response.status_code == 200
    assert response.headers["Content-Disposition"] == "attachment; filename=allWishlistItems.xlsx"
    with BytesIO(response.data) as data:
        workbook = load_workbook(data, read_only=True)
        try:
            rows = list(workbook.active.values)
        finally:
            workbook.close()
    assert rows[0] == ("User", "Description", "Link", "Comment", "Price", "Year")
    assert rows[1][:2] == ("Test User", "Exported")
    assert not list(tmp_path.iterdir())


# @spec VW-FEED-016
def test_export_my_status_updates_streams_excel(client, app, user, other_user, monkeypatch, tmp_path):
    from openpyxl import load_workbook

    with app.app_context():
        db.session.add(Item(description="Status Export", status="Claimed", price=23,
                            priority="Low", user_id=other_user, last_updated_by_id=user))
        db.session.commit()
    login_via_post(client, "test@example.com")
    monkeypatch.chdir(tmp_path)

    response = client.get("/export_my_status_updates")

    assert response.status_code == 200
    assert response.headers["Content-Disposition"] == 'attachment; filename="status_updates_by_Test User.xlsx"'
    with BytesIO(response.data) as data:
        workbook = load_workbook(data, read_only=True)
        try:
            rows = list(workbook.active.values)
        finally:
            workbook.close()
    assert rows == [("Description", "Status", "Price", "Updated By"), ("Status Export", "Claimed", 23, "Test User")]
    assert not list(tmp_path.iterdir())


def test_register_commit_failure_rolls_back(client, monkeypatch):
    def fail_commit():
        raise RuntimeError("boom")

    rolled_back = {"called": False}

    def mark_rollback():
        rolled_back["called"] = True

    monkeypatch.setattr(db.session, "commit", fail_commit)
    monkeypatch.setattr(db.session, "rollback", mark_rollback)

    response = client.post(
        "/register",
        data={"name": "Eve", "email": "eve@example.com"},
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"unexpected error" in response.data
    assert rolled_back["called"] is True


def test_submit_item_database_error_shows_message(client, user, monkeypatch):
    login_via_post(client, "test@example.com")

    def fail_commit():
        raise RuntimeError("db unavailable")

    monkeypatch.setattr(db.session, "commit", fail_commit)

    response = client.post(
        "/submit_item",
        data={
            "description": "Tent",
            "status": "Available",
            "priority": "High",
            "price": "29.99",
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Failed to create item" in response.data


def test_items_preserves_nonexistent_event_filter(client, app, login, user):
    # @spec VW-FEED-005
    """
    Test that filtering by an event that doesn't exist (e.g. valid ID format but no match)
    still preserves the filter value in the session.
    """
    # 999 is assumed to be a non-existent event ID
    response = client.get("/items", query_string={"event_filter": "999", "q": ""})
    assert response.status_code == 200
    # Should be preserved in session as int
    with client.session_transaction() as sess:
        assert sess.get('event_filter') == 999
    # The "Filters active" badge must render when only an event filter is set
    assert b'Filters active' in response.data


def test_items_default_sorting_by_price_desc(client, app, login, user):
    # @spec VW-FEED-006
    with app.app_context():
        cheap = Item(
            description="Budget Watch",
            status="Available",
            priority="Low",
            price=10,
            user_id=user,
        )
        premium = Item(
            description="Luxury Watch",
            status="Available",
            priority="High",
            price=250,
            user_id=user,
        )
        db.session.add_all([cheap, premium])
        db.session.commit()

    response = client.get(
        "/items",
        query_string={"sort_by": "mystery", "sort_order": "desc"},
    )

    assert response.status_code == 200
    body = response.data
    assert body.index(b"Luxury Watch") < body.index(b"Budget Watch")


def test_items_summary_rows_include_totals(client, app, login, user, other_user):
    # @spec VW-FEED-007, VW-FEED-008
    with app.app_context():
        db.session.add_all(
            [
                Item(
                    description="Camera",
                    status="Available",
                    priority="Medium",
                    price=300,
                    user_id=user,
                ),
                Item(
                    description="Tripod",
                    status="Claimed",
                    priority="Low",
                    price=120,
                    user_id=user,
                ),
                Item(
                    description="Backpack",
                    status="Claimed",
                    priority="Medium",
                    price=80,
                    user_id=other_user,
                ),
            ]
        )
        db.session.commit()

    response = client.get("/items")

    assert response.status_code == 200
    assert b"At a Glance" in response.data
    assert b"$120.00" in response.data
    assert b"$300.00" in response.data

def test_claim_item_missing_returns_404(client, app, other_user):
    login_via_post(client, "other@example.com")

    response = client.post("/claim_item/9999")

    assert response.status_code == 404


def test_claim_item_not_available_redirects(client, app, user, other_user):
    with app.app_context():
        item = Item(
            description="Already Claimed",
            status="Claimed",
            priority="Low",
            user_id=user,
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    login_via_post(client, "other@example.com")

    response = client.post(f"/claim_item/{item_id}", follow_redirects=False)

    assert response.status_code == 302


def test_clear_filters_removes_all_session_filters(client, app, login, user):
    # @spec VW-FEED-004
    """Test that ?clear_filters=true clears all filters from session."""
    # First, set some filters in the session
    with client.session_transaction() as sess:
        sess['user_filter'] = user
        sess['status_filter'] = 'Available'
        sess['priority_filter'] = 'High'
        sess['event_filter'] = 1
        sess['q'] = 'search term'
        sess['sort_by'] = 'price'
        sess['sort_order'] = 'desc'

    # Request with clear_filters=true
    response = client.get("/items", query_string={"clear_filters": "true"})

    # Should redirect to /items without filters
    assert response.status_code == 302
    assert response.location.endswith('/items')

    # Verify all filters are cleared from session
    with client.session_transaction() as sess:
        assert sess.get('user_filter') is None
        assert sess.get('status_filter') is None
        assert sess.get('priority_filter') is None
        assert sess.get('event_filter') is None
        assert sess.get('q') is None
        assert sess.get('sort_by') is None
        assert sess.get('sort_order') is None


def test_unclaim_item_nonexistent_returns_404(client, app, login, user):
    """Test that unclaiming a non-existent item returns 404."""
    response = client.post("/unclaim_item/99999")

    assert response.status_code == 404


def test_unclaim_item_not_claimed_by_user_shows_error(client, app, login, user, other_user):
    """Test that a user cannot unclaim an item they did not claim."""
    with app.app_context():
        # Create an item owned by user, claimed by other_user
        item = Item(
            description="Claimed by Other",
            status="Claimed",
            priority="Medium",
            user_id=user,
            last_updated_by_id=other_user,  # other_user claimed this
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    response = client.post(f"/unclaim_item/{item_id}", follow_redirects=True)

    assert response.status_code == 200
    assert b"cannot unclaim this item" in response.data


def test_unclaim_item_available_status_shows_error(client, app, login, user):
    """Test that a user cannot unclaim an item that is Available status."""
    with app.app_context():
        item = Item(
            description="Available Item",
            status="Available",
            priority="Medium",
            user_id=user,
            last_updated_by_id=user,
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    response = client.post(f"/unclaim_item/{item_id}", follow_redirects=True)

    assert response.status_code == 200
    assert b"cannot unclaim this item" in response.data


def test_item_modal_nonexistent_returns_404(client, app, login, user):
    """Test that requesting a modal for a non-existent item returns 404."""
    response = client.get("/items/99999/modal")

    assert response.status_code == 404
    assert b"Item not found" in response.data


def test_unclaim_item_htmx_from_items_list(client, app, login, user, other_user):
    """Test unclaiming an item via HTMX from items list returns partial HTML."""
    with app.app_context():
        item = Item(
            description="HTMX Unclaim Item",
            status="Claimed",
            priority="Medium",
            user_id=other_user,
            last_updated_by_id=user,  # Current user claimed it
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    # POST with HX-Request header (HTMX) but no context param (items list)
    response = client.post(
        f"/unclaim_item/{item_id}",
        headers={"HX-Request": "true"},
    )

    assert response.status_code == 200
    # Should return partial HTML with item card
    assert b"glass-card" in response.data or b"item-card" in response.data


def test_unclaim_item_non_htmx_success(client, app, login, user, other_user):
    """Test unclaiming an item without HTMX redirects with flash message."""
    with app.app_context():
        item = Item(
            description="Non-HTMX Unclaim Item",
            status="Claimed",
            priority="Medium",
            user_id=other_user,
            last_updated_by_id=user,
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    response = client.post(f"/unclaim_item/{item_id}", follow_redirects=True)

    assert response.status_code == 200
    assert b"unclaimed" in response.data


def test_items_preserves_all_session_filters(client, app, login, user):
    # @spec VW-FEED-001, VW-FEED-002, VW-FEED-003
    """Test that items page preserves all session filter types."""
    with app.app_context():
        item = Item(
            description="Session Filter Item",
            status="Available",
            priority="High",
            user_id=user,
        )
        db.session.add(item)
        db.session.commit()

    # Apply various filters
    response = client.get(
        "/items?user_filter=1&status_filter=Available&priority_filter=High&q=test&sort_by=price&sort_order=asc"
    )
    assert response.status_code == 200

    # Visit another page and come back - filters should be preserved in session
    with client.session_transaction() as sess:
        assert sess.get('user_filter') == 1
        assert sess.get('status_filter') == 'Available'
        assert sess.get('priority_filter') == 'High'
        assert sess.get('q') == 'test'
        assert sess.get('sort_by') == 'price'
        assert sess.get('sort_order') == 'asc'


def test_items_preserves_event_filter(client, app, login, user):
    # @spec VW-FEED-002, VW-FEED-003
    """Test that items page preserves event filter in session."""
    from models import Event
    import datetime

    with app.app_context():
        event = Event(
            name="Test Event",
            date=datetime.date.today(),
            created_by_id=user,
        )
        db.session.add(event)
        db.session.commit()
        event_id = event.id

    response = client.get(f"/items?event_filter={event_id}")
    assert response.status_code == 200

    with client.session_transaction() as sess:
        assert sess.get('event_filter') == event_id


def test_get_item_modal_success(client, app, login, user):
    """Test that get_item_modal returns modal HTML for valid item."""
    with app.app_context():
        item = Item(
            description="Modal Test Item",
            status="Available",
            priority="Medium",
            user_id=user,
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    response = client.get(f"/items/{item_id}/modal")

    assert response.status_code == 200
    assert b"Modal Test Item" in response.data


# ==================== Item Variants Tests ====================


def test_submit_item_with_all_variants(client, app, user):
    """Test that submitting an item with size, color, and quantity stores them correctly."""
    login_via_post(client, "test@example.com")

    response = client.post(
        "/submit_item",
        data={
            "description": "Sweater with Variants",
            "status": "Available",
            "priority": "High",
            "price": "49.99",
            "size": "Medium",
            "color": "Navy Blue",
            "quantity": "2",
        },
        follow_redirects=False,
    )

    assert response.status_code == 302
    with app.app_context():
        item = Item.query.filter_by(description="Sweater with Variants").one()
        assert item.size == "Medium"
        assert item.color == "Navy Blue"
        assert item.quantity == 2


def test_submit_item_without_variants(client, app, user):
    """Test that submitting an item without variants leaves fields as null."""
    login_via_post(client, "test@example.com")

    response = client.post(
        "/submit_item",
        data={
            "description": "Item Without Variants",
            "status": "Available",
            "priority": "Medium",
        },
        follow_redirects=False,
    )

    assert response.status_code == 302
    with app.app_context():
        item = Item.query.filter_by(description="Item Without Variants").one()
        assert item.size is None
        assert item.color is None
        assert item.quantity is None


def test_edit_item_add_variants(client, app, user):
    """Test that editing an item can add variant values."""
    login_via_post(client, "test@example.com")
    with app.app_context():
        item = Item(
            description="No Variants Yet",
            status="Available",
            priority="High",
            user_id=user,
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    response = client.post(
        f"/edit_item/{item_id}",
        data={
            "description": "No Variants Yet",
            "status": "Available",
            "priority": "High",
            "size": "Large",
            "color": "Red",
            "quantity": "3",
        },
        follow_redirects=False,
    )

    assert response.status_code == 302
    with app.app_context():
        updated = db.session.get(Item, item_id)
        assert updated.size == "Large"
        assert updated.color == "Red"
        assert updated.quantity == 3


def test_edit_item_remove_variants(client, app, user):
    """Test that editing an item can remove variant values by leaving fields empty."""
    login_via_post(client, "test@example.com")
    with app.app_context():
        item = Item(
            description="Has Variants",
            status="Available",
            priority="High",
            user_id=user,
            size="XL",
            color="Green",
            quantity=5,
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    response = client.post(
        f"/edit_item/{item_id}",
        data={
            "description": "Has Variants",
            "status": "Available",
            "priority": "High",
            "size": "",
            "color": "",
            "quantity": "",
        },
        follow_redirects=False,
    )

    assert response.status_code == 302
    with app.app_context():
        updated = db.session.get(Item, item_id)
        assert updated.size is None
        assert updated.color is None
        assert updated.quantity is None


def test_submit_item_quantity_below_minimum_shows_error(client, user):
    """Test that quantity less than 1 shows validation error."""
    login_via_post(client, "test@example.com")

    response = client.post(
        "/submit_item",
        data={
            "description": "Invalid Quantity",
            "status": "Available",
            "priority": "High",
            "quantity": "0",
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Quantity must be between 1 and 99" in response.data


def test_submit_item_quantity_above_maximum_shows_error(client, user):
    """Test that quantity greater than 99 shows validation error."""
    login_via_post(client, "test@example.com")

    response = client.post(
        "/submit_item",
        data={
            "description": "Too Many",
            "status": "Available",
            "priority": "High",
            "quantity": "100",
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Quantity must be between 1 and 99" in response.data


def test_submit_item_quantity_invalid_number_shows_error(client, user):
    """Test that non-numeric quantity shows validation error."""
    login_via_post(client, "test@example.com")

    response = client.post(
        "/submit_item",
        data={
            "description": "Bad Quantity",
            "status": "Available",
            "priority": "High",
            "quantity": "abc",
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Quantity must be a valid number" in response.data


def test_edit_item_quantity_validation_error(client, app, user):
    """Test that editing with invalid quantity shows validation error."""
    login_via_post(client, "test@example.com")
    with app.app_context():
        item = Item(
            description="Edit Quantity Test",
            status="Available",
            priority="High",
            user_id=user,
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    response = client.post(
        f"/edit_item/{item_id}",
        data={
            "description": "Edit Quantity Test",
            "status": "Available",
            "priority": "High",
            "quantity": "150",
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Quantity must be between 1 and 99" in response.data


def test_submit_item_size_truncated_to_50_chars(client, app, user):
    """Test that size field is truncated to 50 characters."""
    login_via_post(client, "test@example.com")

    long_size = "X" * 100  # 100 characters

    response = client.post(
        "/submit_item",
        data={
            "description": "Long Size Item",
            "status": "Available",
            "priority": "High",
            "size": long_size,
        },
        follow_redirects=False,
    )

    assert response.status_code == 302
    with app.app_context():
        item = Item.query.filter_by(description="Long Size Item").one()
        assert len(item.size) == 50
        assert item.size == "X" * 50


def test_submit_item_color_truncated_to_50_chars(client, app, user):
    """Test that color field is truncated to 50 characters."""
    login_via_post(client, "test@example.com")

    long_color = "B" * 100

    response = client.post(
        "/submit_item",
        data={
            "description": "Long Color Item",
            "status": "Available",
            "priority": "High",
            "color": long_color,
        },
        follow_redirects=False,
    )

    assert response.status_code == 302
    with app.app_context():
        item = Item.query.filter_by(description="Long Color Item").one()
        assert len(item.color) == 50
        assert item.color == "B" * 50


def test_edit_item_quantity_invalid_number_shows_error(client, app, user):
    """Test that editing with non-numeric quantity shows validation error."""
    login_via_post(client, "test@example.com")
    with app.app_context():
        item = Item(
            description="Edit Bad Quantity Test",
            status="Available",
            priority="High",
            user_id=user,
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    response = client.post(
        f"/edit_item/{item_id}",
        data={
            "description": "Edit Bad Quantity Test",
            "status": "Available",
            "priority": "High",
            "quantity": "not_a_number",
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Quantity must be a valid number" in response.data


def test_claim_item_htmx_dashboard_context(client, app, user, other_user):
    """Test claiming item via HTMX from dashboard returns partial with flash."""
    with app.app_context():
        item = Item(
            description="Dashboard Claim Item",
            status="Available",
            priority="Medium",
            user_id=user,
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    login_via_post(client, "other@example.com")

    response = client.post(
        f"/claim_item/{item_id}?context=dashboard",
        headers={"HX-Request": "true"},
    )

    assert response.status_code == 200
    # Should contain dashboard card partial
    assert b"glass-card" in response.data or b"item-card" in response.data


def test_unclaim_item_htmx_dashboard_context(client, app, login, user, other_user):
    """Test unclaiming item via HTMX from dashboard returns partial with flash."""
    with app.app_context():
        item = Item(
            description="Dashboard Unclaim Item",
            status="Claimed",
            priority="Medium",
            user_id=other_user,
            last_updated_by_id=user,  # Current user claimed it
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    response = client.post(
        f"/unclaim_item/{item_id}?context=dashboard",
        headers={"HX-Request": "true"},
    )

    assert response.status_code == 200
    assert b"glass-card" in response.data or b"item-card" in response.data


def test_get_split_modal(client, app, login, other_user):
    """Test that get_split_modal returns modal HTML to a giver."""
    with app.app_context():
        item = Item(
            description="Split Modal Item",
            status="Available",
            priority="Medium",
            user_id=other_user,
            price=100.00,
        )
        db.session.add(item)
        db.session.commit()
        item_id = item.id

    response = client.get(f"/items/{item_id}/split-modal")

    assert response.status_code == 200
    assert b"Split Modal Item" in response.data or b"modal" in response.data


def test_get_split_modal_not_found(client, app, login, user):
    """Test that split modal returns 404 for non-existent item."""
    response = client.get("/items/99999/split-modal")
    assert response.status_code == 404
