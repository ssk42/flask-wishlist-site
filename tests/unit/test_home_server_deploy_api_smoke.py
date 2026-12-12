"""Deploy smoke checks a synthetic API session without leaking or retaining its token."""

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "scripts/deploy-home-server.sh"
SECRET = 'fixture "code" with a \\ slash'
TOKEN = "fixture-secret-token"
EMAIL = "smoke-fixture@example.invalid"


@pytest.mark.parametrize(
    "fault,endpoints,exit_code",
    [
        ("healthy", ["/auth/login", "/me", "/auth/logout"], 0),
        ("check_failed", ["/auth/login", "/me", "/auth/logout"], 22),
        ("check_redirect", ["/auth/login", "/me", "/auth/logout"], 1),
        ("login_failed", ["/auth/login"], 1),
        ("invalid_token", ["/auth/login"], 1),
        ("logout_failed", ["/auth/login", "/me", "/auth/logout"], 1),
        ("logout_redirect", ["/auth/login", "/me", "/auth/logout"], 1),
    ],
)
def test_deploy_api_smoke_is_private_and_cleans_up(
    tmp_path, fault, endpoints, exit_code
):
    remote_home = tmp_path / "host"
    work = remote_home / "home-server"
    work.mkdir(parents=True)
    (work / ".env").write_text(
        f"FAMILY_PASSWORD={shlex.quote(SECRET)}\nWISHLIST_API_SMOKE_EMAIL={shlex.quote(EMAIL)}\n"
        "UNRELATED_FIXTURE_CONFIG=do-not-export\n"
    )
    tools = tmp_path / "bin"
    tools.mkdir()
    ssh = tools / "ssh"
    ssh.write_text("""#!/bin/bash
set -eu
if [[ "$2" == "bash -s" ]]; then
  HOME="$FAKE_REMOTE_HOME" bash -s
else
  : # Earlier deploy stages are not executed by the fixture.
fi
""")
    ssh.chmod(0o755)

    curl = tools / "curl"
    curl.write_text(
        "#!" + sys.executable + "\n" + r"""
import json
import os
import sys

assert not {"FAMILY_PASSWORD", "WISHLIST_API_SMOKE_EMAIL", "SMOKE_FAMILY_CODE",
            "UNRELATED_FIXTURE_CONFIG"}.intersection(os.environ)
mode = os.environ["SMOKE_FAULT"]
args = sys.argv[1:]
value = sys.stdin.read()
assert not any(os.environ[k] in arg for k in ("FIXTURE_SECRET", "FIXTURE_TOKEN") for arg in args)
assert args[-1].startswith("http://127.0.0.1:5000/api/v1")
endpoint = args[-1].removeprefix("http://127.0.0.1:5000/api/v1")
with open(os.environ["SMOKE_LOG"], "a") as log:
    log.write(endpoint + "\n")
if endpoint == "/auth/login":
    assert ["--data-binary", "@-"] == args[args.index("--data-binary"):args.index("--data-binary") + 2]
    assert json.loads(value) == {
        "email": os.environ["FIXTURE_EMAIL"],
        "family_code": os.environ["FIXTURE_SECRET"],
    }
    if mode == "login_failed":
        sys.exit(22)
    token = os.environ["FIXTURE_TOKEN"] if mode != "invalid_token" else "bad\nheader"
    print(json.dumps({"token": token, "user": {"private-data": "not for deploy logs"}}))
elif endpoint in ("/me", "/auth/logout"):
    assert args[args.index("-H") + 1] == "@-"
    assert args[args.index("-o") + 1] == "/dev/null"
    assert value == "Authorization: Bearer " + os.environ["FIXTURE_TOKEN"] + "\n"
    if endpoint == "/me" and mode == "check_failed":
        sys.exit(22)
    if endpoint == "/auth/logout":
        assert args[args.index("-X") + 1] == "POST"
        if mode == "logout_failed":
            sys.exit(22)
    redirects = {"/me": "check_redirect", "/auth/logout": "logout_redirect"}
    print("302" if redirects.get(endpoint) == mode else "200", end="")
else:
    sys.exit("unexpected smoke endpoint")
"""
    )
    curl.chmod(0o755)
    call_log = tmp_path / "calls"
    env = {
        **os.environ,
        "PATH": str(tools) + os.pathsep + os.environ["PATH"],
        "FAKE_REMOTE_HOME": str(remote_home),
        "SMOKE_FAULT": fault,
        "SMOKE_LOG": str(call_log),
        "FIXTURE_SECRET": SECRET,
        "FIXTURE_TOKEN": TOKEN,
        "FIXTURE_EMAIL": EMAIL,
        "FAMILY_PASSWORD": "fixture-value-overridden-by-host-env",
    }

    run = subprocess.run(
        ["bash", str(SCRIPT), "--skip-backup"], env=env, capture_output=True, text=True, timeout=15
    )
    assert run.returncode == exit_code, run.stderr
    assert call_log.read_text().splitlines() == endpoints
    output = run.stdout + run.stderr
    assert not any(value in output for value in (SECRET, TOKEN, EMAIL, "private-data"))
    checked_session = fault in ("healthy", "logout_failed", "logout_redirect")
    assert ("Authenticated API: 200" in output) == checked_session
