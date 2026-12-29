#!/usr/bin/env python3
"""Verify the checked-in browser asset bytes against local upstream npm packs."""

import argparse
import base64
import hashlib
import json
from pathlib import Path
import tarfile


def verify(vendor, packages):
    manifest = json.loads((vendor / "manifest.json").read_text())
    for name, metadata in manifest["packages"].items():
        version = metadata["version"]
        stem = name.removeprefix("@").replace("/", "-")
        archive_path = packages / f"{stem}-{version}.tgz"
        if hashlib.sha256(archive_path.read_bytes()).hexdigest() != metadata["npm_tarball_sha256"]:
            raise ValueError(f"upstream archive hash differs: {name}@{version}")
        with tarfile.open(archive_path, "r:gz") as archive:
            package = json.load(archive.extractfile("package/package.json"))
            if package["name"] != name or package["version"] != version or package["license"] != metadata["license"]:
                raise ValueError(f"upstream package metadata differs: {name}@{version}")
            prefix = f"{name}@{version}/"
            for local, entry in manifest["files"].items():
                if entry["package"] != name:
                    continue
                if entry["version"] != version or not entry["source"].startswith(prefix):
                    raise ValueError(f"invalid upstream file reference: {local}")
                member = archive.getmember("package/" + entry["source"].removeprefix(prefix))
                if not member.isfile():
                    raise ValueError(f"upstream asset is not a regular file: {local}")
                original = archive.extractfile(member).read()
                local_file = vendor / local
                if (
                    not local_file.resolve().is_relative_to(vendor.resolve())
                    or local_file.is_symlink()
                    or original != local_file.read_bytes()
                    or hashlib.sha256(original).hexdigest() != entry["sha256"]
                    or "sha384-" + base64.b64encode(hashlib.sha384(original).digest()).decode() != entry["integrity"]
                ):
                    raise ValueError(f"vendored asset differs from upstream: {local}")
    observed = {p.relative_to(vendor).as_posix() for p in vendor.rglob("*") if p.is_file()}
    if observed != set(manifest["files"]) | {"manifest.json"}:
        raise ValueError("unexpected or missing files in the vendor tree")
    if {entry["package"] for entry in manifest["files"].values()} != set(manifest["packages"]):
        raise ValueError("manifest package coverage differs")
    return len(manifest["packages"]), len(manifest["files"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packages", type=Path, required=True, help="directory of pinned npm pack archives")
    parser.add_argument("--vendor-dir", type=Path, default=Path(__file__).resolve().parents[1] / "static/vendor")
    args = parser.parse_args()
    try:
        n, count = verify(args.vendor_dir, args.packages)
    except (KeyError, ValueError, OSError, tarfile.TarError) as exc:
        parser.exit(1, f"Vendor verification failed: {exc}\n")
    print(f"Verified {count} exact asset/license copies from {n} pinned upstream npm packages.")


if __name__ == "__main__":
    main()
