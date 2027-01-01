"""Web and API item searches treat SQL pattern characters as ordinary text."""
import re
from datetime import datetime, timezone

from bs4 import BeautifulSoup
import pytest
from models import Item, db


@pytest.fixture
def gift_ids(app, user, other_user):
    with app.app_context():
        rows = [
            Item(description='50% Sale', user_id=user, status='Claimed', last_updated_by_id=other_user),
            Item(description='500 Sale', user_id=other_user, status='Available'),
            Item(description='Size_L Shirt', user_id=other_user, status='Available'),
            Item(description='SizeXL Shirt', user_id=other_user, status='Available'),
            Item(description='A/B Adapter', user_id=other_user, status='Available'),
            Item(description='A\\B Adapter', user_id=other_user, status='Available'),
            Item(description='Archived 50% Sale', user_id=user, status='Available', archived_at=datetime.now(timezone.utc)),
            Item(description='Their 50% Sale', user_id=other_user, status='Available', archived_at=datetime.now(timezone.utc)),
        ]
        db.session.add_all(rows); db.session.commit()
        return [row.id for row in rows]


def card_ids(response):
    assert response.status_code == 200
    soup = BeautifulSoup(response.data, 'html.parser')
    return {int(node['id'].split('-')[-1]) for node in soup.find_all(id=re.compile(r'^item-card-\d+$'))}


QUERIES = [('50%',0), ('%',0), ('size_l',2), ('_',2), ('a/b',4), ('a\\b',5)]


# @spec VW-FEED-005
@pytest.mark.parametrize('query, expected_index', QUERIES)
def test_web_literal_substring_and_retained_filter(client, login, gift_ids, query, expected_index):
    expected = {gift_ids[expected_index]}
    assert card_ids(client.get('/items', query_string={'q': query})) == expected
    assert card_ids(client.get('/items')) == expected


# @spec VW-FEED-005, OWN-ITEM-012
@pytest.mark.parametrize('query, expected_index', QUERIES)
def test_api_literal_substring_and_owner_mask(client, gift_ids, query, expected_index):
    login = client.post('/api/v1/auth/login', json={'email':'test@example.com','family_code':'testsecret'})
    headers = {'Authorization': f"Bearer {login.get_json()['token']}"}
    response = client.get('/api/v1/items', query_string={'q':query}, headers=headers)
    assert response.status_code == 200
    items = response.get_json()['items']
    assert {item['id'] for item in items} == {gift_ids[expected_index]}
    if expected_index == 0:
        assert 'status' not in items[0] and 'last_updated_by' not in items[0]


def test_web_archived_scope_and_literal_query_remain_owner_only(client, login, gift_ids):
    response=client.get('/items', query_string={'status_filter':'Archived','q':'50%'})
    assert card_ids(response) == {gift_ids[6]}
