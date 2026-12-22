"""The installed web app and its worker share the site root scope."""


def test_white_noise_serves_the_public_worker_as_javascript_at_root(client):
    response = client.get("/wishlist-offline-worker.js")

    assert response.status_code == 200
    assert response.mimetype in ("text/javascript", "application/javascript")
    assert b"self.addEventListener('fetch'" in response.data


def test_public_login_registers_the_root_offline_worker(client):
    login = client.get("/login")

    assert login.status_code == 200
    assert b'data-sw-url="/wishlist-offline-worker.js"' in login.data
    assert b'data-sw-url="/static/sw.js"' not in login.data
