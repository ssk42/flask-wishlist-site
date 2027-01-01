#!/usr/bin/env python3
"""Verify newly built Wishlist images without touching live services or data."""

import argparse
import hashlib
import json
from pathlib import Path
import posixpath
import re
import subprocess
import sys


SERVICES = ("flask_app", "celery_worker", "beat")
TAGS = tuple(f"home-server-{service}" for service in SERVICES)
RUNTIME_FILES = (
    "app.py", "config.py", "models.py", "extensions.py", "celery_app.py",
    "requirements.txt", "scripts/verify-public-wishlist-assets.py",
)
RUNTIME_DIRS = ("blueprints", "services", "templates", "static", "migrations")
SHA = re.compile(r"[0-9a-f]{40}")
IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}")
CONTAINER_ID = re.compile(r"[0-9a-f]{64}")
EXPECTED_ORIGINS = {
    "https://github.com/ssk42/flask-wishlist-site",
    "https://github.com/ssk42/flask-wishlist-site.git",
    "git@github.com:ssk42/flask-wishlist-site.git",
}

HASH_PROBE = """
import hashlib
import json
from pathlib import Path
import stat
import sys

root = Path(sys.argv[1]).resolve()
manifest = json.load(sys.stdin)
for name, expected in manifest.items():
    path = root / name
    if (
        not path.resolve().is_relative_to(root)
        or not stat.S_ISREG(path.lstat().st_mode)
        or hashlib.sha256(path.read_bytes()).hexdigest() != expected
    ):
        sys.exit(1)
# Refuse ignored runtime files that were not in the release commit (including
# symlinked directory trees); an extra module/template can override behavior.
for directory in sys.argv[2:]:
    for path in (root / directory).rglob("*"):
        if path.is_symlink() or (
            not path.is_dir() and path.relative_to(root).as_posix() not in manifest
        ):
            sys.exit(1)
# Reject local state and diagnostics even outside the runtime manifest.
# Check filenames only; never open a log, SQLite file or local environment file.
if (root / "instance").exists() or (root / "instance").is_symlink():
    sys.exit(1)
for path in root.rglob("*"):
    name = path.name.lower()
    if path.name == ".env.example" and path.parent == root and not path.is_symlink():
        continue
    if (
        name == ".env" or name.startswith(".env.")
        or name.endswith(".log") or ".log." in name or name == "logs"
        or any(name.endswith(ext) or ext + "-" in name or ext + "." in name
               for ext in (".db", ".sqlite", ".sqlite3"))
    ):
        sys.exit(1)
"""

STARTUP_PROBE = """
from pathlib import Path
import runpy
import signal
signal.alarm(60)
if Path("/tmp/wishlist-release-probe.sqlite").exists():
    raise RuntimeError("synthetic database already exists")
import sentry_sdk
from sentry_sdk.transport import Transport

class DiscardTransport(Transport):
    def capture_event(self, event):
        pass
    def capture_envelope(self, envelope):
        pass

# Exercise the real installed SDK's initialization and option parsing.
# Even an unexpectedly configured profiler/error must stay inside this container.
real_init = sentry_sdk.init
def isolated_init(*args, **kwargs):
    kwargs["transport"] = DiscardTransport
    return real_init(*args, **kwargs)

sentry_sdk.init = isolated_init

from app import app
from models import db
from celery_app import celery_app
import services.celery_tasks

if not sentry_sdk.get_client().is_active():
    raise RuntimeError("SDK was not initialized")
if not app.config["SESSION_COOKIE_SECURE"] or app.config["TESTING"]:
    raise RuntimeError("production configuration was not loaded")
if app.config["SQLALCHEMY_DATABASE_URI"] != "sqlite:////tmp/wishlist-release-probe.sqlite":
    raise RuntimeError("unexpected synthetic database")
with app.app_context():
    db.create_all()
    # The helper and all asset files have already passed the committed-source
    # hash check in this immutable image. Never use the public network here.
    root = Path.cwd()
    verifier = runpy.run_path(str(root / "scripts/verify-public-wishlist-assets.py"))
    verifier["verify_candidate_assets"](app.test_client(), root)
    db.session.remove()
if not all(entry["task"] in celery_app.tasks for entry in
           celery_app.conf.beat_schedule.values()):
    raise RuntimeError("configured background tasks did not load")
"""


class VerificationError(Exception):
    pass


def capture(*args, cwd, label, input_bytes=None):
    """Keep Compose's resolved private environment and diagnostic output private."""
    try:
        result = subprocess.run(
            args, cwd=cwd, input=input_bytes, stdin=None if input_bytes is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=120,
        )
        return result.stdout
    except (subprocess.SubprocessError, OSError):
        raise VerificationError(label) from None


def checkout_is_exact(checkout, expected):
    def git(*args):
        return capture("git", "--no-replace-objects", *args, cwd=checkout, label="could not verify checkout").decode().strip()

    if git("for-each-ref", "refs/replace"):
        raise VerificationError("checkout has Git replacement refs")
    if git("remote", "get-url", "origin") not in EXPECTED_ORIGINS:
        raise VerificationError("unexpected Wishlist origin")
    if git("symbolic-ref", "--quiet", "--short", "HEAD") != "main":
        raise VerificationError("checkout must be on main")
    if git("rev-parse", "--verify", "HEAD") != expected:
        raise VerificationError("checkout differs from checked main")
    if git("status", "--porcelain", "--untracked-files=normal"):
        raise VerificationError("checkout is dirty")


def source_manifest(checkout, expected):
    """Hash the committed Git blobs, not potentially ignored checkout changes."""
    paths = capture(
        "git", "--no-replace-objects", "--literal-pathspecs", "ls-tree", "-r", "-z", "--full-tree", expected, "--",
        *RUNTIME_FILES, *RUNTIME_DIRS, cwd=checkout, label="could not list runtime source",
    )
    manifest = {}
    for entry in paths.split(b"\0"):
        if not entry:
            continue
        metadata, raw_name = entry.split(b"\t", 1)
        mode, kind, object_id = metadata.decode("ascii").split()
        name = raw_name.decode("utf-8")
        if mode not in ("100644", "100755") or kind != "blob":
            raise VerificationError("non-regular tracked runtime source")
        blob = capture(
            "git", "--no-replace-objects", "cat-file", "blob", object_id,
            cwd=checkout, label="could not hash runtime source",
        )
        manifest[name] = hashlib.sha256(blob).hexdigest()
    if not set(RUNTIME_FILES) <= manifest.keys() or any(
        not any(name.startswith(directory + "/") for name in manifest)
        for directory in RUNTIME_DIRS
    ):
        raise VerificationError("incomplete committed runtime source")
    return json.dumps(manifest, sort_keys=True).encode()


def check_mount_destination(target):
    if not isinstance(target, str) or not target.startswith("/"):
        raise VerificationError("unexpected container mount destination")
    normalized = posixpath.normpath("/" + target.lstrip("/"))
    if normalized in ("/", "/app") or normalized.startswith("/app/"):
        raise VerificationError("container mount overrides the verified application tree")


def image_ids(compose_dir):
    # Use the actual resolved project and service mappings, not just similarly
    # named tags that might belong to a different configuration. Never display
    # or persist full Compose config (it contains the private environment).
    contents = capture(
        "docker", "compose", "config", "--format", "json",
        cwd=compose_dir, label="could not resolve Compose image mappings",
    )
    try:
        config = json.loads(contents)
        if config["name"] != "home-server":
            raise ValueError()
        for service, tag in zip(SERVICES, TAGS):
            definition = config["services"][service]
            if (definition.get("image") or f'{config["name"]}-{service}') not in (tag, tag + ":latest"):
                raise ValueError()
            for volume in definition.get("volumes", []):
                check_mount_destination(volume["target"])
    except (TypeError, KeyError, ValueError):
        raise VerificationError("unexpected Compose image mapping") from None

    ids = []
    for tag in TAGS:
        value = capture(
            "docker", "image", "inspect", "--format", "{{.Id}}", tag,
            cwd=compose_dir, label=f"could not inspect {tag}",
        ).decode().strip()
        if not IMAGE_ID.fullmatch(value):
            raise VerificationError(f"invalid image ID for {tag}")
        ids.append(value)
    return tuple(ids)


def check_running_images(compose_dir, ids):
    """Compare what Compose actually started with the verified image receipt."""
    for service, expected_id in zip(SERVICES, ids):
        running = capture(
            "docker", "compose", "ps", "--status", "running", "-q", service,
            cwd=compose_dir, label=f"could not find running {service}",
        ).decode().strip()
        if not CONTAINER_ID.fullmatch(running):
            raise VerificationError(f"expected exactly one running {service} container")
        details = capture(
            "docker", "inspect", "--type", "container", "--format",
            "{{.Image}} {{.State.Running}}{{println}}{{range .Mounts}}{{println .Destination}}{{end}}",
            running, cwd=compose_dir, label=f"could not inspect running {service}",
        ).decode().strip().splitlines()
        if not details or details[0] != expected_id + " true":
            raise VerificationError(f"running {service} image differs from the verified receipt")
        for destination in details[1:]:
            if destination:
                check_mount_destination(destination)


def run_candidate_checks(compose_dir, ids, manifest):
    # Run by immutable image ID; do not pull, use host networking, mount host
    # files, source the production .env, or start a persistent service.
    base = ("docker", "run", "--rm", "--network", "none", "--pull", "never",
            "--no-healthcheck", "--workdir", "/app", "--entrypoint", "python")
    for image_id in dict.fromkeys(ids):
        capture(
            *base, "-i", image_id, "-c", HASH_PROBE, "/app", *RUNTIME_DIRS,
            cwd=compose_dir, input_bytes=manifest, label="candidate runtime hashes differ",
        )
        capture(
            *base, image_id, "-m", "pip", "check",
            cwd=compose_dir, label="candidate dependency check failed",
        )
        capture(
            *base,
            "-e", "FLASK_ENV=production",
            "-e", "DATABASE_URL=sqlite:////tmp/wishlist-release-probe.sqlite",
            "-e", "SECRET_KEY=synthetic-release-check",
            "-e", "FAMILY_PASSWORD=synthetic-release-check",
            "-e", "RATELIMIT_STORAGE_URI=memory://",
            "-e", "REDIS_URL=redis://127.0.0.1:6379/0",
            "-e", "CELERY_BROKER_URL=redis://127.0.0.1:6379/0",
            "-e", "SENTRY_DSN=http://synthetic@127.0.0.1:9/1",
            image_id, "-c", STARTUP_PROBE,
            cwd=compose_dir, label="candidate synthetic production startup failed",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-main", required=True)
    parser.add_argument("--assert-ids", nargs=3, metavar="IMAGE_ID",
                        help="Recheck a previously verified receipt immediately before use")
    parser.add_argument("--assert-running", action="store_true",
                        help="Also verify the actual running containers after recreation")
    args = parser.parse_args()
    if not SHA.fullmatch(args.expected_main):
        parser.error("expected main must be a full lowercase commit SHA")
    if args.assert_ids is not None and not all(IMAGE_ID.fullmatch(value) for value in args.assert_ids):
        parser.error("invalid verified image IDs")
    if args.assert_running and args.assert_ids is None:
        parser.error("--assert-running requires a previously verified three-image receipt")
    compose_dir = Path.home() / "home-server"
    checkout = compose_dir / "flask-app"
    try:
        checkout_is_exact(checkout, args.expected_main)
        ids = image_ids(compose_dir)
        if args.assert_ids is None:
            manifest = source_manifest(checkout, args.expected_main)
            run_candidate_checks(compose_dir, ids, manifest)
        elif ids != tuple(args.assert_ids):
            raise VerificationError("verified image IDs changed")
        if args.assert_running:
            check_running_images(compose_dir, ids)
        checkout_is_exact(checkout, args.expected_main)
        if image_ids(compose_dir) != ids:
            raise VerificationError("candidate image IDs changed during verification")
    except (VerificationError, UnicodeError, OSError, ValueError) as exc:
        # Never echo subprocess stdout/stderr, config, or source content.
        print(f"!! candidate image verification failed: {exc if isinstance(exc, VerificationError) else 'invalid verification data'}",
              file=sys.stderr)
        return 1
    print("Verified candidate images:", *ids)
    return 0


if __name__ == "__main__":
    sys.exit(main())
