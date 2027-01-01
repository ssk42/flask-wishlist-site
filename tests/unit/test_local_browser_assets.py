"""Local critical browser assets remain byte-identical to the pinned upstream copies."""
import base64
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit

import pytest

from config import ProductionConfig


ROOT = Path(__file__).resolve().parents[2] / "static" / "vendor"
CORE = {
    "bootstrap/5.3.2/css/bootstrap.min.css",
    "bootstrap/5.3.2/js/bootstrap.bundle.min.js",
    "htmx/1.9.10/htmx.min.js",
    "bootstrap-icons/1.11.3/font/bootstrap-icons.min.css",
}
ICONS = "bootstrap-icons/1.11.3/font/bootstrap-icons.min.css"

# @spec GIV-CLM-032
PINNED_SRI = {
    "bootstrap/5.3.2/css/bootstrap.min.css": "sha384-T3c6CoIi6uLrA9TneNEoa7RxnatzjcDSCmG1MXxSR1GAsXEV/Dwwykc2MPK8M2HN",
    "bootstrap/5.3.2/js/bootstrap.bundle.min.js": "sha384-C6RzsynM9kWDrMNeT87bh95OGNyZPhcTNXj1NW7RuBCsyN/o0jlpcV8Qyq46cDfL",
    "htmx/1.9.10/htmx.min.js": "sha384-D1Kt99CQMDuVetoL1lrYwg5t+9QdHe7NLX/SoJYkXDFfX37iInKRy5xLSi8nO7UC",
}


class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.assets = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and "src" in attrs:
            self.assets.append((tag, attrs["src"], attrs.get("integrity")))
        if tag == "link" and attrs.get("rel") == "stylesheet":
            self.assets.append((tag, attrs["href"], attrs.get("integrity")))


def _directives():
    policy = ProductionConfig.SECURITY_HEADERS["Content-Security-Policy"]
    return {d.split()[0]: d.split()[1:] for d in policy.split(";") if d.strip()}


def _manifest():
    return json.loads((ROOT / "manifest.json").read_text())["files"]


def _sri(data):
    return "sha384-" + base64.b64encode(hashlib.sha384(data).digest()).decode("ascii")


# @spec GIV-CLM-032
def test_core_browser_assets_are_served_from_the_application_origin(client):
    response = client.get("/login")
    parser = Assets()
    parser.feed(response.get_data(as_text=True))
    response.close()
    urls = [url for _, url, _ in parser.assets]
    for name in CORE:
        assert urls.count("/static/vendor/" + name) == 1, name
    assert all(url.startswith("/static/") for tag, url, _ in parser.assets if tag == "script")
    assert _directives()["script-src"] == ["'self'"]
    assert "https://cdn.jsdelivr.net" not in _directives()["font-src"]
    assert "'self'" in _directives()["font-src"]

    for tag, url, integrity in parser.assets:
        if not url.startswith("/static/vendor/"):
            continue
        name = url.removeprefix("/static/vendor/")
        served = client.get(url)
        assert served.status_code == 200
        try:
            assert served.data == (ROOT / name).read_bytes()
            assert integrity == _sri(served.data)
            if name in PINNED_SRI:
                assert integrity == PINNED_SRI[name]
            assert served.mimetype in ("text/css", "text/javascript", "application/javascript")
        finally:
            served.close()


# @spec GIV-CLM-032
def test_vendor_manifest_covers_every_byte_and_preserves_upstream_licenses(client):
    files = _manifest()
    actual = {p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*") if p.is_file()}
    assert actual == set(files) | {"manifest.json"}
    assert CORE <= set(files)
    for name, entry in files.items():
        item = ROOT / name
        assert not item.is_symlink() and hashlib.sha256(item.read_bytes()).hexdigest() == entry["sha256"]
        assert entry["source"]
    assert files["bootstrap/5.3.2/LICENSE"]["package"] == "bootstrap"
    assert files["bootstrap/5.3.2/LICENSE.popper"]["package"] == "@popperjs/core"
    assert files["htmx/1.9.10/LICENSE"]["package"] == "htmx.org"
    assert files["bootstrap-icons/1.11.3/LICENSE"]["package"] == "bootstrap-icons"

    # The icons stylesheet uses relative font URLs (with a version query).
    css = (ROOT / ICONS).read_text()
    urls = re.findall(r"url\([\"']?([^\"')]+)", css)
    expected_font_paths = set()
    for url in urls:
        resolved = urljoin("/static/vendor/" + ICONS, url)
        path = urlsplit(resolved).path
        assert path.startswith("/static/vendor/bootstrap-icons/1.11.3/font/fonts/")
        name = path.removeprefix("/static/vendor/")
        expected_font_paths.add(name)
        served = client.get(resolved)
        try:
            assert served.status_code == 200
            assert hashlib.sha256(served.data).hexdigest() == files[name]["sha256"]
        finally:
            served.close()
    assert expected_font_paths == {
        "bootstrap-icons/1.11.3/font/fonts/bootstrap-icons.woff",
        "bootstrap-icons/1.11.3/font/fonts/bootstrap-icons.woff2",
    }


# @spec GIV-CLM-032
@pytest.mark.parametrize('extension, media_type', [('woff', 'font/woff'), ('woff2', 'font/woff2')])
@pytest.mark.parametrize('host_mapping', [None, 'application/octet-stream'])
def test_icon_fonts_have_standard_mime_with_incomplete_host_registry(app, monkeypatch, extension, media_type, host_mapping):
    import mimetypes
    from app import create_app

    # Simulate a missing/incorrect registry after an existing app has started,
    # without resetting or mutating the process's actual registry for later tests.
    isolated = mimetypes.MimeTypes(filenames=())
    for mapping in isolated.types_map:
        mapping.pop('.' + extension, None)
    if host_mapping:
        isolated.types_map[True]['.' + extension] = host_mapping
    monkeypatch.setattr(mimetypes, '_db', isolated)
    monkeypatch.setattr(mimetypes, 'inited', True)
    assert mimetypes.guess_type('bootstrap-icons.' + extension)[0] == host_mapping
    path = '/static/vendor/bootstrap-icons/1.11.3/font/fonts/bootstrap-icons.' + extension
    monkeypatch.setenv('FLASK_ENV', 'testing')
    for index in range(2):
        fixture = app if index == 0 else create_app()
        for method in ('GET', 'HEAD'):
            served = fixture.test_client().open(path + '?dd67030699838ea613ee6dbda90effa6', method=method)
            try:
                assert served.status_code == 200
                assert served.mimetype == media_type
                if method == 'GET':
                    assert served.data == (ROOT / path.removeprefix('/static/vendor/')).read_bytes()
            finally:
                served.close()
        partial = fixture.test_client().get(path, headers={'Range': 'bytes=0-3'})
        try:
            assert partial.status_code == 206 and partial.mimetype == media_type
            assert partial.data == (ROOT / path.removeprefix('/static/vendor/')).read_bytes()[:4]
        finally:
            partial.close()
        missing = fixture.test_client().get(path.replace('bootstrap-icons.', 'missing.'))
        assert missing.status_code == 404 and missing.mimetype != media_type
    # The app's response must not rely on mutating the shared MIME registry.
    assert mimetypes.guess_type('bootstrap-icons.' + extension)[0] == host_mapping
