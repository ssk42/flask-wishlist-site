"""Browser tests for Notifications functionality."""
import uuid
import time
import re
import pytest
from playwright.sync_api import expect


def test_notifications_page_renders(page, live_server):
    """Test notifications page renders for logged in user."""
    user_email = f"user+{uuid.uuid4().hex[:8]}@example.com"

    page.goto(f"{live_server}/register")
    page.fill('input[name="name"]', "Notif User")
    page.fill('input[name="email"]', user_email)
    page.click('button[type="submit"]')
    page.goto(f"{live_server}/login")
    page.fill('input[name="name"]', "Notif User")
    page.click('button[type="submit"]')

    page.goto(f"{live_server}/notifications")
    expect(page.locator('h1:has-text("Notifications")')).to_be_visible()


def test_notifications_requires_login(page, live_server):
    """Test notifications page redirects to login when not authenticated."""
    page.goto(f"{live_server}/notifications")
    expect(page).to_have_url(f"{live_server}/login?next=%2Fnotifications")


# @spec GIV-SEC-003, GIV-SEC-004, GIV-SEC-006
def test_notification_generated_on_comment(page, live_server, browser_app):
    """Only previous commenters get the actual notification and gift link."""
    from models import Item, Notification, User, db
    from urllib.parse import urlsplit
    with browser_app.app_context():
        owner = User(name='Fixture owner', email='notification-owner@example.invalid')
        first = User(name='Commenter One', email='notification-first@example.invalid')
        second = User(name='Commenter Two', email='notification-second@example.invalid')
        db.session.add_all([owner, first, second]); db.session.flush()
        gift = Item(description='Notification fixture gift', user_id=owner.id)
        db.session.add(gift); db.session.commit()
        gift_id, first_id = gift.id, first.id
    detail=live_server+f'/items/{gift_id}'
    page.route(lambda url: urlsplit(url).scheme in ('http','https') and urlsplit(url).netloc != urlsplit(live_server).netloc,lambda route: route.abort())

    def login_as(name, next_path):
        page.goto(live_server+'/login?next='+next_path)
        field=page.get_by_label('Your name'); field.fill(name); field.press('Enter')
        expect(page).to_have_url(live_server+next_path)

    def post_comment(text):
        card=page.locator(f'#item-card-{gift_id}')
        card.get_by_role('button',name=re.compile('Comments')).click()
        card.get_by_placeholder('Secret comment...').fill(text)
        with page.expect_response(lambda r: urlsplit(r.url).path==f'/item/{gift_id}/comment' and r.request.method=='POST') as posted:
            card.get_by_role('button',name='Post',exact=True).click()
        assert posted.value.status==302
        expect(page).to_have_url(detail)
        card.get_by_role('button',name=re.compile('Comments')).click()
        expect(card.get_by_text(text,exact=False)).to_be_visible()

    login_as('Commenter One',f'/items/{gift_id}')
    post_comment('First comment fixture')
    page.goto(live_server+'/notifications')
    expect(page.get_by_text('No notifications yet.',exact=True)).to_be_visible()
    page.goto(live_server+'/logout')
    login_as('Commenter Two',f'/items/{gift_id}')
    card=page.locator(f'#item-card-{gift_id}')
    with page.expect_response(lambda r: urlsplit(r.url).path==f'/items/{gift_id}/modal') as response:
        card.get_by_role('button',name='Quick View',exact=True).click()
    assert response.value.status == 200
    modal=page.locator('#quickViewModal')
    expect(modal).to_be_visible(timeout=7000)
    modal.get_by_text('Claim This Item',exact=True).click(timeout=7000)
    expect(modal).not_to_be_visible()
    expect(card.get_by_text('Unclaim',exact=True)).to_be_visible()
    # A real card replacement must retain detail context for the next comment.
    post_comment('Second comment fixture')
    page.goto(live_server+'/notifications')
    expect(page.get_by_text('No notifications yet.',exact=True)).to_be_visible()
    page.goto(live_server+'/logout')
    login_as('Commenter One','/notifications')
    notifications=page.locator('.list-group-item')
    expect(notifications).to_have_count(1)
    expect(notifications.first).to_contain_text('Commenter Two commented on an item for Fixture owner: Notification fixture gift')
    expect(notifications.first).to_have_attribute('href',f'/items/{gift_id}')
    notifications.first.click()
    expect(page).to_have_url(detail)
    expect(page.locator(f'#item-card-{gift_id}')).to_be_visible()
    page.goto(live_server+'/logout')
    login_as('Fixture owner','/notifications')
    expect(page.get_by_text('No notifications yet.',exact=True)).to_be_visible()
    page.goto(detail)
    expect(page.get_by_text('Second comment fixture',exact=False)).to_have_count(0)
    with browser_app.app_context():
        notes=Notification.query.all()
        assert len(notes)==1 and notes[0].user_id==first_id and notes[0].link==f'/items/{gift_id}'


def test_notifications_empty_state(page, live_server):
    """Test notifications page shows empty state when no notifications."""
    user_email = f"user+{uuid.uuid4().hex[:8]}@example.com"

    page.goto(f"{live_server}/register")
    page.fill('input[name="name"]', "Empty Notif User")
    page.fill('input[name="email"]', user_email)
    page.click('button[type="submit"]')
    page.goto(f"{live_server}/login")
    page.fill('input[name="name"]', "Empty Notif User")
    page.click('button[type="submit"]')

    page.goto(f"{live_server}/notifications")
    # Should show some indication of no notifications
    expect(page.locator('h1:has-text("Notifications")')).to_be_visible()


@pytest.mark.parametrize('delivery', ['beacon', 'fallback'])
def test_notification_click_marks_read_with_real_csrf(page, live_server, browser_app, monkeypatch, delivery):
    from models import Item, Notification, User, db
    from config import ProductionConfig
    from urllib.parse import urlsplit
    monkeypatch.setitem(browser_app.config, 'SECURITY_HEADERS', ProductionConfig.SECURITY_HEADERS)
    with browser_app.app_context():
        viewer=User(name='Read fixture',email='read-fixture@example.invalid')
        owner=User(name='Gift fixture',email='gift-fixture@example.invalid')
        db.session.add_all([viewer,owner]); db.session.flush()
        gift=Item(description='Linked target fixture',user_id=owner.id); db.session.add(gift); db.session.flush()
        note=Notification(user_id=viewer.id,message='Fixture unread note',link=f'/items#item-{gift.id}')
        db.session.add(note); db.session.commit(); note_id,item_id=note.id,gift.id
    page.route(lambda url: urlsplit(url).scheme in ('http','https') and urlsplit(url).netloc != urlsplit(live_server).netloc,lambda route: route.abort())
    if delivery == 'fallback':
        page.add_init_script('Object.defineProperty(navigator, "sendBeacon", {value: () => false, configurable: true})')
    page.goto(live_server+'/login?next=/items')
    name=page.get_by_label('Your name'); name.fill('Read fixture'); name.press('Enter')
    expect(page).to_have_url(live_server+'/items')
    page.goto(live_server+'/items?q=does-not-match')
    page.goto(live_server+'/notifications')
    page.get_by_text('Fixture unread note',exact=True).click()
    expect(page).to_have_url(live_server+f'/items/{item_id}')
    expect(page.locator(f'#item-card-{item_id}')).to_be_visible()
    # Unload beacons may not produce a Playwright page response event. Poll the
    # actual synthetic persisted receipt, not an arbitrary sleep or stub.
    deadline=time.monotonic()+5
    while time.monotonic()<deadline:
        with browser_app.app_context():
            if db.session.get(Notification,note_id).is_read:
                break
        time.sleep(.05)
    else: pytest.fail('real CSRF-protected read receipt was not persisted')
    page.get_by_role('link',name='Back to gifts').click()
    expect(page.get_by_role('searchbox',name='Search items by description')).to_have_value('does-not-match')
    expect(page.locator(f'#item-card-{item_id}')).to_have_count(0)


def test_notification_receipt_failure_does_not_block_navigation(page, live_server, browser_app):
    from models import Notification, User, db
    from urllib.parse import urlsplit
    with browser_app.app_context():
        viewer=User(name='Receipt failure',email='receipt-failure@example.invalid'); db.session.add(viewer); db.session.flush()
        note=Notification(user_id=viewer.id,message='Receipt failure fixture',link='/items'); db.session.add(note); db.session.commit(); note_id=note.id
    page.add_init_script('Object.defineProperty(navigator, "sendBeacon", {value: () => false, configurable: true})')
    page.route(lambda url: urlsplit(url).scheme in ('http','https') and urlsplit(url).netloc != urlsplit(live_server).netloc,lambda route: route.abort())
    page.route(f'**/notifications/read/{note_id}',lambda route:route.abort())
    page.goto(live_server+'/login?next=/notifications')
    name=page.get_by_label('Your name'); name.fill('Receipt failure'); name.press('Enter')
    expect(page).to_have_url(live_server+'/notifications')
    page.get_by_text('Receipt failure fixture',exact=True).click()
    expect(page).to_have_url(live_server+'/items',timeout=4000)
    with browser_app.app_context(): assert not db.session.get(Notification,note_id).is_read
