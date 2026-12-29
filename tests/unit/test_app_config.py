import importlib.util
import sys
from pathlib import Path


def test_database_url_conversion(monkeypatch, tmp_path):
    module_name = "app_config_under_test"
    app_path = Path(__file__).resolve().parents[2] / "app.py"

    monkeypatch.setenv("DATABASE_URL", "postgres://example.com/db")
    monkeypatch.chdir(tmp_path)

    spec = importlib.util.spec_from_file_location(module_name, app_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        assert spec.loader is not None
        spec.loader.exec_module(module)

        configured_uri = module.app.config["SQLALCHEMY_DATABASE_URI"]
        assert configured_uri == "postgresql+psycopg2://example.com/db"
        assert module.os.environ["DATABASE_URL"] == configured_uri
    finally:
        sys.modules.pop(module_name, None)
        if hasattr(module, "db"):
            with module.app.app_context():
                module.db.session.remove()


def test_root_static_assets_work_from_a_separate_working_directory(monkeypatch, tmp_path):
    from app import create_app
    from models import db

    monkeypatch.setenv("FLASK_ENV", "testing")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'fixtures.sqlite'}")
    monkeypatch.chdir(tmp_path)
    app = create_app()

    try:
        response = app.test_client().get("/css/main.css")
        assert response.status_code == 200
        assert response.mimetype == "text/css"
        assert response.data == (Path(app.static_folder) / "css" / "main.css").read_bytes()
    finally:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()


def test_root_worker_is_not_cacheable_and_has_a_content_validator(client, app):
    import hashlib

    expected = (Path(app.static_folder) / "wishlist-offline-worker.js").read_bytes()
    response = client.get("/wishlist-offline-worker.js")

    assert response.status_code == 200
    assert response.mimetype in ("text/javascript", "application/javascript")
    assert response.data == expected
    assert "no-store" in response.headers["Cache-Control"]
    assert response.headers["CDN-Cache-Control"] == "no-store"
    assert response.headers["ETag"] == f'W/"sha256-{hashlib.sha256(expected).hexdigest()}"'
    head = client.head("/wishlist-offline-worker.js")
    assert head.status_code == 200
    assert head.data == b""
    assert head.headers["Cache-Control"] == response.headers["Cache-Control"]
    assert head.headers["CDN-Cache-Control"] == "no-store"
    assert head.headers["ETag"] == response.headers["ETag"]


def test_worker_conditional_revalidation_does_not_keep_legacy_validator(client):
    url = "/wishlist-offline-worker.js"
    current = client.get(url)
    stale = client.get(url, headers={"If-None-Match": '"legacy-time-and-size"'})
    assert stale.status_code == 200
    assert stale.data == current.data
    assert "no-store" in stale.headers["Cache-Control"]
    current_tag = current.headers["ETag"]
    same = client.get(url, headers={"If-None-Match": current_tag})
    assert same.status_code == 304
    assert same.data == b""
    assert "no-store" in same.headers["Cache-Control"]


def test_other_root_static_files_keep_their_normal_policy(client):
    response = client.get("/css/main.css")
    assert response.status_code == 200
    assert "no-store" not in response.headers["Cache-Control"]
    assert "CDN-Cache-Control" not in response.headers
    assert not response.headers["ETag"].startswith('W/"sha256-')
    legacy = client.get("/static/sw.js")
    assert legacy.status_code == 200
    assert "CDN-Cache-Control" not in legacy.headers


def test_root_worker_validator_changes_even_at_equal_size_and_mtime(tmp_path):
    import os

    from app import _worker_cache_headers
    from whitenoise import WhiteNoise
    from werkzeug.test import Client
    from werkzeug.wrappers import Response

    worker = tmp_path / "wishlist-offline-worker.js"
    timestamp = 1_700_000_000

    def create_client(content):
        worker.write_bytes(content)
        os.utime(worker, (timestamp, timestamp))
        middleware = WhiteNoise(
            Response("not found", status=404), root=str(tmp_path),
            add_headers_function=_worker_cache_headers,
        )
        return Client(middleware, Response)

    old = create_client(b"// active!\n").get("/wishlist-offline-worker.js")
    new = create_client(b"// retire!\n").get(
        "/wishlist-offline-worker.js", headers={"If-None-Match": old.headers["ETag"]},
    )
    assert old.status_code == new.status_code == 200
    assert len(old.data) == len(new.data)
    assert old.headers["Last-Modified"] == new.headers["Last-Modified"]
    assert old.headers["ETag"] != new.headers["ETag"]
    assert new.data == b"// retire!\n"
    assert "no-store" in new.headers["Cache-Control"]
