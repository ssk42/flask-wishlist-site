"""The release planner reads only committed presentation-file changes."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "plan-home-server-web-release.py"
CSS = "static/css/main.css"
TEMPLATE = "templates/partials/_flash_messages.html"
SIDEBAR_JS = "static/js/app-behaviors.js"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def write(repo, file, content):
    path = repo / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def commit(repo):
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "fixture revision")
    return git(repo, "rev-parse", "HEAD")


def plan(repo, base, candidate, *options):
    return subprocess.run(
        [sys.executable, str(SCRIPT), base, candidate, "--repo", str(repo), *options],
        capture_output=True,
        text=True,
        timeout=10,
    )


def digest(content):
    return hashlib.sha256(content).hexdigest()


@pytest.fixture
def web_repo(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    git(tmp_path, "config", "user.name", "Test release")
    write(tmp_path, CSS, b"old css\n")
    write(tmp_path, TEMPLATE, b"old template\n")
    return tmp_path, commit(tmp_path)


def test_mixed_plan_hashes_only_committed_files(web_repo):
    repo, base = web_repo
    write(repo, CSS, b"new css\n")
    write(repo, TEMPLATE, b"new template\n")
    write(repo, "docs/CHANGELOG.md", b"not part of serving image")
    write(repo, "tests/fake.py", b"not part of serving image")
    candidate = commit(repo)
    write(repo, TEMPLATE, b"actual worktree not part of release\n")
    result = plan(repo, base, candidate)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "base": base,
        "candidate": candidate,
        "files": [
            {"path": CSS, "before_sha256": digest(b"old css\n"), "after_sha256": digest(b"new css\n")},
            {"path": TEMPLATE, "before_sha256": digest(b"old template\n"), "after_sha256": digest(b"new template\n")},
        ],
    }
    assert git(repo, "status", "--porcelain") == "M " + TEMPLATE
    assert (repo / TEMPLATE).read_bytes() == b"actual worktree not part of release\n"


def test_templates_only_plan_does_not_use_css_as_proof(web_repo):
    repo, base = web_repo
    write(repo, TEMPLATE, b"new template")
    result = plan(repo, base, commit(repo))
    assert result.returncode == 0, result.stderr
    assert [entry["path"] for entry in json.loads(result.stdout)["files"]] == [TEMPLATE]


@pytest.mark.parametrize("file", ["app.py", "Dockerfile", "requirements.txt", "static/js/app-behaviors.js"])
def test_non_presentation_change_stops_whole_plan(web_repo, file):
    repo, base = web_repo
    write(repo, CSS, b"new css")
    write(repo, file, b"runtime change")
    result = plan(repo, base, commit(repo))
    assert result.returncode != 0
    assert file in result.stderr
    assert not result.stdout


@pytest.mark.parametrize("mode", ["remove", "new", "symlink", "executable", "unusual path"])
def test_non_copyable_presentation_change_is_refused(web_repo, mode):
    repo, base = web_repo
    template = repo / TEMPLATE
    if mode == "remove":
        template.unlink()
    elif mode == "new":
        write(repo, "templates/new.html", b"new")
    elif mode == "symlink":
        template.unlink()
        template.symlink_to("../base.html")
    elif mode == "executable":
        template.chmod(0o755)
    else:
        unusual = "templates/line\nbreak.html"
        write(repo, unusual, b"before")
        base = commit(repo)
        write(repo, unusual, b"after")
    result = plan(repo, base, commit(repo))
    assert result.returncode != 0
    assert not result.stdout


def test_reflike_values_and_non_ancestor_fail(web_repo):
    repo, base = web_repo
    write(repo, CSS, b"new")
    candidate = commit(repo)
    assert plan(repo, "HEAD~", candidate).returncode != 0
    assert plan(repo, candidate, base).returncode != 0
    assert plan(repo, base, base).returncode != 0


def test_docs_only_is_not_a_web_release(web_repo):
    repo, base = web_repo
    write(repo, "docs/path.md", b"docs only")
    result = plan(repo, base, commit(repo))
    assert result.returncode != 0
    assert "no changed presentation files" in result.stderr
    assert not result.stdout



def test_sidebar_exception_is_explicit_and_limits_the_release_to_two_assets(web_repo):
    repo, _ = web_repo
    write(repo, SIDEBAR_JS, b"old sidebar behavior")
    base = commit(repo)
    write(repo, CSS, b"new sidebar styles")
    write(repo, SIDEBAR_JS, b"new sidebar behavior")
    candidate = commit(repo)

    ordinary = plan(repo, base, candidate)
    assert ordinary.returncode != 0
    explicit = plan(repo, base, candidate, "--with-sidebar-behavior")
    assert explicit.returncode == 0, explicit.stderr
    assert [file["path"] for file in json.loads(explicit.stdout)["files"]] == [CSS, SIDEBAR_JS]


@pytest.mark.parametrize("extras,include_css", [
    ([], False),
    ([TEMPLATE], True),
    (["static/js/item-form.js"], True),
    (["services/item_service.py"], True),
])
def test_sidebar_exception_still_rejects_partial_or_wider_releases(web_repo, extras, include_css):
    repo, _ = web_repo
    write(repo, SIDEBAR_JS, b"old sidebar behavior")
    base = commit(repo)
    write(repo, SIDEBAR_JS, b"new sidebar behavior")
    if include_css:
        write(repo, CSS, b"new sidebar styles")
    for file in extras:
        write(repo, file, b"out of scope")
    refusal = plan(repo, base, commit(repo), "--with-sidebar-behavior")
    assert refusal.returncode != 0
    assert not refusal.stdout
