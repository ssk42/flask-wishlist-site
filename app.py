"""Flask application factory and configuration."""

import os
import hashlib
import logging
import click
from flask import Flask, render_template, request, jsonify
from flask_migrate import Migrate
from flask_login import LoginManager
from flask_wtf.csrf import CSRFProtect
from flask_mail import Mail
from flask_compress import Compress
from whitenoise import WhiteNoise
import sentry_sdk
from sentry_sdk.integrations.flask import FlaskIntegration
from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration

from extensions import limiter, cache
from config import get_config

# Import db and models from models.py
from models import db, User, Event, Item, Notification



def _worker_cache_headers(headers, path, url):
    """Keep the same root worker URL safe to activate and retire."""
    if url != "/wishlist-offline-worker.js":
        return
    # WhiteNoise's normal static max-age is appropriate for other assets but
    # can be extended by the CDN. The worker must see the current bytes when
    # an already-installed registration updates, including on rollback.
    headers["Cache-Control"] = "no-store, max-age=0"
    headers["CDN-Cache-Control"] = "no-store"
    # WhiteNoise normally derives the ETag from file mtime and size. Use the
    # actual script content so equal-size builds can never reuse that tag.
    with open(path, "rb") as worker:
        fingerprint = hashlib.file_digest(worker, "sha256").hexdigest()
    headers["ETag"] = f'W/"sha256-{fingerprint}"'


def create_app(config_name=None):
    """Application factory for creating Flask app instances."""
    # Initialize Sentry before app creation. Captured only in production, or
    # explicitly opted-in via SENTRY_ENABLED=true — otherwise local dev/test
    # runs page the "recently active members" list with laptop-only noise
    # (e.g. Celery/Redis "retry limit" fatals with no local Redis running).
    _app_env = os.getenv('FLASK_ENV', 'development')
    _sentry_on = os.getenv('SENTRY_DSN') and (
        _app_env == 'production' or os.getenv('SENTRY_ENABLED', '').lower() == 'true'
    )
    if _sentry_on:
        sentry_sdk.init(
            dsn=os.getenv('SENTRY_DSN'),
            integrations=[
                FlaskIntegration(),
                SqlalchemyIntegration(),
            ],
            traces_sample_rate=1.0,
            # SDK 3 removed transaction profiling. Keep profiling tied to
            # active traces and preserve the configured sampling rates.
            profile_session_sample_rate=1.0,
            profile_lifecycle="trace",
            # SDK 3's collection defaults are more permissive. This family
            # application needs diagnostics, not request, gift, or auth data.
            data_collection={
                "user_info": False,
                "cookies": {"mode": "off"},
                "http_headers": {"request": {"mode": "off"}},
                "http_bodies": [],
                "url_query_params": {"mode": "off"},
                "database_query_data": False,
                "queues": False,
                "stack_frame_variables": False,
                "gen_ai": {"inputs": False, "outputs": False},
                "mcp": {"inputs": False, "outputs": False},
                "graphql": {"document": False, "variables": False},
            },
            max_request_body_size="never",
            environment=_app_env
        )

    app = Flask(__name__)

    # Setup logging
    try:
        from services.logging_config import setup_logging
        setup_logging(app)
    except ImportError:
        logging.basicConfig(level=logging.INFO)
        app.logger.info('Using basic logging configuration')

    # Load configuration
    app.config.from_object(get_config())

    # Database configuration override (handle Heroku/Env vars dynamically)
    uri = os.getenv("DATABASE_URL")
    if uri:
        if uri.startswith("postgres://"):
            # Explicit psycopg2 driver: SQLAlchemy 2.1+ defaults postgresql:// to psycopg (v3)
            uri = uri.replace("postgres://", "postgresql+psycopg2://", 1)
        elif uri.startswith("postgresql://") and "+psycopg" not in uri:
            uri = uri.replace("postgresql://", "postgresql+psycopg2://", 1)
        os.environ['DATABASE_URL'] = uri
        app.config['SQLALCHEMY_DATABASE_URI'] = uri

    # Ensure instance folder exists for SQLite
    if app.config.get('SQLALCHEMY_DATABASE_URI', '').startswith('sqlite'):
        try:
            os.makedirs(app.instance_path)
        except OSError:
            pass

    # Security headers (now loaded from config, just applying them)
    @app.after_request
    def set_security_headers(response):
        """Add security headers to all responses."""
        headers = app.config.get('SECURITY_HEADERS', {})
        for header, value in headers.items():
            response.headers[header] = value
        # @spec GIV-CLM-032: slim Linux/Python may lack standard font MIME
        # types, and other callers can reset the process-wide MIME registry.
        # Set the type on successful Flask static responses without mutating
        # that registry, including HEAD and partial byte-range responses.
        if request.endpoint == 'static' and response.status_code in (200, 206):
            filename = (request.view_args or {}).get('filename', '')
            suffix = filename.rsplit('.', 1)[-1].lower()
            if suffix in ('woff', 'woff2'):
                response.mimetype = 'font/' + suffix
        return response

    # Initialize extensions
    db.init_app(app)
    Migrate(app, db)
    csrf = CSRFProtect(app)
    Mail(app)
    Compress(app)
    # Configure Limiter (storage options configured via RATELIMIT_STORAGE_URI in config)
    limiter.init_app(app)
    
    # Initialize caching
    cache.init_app(app)

    # Serve the app’s bundled assets regardless of the process working directory.
    app.wsgi_app = WhiteNoise(
        app.wsgi_app, root=app.static_folder, add_headers_function=_worker_cache_headers
    )

    # Initialize login manager
    login_manager = LoginManager()
    login_manager.init_app(app)
    login_manager.login_view = 'auth.login'  # @spec AUTH-FLOW-006
    login_manager.login_message_category = 'info'

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    @login_manager.request_loader
    def load_user_from_request(req):
        """Authenticate API clients via 'Authorization: Bearer <token>'."""
        auth_header = req.headers.get('Authorization', '')
        if auth_header.startswith('Bearer '):
            from services.api_auth import resolve_token
            return resolve_token(auth_header[len('Bearer '):])
        return None

    # Register blueprints
    from blueprints import auth_bp, api_bp, api_v1_bp, dashboard_bp, events_bp, social_bp, items_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(api_bp)
    app.register_blueprint(api_v1_bp)
    csrf.exempt(api_v1_bp)  # token auth replaces CSRF for the JSON API
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(events_bp)
    app.register_blueprint(social_bp)
    app.register_blueprint(items_bp)

    @app.context_processor
    def inject_navigation_helpers():
        # @spec VW-UI-006
        """Expose lazy helpers; fragments incur no navigation queries."""
        from services.navigation_counts import claim_summary, unread_count
        return {'navigation_claim_summary': claim_summary,
                'navigation_unread_count': unread_count}

    # Global Error Handlers
    #
    # /api/v1 is a JSON-only API consumed by native clients; every error
    # under that prefix (including framework-level ones Flask/Werkzeug
    # raises before any blueprint code runs, e.g. unmatched routes, wrong
    # HTTP method, or the rate limiter) must return the documented
    # {"error": <code>} envelope instead of an HTML page. All other paths
    # keep the existing HTML behavior unchanged.
    # Note: 400 and 401 under /api/v1 are already covered without an
    # app-level handler here — the blueprint returns its own JSON
    # {"error": ...} directly (see _json_error in blueprints/api_v1.py,
    # used for both validation 400s and the before_request 401 auth gate),
    # and adding a global 400 handler would also intercept web-side
    # CSRFError (a 400 subclass), which is outside this fix's scope.
    def _is_api_v1_request():
        return request.path.startswith('/api/v1')

    @app.errorhandler(404)
    def not_found_error(error):
        if _is_api_v1_request():
            return jsonify({'error': 'not_found'}), 404
        return render_template('errors/404.html'), 404

    @app.errorhandler(405)
    def method_not_allowed_error(error):
        if _is_api_v1_request():
            return jsonify({'error': 'method_not_allowed'}), 405
        return error.get_response()

    @app.errorhandler(429)
    def rate_limited_error(error):
        if _is_api_v1_request():
            return jsonify({'error': 'rate_limited'}), 429
        return error.get_response()

    @app.errorhandler(500)
    def internal_error(error):
        db.session.rollback()
        # Explicit capture for Sentry as requested
        if os.getenv('SENTRY_DSN'):
            sentry_sdk.capture_exception(error)
        if _is_api_v1_request():
            return jsonify({'error': 'server_error'}), 500
        return render_template('errors/500.html'), 500

    @app.errorhandler(403)
    def forbidden_error(error):
        if _is_api_v1_request():
            return jsonify({'error': 'forbidden'}), 403
        return render_template('errors/403.html'), 403

    # CLI commands
    @app.cli.command('send-reminders')
    def send_reminders_command():
        """Send event reminder emails for events happening in 7 days."""
        from services.tasks import send_event_reminders
        click.echo('Sending event reminders...')
        stats = send_event_reminders(app, db, Event, Item, User)
        click.echo(f'Events processed: {stats["events_processed"]}')
        click.echo(f'Emails sent: {stats["emails_sent"]}')
        click.echo(f'Errors: {stats["errors"]}')
        if stats['errors'] > 0:
            raise SystemExit(1)

    @app.cli.command('update-prices')
    @click.option('--force', is_flag=True, help='Force update all items regardless of last update time')
    def update_prices_command(force):
        """Update prices for items with links that haven't been updated in 7 days."""
        from services.price_service import update_stale_prices
        if force:
            click.echo('Force updating ALL prices (ignoring 7-day window)...')
        else:
            click.echo('Updating stale prices...')
        stats = update_stale_prices(app, db, Item, Notification, force_all=force)
        click.echo(f'Items processed: {stats["items_processed"]}')
        click.echo(f'Prices updated: {stats["prices_updated"]}')
        click.echo(f'Price drops detected: {stats["price_drops"]}')
        click.echo(f'Errors: {stats["errors"]}')

    return app


# Create app instance for backwards compatibility
app = create_app()


if __name__ == '__main__':
    app.run()  # pragma: no cover
