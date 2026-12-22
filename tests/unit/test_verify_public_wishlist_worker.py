"""Public installed-app worker rollout must fail closed."""
from copy import deepcopy
import hashlib
from pathlib import Path
import runpy
import subprocess

import pytest


MODULE = runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts" / "verify-public-wishlist-worker.py"))
Response = MODULE["Response"]
VerificationError = MODULE["VerificationError"]
verify_release = MODULE["verify_release"]
committed_bytes = MODULE["committed_bytes"]
WORKER = MODULE["WORKER"]
REGISTER = MODULE["REGISTER"]
LOGIN = MODULE["LOGIN"]
WORKER_BODY = b"// checked root worker"
REGISTER_BODY = b"// checked registration"
TAG = 'W/"sha256-' + hashlib.sha256(WORKER_BODY).hexdigest() + '"'
BASE_HEADERS = {
    "content-type": "text/javascript; charset=utf-8",
    "cache-control": "no-store, max-age=0",
    "cdn-cache-control": "no-store",
    "cf-cache-status": "BYPASS",
    "age": "0",
    "etag": TAG,
}


def fixture_request(stage, fault=None):
    calls = []

    def request(path, tag=None):
        calls.append((path, tag))
        headers = deepcopy(BASE_HEADERS)
        if path == WORKER:
            status, body = (304, b"") if tag == TAG else (200, WORKER_BODY)
            if fault == "wrong-bytes":
                body = b"// stale root worker"
            elif fault == "html":
                headers["content-type"] = "text/html"
            elif fault == "redirect":
                status = 302
            elif fault == "positive-ttl":
                headers["cache-control"] = "no-store, max-age=14400"
            elif fault == "cdn-ttl":
                headers["cdn-cache-control"] = "no-store, s-maxage=3600"
            elif fault == "edge-hit":
                headers["cf-cache-status"] = "REVALIDATED"
            elif fault == "age":
                headers["age"] = "123"
            elif fault == "stale-tag":
                headers["etag"] = 'W/"wrong"'
            elif fault == "stale-conditional" and tag is not None and tag != TAG:
                status, body = 304, b""
            elif fault == "same-conditional" and tag == TAG:
                status, body = 200, WORKER_BODY
            elif fault == "conditional-cache" and tag == TAG:
                headers["cache-control"] = "public, max-age=14400"
            elif fault == "contradictory-cache":
                headers["cache-control"] = "no-store, max-age=0, max-age=14400"
            elif fault == "contradictory-public":
                headers["cache-control"] = "public, no-store"
            elif fault == "whitespace-ttl":
                headers["cache-control"] = "no-store, max-age = 14400"
            elif fault == "no-cache":
                headers["cache-control"] = "no-cache"
            return Response(status, headers, body)
        if path == REGISTER:
            body = b"// old static registration" if fault == "stale-registration" else REGISTER_BODY
            return Response(200, {"content-type": "application/javascript"}, body)
        assert path == LOGIN
        worker_url = MODULE["STAGES"][stage]
        if fault == "wrong-shell":
            worker_url = "/wrong-worker.js"
        body = f'<html><script src="{REGISTER}" data-sw-url="{worker_url}"></script></html>'.encode()
        if fault == "duplicate-shell":
            body += body
        return Response(200, {"content-type": "text/html; charset=UTF-8"}, body)

    return request, calls


@pytest.mark.parametrize("stage", ["retirement", "active"])
def test_checked_public_bytes_policy_validator_and_shell(stage):
    request, calls = fixture_request(stage)
    result = verify_release(request, WORKER_BODY, REGISTER_BODY, stage)
    assert result["stage"] == stage
    assert result["worker_http"] == [200, 200, 304]
    assert result["registration_url"] == MODULE["STAGES"][stage]
    assert [path for path, _ in calls] == [WORKER, WORKER, WORKER, REGISTER, LOGIN]
    assert calls[1][1] != TAG and calls[2][1] == TAG


@pytest.mark.parametrize("fault", [
    "wrong-bytes", "html", "redirect", "positive-ttl", "cdn-ttl", "edge-hit", "age",
    "stale-tag", "stale-conditional", "same-conditional", "conditional-cache",
    "contradictory-cache", "contradictory-public", "whitespace-ttl", "no-cache", "stale-registration", "wrong-shell", "duplicate-shell",
])
def test_public_rollout_rejects_inconsistent_response(fault):
    request, _ = fixture_request("retirement", fault)
    with pytest.raises(VerificationError):
        verify_release(request, WORKER_BODY, REGISTER_BODY, "retirement")


def test_reads_committed_blob_not_dirty_worktree(tmp_path):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(tmp_path), *args], text=True).strip()

    git("init", "-qb", "main")
    (tmp_path / "static").mkdir()
    worker = tmp_path / "static" / "wishlist-offline-worker.js"
    worker.write_bytes(WORKER_BODY)
    git("add", ".")
    git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "worker")
    commit = git("rev-parse", "HEAD")
    worker.write_bytes(b"uncommitted changes")
    assert committed_bytes(tmp_path, commit, "static/wishlist-offline-worker.js") == WORKER_BODY
    with pytest.raises(VerificationError):
        committed_bytes(tmp_path, "HEAD", "static/wishlist-offline-worker.js")
    with pytest.raises(VerificationError):
        committed_bytes(tmp_path, commit, "static/nonexistent.js")


@pytest.mark.parametrize("fault", [None, "encoded", "too-large", "challenge"])
def test_actual_http_fetch_uses_only_canonical_anonymous_requests(monkeypatch, fault):
    calls = []

    class HTTPResponse:
        status = 302  # The fetcher must not follow a redirect to another URL.

        def getheaders(self):
            headers = [
                ("Location", "https://example.invalid/elsewhere"),
                ("Cache-Control", "no-store"),
                ("Cache-Control", "max-age=0"),
            ]
            if fault == "encoded":
                headers.append(("Content-Encoding", "gzip"))
            elif fault == "challenge":
                headers.append(("CF-Mitigated", "challenge"))
            return headers

        def read(self, limit):
            assert fault != "challenge", "do not read or attempt a challenge body"
            assert limit == MODULE["MAX_BODY"] + 1
            return b"x" * limit if fault == "too-large" else b""

    class Connection:
        def __init__(self, host, timeout):
            assert host == MODULE["HOST"]
            assert timeout == 12

        def request(self, method, path, headers):
            calls.append((method, path, headers))

        def getresponse(self):
            return HTTPResponse()

        def close(self):
            calls.append("closed")

    monkeypatch.setattr(MODULE["http"].client, "HTTPSConnection", Connection)
    if fault:
        with pytest.raises(VerificationError):
            MODULE["fetch"](WORKER, TAG)
    else:
        response = MODULE["fetch"](WORKER, TAG)
        assert response.status == 302
        assert response.headers["cache-control"] == "no-store, max-age=0"
    assert calls == [
        ("GET", WORKER, {"Accept-Encoding": "identity",
                         "User-Agent": "Wishlist-release-verification/1.0",
                         "If-None-Match": TAG}),
        "closed",
    ]
