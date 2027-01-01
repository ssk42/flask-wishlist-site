"""Existing/new item notification links locate the active gift without losing filters."""
from datetime import datetime, timezone
from models import Comment, Item, Notification, db


def test_legacy_item_notification_normalizes_in_web_and_api(client, app, login, user, other_user):
    with app.app_context():
        gift=Item(description='Target notification gift',user_id=other_user)
        db.session.add(gift); db.session.flush(); item_id=gift.id
        db.session.add(Notification(user_id=user,message='Fixture notification',link=f'/items#item-{item_id}'))
        db.session.commit()
    assert f'href="/items/{item_id}"'.encode() in client.get('/notifications').data
    token=client.post('/api/v1/auth/login',json={'email':'test@example.com','family_code':'testsecret'}).get_json()['token']
    response=client.get('/api/v1/notifications',headers={'Authorization':f'Bearer {token}'})
    assert response.get_json()['notifications'][0]['link']==f'/items/{item_id}'


def test_item_detail_preserves_filters_and_masks_owner(client, app, login, user, other_user):
    with app.app_context():
        gift=Item(description='Own active fixture',user_id=user,status='Claimed',last_updated_by_id=other_user)
        other=Item(description='Hidden by current search',user_id=other_user)
        archived=Item(description='Archived fixture',user_id=other_user,archived_at=datetime.now(timezone.utc))
        db.session.add_all([gift,other,archived]); db.session.flush(); ids=(gift.id,other.id,archived.id)
        db.session.add(Comment(item_id=gift.id,user_id=other_user,text='Secret coordination fixture'))
        db.session.commit()
    client.get('/items',query_string={'q':'does-not-match'})
    response=client.get(f'/items/{ids[0]}')
    assert response.status_code==200
    assert b'Own active fixture' in response.data and b'Secret coordination fixture' not in response.data
    assert b'Claimed by Other User' not in response.data
    assert f'id="item-card-{ids[0]}"'.encode() in response.data
    assert client.get(f'/items/{ids[1]}').status_code==200
    assert client.get(f'/items/{ids[2]}').status_code==404
    assert client.get('/items/999999').status_code==404
    with client.session_transaction() as session: assert session['q']=='does-not-match'


def test_notification_link_only_normalizes_known_legacy_item_anchors():
    from services.notification_service import notification_link
    assert notification_link('/items#item-42') == '/items/42'
    for path in ('/items/42','/items?status=Archived','/events/7','/my-claims','/items#item-42-extra','/items#other-42','/activity'):
        assert notification_link(path)==path
