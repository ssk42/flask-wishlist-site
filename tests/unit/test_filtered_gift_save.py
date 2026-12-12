"""Saved gifts stay discoverable while the user's filter state is preserved."""
from datetime import date, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest

from models import Event, db


# @spec VW-UI-012
@pytest.mark.parametrize("key,value", [
    ("q", "not a matching fixture title"),
    ("user_filter", None),
    ("event_filter", None),
    ("status_filter", "Purchased"),
    ("status_filter", "Archived"),
    ("priority_filter", "Low"),
])
def test_save_under_filter_provides_an_unfiltered_way_to_find_gift(client, login, other_user, app, key, value):
    if key == "user_filter":
        value = str(other_user)
    if key == "event_filter":
        with app.app_context():
            event = Event(name="Fixture party", date=date.today() + timedelta(days=30), created_by_id=login)
            db.session.add(event)
            db.session.commit()
            value = str(event.id)
    client.get("/items", query_string={key: value})
    saved = client.post("/submit_item", data={"description": "A fixture gift"})
    assert saved.status_code == 302
    destination = urlsplit(saved.headers["Location"])
    assert destination.path == "/items"
    assert parse_qs(destination.query)[key] == [value]

    filtered = client.get(saved.headers["Location"])
    assert b"Item added to your wishlist!" in filtered.data
    assert b"Filters may hide it here." in filtered.data
    assert b'href="/my-requests">Find it in My Requests</a>' in filtered.data
    assert b"A fixture gift" not in filtered.data

    my_requests = client.get("/my-requests")
    assert b"A fixture gift" in my_requests.data
    assert b"Find it in My Requests" not in my_requests.data  # Flash was consumed.


@pytest.mark.parametrize("query", [{}, {"sort_by": "price"}, {"sort_order": "desc"}])
def test_saving_without_a_visibility_filter_has_no_filter_warning(client, login, query):
    client.get("/items", query_string=query)
    filtered = client.post("/submit_item", data={"description": "A fixture gift"}, follow_redirects=True)
    assert b"Item added to your wishlist!" in filtered.data
    assert b"Filters may hide it here" not in filtered.data
    assert b"Find it in My Requests" not in filtered.data
    assert b"A fixture gift" in filtered.data
