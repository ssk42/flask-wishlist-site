"""Saved gifts stay discoverable while the user's filter state is preserved."""
from urllib.parse import parse_qs, urlsplit


# @spec VW-UI-012
def test_save_under_search_filter_provides_an_unfiltered_way_to_find_gift(client, login):
    client.get("/items", query_string={"q": "not a matching fixture title"})
    saved = client.post("/submit_item", data={"description": "A fixture gift"})
    assert saved.status_code == 302
    destination = urlsplit(saved.headers["Location"])
    assert destination.path == "/items"
    assert parse_qs(destination.query)["q"] == ["not a matching fixture title"]

    filtered = client.get(saved.headers["Location"])
    assert b"Item added to your wishlist!" in filtered.data
    assert b"Filters may hide it here. Find it in My Requests." in filtered.data
    assert b"A fixture gift" not in filtered.data

    my_requests = client.get("/my-requests")
    assert b"A fixture gift" in my_requests.data


def test_saving_without_a_visibility_filter_has_no_filter_warning(client, login):
    client.get("/items", query_string={"sort_by": "price"})
    filtered = client.post("/submit_item", data={"description": "A fixture gift"}, follow_redirects=True)
    assert b"Item added to your wishlist!" in filtered.data
    assert b"Filters may hide it here" not in filtered.data
    assert b"A fixture gift" in filtered.data
