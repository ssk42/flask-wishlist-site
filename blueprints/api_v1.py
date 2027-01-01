"""JSON API v1 for native clients (iOS app).

Auth: 'Authorization: Bearer <token>' resolved by the app-level
request_loader. The before_request gate below rejects everything
unauthenticated except login. CSRF is exempted at registration time
in app.py (token auth replaces it).
"""

import hmac

from flask import Blueprint, current_app, g, jsonify, request
from flask_login import current_user
from sqlalchemy import func
from sqlalchemy.orm import joinedload

from extensions import limiter
from models import Device, Event, Item, Notification, User, db
from services.api_auth import issue_token, revoke_token
from services.api_serializers import serialize_event, serialize_item, serialize_notification, serialize_user
from config import PRIORITY_CHOICES
from services import item_service
from services.form_validators import FormValidator, validate_item_fields
from services.item_service import ItemActionError

bp = Blueprint('api_v1', __name__, url_prefix='/api/v1')

PUBLIC_ENDPOINTS = {'api_v1.login'}


def _json_error(status, code, message=None):
    payload = {'error': code}
    if message:
        payload['message'] = message
    return jsonify(payload), status


@bp.before_request
def require_token_auth():
    if request.endpoint in PUBLIC_ENDPOINTS:
        return None
    # A security gate must reflect THIS request's credentials, never a
    # current_user cached earlier in the same app context. In production each
    # request gets its own app context, so this pop is a no-op; it only matters
    # under the test harness (one shared app context per test), where it forces
    # re-resolution via the request_loader so a just-revoked token is rejected.
    g.pop('_login_user', None)
    if not current_user.is_authenticated:
        return _json_error(401, 'unauthorized')
    return None


@bp.route('/auth/login', methods=['POST'])
@limiter.limit('5 per minute')
def login():
    data = request.get_json(silent=True) or {}
    email = (data.get('email') or '').strip().lower()
    supplied_code = data.get('family_code') or ''
    family_code = current_app.config.get('FAMILY_PASSWORD') or ''

    if not supplied_code or not family_code:
        return _json_error(401, 'invalid_family_code')

    if not hmac.compare_digest(supplied_code.encode(), family_code.encode()):
        return _json_error(401, 'invalid_family_code')

    user = User.query.filter_by(email=email).first()
    if user is None:
        current_app.logger.warning(f'API login failed for email: {email}')
        return _json_error(401, 'unknown_email')

    current_app.logger.info(f'API login: {email} (user_id={user.id})')
    return jsonify({'token': issue_token(user.id), 'user': serialize_user(user)})


@bp.route('/auth/logout', methods=['POST'])
def logout():
    auth_header = request.headers.get('Authorization', '')
    revoke_token(auth_header[len('Bearer '):] if auth_header.startswith('Bearer ') else None)
    return jsonify({'ok': True})


@bp.route('/me', methods=['GET'])
def me():
    # @spec IOS-NET-012
    """Profile for session restore: the token's own user (no roster counts)."""
    return jsonify({'user': serialize_user(current_user)})


@bp.route('/users', methods=['GET'])
def list_users():
    # @spec OWN-ITEM-012
    counts = dict(
        db.session.query(Item.user_id, func.count(Item.id)).filter(Item.archived_at.is_(None)).group_by(Item.user_id).all()
    )
    users = User.query.order_by(User.name).all()
    return jsonify({'users': [serialize_user(u, item_count=counts.get(u.id, 0)) for u in users]})


@bp.route('/events', methods=['GET'])
def list_events():
    # @spec OWN-EVT-001, OWN-EVT-010
    """All events, family-visible (no user filter); item counts exclude archived."""
    events = (
        Event.query.options(joinedload(Event.created_by))
        .order_by(Event.date.asc(), Event.id.asc())
        .all()
    )
    counts = dict(
        db.session.query(Item.event_id, func.count(Item.id))
        .filter(Item.event_id.isnot(None), Item.archived_at.is_(None))
        .group_by(Item.event_id)
        .all()
    )
    return jsonify({'events': [serialize_event(e, item_count=counts.get(e.id, 0)) for e in events]})


@bp.route('/events/<int:event_id>', methods=['GET'])
def get_event(event_id):
    # @spec OWN-EVT-001, OWN-EVT-011
    """Single event with its (non-archived) items, surprise protection applied."""
    event = (
        Event.query.options(joinedload(Event.created_by))
        .filter_by(id=event_id)
        .first()
    )
    if event is None:
        return _json_error(404, 'not_found')
    items = (
        Item.query.options(joinedload(Item.last_updated_by))
        .filter(Item.event_id == event.id, Item.archived_at.is_(None))
        .order_by(Item.created_at.desc(), Item.id.desc())
        .all()
    )
    return jsonify({
        'event': serialize_event(event, item_count=len(items)),
        'items': [serialize_item(i, current_user) for i in items],
    })

def _validated_event_fields(data, partial=False):
    """Run the shared web event validations over a JSON payload.

    Create validates name + date (both required); patch validates only the
    keys present so partial updates work. Returns (fields_dict, errors_list).
    """
    validator = FormValidator(_stringified(data))
    name = event_date = None
    if not partial or 'name' in data:
        name = validator.required('name', 'Event name is required.')
    if not partial or 'date' in data:
        event_date = validator.parse_date('date', required=True,
                                          error_message='Event date is required.',
                                          format_error='Invalid date format. Please use YYYY-MM-DD.')
    if not validator.is_valid():
        return None, validator.errors
    fields = {}
    if not partial or 'name' in data:
        fields['name'] = name
    if not partial or 'date' in data:
        fields['date'] = event_date
    return fields, None


@bp.route('/events', methods=['POST'])
def create_event():
    # @spec OWN-EVT-012
    """Create an event owned by the token's user."""
    data = request.get_json(silent=True) or {}
    fields, errors = _validated_event_fields(data)
    if errors:
        return jsonify({'errors': errors}), 400
    event = Event(name=fields['name'], date=fields['date'],
                  created_by_id=current_user.id)
    db.session.add(event)
    db.session.commit()
    current_app.logger.info(f'API event created by user_id={current_user.id}: {event.name[:50]}')
    return jsonify({'event': serialize_event(event, item_count=0)}), 201


@bp.route('/events/<int:event_id>', methods=['PATCH'])
def update_event(event_id):
    # @spec OWN-EVT-013
    """Partial event update; creator-only."""
    event = db.session.get(Event, event_id)
    if event is None:
        return _json_error(404, 'not_found')
    if event.created_by_id != current_user.id:
        return _json_error(403, 'forbidden')
    data = request.get_json(silent=True) or {}
    fields, errors = _validated_event_fields(data, partial=True)
    if errors:
        return jsonify({'errors': errors}), 400
    for key, value in fields.items():
        setattr(event, key, value)
    db.session.commit()
    count = Item.query.filter(
        Item.event_id == event.id, Item.archived_at.is_(None)).count()
    return jsonify({'event': serialize_event(event, item_count=count)})


@bp.route('/events/<int:event_id>', methods=['DELETE'])
def delete_event(event_id):
    # @spec OWN-EVT-014
    """Delete an event; associated items survive with event_id nulled."""
    event = db.session.get(Event, event_id)
    if event is None:
        return _json_error(404, 'not_found')
    if event.created_by_id != current_user.id:
        return _json_error(403, 'forbidden')
    Item.query.filter_by(event_id=event_id).update({'event_id': None})
    db.session.delete(event)
    db.session.commit()
    return jsonify({'ok': True})


@bp.route('/items', methods=['GET'])
def list_items():
    # @spec OWN-ITEM-012
    query = Item.query.options(joinedload(Item.last_updated_by))\
        .filter(Item.archived_at.is_(None))

    user_id = request.args.get('user_id', type=int)
    status = request.args.get('status')
    category = request.args.get('category')
    q = request.args.get('q')

    if user_id:
        query = query.filter(Item.user_id == user_id)
    if status:
        # Surprise protection: a status filter must never reveal the status
        # of the viewer's own items by their inclusion in the result set.
        query = query.filter(Item.status == status, Item.user_id != current_user.id)
    if category:
        query = query.filter(Item.category == category)
    if q:
        # Match the web list's literal case-insensitive description search.
        query = query.filter(Item.description.icontains(q, autoescape=True))

    items = query.order_by(Item.created_at.desc(), Item.id.desc()).all()
    return jsonify({'items': [serialize_item(i, current_user) for i in items]})


@bp.route('/my-claims', methods=['GET'])
def my_claims():
    # @spec OWN-ITEM-012
    items = (
        Item.query.options(joinedload(Item.user), joinedload(Item.last_updated_by))
        .filter(
            Item.last_updated_by_id == current_user.id,
            Item.status.in_(['Claimed', 'Purchased']),
            Item.user_id != current_user.id,
            Item.archived_at.is_(None),
        )
        .order_by(Item.user_id, Item.description)
        .all()
    )
    return jsonify({'items': [serialize_item(i, current_user) for i in items]})


def _get_item_or_none(item_id):
    # @spec OWN-ITEM-012, OWN-ITEM-013
    item = db.session.get(Item, item_id)
    if item is not None and item.archived_at is not None:
        return None
    return item


def _stringified(data):
    """JSON payloads carry numbers; FormValidator expects form-style strings."""
    return {k: ('' if v is None else str(v)) for k, v in data.items()}


def _validated_item_fields(data):
    """Run the shared web validations over a JSON payload.

    Returns (fields_dict, errors_list); exactly one is meaningful.
    """
    validator = FormValidator(_stringified(data))
    description = validator.required('description', 'A description is required.')
    link = validator.optional('link')
    image_url = validator.optional('image_url')
    category = validator.optional('category')
    priority = validator.choice('priority', PRIORITY_CHOICES, default=PRIORITY_CHOICES[0])
    event_id = validator.parse_int('event_id')
    price = validator.parse_float('price', 'Price must be a valid number.')
    size = validator.optional('size', max_length=50)
    color = validator.optional('color', max_length=50)
    quantity = validator.parse_int('quantity', 'Quantity must be a valid number.',
                                   min_value=1, max_value=99,
                                   range_error='Quantity must be between 1 and 99.')
    validate_item_fields(validator, description, link, image_url, price, event_id)
    if not validator.is_valid():
        return None, validator.errors
    return {
        'description': description, 'link': link, 'image_url': image_url,
        'category': category, 'priority': priority, 'event_id': event_id,
        'price': price, 'size': size, 'color': color, 'quantity': quantity,
    }, None


@bp.route('/items', methods=['POST'])
def create_item():
    data = request.get_json(silent=True) or {}
    fields, errors = _validated_item_fields(data)
    if errors:
        return jsonify({'errors': errors}), 400

    item = Item(user_id=current_user.id, status='Available', **fields)
    db.session.add(item)
    db.session.commit()
    current_app.logger.info(f'API item created by user_id={current_user.id}: {item.description[:50]}')
    return jsonify({'item': serialize_item(item, current_user)}), 201


@bp.route('/items/<int:item_id>', methods=['GET'])
def get_item(item_id):
    # @spec IOS-NET-013, OWN-ITEM-012
    """Single-item fetch with its owner, for deep-link routing.
    Surprise protection is enforced by serialize_item (omits status/last_updated_by
    for the viewer's own item)."""
    item = (
        Item.query.options(joinedload(Item.last_updated_by), joinedload(Item.user))
        .filter(Item.id == item_id).first()
    )
    if item is None or item.archived_at is not None:
        return _json_error(404, 'not_found')
    return jsonify({
        'item': serialize_item(item, current_user),
        'owner': serialize_user(item.user),
    })


@bp.route('/items/<int:item_id>', methods=['PATCH'])
def update_item(item_id):
    item = _get_item_or_none(item_id)
    if item is None:
        return _json_error(404, 'not_found')
    if item.user_id != current_user.id:
        return _json_error(403, 'forbidden')

    # Merge current values with the patch so partial updates validate correctly.
    merged = {
        'description': item.description, 'link': item.link, 'image_url': item.image_url,
        'category': item.category, 'priority': item.priority, 'event_id': item.event_id,
        'price': item.price, 'size': item.size, 'color': item.color,
        'quantity': item.quantity,
    }
    patch = request.get_json(silent=True) or {}
    merged.update(patch)
    fields, errors = _validated_item_fields(merged)
    if errors:
        return jsonify({'errors': errors}), 400

    # Only persist fields the patch actually sent. Validation ran over the full
    # merged dict for context, but choice()/optional() coercion can rewrite
    # fields the patch never touched (e.g. a stored priority of None becomes the
    # default), which would silently lose the item's real value.
    for key, value in fields.items():
        if key in patch:
            setattr(item, key, value)
    db.session.commit()
    return jsonify({'item': serialize_item(item, current_user)})


@bp.route('/items/<int:item_id>', methods=['DELETE'])
def delete_item(item_id):
    item = _get_item_or_none(item_id)
    if item is None:
        return _json_error(404, 'not_found')
    if item.user_id != current_user.id:
        return _json_error(403, 'forbidden')
    db.session.delete(item)
    db.session.commit()
    return jsonify({'ok': True})


def _item_action(item_id, action):
    item = _get_item_or_none(item_id)
    if item is None:
        return _json_error(404, 'not_found')
    try:
        action(item, current_user.id)
    except ItemActionError as err:
        return _json_error(409, err.code, err.message)
    return jsonify({'item': serialize_item(item, current_user)})


@bp.route('/items/<int:item_id>/claim', methods=['POST'])
def claim_item(item_id):
    return _item_action(item_id, item_service.claim_item)


@bp.route('/items/<int:item_id>/unclaim', methods=['POST'])
def unclaim_item(item_id):
    return _item_action(item_id, item_service.unclaim_item)


@bp.route('/items/<int:item_id>/purchase', methods=['POST'])
def purchase_item(item_id):
    return _item_action(item_id, item_service.purchase_item)


@bp.route('/notifications', methods=['GET'])
def list_notifications():
    notifications = (
        Notification.query.filter_by(user_id=current_user.id)
        .order_by(Notification.created_at.desc())
        .limit(100)
        .all()
    )
    unread = Notification.query.filter_by(user_id=current_user.id, is_read=False).count()
    return jsonify({
        'notifications': [serialize_notification(n) for n in notifications],
        'unread_count': unread,
    })


@bp.route('/notifications/<int:notification_id>/read', methods=['POST'])
def mark_notification_read(notification_id):
    notification = db.session.get(Notification, notification_id)
    if notification is None or notification.user_id != current_user.id:
        return _json_error(404, 'not_found')
    notification.is_read = True
    db.session.commit()
    return jsonify({'ok': True})


@bp.route('/notifications/read-all', methods=['POST'])
def mark_all_notifications_read():
    Notification.query.filter_by(user_id=current_user.id, is_read=False).update({'is_read': True})
    db.session.commit()
    return jsonify({'ok': True})


@bp.route('/devices', methods=['POST'])
def register_device():
    data = request.get_json(silent=True) or {}
    apns_token = (data.get('apns_token') or '').strip()
    if not apns_token:
        return _json_error(400, 'missing_apns_token')

    device = Device.query.filter_by(apns_token=apns_token).first()
    if device is None:
        device = Device(apns_token=apns_token, user_id=current_user.id,
                        platform=(data.get('platform') or 'ios'))
        db.session.add(device)
    else:
        device.user_id = current_user.id  # phone changed hands / re-login
    db.session.commit()
    return jsonify({'ok': True}), 201


@bp.route('/devices/<path:apns_token>', methods=['DELETE'])
def delete_device(apns_token):
    device = Device.query.filter_by(apns_token=apns_token, user_id=current_user.id).first()
    if device is not None:
        db.session.delete(device)
        db.session.commit()
    return jsonify({'ok': True})


@bp.route('/metadata', methods=['POST'])
def fetch_url_metadata():
    import services.price_service as price_service
    from services.url_guard import is_public_http_url, restrict_outbound_to_public_urls

    data = request.get_json(silent=True) or {}
    url = data.get('url')
    if not url:
        return _json_error(400, 'missing_url')
    # Reject obviously-internal targets up front, then enforce the same check
    # on every redirect hop the fetcher follows (a public URL can 302 inward).
    if not is_public_http_url(url):
        return _json_error(400, 'invalid_url')
    try:
        with restrict_outbound_to_public_urls():
            return jsonify(price_service.fetch_metadata(url))
    except Exception as exc:
        current_app.logger.error(f'API metadata fetch failed: {exc}')
        return _json_error(502, 'fetch_failed')
