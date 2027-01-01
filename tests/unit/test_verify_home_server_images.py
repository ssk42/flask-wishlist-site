"""Only exact, isolated, successfully probed images may be admitted."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "verify-home-server-images.py"
IDS = tuple("sha256:" + str(n) * 64 for n in (1, 2, 3))
RUNTIME = (
    "app.py", "config.py", "models.py", "extensions.py", "celery_app.py",
    "requirements.txt", "scripts/verify-public-wishlist-assets.py", "blueprints/__init__.py", "services/module.py",
    "templates/login.html", "static/css/main.css", "migrations/env.py",
)


@pytest.fixture
def candidate(tmp_path):
    home = tmp_path / "home"
    checkout = home / "home-server" / "flask-app"
    checkout.mkdir(parents=True)

    def git(*args):
        return subprocess.check_output(["git", "-C", str(checkout), *args], text=True).strip()

    git("init", "-qb", "main")
    git("remote", "add", "origin", "https://github.com/ssk42/flask-wishlist-site.git")
    for name in RUNTIME:
        path = checkout / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(("fixture " + name).encode())
    (checkout / "README.md").write_text("not runtime")
    git("add", ".")
    git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "commit", "-qm", "runtime")
    sha = git("rev-parse", "HEAD")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    trace = tmp_path / "trace"
    trace.touch()
    docker = bin_dir / "docker"
    docker.write_text("#!" + sys.executable + "\n" + r"""
import json
import os
from pathlib import Path
import sys

args = sys.argv[1:]
mode = os.environ["SCENARIO"]
log = Path(os.environ["DOCKER_TRACE"])
prior = [json.loads(line) for line in log.read_text().splitlines()]
with log.open("a") as output:
    output.write(json.dumps(args) + "\n")
services = ("flask_app", "celery_worker", "beat")
tags = tuple("home-server-" + service for service in services)
ids = tuple("sha256:" + str(n) * 64 for n in (1, 2, 3))
if args == ["compose", "config", "--format", "json"]:
    config = {
        "name": "home-server",
        "services": {service: {"environment": {"PASSWORD": "PRIVATE_COMPOSE_FIELD"}}
                     for service in services},
    }
    if mode == "unexpected-mapping":
        config["services"]["beat"]["image"] = "other:latest"
    if mode == "changed-mapping" and len(prior):
        config["services"]["beat"]["image"] = "other:latest"
    if mode == "configured-overlay":
        config["services"]["beat"]["volumes"] = [{"target": "/run/../app/templates"}]
    if mode == "double-slash-overlay":
        config["services"]["beat"]["volumes"] = [{"target": "//app/templates"}]
    if mode == "safe-mount":
        config["services"]["beat"]["volumes"] = [{"target": "/run/secrets/apns.p8"}]
    if mode == "unexpected-project":
        config["name"] = "other"
    print(json.dumps(config))
elif args[:5] == ["compose", "ps", "--status", "running", "-q"]:
    service = args[5]
    index = services.index(service)
    container_ids = tuple(chr(ord("a")+n)*64 for n in range(3))
    if mode == "missing-running" and index == 1:
        pass
    elif mode == "multiple-running" and index == 1:
        print(container_ids[0] + "\n" + container_ids[1])
    else:
        print(container_ids[index])
elif args[:4] == ["inspect", "--type", "container", "--format"]:
    assert ".Image" in args[4] and ".State.Running" in args[4] and ".Destination" in args[4]
    index = tuple(chr(ord("a")+n)*64 for n in range(3)).index(args[5])
    running = "false" if mode == "stopped-running" and index == 1 else "true"
    image = ids[0] if mode == "wrong-running" and index == 1 else ids[index]
    print(image + " " + running)
    print("/app/templates" if mode == "runtime-overlay" and index == 1 else "/run/secrets/apns.p8")
elif args[:4] == ["image", "inspect", "--format", "{{.Id}}"]:
    index = tags.index(args[4])
    if mode == "missing-image" and index == 1:
        sys.exit(1)
    if mode == "invalid-image" and index == 1:
        print("not-an-id")
    elif mode == "tag-changed" and index == 1 and sum(
        c[:2] == ["image", "inspect"] and c[-1] == args[-1] for c in prior
    ):
        print("sha256:" + "9" * 64)
    elif mode == "shared-images":
        print(ids[0])
    else:
        print(ids[index])
elif args[:12] == ["run", "--rm", "--network", "none", "--pull", "never",
                  "--no-healthcheck", "--workdir", "/app", "--entrypoint", "python", "-i"]:
    assert args[12] in ids and args[13] == "-c"
    assert args[15:] == ["/app", "blueprints", "services", "templates", "static", "migrations"]
    manifest = json.load(sys.stdin)
    assert manifest == json.loads(os.environ["EXPECTED_MANIFEST"])
    if mode == "hash-mismatch":
        print("PRIVATE_COMPOSE_FIELD", file=sys.stderr)
        sys.exit(1)
elif args[:11] == ["run", "--rm", "--network", "none", "--pull", "never",
                   "--no-healthcheck", "--workdir", "/app", "--entrypoint", "python"]:
    assert "-v" not in args and "--mount" not in args and "--env-file" not in args
    if args[-3:] == ["-m", "pip", "check"]:
        assert args[-4] in ids
        if mode == "pip-failure":
            sys.exit(1)
    else:
        assert args[-3] in ids and args[-2] == "-c"
        assert "SENTRY_DSN=http://synthetic@127.0.0.1:9/1" in args
        assert "DATABASE_URL=sqlite:////tmp/wishlist-release-probe.sqlite" in args
        assert "RATELIMIT_STORAGE_URI=memory://" in args
        assert "FLASK_ENV=production" in args
        assert "PRIVATE_COMPOSE_FIELD" not in " ".join(args)
        assert "verify_candidate_assets" in args[-1]
        if mode in ("startup-failure", "asset-delivery-failure"):
            sys.exit(1)
else:
    raise RuntimeError("unexpected Docker command")
""")
    docker.chmod(0o755)
    manifest = {name: hashlib.sha256(("fixture " + name).encode()).hexdigest() for name in RUNTIME}

    def run(scenario="success", *, pin=None, ids=None, running=False):
        trace.write_text("")
        arguments = [sys.executable, str(SCRIPT), "--expected-main", pin or sha]
        if ids is not None:
            arguments += ["--assert-ids", *ids]
        if running:
            arguments.append("--assert-running")
        result = subprocess.run(
            arguments, capture_output=True, text=True, timeout=30,
            env={**os.environ, "HOME": str(home),
                 "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"],
                 "DOCKER_TRACE": str(trace), "SCENARIO": scenario,
                 "EXPECTED_MANIFEST": json.dumps(manifest)},
        )
        commands = [json.loads(line) for line in trace.read_text().splitlines()]
        assert "PRIVATE_COMPOSE_FIELD" not in (result.stdout + result.stderr)
        return result, commands

    return run, checkout, git


def test_all_three_immutable_images_checked_before_receipt(candidate):
    run, _, _ = candidate
    result, commands = run()
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "Verified candidate images: " + " ".join(IDS)
    assert sum(command[0] == "run" for command in commands) == 9
    assert sum(command[:2] == ["image", "inspect"] for command in commands) == 6


def test_shared_images_checked_once_by_id(candidate):
    run, _, _ = candidate
    result, commands = run("shared-images")
    assert result.returncode == 0, result.stderr
    assert sum(command[0] == "run" for command in commands) == 3


@pytest.mark.parametrize("scenario", [
    "unexpected-mapping", "unexpected-project", "changed-mapping", "missing-image",
    "invalid-image", "tag-changed", "hash-mismatch", "pip-failure", "startup-failure", "asset-delivery-failure", "configured-overlay", "double-slash-overlay",
])
def test_no_receipt_after_candidate_failure(candidate, scenario):
    run, _, _ = candidate
    result, _ = run(scenario)
    assert result.returncode == 1
    assert "candidate image verification failed" in result.stderr
    assert not result.stdout


@pytest.mark.parametrize("scenario", ["dirty", "different-head", "non-main", "bad-pin", "unexpected-origin", "replace-ref"])
def test_reject_unsafe_checkout_before_docker(candidate, scenario):
    run, checkout, git = candidate
    pin = None
    if scenario == "dirty":
        (checkout / "app.py").write_text("unsaved release")
    elif scenario == "different-head":
        pin = "a" * 40
    elif scenario == "bad-pin":
        pin = "HEAD"
    elif scenario == "non-main":
        git("checkout", "-qb", "another")
    elif scenario == "replace-ref":
        # A replacement reference can alter Git object traversal even when
        # HEAD prints the same checked revision.
        head = git("rev-parse", "HEAD")
        git("update-ref", "refs/replace/" + head, head)
    else:
        git("remote", "set-url", "origin", "https://github.com/fixture/other.git")
    result, commands = run(pin=pin)
    assert result.returncode != 0 and not result.stdout
    assert not commands


def test_assert_receipt_rechecks_ids_without_running_containers(candidate):
    run, _, _ = candidate
    result, commands = run(ids=IDS)
    assert result.returncode == 0, result.stderr
    assert not any(command[0] == "run" for command in commands)
    assert run(ids=IDS[::-1])[0].returncode == 1
    assert run("tag-changed", ids=IDS)[0].returncode == 1
    result, commands = run(ids=("wrong", *IDS[1:]))
    assert result.returncode == 2 and not commands


@pytest.mark.parametrize("fault", [
    None, "different-bytes", "missing", "outside-symlink", "extra-module",
    "directory-symlink", "dot-env", "root-log", "root-rotated-log",
    "nested-rotated-log", "sqlite-wal", "sqlite-journal", "nested-env",
    "instance-state", "sqlite-backup", "root-env-variant",
])
def test_real_hash_probe_rejects_unexpected_runtime_content(tmp_path, fault):
    # Execute the exact in-container Python probe against an isolated local
    # tree, avoiding any dependence on a Docker daemon in hosted unit tests.
    root = tmp_path / "app"
    root.mkdir()
    (root / "services").mkdir()
    source = root / "services" / "module.py"
    data = b"committed source"
    source.write_bytes(data)
    expected = {"services/module.py": hashlib.sha256(data).hexdigest()}
    if fault == "different-bytes":
        source.write_bytes(b"modified source")
    elif fault == "missing":
        source.unlink()
    elif fault == "outside-symlink":
        external = tmp_path / "elsewhere.py"
        external.write_bytes(data)
        source.unlink()
        source.symlink_to(external)
    elif fault == "extra-module":
        (root / "services" / "ignored.py").write_bytes(b"not committed")
    elif fault == "directory-symlink":
        (root / "services" / "extra").symlink_to(tmp_path, target_is_directory=True)
    elif fault == "dot-env":
        (root / ".env").write_bytes(b"FIXTURE_SECRET=not-a-real-secret")
    elif fault == "root-log":
        (root / "wishlist.log").write_bytes(b"synthetic log")
    elif fault == "root-rotated-log":
        (root / "wishlist.log.1").write_bytes(b"synthetic rotated log")
    elif fault == "nested-rotated-log":
        (root / "docs").mkdir()
        (root / "docs" / "wishlist.log.2.gz").write_bytes(b"synthetic rotated log")
    elif fault == "sqlite-wal":
        (root / "wishlist.sqlite-wal").write_bytes(b"synthetic database sidecar")
    elif fault == "sqlite-journal":
        (root / "wishlist.db-journal").write_bytes(b"synthetic database journal")
    elif fault == "nested-env":
        (root / "docs").mkdir()
        (root / "docs" / ".env.dev").write_bytes(b"FIXTURE_SECRET=not-a-real-secret")
    elif fault == "instance-state":
        (root / "instance").mkdir()
        (root / "instance" / "local-state").write_bytes(b"synthetic state")
    elif fault == "sqlite-backup":
        (root / "wishlist.sqlite3.bak").write_bytes(b"synthetic database backup")
    elif fault == "root-env-variant":
        (root / ".env.staging").write_bytes(b"FIXTURE_SECRET=not-a-real-secret")
    # The checked-in public example remains admissible.
    (root / ".env.example").write_text("EXAMPLE_KEY=example")
    probe = runpy.run_path(str(SCRIPT))["HASH_PROBE"]
    result = subprocess.run(
        [sys.executable, "-c", probe, str(root), "services"],
        input=json.dumps(expected), capture_output=True, text=True, timeout=10,
    )
    assert (result.returncode == 0) == (fault is None), result.stderr


@pytest.mark.parametrize("scenario", ["wrong-running", "missing-running",
    "multiple-running", "stopped-running", "runtime-overlay"])
def test_running_container_verification_refuses_wrong_image_or_mount(candidate, scenario):
    run, _, _ = candidate
    result, commands = run(scenario, ids=IDS, running=True)
    assert result.returncode == 1
    assert not result.stdout
    assert not any(command[0] == "run" for command in commands)


def test_running_verification_checks_all_services_and_safe_mounts(candidate):
    run, _, _ = candidate
    result, commands = run("safe-mount", ids=IDS, running=True)
    assert result.returncode == 0, result.stderr
    assert sum(command[:2] == ["inspect", "--type"] for command in commands) == 3
    assert not any(command[0] == "run" for command in commands)
    result, commands = run(running=True)
    assert result.returncode == 2 and not commands


def test_missing_asset_verifier_is_rejected_before_image_execution(candidate):
    run, checkout, git = candidate
    (checkout / "scripts/verify-public-wishlist-assets.py").unlink()
    git("add", "-u")
    git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "missing verifier")
    result, commands = run(pin=git("rev-parse", "HEAD"))
    assert result.returncode == 1 and not result.stdout
    assert "incomplete committed runtime source" in result.stderr
    assert not any(command[0] == "run" for command in commands)
