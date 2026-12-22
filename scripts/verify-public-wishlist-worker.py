#!/usr/bin/env python3
"""Read-only verification of the installed-app worker at the public edge."""

import argparse
from dataclasses import dataclass
import hashlib
from html.parser import HTMLParser
import http.client
import json
from pathlib import Path
import re
import subprocess
import sys


HOST = "gifts.stevereitz.dev"
WORKER = "/wishlist-offline-worker.js"
REGISTER = "/static/js/sw-register.js"
LOGIN = "/login"
STAGES = {"retirement": "/static/sw.js", "active": WORKER}
MAX_BODY = 512 * 1024
SHA = re.compile(r"[0-9a-f]{40}")
JAVASCRIPT = {"application/javascript", "text/javascript", "application/ecmascript", "text/ecmascript"}


class VerificationError(Exception):
    pass


@dataclass(frozen=True)
class Response:
    status: int
    headers: dict
    body: bytes


def fetch(path, validator=None):
    """Canonical HTTPS GETs only: no redirects, cookies, auth or cache-busting."""
    if path not in (WORKER, REGISTER, LOGIN):
        raise VerificationError("unexpected public path")
    headers = {"Accept-Encoding": "identity", "User-Agent": "Wishlist-release-verification/1.0"}
    if validator is not None:
        headers["If-None-Match"] = validator
    connection = http.client.HTTPSConnection(HOST, timeout=12)
    try:
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        response_headers = {}
        for name, value in response.getheaders():
            name = name.lower()
            # Repeated cache directives must all be considered; duplicate
            # single-valued validators or media types are refused below.
            response_headers[name] = ", ".join(filter(None, (response_headers.get(name), value)))
        if response_headers.get("cf-mitigated", "").strip().lower() == "challenge":
            raise VerificationError(f"public edge challenged {path}; the stage is not verified")
        body = response.read(MAX_BODY + 1)
        if len(body) > MAX_BODY:
            raise VerificationError("public response exceeds the verification size limit")
        if response_headers.get("content-encoding", "identity").lower() != "identity":
            raise VerificationError("public response did not honor identity encoding")
        return Response(response.status, response_headers, body)
    except (OSError, http.client.HTTPException):
        raise VerificationError("public HTTPS request failed") from None
    finally:
        connection.close()


def committed_bytes(repo, commit, filename):
    def git(*args):
        return subprocess.check_output(
            ["git", "--no-replace-objects", "--literal-pathspecs", "-C", str(repo), *args],
            stderr=subprocess.DEVNULL, timeout=15,
        )

    try:
        if not SHA.fullmatch(commit) or git("cat-file", "-t", commit) != b"commit\n":
            raise ValueError()
        record = git("ls-tree", "--full-tree", "-z", commit, "--", filename)
        metadata, _, name = record.partition(b"\t")
        parts = metadata.split()
        if len(parts) != 3 or parts[:2] != [b"100644", b"blob"] or name != filename.encode() + b"\0":
            raise ValueError()
        return git("cat-file", "blob", parts[2].decode("ascii"))
    except (ValueError, OSError, subprocess.SubprocessError):
        raise VerificationError("could not read the exact committed public script") from None


def check_no_store(response):
    def check_directives(value):
        directives = [directive.strip().lower() for directive in value.split(",")]
        if "no-store" not in directives:
            raise VerificationError("public worker is missing no-store")
        for directive in directives:
            name, _, amount = directive.partition("=")
            name = name.strip()
            if name == "public":
                raise VerificationError("public worker cache directives are contradictory")
            if name in ("max-age", "s-maxage", "stale-while-revalidate", "stale-if-error"):
                if not amount.strip().strip('"').isdigit() or int(amount.strip().strip('"')) != 0:
                    raise VerificationError("public worker has a positive or invalid cache lifetime")

    check_directives(response.headers.get("cache-control", ""))
    # An edge may consume its CDN-only header. If it remains, it must agree.
    if "cdn-cache-control" in response.headers:
        check_directives(response.headers["cdn-cache-control"])
    age = response.headers.get("age")
    if age is not None and (not age.isdigit() or int(age) != 0):
        raise VerificationError("public worker has an aged cache response")
    cache_status = response.headers.get("cf-cache-status")
    if cache_status is not None and cache_status.upper() not in {"BYPASS", "DYNAMIC"}:
        raise VerificationError("public worker is not bypassing the CDN cache")


def media_type(response):
    return response.headers.get("content-type", "").split(";", 1)[0].strip().lower()


def check_script(response, expected, label):
    if response.status != 200:
        raise VerificationError(f"{label}: expected HTTP 200, got {response.status}")
    if media_type(response) not in JAVASCRIPT:
        raise VerificationError(f"{label}: response is not JavaScript")
    if response.body != expected:
        raise VerificationError(f"{label}: served bytes differ from the checked commit")


class RegistrationParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.worker_urls = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            attributes = dict(attrs)
            if attributes.get("src") == REGISTER:
                self.worker_urls.append(attributes.get("data-sw-url"))


def verify_release(request, worker, registration, stage):
    expected_sha = hashlib.sha256(worker).hexdigest()
    validator = f'W/"sha256-{expected_sha}"'

    def check_worker(response):
        check_script(response, worker, "public root worker")
        check_no_store(response)
        if response.headers.get("etag") != validator:
            raise VerificationError("public root worker does not have the expected content validator")

    check_worker(request(WORKER))
    # A made-up stale content validator must get the current bytes. The exact
    # current one instead exercises the conditional update response.
    stale = "0" * 64 if expected_sha != "0" * 64 else "1" * 64
    check_worker(request(WORKER, f'W/"sha256-{stale}"'))
    same = request(WORKER, validator)
    if same.status != 304 or same.body or same.headers.get("etag") != validator:
        raise VerificationError("public root worker conditional validation failed")
    check_no_store(same)

    # The app shell points to this external script. Prove that the public
    # unauthenticated shell and the registration bytes agree with the stage.
    check_script(request(REGISTER), registration, "public worker-registration script")
    login = request(LOGIN)
    if login.status != 200 or media_type(login) != "text/html":
        raise VerificationError("public login page did not return HTML 200")
    parser = RegistrationParser()
    try:
        parser.feed(login.body.decode("utf-8"))
        parser.close()
    except (ValueError, UnicodeError):
        raise VerificationError("public login page could not be parsed") from None
    if parser.worker_urls != [STAGES[stage]]:
        raise VerificationError("public app shell is not registering the expected worker URL")
    return {
        "stage": stage,
        "worker_sha256": expected_sha,
        "registration_sha256": hashlib.sha256(registration).hexdigest(),
        "registration_url": STAGES[stage],
        "worker_http": [200, 200, 304],
        "public_cache": "no-store",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-main", required=True, help="exact reviewed release commit")
    parser.add_argument("--stage", choices=tuple(STAGES), required=True)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    args = parser.parse_args()
    try:
        worker = committed_bytes(args.repo, args.expected_main, "static/wishlist-offline-worker.js")
        registration = committed_bytes(args.repo, args.expected_main, "static/js/sw-register.js")
        result = verify_release(fetch, worker, registration, args.stage)
    except VerificationError as exc:
        print(f"Public worker verification failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
