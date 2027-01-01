#!/usr/bin/env python3
"""Compare installed dependency versions in two verified immutable Wishlist images."""
import argparse
import json
import re
import subprocess

IMAGE_ID = re.compile(r'sha256:[0-9a-f]{64}')
PLATFORM = re.compile(r'linux/[a-z0-9_]+')
NAME = re.compile(r'[A-Za-z0-9](?:[A-Za-z0-9._-]{0,126}[A-Za-z0-9])?')
VERSION = re.compile(r'[A-Za-z0-9.!+_-]{1,128}')
MAX_OUTPUT = 1024 * 1024


class ComparisonError(Exception):
    pass


def capture(*args):
    try:
        result = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, check=True, timeout=45)
    except (OSError, subprocess.SubprocessError):
        # Do not print Docker diagnostic output: image metadata may contain
        # environment values, and a package index URL may contain credentials.
        raise ComparisonError('could not read isolated image inventory') from None
    if len(result.stdout) > MAX_OUTPUT:
        raise ComparisonError('image inventory exceeded size limit')
    return result.stdout


def inspect_image(image, read):
    try:
        observed, platform = read('docker', 'image', 'inspect', '--format', '{{.Id}} {{.Os}}/{{.Architecture}}', image).decode('ascii').split()
    except (ValueError, UnicodeError):
        raise ComparisonError('invalid immutable image inspection') from None
    if observed != image or not PLATFORM.fullmatch(platform):
        raise ComparisonError('image ID or Linux platform differs from requested image')
    return platform


def parse_inventory(raw):
    try:
        values = json.loads(raw)
        if not isinstance(values, list) or not values or len(values) > 10000:
            raise ValueError()
        result = {}
        for item in values:
            # Only names and versions, not paths, package source URLs, or
            # environment data. Reject rather than echo unexpected fields.
            if not isinstance(item, dict) or set(item) != {'name', 'version'}:
                raise ValueError()
            name, version = item['name'], item['version']
            if (not isinstance(name, str) or not NAME.fullmatch(name)
                    or not isinstance(version, str) or not VERSION.fullmatch(version)):
                raise ValueError()
            normalized = re.sub(r'[-_.]+', '-', name).lower()
            if normalized in result:
                raise ValueError()
            result[normalized] = version
        return result
    except (TypeError, ValueError, UnicodeError):
        raise ComparisonError('invalid or ambiguous package inventory') from None


def inventory(image, read):
    return parse_inventory(read(
        'docker', 'run', '--rm', '--network', 'none', '--pull', 'never', '--no-healthcheck',
        '--entrypoint', 'python', image, '-m', 'pip', 'list', '--format=json', '--disable-pip-version-check',
    ))


def compare_images(before, after, read=capture):
    if not IMAGE_ID.fullmatch(before) or not IMAGE_ID.fullmatch(after):
        raise ComparisonError('use full immutable sha256 image IDs, not tags')
    platform = inspect_image(before, read)
    if before != after and inspect_image(after, read) != platform:
        raise ComparisonError('cannot compare images for different Linux platforms')
    previous = inventory(before, read)
    candidate = previous if before == after else inventory(after, read)
    return {
        'before': before, 'after': after, 'platform': platform,
        'before_count': len(previous), 'after_count': len(candidate),
        'added': [{'name': name, 'version': candidate[name]} for name in sorted(candidate.keys() - previous.keys())],
        'removed': [{'name': name, 'version': previous[name]} for name in sorted(previous.keys() - candidate.keys())],
        'changed': [{'name': name, 'before': previous[name], 'after': candidate[name]}
                    for name in sorted(previous.keys() & candidate.keys()) if previous[name] != candidate[name]],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--before', required=True, help='full immutable ID of the known-serving image')
    parser.add_argument('--after', required=True, help='full immutable ID of the admitted candidate image')
    args = parser.parse_args()
    try:
        result = compare_images(args.before, args.after)
    except ComparisonError as exc:
        parser.exit(1, f'Dependency comparison failed: {exc}\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
