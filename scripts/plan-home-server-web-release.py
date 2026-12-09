"""Print checksums for a reviewed, presentation-only Wishlist release.

This reads committed Git objects. It does not fetch, inspect user data, build
an image, or connect to the server. The rollout still requires the runbook gates.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess


CSS = "static/css/main.css"
SIDEBAR_JS = "static/js/app-behaviors.js"
TEMPLATE = re.compile(r"templates/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+[.]html")


class UnsafeRelease(Exception):
    """The approved Git objects are not eligible for a narrow release."""


def git(repo, *args):
    return subprocess.run(
        ["git", "--no-replace-objects", "--literal-pathspecs", "-C", str(repo), *args],
        check=True,
        capture_output=True,
    ).stdout


def blob_hash(repo, commit, file):
    record = git(repo, "ls-tree", "--full-tree", "-z", commit, "--", file)
    meta, _, name = record.partition(b"\t")
    fields = meta.split()
    if len(fields) != 3 or fields[:2] != [b"100644", b"blob"] or name != file.encode() + b"\0":
        raise UnsafeRelease(f"expected an existing regular non-executable file: {file}")
    return hashlib.sha256(git(repo, "cat-file", "blob", fields[2].decode("ascii"))).hexdigest()


def release_plan(repo, base, candidate, with_sidebar_behavior=False):
    for revision in (base, candidate):
        if re.fullmatch(r"[a-f0-9]{40}", revision) is None:
            raise UnsafeRelease("provide full lowercase commit hashes, not branch names")
        if git(repo, "cat-file", "-t", revision) != b"commit\n":
            raise UnsafeRelease(f"not a commit: {revision}")

    if base == candidate:
        raise UnsafeRelease("base and candidate must be different commits")
    try:
        git(repo, "merge-base", "--is-ancestor", base, candidate)
    except subprocess.CalledProcessError as exc:
        if exc.returncode != 1:
            raise
        raise UnsafeRelease("candidate is not a fast-forward from the base") from exc

    raw = git(
        repo, "diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--ignore-submodules=none",
        "--name-status", "-z", base, candidate, "--",
    )
    fields = raw.split(b"\0")
    if fields[-1] != b"" or len(fields) % 2 != 1:
        raise UnsafeRelease("unexpected Git diff format")
    files = []
    for status, name in zip(fields[:-1:2], fields[1:-1:2]):
        file = name.decode("utf-8", errors="surrogateescape")
        if file.startswith(("docs/", "tests/")):
            continue
        sidebar_script = with_sidebar_behavior and file == SIDEBAR_JS
        if file != CSS and not sidebar_script and TEMPLATE.fullmatch(file) is None:
            raise UnsafeRelease(f"not a presentation-only file: {file!r}")
        if status != b"M":
            raise UnsafeRelease(f"only modifications to existing presentation files are supported: {file}")
        before = blob_hash(repo, base, file)
        after = blob_hash(repo, candidate, file)
        if before == after:
            raise UnsafeRelease(f"unsupported mode-only change: {file}")
        files.append({"path": file, "before_sha256": before, "after_sha256": after})
    if with_sidebar_behavior and {entry["path"] for entry in files} != {CSS, SIDEBAR_JS}:
        raise UnsafeRelease("a sidebar release must contain only the matched CSS and browser behavior assets")
    if not files:
        raise UnsafeRelease("no changed presentation files")
    return {"base": base, "candidate": candidate, "files": sorted(files, key=lambda x: x["path"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("base", help="verified currently deployed commit")
    parser.add_argument("candidate", help="reviewed target commit")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="path to the Wishlist Git checkout")
    parser.add_argument("--with-sidebar-behavior", action="store_true",
                        help="require the exact sidebar CSS and app-behaviors.js pair")
    args = parser.parse_args()
    try:
        plan = release_plan(args.repo, args.base, args.candidate, args.with_sidebar_behavior)
    except UnsafeRelease as exc:
        parser.exit(1, f"No web-only release plan: {exc}\n")
    except subprocess.CalledProcessError:
        parser.exit(1, "No web-only release plan: could not read the specified local Git objects.\n")
    print(json.dumps(plan, indent=2))


if __name__ == "__main__":
    main()
