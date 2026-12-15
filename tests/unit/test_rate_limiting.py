import pytest
from app import create_app
from config import TestingConfig
from extensions import limiter


@pytest.fixture
def rate_limit_app(monkeypatch):
    """Initialize the limiter with explicit, isolated test configuration."""
    monkeypatch.setenv("FLASK_ENV", "testing")
    monkeypatch.setattr(TestingConfig, "RATELIMIT_ENABLED", True)
    monkeypatch.setattr(TestingConfig, "RATELIMIT_STORAGE_URI", "memory://")
    original_enabled = limiter.enabled
    app = create_app()
    try:
        with app.app_context():
            yield app
    finally:
        try:
            limiter.reset()
        finally:
            limiter.enabled = original_enabled

def test_login_rate_limit(rate_limit_app):
    # @spec AUTH-FLOW-004
    """Test that login endpoint is rate limited."""
    client = rate_limit_app.test_client()
    
    # Hit the endpoint 5 times (allowed)
    for _ in range(5):
        response = client.get('/login')
        assert response.status_code == 200

    # The 6th time should be blocked
    response = client.get('/login')
    assert response.status_code == 429
    assert b"Too Many Requests" in response.data

def test_register_rate_limit(rate_limit_app):
    # @spec AUTH-FLOW-004
    """Test that register endpoint is rate limited."""
    client = rate_limit_app.test_client()
    
    # Hit the endpoint 5 times (allowed)
    for _ in range(5):
        response = client.get('/register')
        assert response.status_code == 200

    # The 6th time should be blocked
    response = client.get('/register')
    assert response.status_code == 429
    assert b"Too Many Requests" in response.data

def test_forgot_email_rate_limit(rate_limit_app):
    # @spec AUTH-REC-011
    """AUTH-REC-011: forgot_email is rate limited like login/register."""
    client = rate_limit_app.test_client()

    for _ in range(5):
        response = client.get('/forgot_email')
        assert response.status_code == 200

    response = client.get('/forgot_email')
    assert response.status_code == 429
    assert b"Too Many Requests" in response.data
