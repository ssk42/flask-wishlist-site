"""The home-server deploy only advances to a checked release."""

import os
from pathlib import Path
import subprocess

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "deploy-home-server.sh"


def _git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


def _commit(repo, content):
    (repo / "release.txt").write_text(content)
    _git(repo, "add", "release.txt")
    _git(repo, "-c", "user.name=Release fixture", "-c", "user.email=release@example.invalid", "commit", "-qm", content)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def release_fixture(tmp_path):
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    _git(upstream, "init", "-qb", "main")
    old = _commit(upstream, "old")
    remote_home = tmp_path / "remote"
    checkout = remote_home / "home-server" / "flask-app"
    checkout.parent.mkdir(parents=True)
    _git(tmp_path, "clone", "-q", str(upstream), str(checkout))
    candidate = _commit(upstream, "candidate")

    tools = tmp_path / "bin"
    tools.mkdir()
    trace = tmp_path / "trace"
    trace.touch()
    ssh = tools / "ssh"
    ssh.write_text("""#!/bin/bash
set -eu
[[ "$1" == steve@hp-server ]]
shift
if [[ "$*" == "echo ok" ]]; then echo 'ssh' >> "$RELEASE_TRACE"; exit 0; fi
if [[ "$1" == 'bash -s -- backup' ]]; then
  echo 'backup' >> "$RELEASE_TRACE"
  if [[ "$RELEASE_SCENARIO" == pinned ]]; then
    cat >/dev/null
    echo 'fixture stopped at database backup' >&2
    exit 71
  fi
  if [[ "$RELEASE_SCENARIO" == backup-silent ]]; then
    cat >/dev/null
    exit 0
  fi
  # SSH forwards the script as a non-seekable stream, not a heredoc file.
  set -o pipefail
  cat | HOME="$FAKE_REMOTE_HOME" bash -s -- backup
  exit $?
fi
if [[ "$1" == bash && "$2" == -s && "$3" == -- ]]; then
  shift 3
  HOME="$FAKE_REMOTE_HOME" bash -s -- "$@"
  exit $?
fi
case "$1" in
  *'flask db current'*|*'flask db heads'*)
    [[ "$1" == 'cd ~/home-server && docker compose exec -T -e FLASK_APP=app.py flask_app flask db '* ]] || exit 73
    if [[ "$RELEASE_SCENARIO" == diagnostic-unavailable ]]; then
      echo 'do not echo raw remote diagnostics' >&2
      exit 74
    fi
    if [[ "$RELEASE_SCENARIO" == diagnostic-unexpected ]]; then
      echo "do not echo raw remote diagnostics"
      exit 0
    fi
    if [[ "$RELEASE_SCENARIO" == diagnostic-with-startup-log ]]; then
      echo '{"message": "do not echo raw remote diagnostics"}'
    fi
    echo 'f2a4c6e8b1d3 (head)'
    ;;
  *'docker compose ps --status running --services watchtower'*)
    echo 'probe' >> "$RELEASE_TRACE"
    case "$RELEASE_SCENARIO" in
      initially-stopped|stopped-build-error) ;;
      unknown-state) echo unexpected ;;
      *) echo watchtower ;;
    esac
    ;;
  *'docker compose stop watchtower'*)
    echo 'pause' >> "$RELEASE_TRACE"
    case "$RELEASE_SCENARIO" in
      stop-error) exit 64 ;;
      dirty-before-build) touch "$FAKE_REMOTE_HOME/home-server/flask-app/local-draft.txt" ;;
      changed-before-build) "$REAL_GIT" -C "$FAKE_REMOTE_HOME/home-server/flask-app" checkout -q HEAD^ ;;
    esac
    ;;
  *'docker compose build flask_app celery_worker beat'*)
    HOME="$FAKE_REMOTE_HOME" bash -c "$1"
    ;;
  *'docker compose run --rm -T --pull never flask_app flask db upgrade'*)
    [[ "$1" == *"scripts/verify-home-server-images.py"* && "$1" == *"--assert-ids 'sha256:$(printf '%064d' 1)' 'sha256:$(printf '%064d' 2)' 'sha256:$(printf '%064d' 3)'"* ]] || exit 73
    if [[ "$RELEASE_SCENARIO" == changed-before-migrate ]]; then exit 1; fi
    echo 'migrate' >> "$RELEASE_TRACE"
    if [[ "$RELEASE_SCENARIO" == migration-error ]]; then exit 66; fi
    ;;
  *'docker compose up -d --no-build --pull never --no-deps --force-recreate'*)
    [[ "$1" == *"scripts/verify-home-server-images.py"* && "$1" == *"--assert-ids 'sha256:$(printf '%064d' 1)' 'sha256:$(printf '%064d' 2)' 'sha256:$(printf '%064d' 3)'"* ]] || exit 73
    if [[ "$RELEASE_SCENARIO" == changed-before-up ]]; then exit 1; fi
    echo 'up' >> "$RELEASE_TRACE"
    [[ "$1" == *'--wait --wait-timeout 120'* && "$1" == *'--assert-running'* ]] || exit 73
    if [[ "$RELEASE_SCENARIO" == restart-error ]]; then exit 67; fi
    echo 'verify-running' >> "$RELEASE_TRACE"
    if [[ "$RELEASE_SCENARIO" == running-mismatch ]]; then exit 1; fi
    ;;
  *'scripts/verify-home-server-images.py'*'--expected-main '*)
    echo 'verify-images' >> "$RELEASE_TRACE"
    [[ "$1" == *'--expected-main '* ]] || exit 73
    case "$RELEASE_SCENARIO" in
      verify-error) exit 75 ;;
      verify-silent) exit 0 ;;
      verify-malformed) echo 'Verified candidate images: invalid'; exit 0 ;;
    esac
    echo "Verified candidate images: sha256:$(printf '%064d' 1) sha256:$(printf '%064d' 2) sha256:$(printf '%064d' 3)"
    ;;
  *'docker compose start watchtower'*)
    echo 'restore' >> "$RELEASE_TRACE"
    if [[ "$RELEASE_SCENARIO" == restore-error ]]; then exit 68; fi
    ;;
  *'login:%{http_code}'*)
    echo 'post-release' >> "$RELEASE_TRACE"
    [[ "$1" == *'--max-time 8'* ]] || exit 73
    case "$RELEASE_SCENARIO" in
      login-redirect) echo login:302 ;;
      login-down) exit 22 ;;
      *) echo login:200 ;;
    esac
    ;;
  *'celery -A celery_app inspect --timeout 8 ping'*)
    echo 'worker-ping' >> "$RELEASE_TRACE"
    if [[ "$RELEASE_SCENARIO" == worker-down ]]; then exit 69; fi
    ;;
  'bash -s')
    echo 'auth-smoke' >> "$RELEASE_TRACE"
    cat >/dev/null
    ;;
  *) printf 'unexpected remote command: %s\\n' "$1" >&2; exit 73 ;;
esac
""")
    ssh.chmod(0o755)
    git_shim = tools / "git"
    git_shim.write_text("""#!/bin/bash
set -eu
if [[ "$*" == "remote get-url origin" ]]; then
  if [[ "${RELEASE_SCENARIO:-}" == wrong-origin ]]; then
    echo https://github.com/example/unrelated.git
  else
    echo https://github.com/ssk42/flask-wishlist-site.git
  fi
  exit 0
fi
if [[ "$1" == fetch ]]; then
  echo 'fetch' >> "$RELEASE_TRACE"
  "$REAL_GIT" "$@"
  if [[ "${RELEASE_SCENARIO:-}" == dirty-during-fetch ]]; then
    printf 'keep me\\n' > added-during-fetch.txt
  fi
  if [[ "${RELEASE_SCENARIO:-}" == moved-during-fetch ]]; then
    "$REAL_GIT" switch -qc moving-branch
  fi
  exit 0
fi
exec "$REAL_GIT" "$@"
""")
    git_shim.chmod(0o755)

    docker = tools / "docker"
    docker.write_text("""#!/bin/bash
set -eu
if [[ "$*" == 'compose exec -T db pg_dump -U fixture-user fixture-db' ]]; then
  echo 'dump' >> "$RELEASE_TRACE"
  # Compose can consume stdin even with -T; the dump has no input.
  cat >/dev/null
  case "$RELEASE_SCENARIO" in
    backup-empty) exit 0 ;;
    backup-interrupted) echo "partial fixture output"; exit 87 ;;
    *) echo "verified fixture dump"; exit 0 ;;
  esac
fi
[[ "$*" == 'compose build flask_app celery_worker beat' ]]
echo 'build' >> "$RELEASE_TRACE"
case "$RELEASE_SCENARIO" in
  build-error|stopped-build-error|restore-error) exit 65 ;;
esac
""")
    docker.chmod(0o755)

    real_git = subprocess.check_output(["which", "git"], text=True).strip()
    env = {
        **os.environ,
        "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        "FAKE_REMOTE_HOME": str(remote_home),
        "REAL_GIT": real_git,
        "RELEASE_TRACE": str(trace),
        # Git in the fixture reads only temporary repositories and never a real remote.
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
    }
    return upstream, checkout, old, candidate, trace, env


@pytest.mark.parametrize(
    "args",
    [[], ["--expected-main"], ["--expected-main", "main"], ["--expected-main", "a" * 39],
     ["--expected-main", "a" * 40, "--expected-main", "b" * 40]],
)
def test_requires_one_full_sha_before_attempting_ssh(release_fixture, args):
    _, _, _, _, trace, env = release_fixture
    result = subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=10)
    assert result.returncode == 2
    assert "--expected-main" in result.stderr
    assert trace.read_text() == ""


@pytest.mark.parametrize(
    "state",
    [
        "pinned", "dirty", "hidden-untracked", "missing", "not-a-repo", "wrong-origin",
        "different-branch", "origin-advanced", "non-fast-forward", "dirty-during-fetch", "moved-during-fetch",
    ],
)
def test_deploy_pin_controls_checkout_before_database_or_containers(release_fixture, state):
    upstream, checkout, old, candidate, trace, env = release_fixture
    if state == "hidden-untracked":
        _git(checkout, "config", "status.showUntrackedFiles", "no")
    if state in ("dirty", "hidden-untracked"):
        (checkout / "untracked.txt").write_text("synthetic work to keep")
    if state == "missing":
        checkout.rename(checkout.with_name("preserved-checkout"))
    if state == "not-a-repo":
        (checkout / ".git").rename(checkout / "saved-dotgit")
    if state == "different-branch":
        _git(checkout, "switch", "-qc", "not-main")
    if state == "origin-advanced":
        _commit(upstream, "unreviewed")
    if state == "non-fast-forward":
        old = _commit(checkout, "local differs")
    env["RELEASE_SCENARIO"] = state

    result = subprocess.run(
        ["bash", str(SCRIPT), "--expected-main", candidate],
        env=env, capture_output=True, text=True, timeout=10,
    )
    events = trace.read_text().splitlines()
    if state == "pinned":
        assert result.returncode == 71
        assert "Verified release checkout:" in result.stdout
        assert events == ["ssh", "fetch", "backup"]
        assert _git(checkout, "rev-parse", "HEAD") == candidate
        return

    assert result.returncode != 0
    assert "Verified release checkout:" not in result.stdout
    assert "backup" not in events
    assert "unexpected remote command" not in result.stderr
    should_fetch = state in ("origin-advanced", "non-fast-forward", "dirty-during-fetch", "moved-during-fetch")
    assert ("fetch" in events) == should_fetch
    if state not in ("missing", "not-a-repo"):
        assert _git(checkout, "rev-parse", "HEAD") == old
    if state in ("dirty", "hidden-untracked"):
        assert "dirty worktree" in result.stderr
        assert (checkout / "untracked.txt").read_text() == "synthetic work to keep"
    if state == "origin-advanced":
        assert "origin main differs from the checked release" in result.stderr
    if state == "dirty-during-fetch":
        assert "became dirty during fetch" in result.stderr
        assert (checkout / "added-during-fetch.txt").read_text() == "keep me\n"


@pytest.mark.parametrize(
    ("state", "exit_code", "steps"),
    [
        ("running", 0, ["pause", "build", "verify-images", "migrate", "up", "verify-running", "restore", "post-release", "worker-ping", "auth-smoke"]),
        ("initially-stopped", 0, ["build", "verify-images", "migrate", "up", "verify-running", "post-release", "worker-ping", "auth-smoke"]),
        ("login-redirect", 1, ["pause", "build", "verify-images", "migrate", "up", "verify-running", "restore", "post-release"]),
        ("login-down", 1, ["pause", "build", "verify-images", "migrate", "up", "verify-running", "restore", "post-release"]),
        ("worker-down", 1, ["pause", "build", "verify-images", "migrate", "up", "verify-running", "restore", "post-release", "worker-ping"]),
        ("stop-error", 64, ["pause", "restore"]),
        ("build-error", 65, ["pause", "build", "restore"]),
        ("stopped-build-error", 65, ["build"]),
        ("verify-error", 1, ["pause", "build", "verify-images", "restore"]),
        ("verify-silent", 1, ["pause", "build", "verify-images", "restore"]),
        ("verify-malformed", 1, ["pause", "build", "verify-images", "restore"]),
        ("changed-before-migrate", 1, ["pause", "build", "verify-images", "restore"]),
        ("changed-before-up", 1, ["pause", "build", "verify-images", "migrate", "restore"]),
        ("migration-error", 66, ["pause", "build", "verify-images", "migrate", "restore"]),
        ("restart-error", 67, ["pause", "build", "verify-images", "migrate", "up", "restore"]),
        ("running-mismatch", 1, ["pause", "build", "verify-images", "migrate", "up", "verify-running", "restore"]),
        ("restore-error", 65, ["pause", "build", "restore"]),
        ("unknown-state", 1, []),
        ("dirty-before-build", 1, ["pause", "restore"]),
        ("changed-before-build", 1, ["pause", "restore"]),
    ],
)
def test_watchtower_returns_to_its_prior_state_after_release_attempt(release_fixture, state, exit_code, steps):
    _, checkout, _, candidate, trace, env = release_fixture
    env["RELEASE_SCENARIO"] = state
    # This entirely mocked run does not have a database or credentials.
    result = subprocess.run(
        ["bash", str(SCRIPT), "--expected-main", candidate, "--skip-backup"],
        env=env, capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == exit_code, result.stdout + result.stderr
    assert trace.read_text().splitlines() == ["ssh", "fetch", "probe", *steps]
    if state in ("login-redirect", "login-down"):
        assert "did not return HTTP 200" in result.stderr
    if state == "worker-down":
        assert "worker did not respond" in result.stderr
    if state == "restore-error":
        assert "could not restore Watchtower" in result.stderr
    if state in ("verify-error", "verify-silent", "verify-malformed"):
        assert "candidate image verification" in result.stderr
        assert "migrate" not in steps and "up" not in steps
    if state == "dirty-before-build":
        assert "became dirty before the build" in result.stderr
        assert (checkout / "local-draft.txt").exists()
    if state == "changed-before-build":
        assert "changed before the build" in result.stderr



@pytest.mark.parametrize("state", ["backup-healthy", "backup-empty", "backup-interrupted", "backup-silent"])
def test_database_backup_is_private_and_never_overwrites_previous_dump(release_fixture, state):
    _, checkout, _, candidate, trace, env = release_fixture
    env["RELEASE_SCENARIO"] = state
    fixture_home = checkout.parent.parent
    (checkout.parent / ".env").write_text("POSTGRES_USER=fixture-user\nPOSTGRES_DB=fixture-db\n")
    earlier = fixture_home / "wishlist-backup-earlier.sql"
    earlier.write_text("keep this verified backup")

    for _ in range(2):
        run = subprocess.run(
            ["bash", str(SCRIPT), "--expected-main", candidate],
            env=env, capture_output=True, text=True, timeout=15,
        )
        assert not list(fixture_home.glob(".wishlist-pending-*"))
        assert earlier.read_text() == "keep this verified backup"
        if state == "backup-healthy":
            assert run.returncode == 0, run.stderr
            assert "Database backup verified" in run.stdout
        else:
            assert run.returncode != 0
            assert "Database backup verified" not in run.stdout
            if state == "backup-silent":
                assert "did not confirm a completed database backup" in run.stderr

    new_backups = set(fixture_home.glob("wishlist-backup-*.sql")) - {earlier}
    if state == "backup-healthy":
        assert len(new_backups) == 2
        assert all(f.read_text() == "verified fixture dump\n" for f in new_backups)
        assert all(f.stat().st_mode & 0o777 == 0o600 for f in new_backups)
    else:
        assert not new_backups
        assert "probe" not in trace.read_text()


@pytest.mark.parametrize("state", ["running", "diagnostic-with-startup-log", "diagnostic-unavailable", "diagnostic-unexpected"])
def test_release_reports_schema_from_live_compose_project(release_fixture, state):
    _, _, _, candidate, trace, env = release_fixture
    env["RELEASE_SCENARIO"] = state
    run = subprocess.run(
        ["bash", str(SCRIPT), "--expected-main", candidate, "--skip-backup"],
        env=env, capture_output=True, text=True, timeout=10,
    )

    assert run.returncode == 0, run.stderr
    assert "migrate" in trace.read_text().splitlines()
    for revision in ("current", "heads"):
        expected = "f2a4c6e8b1d3 (head)" if state in ("running", "diagnostic-with-startup-log") else "unavailable"
        assert f"Schema {revision}: {expected}" in run.stdout
    assert "do not echo raw remote diagnostics" not in run.stdout + run.stderr
