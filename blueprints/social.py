"""Social blueprint for comments and notifications."""

from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, abort
from flask_login import login_required, current_user

from models import db, User, Item, Comment, Notification
from services.utils import get_items_url_with_filters
from services.navigation_counts import seed_unread_count

bp = Blueprint('social', __name__)


@bp.route('/item/<int:item_id>/comment', methods=['POST'])
@login_required
def add_comment(item_id):
    # @spec GIV-SEC-002, GIV-SEC-003, GIV-SEC-004, OWN-ITEM-013
    """Add a comment to an item."""
    item = db.session.get(Item, item_id)
    if item is None:
        abort(404)
    if item.archived_at is not None:
        flash('This item is archived.', 'warning')
        return redirect(get_items_url_with_filters())
    return_url = (url_for('items.item_detail_page', item_id=item.id)
                  if request.args.get('context') == 'detail' else get_items_url_with_filters())
    text = request.form.get('text', '').strip()

    if not text:
        flash('Comment cannot be empty.', 'warning')
        return redirect(return_url)

    if item.user_id == current_user.id:
        flash('You cannot comment on your own wishlist item.', 'danger')
        return redirect(return_url)

    # Add Comment
    comment = Comment(text=text, user_id=current_user.id, item_id=item.id)
    db.session.add(comment)

    # Generate Notifications
    # Notify other commenters on this item
    previous_commenters = db.session.query(User).join(Comment).filter(
        Comment.item_id == item_id,
        User.id != current_user.id,  # Don't notify self
        User.id != item.user_id      # Don't notify owner
    ).distinct().all()

    for recipient in previous_commenters:
        msg = f"{current_user.name} commented on an item for {item.user.name}: {item.description[:30]}..."
        link = url_for('items.item_detail_page', item_id=item.id)
        from services.notification_service import create_notification
        create_notification(recipient.id, msg, link)

    db.session.commit()
    flash('Comment added!', 'success')
    return redirect(return_url)


@bp.route('/notifications')
@login_required
def notifications():
    # @spec GIV-SEC-005
    """List all notifications for the current user."""
    notifs = Notification.query.filter_by(user_id=current_user.id)\
        .order_by(Notification.created_at.desc()).all()
    # @spec VW-UI-010
    seed_unread_count(notifs)
    from services.notification_service import notification_link
    return render_template('notifications.html', notifications=notifs, notification_link=notification_link)


@bp.route('/notifications/read/<int:notif_id>', methods=['POST'])
@login_required
def mark_notification_read(notif_id):
    # @spec GIV-SEC-006
    """Mark a notification as read."""
    notif = Notification.query.filter_by(id=notif_id, user_id=current_user.id).first_or_404()
    notif.is_read = True
    db.session.commit()
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({'success': True})
    return redirect(url_for('social.notifications'))
