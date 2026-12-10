"""Only the exact current page is marked in each navigation layout."""

import pytest
from bs4 import BeautifulSoup
from flask import url_for


@pytest.mark.parametrize(
    ("endpoint", "in_mobile"),
    [
        ("dashboard.index", True),
        ("items.items_list", True),
        ("items.my_requests", True),
        ("items.my_claims", True),
        ("events.events_list", False),
        ("social.notifications", True),
        ("items.submit_item", False),
    ],
)
def test_current_navigation_matches_the_requested_page(client, login, endpoint, in_mobile):
    with client.application.test_request_context():
        path = url_for(endpoint)
    response = client.get(path)
    assert response.status_code == 200

    markup = BeautifulSoup(response.data, "html.parser")
    _assert_link_state(markup.select_one(".sidebar"), path, endpoint != "items.submit_item")
    _assert_link_state(markup.select_one(".mobile-tabs"), path, in_mobile)


def test_login_is_current_in_both_guest_navigation_layouts(client):
    response = client.get("/login")
    assert response.status_code == 200

    markup = BeautifulSoup(response.data, "html.parser")
    _assert_link_state(markup.select_one(".sidebar"), "/login", True)
    _assert_link_state(markup.select_one(".mobile-tabs"), "/login", True)


def _assert_link_state(container, path, is_current):
    expected = [path] if is_current else []
    assert [link["href"] for link in container.select("a.active")] == expected
    assert [link["href"] for link in container.select('a[aria-current="page"]')] == expected
