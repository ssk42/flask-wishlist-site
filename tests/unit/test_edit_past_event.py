"""An unrelated gift edit must not unlink a past event."""
from datetime import date, timedelta

import pytest

from models import Event, Item, db


@pytest.fixture
def event_gift(app, login):
    with app.app_context():
        past = Event(name="Last week's birthday", date=date.today() - timedelta(days=7), created_by_id=login)
        unrelated = Event(name="Unrelated past event", date=date.today() - timedelta(days=14), created_by_id=login)
        upcoming = Event(name="Next week's birthday", date=date.today() + timedelta(days=7), created_by_id=login)
        db.session.add_all([past, unrelated, upcoming])
        db.session.flush()
        gift = Item(description="Existing gift", user_id=login, event_id=past.id)
        db.session.add(gift)
        db.session.commit()
        return gift.id, past.id, upcoming.id, unrelated.id


# @spec OWN-ITEM-024
def test_edit_lists_only_upcoming_events_and_the_already_linked_past_event(client, event_gift):
    gift_id, past_id, upcoming_id, unrelated_id = event_gift
    edit = client.get(f"/edit_item/{gift_id}")
    assert (
        f'<option value="{past_id}" selected>' in edit.get_data(as_text=True)
    ), "The linked past event must still be selected"
    body = edit.get_data(as_text=True)
    assert f'<option value="{upcoming_id}"' in body
    assert f'<option value="{unrelated_id}"' not in body


# @spec OWN-ITEM-024
def test_add_does_not_offer_past_events(client, event_gift):
    _, past_id, upcoming_id, unrelated_id = event_gift
    body = client.get("/submit_item").get_data(as_text=True)
    assert f'<option value="{upcoming_id}"' in body
    assert f'<option value="{past_id}"' not in body
    assert f'<option value="{unrelated_id}"' not in body


@pytest.mark.parametrize("choice", ["omitted", "preserved", "cleared", "upcoming"])
# @spec OWN-ITEM-024
def test_saving_a_gift_edit_respects_the_event_choice(client, app, event_gift, choice):
    gift_id, past_id, upcoming_id, _ = event_gift
    payload = {"description": "Updated gift", "priority": "High"}
    if choice != "omitted":
        payload["event_id"] = {"preserved": str(past_id), "cleared": "", "upcoming": str(upcoming_id)}[choice]

    response = client.post(f"/edit_item/{gift_id}", data=payload)
    assert response.status_code == 302
    with app.app_context():
        gift = db.session.get(Item, gift_id)
        assert gift.description == "Updated gift"
        assert gift.event_id == {"omitted": past_id, "preserved": past_id, "cleared": None, "upcoming": upcoming_id}[choice]
