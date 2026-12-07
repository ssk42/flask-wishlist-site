"""Exercise the home-server deploy's checkout guard using a fake SSH transport."""

import os
from pathlib import Path
import subprocess

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "deploy-home-server.sh"


@pytest.mark.parametrize("state", ["clean", "dirty", "hidden-untracked", "missing", "not-a-repo"])
def test_deploy_stops_before_fetch_if_checkout_cannot_be_verified(tmp_path, state):
    remote_home = tmp_path / "remote"
    checkout = remote_home / "home-server" / "flask-app"
    if state != "missing":
        checkout.mkdir(parents=True)
    if state in ("clean", "dirty", "hidden-untracked"):
        subprocess.run(["git", "init", "-q", str(checkout)], check=True)
    if state == "hidden-untracked":
        subprocess.run(["git", "-C", str(checkout), "config", "status.showUntrackedFiles", "no"], check=True)
    if state in ("dirty", "hidden-untracked"):
        (checkout / "untracked.txt").write_text("synthetic fixture")

    tools = tmp_path / "bin"
    tools.mkdir()
    ssh = tools / "ssh"
    ssh.write_text("""#!/bin/bash
set -eu
case "$2" in
    'echo ok') exit 0 ;;
    *'git status --porcelain'*) HOME="$FAKE_REMOTE_HOME" bash -c "$2" ;;
    *'git fetch origin'*) echo 'mock fetch reached' >&2; exit 71 ;;
    *) echo 'unexpected SSH command' >&2; exit 73 ;;
esac
""")
    ssh.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        "FAKE_REMOTE_HOME": str(remote_home),
    }
    result = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=10)
    if state == "clean":
        assert result.returncode == 71
        assert "mock fetch reached" in result.stderr
    else:
        assert result.returncode != 0
        assert "mock fetch reached" not in result.stderr
        assert "unexpected SSH command" not in result.stderr
        if state in ("dirty", "hidden-untracked"):
            assert "dirty worktree" in result.stderr
