"""The gift editor keeps a linked event even after its date passes."""
from datetime import date, timedelta

from playwright.sync_api import expect


# @spec OWN-ITEM-024
def test_edit_keeps_past_event_until_the_owner_explicitly_clears_it(page, browser_app, live_server):
    from models import Event, Item, User, db

    with browser_app.app_context():
        owner = User(name="Past event fixture editor", email="event-editor@example.invalid")
        db.session.add(owner)
        db.session.flush()
        event = Event(name="Last week's celebration", date=date.today() - timedelta(days=7), created_by_id=owner.id)
        db.session.add(event)
        db.session.flush()
        item = Item(description="Gift from the celebration", priority="High", user_id=owner.id, event_id=event.id)
        db.session.add(item)
        db.session.commit()
        item_id, event_id = item.id, event.id

    edit_path = f"/edit_item/{item_id}"
    page.goto(f"{live_server}/login?next={edit_path}")
    name = page.get_by_label("Your name")
    name.fill("Past event fixture editor")
    name.press("Enter")
    expect(page).to_have_url(live_server + edit_path)
    choices = page.get_by_label("Event (optional)")
    expect(choices).to_have_value(str(event_id))
    page.get_by_label("Description").fill("Edited title, same event")
    page.locator("form[data-item-form] button[type=submit]").click()
    expect(page.get_by_role("alert").filter(has_text="Item updated successfully")).to_be_visible()
    with browser_app.app_context():
        assert db.session.get(Item, item_id).event_id == event_id

    page.goto(live_server + edit_path)
    choices.select_option("")
    page.locator("form[data-item-form] button[type=submit]").click()
    expect(page.get_by_role("alert").filter(has_text="Item updated successfully")).to_be_visible()
    with browser_app.app_context():
        item = db.session.get(Item, item_id)
        assert item.event_id is None
        assert item.description == "Edited title, same event"
