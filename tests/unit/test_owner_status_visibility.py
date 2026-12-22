"""Status-based list views must not reveal the status of the viewer's gifts."""

import pytest
from bs4 import BeautifulSoup

from models import Item, db


@pytest.fixture
def gifts(app, user, other_user):
    with app.app_context():
        self_a = Item(description="Own alpha fixture", user_id=user, status="Available", price=100)
        self_z = Item(description="Own zulu fixture", user_id=user, status="Purchased", price=300)
        other_available = Item(description="Other available fixture", user_id=other_user, status="Available", price=25)
        other_claimed = Item(description="Other claimed fixture", user_id=other_user, status="Claimed", price=50)
        db.session.add_all([self_a, self_z, other_available, other_claimed])
        db.session.commit()
        return self_a.id, self_z.id, other_available.id, other_claimed.id


def _page(client, **query):
    response = client.get("/items", query_string=query)
    assert response.status_code == 200
    return BeautifulSoup(response.data, "html.parser")


def _cards(markup):
    return [int(card["id"].removeprefix("item-card-")) for card in markup.select("[id^='item-card-']")]


@pytest.mark.parametrize("status", ["Available", "Claimed", "Purchased", "Splitting", "Received"])
def test_status_filter_lists_only_gifts_to_give(client, login, gifts, status):
    expected = {"Available": [gifts[2]], "Claimed": [gifts[3]]}.get(status, [])
    markup = _page(client, status_filter=status)
    assert _cards(markup) == expected


@pytest.mark.parametrize("status", ["Claimed", "Purchased", "Received", "Splitting"])
@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_own_state_does_not_affect_status_order_or_totals(client, app, login, gifts, status, direction):
    def snapshot():
        markup = _page(client, sort_by="status", sort_order=direction)
        stats = {c.select_one(".stat-label").get_text(strip=True):
                 (c.select_one(".stat-value").get_text(strip=True),
                  c.select_one(".stat-secondary").get_text(strip=True))
                 for c in markup.select(".stat-card")}
        return _cards(markup), stats

    before, before_stats = snapshot()
    with app.app_context():
        db.session.get(Item, gifts[0]).status = status
        db.session.get(Item, gifts[1]).status = "Available"
        db.session.commit()

    after, after_stats = snapshot()
    assert before == after
    assert set(after) == set(gifts)
    assert after_stats == before_stats
    assert after_stats["Available"] == ("1", "$25")
    assert after_stats["Claimed"] == ("1", "$50")


def test_own_gifts_remain_visible_in_requests_and_non_status_list(client, login, user, gifts):
    assert _cards(_page(client, user_filter=user)) == list(gifts[:2])
    requests = client.get("/my-requests")
    assert requests.status_code == 200
    assert set(_cards(BeautifulSoup(requests.data, "html.parser"))) == set(gifts[:2])
