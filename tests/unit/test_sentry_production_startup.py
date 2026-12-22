"""Exercise the installed SDK with a local-only, synthetic capture transport."""
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import pytest


@pytest.mark.parametrize("positive_control", [False, True])
def test_configured_production_sdk_starts_without_collecting_fixture_payloads(tmp_path, positive_control):
    # The normal test app deliberately does not initialize telemetry. Use a
    # subprocess so SDK integration patches/profiler state cannot leak across
    # pytest fixtures. The transport never sends network traffic.
    root = Path(__file__).resolve().parents[2]
    code = textwrap.dedent(r"""
        import os
        import sentry_sdk
        from sentry_sdk.transport import Transport
        from flask import request
        from flask_login import login_user
        from sqlalchemy import text

        envelopes = []
        class LocalCapture(Transport):
            def capture_envelope(self, envelope):
                envelopes.append(envelope.serialize())

        # The positive control verifies that the SDK really would emit the
        # synthetic fields if collection were enabled; this test never sends
        # telemetry and does not alter the application's configuration.
        positive_control = os.environ["SENTRY_FIXTURE_POSITIVE_CONTROL"] == "1"
        original_init = sentry_sdk.init
        def local_init(*args, **kwargs):
            kwargs["transport"] = LocalCapture
            if positive_control:
                kwargs["data_collection"]["user_info"] = True
                kwargs["data_collection"]["database_query_data"] = True
            return original_init(*args, **kwargs)
        sentry_sdk.init = local_init

        from app import app
        from models import db, User

        client = sentry_sdk.get_client()
        assert client.is_active()
        assert client.options["traces_sample_rate"] == 1.0
        assert client.options["profile_session_sample_rate"] == 1.0
        assert client.options["profile_lifecycle"] == "trace"
        collection = client.options["data_collection"]
        assert collection["user_info"] is positive_control
        assert collection["cookies"]["mode"] == "off"
        assert collection["http_headers"]["request"]["mode"] == "off"
        assert collection["http_bodies"] == []
        assert collection["url_query_params"]["mode"] == "off"
        assert collection["database_query_data"] is positive_control
        assert collection["queues"] is False
        assert collection["stack_frame_variables"] is False

        # The probe route is synthetic; don't require a real user form token.
        app.config["WTF_CSRF_ENABLED"] = False

        @app.post("/synthetic-telemetry-probe")
        def probe():
            sensitive_body = request.get_json()
            fixture_user = User.query.filter_by(email="SYNTHETIC_USER_MARKER@example.invalid").one()
            assert login_user(fixture_user)
            # Use a bound parameter, never a SQL literal. The SQL span should
            # still be useful without exporting the user's private value.
            result = db.session.execute(
                text("SELECT :private_value"), {"private_value": "SYNTHETIC_SQL_MARKER"},
            ).scalar_one()
            assert result == "SYNTHETIC_SQL_MARKER"
            fixture_local_value = "SYNTHETIC_FRAME_VARIABLE_MARKER"
            try:
                raise RuntimeError("Synthetic safe diagnostic")
            except RuntimeError as error:
                sentry_sdk.capture_exception(error)
            return {}, 200

        with app.app_context():
            db.create_all()
            db.session.add(User(name="Fixture user", email="SYNTHETIC_USER_MARKER@example.invalid"))
            db.session.commit()
            with app.test_client() as browser:
                assert browser.get("/login").status_code == 200
                browser.set_cookie("fixture_cookie", "SYNTHETIC_COOKIE_MARKER")
                assert browser.post(
                    "/synthetic-telemetry-probe?fixture_query=SYNTHETIC_QUERY_MARKER",
                    json={"description": "SYNTHETIC_BODY_MARKER"},
                    headers={"X-Fixture-Header": "SYNTHETIC_HEADER_MARKER"},
                ).status_code == 200
            db.session.remove()
            db.engine.dispose()
        sentry_sdk.flush(timeout=3)
        captured = b"\n".join(envelopes)
        assert b"Synthetic safe diagnostic" in captured, "The fixture error must reach the capture transport"
        assert b"SELECT" in captured, "The fixture query must be traced, not silently skipped"
        for marker in (
            b"SYNTHETIC_BODY_MARKER", b"SYNTHETIC_COOKIE_MARKER", b"SYNTHETIC_QUERY_MARKER",
            b"SYNTHETIC_HEADER_MARKER", b"SYNTHETIC_FRAME_VARIABLE_MARKER",
        ):
            assert marker not in captured, f"Unexpected telemetry payload marker {marker!r}"
        for marker in (b"SYNTHETIC_SQL_MARKER", b"SYNTHETIC_USER_MARKER"):
            assert (marker in captured) is positive_control
        print("Configured SDK and synthetic privacy regression passed")
    """)
    env = {
        key: value for key, value in os.environ.items()
        if key in {"PATH", "HOME", "TMPDIR", "TEMP", "LANG", "LC_ALL", "SYSTEMROOT"}
    }
    env.update(
        PYTHONPATH=str(root),
        PYTHONDONTWRITEBYTECODE="1",
        FLASK_ENV="production",
        DATABASE_URL=f"sqlite:///{tmp_path / 'sentry-startup.sqlite'}",
        SECRET_KEY="synthetic-test-only",
        FAMILY_PASSWORD="synthetic-test-only",
        SENTRY_DSN="http://synthetic@127.0.0.1:9/1",
        SENTRY_FIXTURE_POSITIVE_CONTROL="1" if positive_control else "0",
    )
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=tmp_path, env=env,
        capture_output=True, text=True, timeout=45,
    )
    assert result.returncode == 0, result.stderr
    assert "Configured SDK and synthetic privacy regression passed" in result.stdout
