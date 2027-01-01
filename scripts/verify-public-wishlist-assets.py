#!/usr/bin/env python3
"""Check exact committed core browser assets through the anonymous public edge."""
import argparse
import base64
from dataclasses import dataclass
import hashlib
import http.client
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit

HOST = 'gifts.stevereitz.dev'
LOGIN = '/login'
PREFIX = '/static/vendor/'
ICON = 'bootstrap-icons/1.11.3/font/bootstrap-icons.min.css'
CORE = {
    'bootstrap/5.3.2/css/bootstrap.min.css': ('link', {'text/css'}),
    'bootstrap/5.3.2/js/bootstrap.bundle.min.js': ('script', {'application/javascript', 'text/javascript'}),
    'htmx/1.9.10/htmx.min.js': ('script', {'application/javascript', 'text/javascript'}),
    ICON: ('link', {'text/css'}),
}
FONT_DIR = 'bootstrap-icons/1.11.3/font/fonts/'
FONT_NAMES = {
    FONT_DIR + 'bootstrap-icons.woff': {'font/woff'},
    FONT_DIR + 'bootstrap-icons.woff2': {'font/woff2'},
}
FONT_QUERY = re.compile(r'[0-9a-f]{32}')
MAX_BODY = 1024 * 1024
SHA = re.compile(r'[0-9a-f]{40}')


class VerificationError(Exception):
    pass


@dataclass(frozen=True)
class Response:
    status: int
    headers: dict[str, str]
    body: bytes


@dataclass(frozen=True)
class Asset:
    path: str
    data: bytes
    media_types: frozenset[str]
    sri: str
    tag: str | None


def request_path_ok(path):
    if path == LOGIN or path in {PREFIX + name for name in CORE}:
        return True
    parts = urlsplit(path)
    return (not parts.scheme and not parts.netloc and not parts.fragment
            and parts.path in {PREFIX + name for name in FONT_NAMES}
            and bool(FONT_QUERY.fullmatch(parts.query)))


def fetch(path):
    if not request_path_ok(path):
        raise VerificationError('unexpected public path')
    connection = http.client.HTTPSConnection(HOST, timeout=12)
    try:
        connection.request('GET', path, headers={
            'Accept-Encoding': 'identity', 'User-Agent': 'Wishlist-asset-release-verification/1.0',
        })
        response = connection.getresponse()
        headers = {}
        for name, value in response.getheaders():
            name = name.lower()
            headers[name] = ', '.join(filter(None, (headers.get(name), value)))
        if 'challenge' in {v.strip().lower() for v in headers.get('cf-mitigated', '').split(',')}:
            raise VerificationError(f'public edge challenged {path}; verification stopped')
        if headers.get('content-encoding', 'identity').lower() != 'identity':
            raise VerificationError(f'unexpected content encoding for {path}')
        body = response.read(MAX_BODY + 1)
        if len(body) > MAX_BODY:
            raise VerificationError(f'public response exceeds size limit for {path}')
        return Response(response.status, headers, body)
    except (OSError, http.client.HTTPException):
        raise VerificationError(f'HTTPS request failed for {path}') from None
    finally:
        connection.close()


def committed_bytes(repo, commit, name):
    def git(*args):
        return subprocess.check_output(
            ['git', '--no-replace-objects', '--literal-pathspecs', '-C', str(repo), *args],
            stderr=subprocess.DEVNULL, timeout=15,
        )
    try:
        if not SHA.fullmatch(commit) or git('cat-file', '-t', commit) != b'commit\n':
            raise ValueError()
        metadata, _, filename = git('ls-tree', '--full-tree', '-z', commit, '--', name).partition(b'\t')
        fields = metadata.split()
        if len(fields) != 3 or fields[:2] != [b'100644', b'blob'] or filename != name.encode() + b'\0':
            raise ValueError()
        return git('cat-file', 'blob', fields[2].decode('ascii'))
    except (ValueError, OSError, subprocess.SubprocessError):
        raise VerificationError('could not read exact committed asset') from None


def asset_sri(data):
    return 'sha384-' + base64.b64encode(hashlib.sha384(data).digest()).decode('ascii')


def expected_assets(read):
    """Load the six allowlisted payloads, checking manifest and CSS font references."""
    try:
        manifest = json.loads(read('static/vendor/manifest.json'))['files']
        assets = []
        for name, (tag, media) in CORE.items():
            data = read('static/vendor/' + name)
            entry = manifest[name]
            sri = asset_sri(data)
            if hashlib.sha256(data).hexdigest() != entry['sha256'] or sri != entry['integrity']:
                raise VerificationError(f'committed manifest differs for {name}')
            assets.append(Asset(PREFIX + name, data, frozenset(media), sri, tag))
        icon_css = next(a.data for a in assets if a.path == PREFIX + ICON).decode('utf-8')
        refs = re.findall(r'url\(\s*["\']?([^"\')\s]+)["\']?\s*\)', icon_css)
        seen = set()
        for ref in refs:
            parts = urlsplit(ref)
            if (parts.scheme or parts.netloc or parts.fragment or not parts.path.startswith('fonts/')
                    or not FONT_QUERY.fullmatch(parts.query)):
                raise VerificationError('icon CSS contains an unexpected font reference')
            name = ICON.rsplit('/', 1)[0] + '/' + parts.path
            if name not in FONT_NAMES or name in seen:
                raise VerificationError('icon CSS refers to missing, duplicate or unknown font')
            data = read('static/vendor/' + name)
            entry = manifest[name]
            sri = asset_sri(data)
            if hashlib.sha256(data).hexdigest() != entry['sha256'] or sri != entry['integrity']:
                raise VerificationError(f'committed manifest differs for {name}')
            seen.add(name)
            assets.append(Asset(PREFIX + name + '?' + parts.query, data,
                                frozenset(FONT_NAMES[name]), sri, None))
        if seen != set(FONT_NAMES):
            raise VerificationError('icon stylesheet does not reference both committed fonts')
        return tuple(assets)
    except (KeyError, TypeError, ValueError, UnicodeError) as exc:
        raise VerificationError('committed vendor manifest or stylesheet is invalid') from exc


class ShellParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.assets = []
        self.script_without_src = False
        self.base = False
        self.duplicate_attributes = False

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == 'base':
            self.base = True
        if tag == 'script' or (tag == 'link' and 'stylesheet' in (values.get('rel') or '').lower().split()):
            if len(values) != len(attrs):
                self.duplicate_attributes = True
            url = values.get('src' if tag == 'script' else 'href')
            if tag == 'script' and not url:
                self.script_without_src = True
            self.assets.append((tag, url, values))


def media_type(response):
    value = response.headers.get('content-type', '')
    if ',' in value:
        return ''  # Repeated Content-Type headers are ambiguous.
    return value.split(';', 1)[0].strip().lower()


def verify_policy(policy):
    # Refuse duplicate or overriding element/attribute directives. The exact
    # current policy permits optional Google fonts, not a third-party script.
    if ',' in policy:
        raise VerificationError('multiple public CSP policies are ambiguous')
    directives = {}
    for part in policy.split(';'):
        words = part.split()
        if not words:
            continue
        name = words[0].lower()
        if name in directives:
            raise VerificationError('duplicate public CSP directive')
        directives[name] = words[1:]
    required = {
        'default-src': {"'self'"}, 'script-src': {"'self'"},
        'style-src': {"'self'", "'unsafe-inline'", 'https://fonts.googleapis.com'},
        'font-src': {"'self'", 'https://fonts.gstatic.com'},
    }
    for name, expected in required.items():
        actual = directives.get(name, [])
        if set(actual) != expected or len(actual) != len(expected):
            raise VerificationError(f'public CSP differs for {name}')
    if any(name in directives for name in ('script-src-elem', 'script-src-attr', 'style-src-elem', 'style-src-attr')):
        raise VerificationError('unexpected public CSP override')


def verify_shell(response, assets):
    if response.status != 200 or media_type(response) != 'text/html':
        raise VerificationError('anonymous login shell is not HTTP 200 HTML')
    verify_policy(response.headers.get('content-security-policy', ''))
    parser = ShellParser()
    try:
        parser.feed(response.body.decode('utf-8'))
        parser.close()
    except (UnicodeError, ValueError):
        raise VerificationError('could not parse anonymous login shell') from None
    if parser.base or parser.script_without_src or parser.duplicate_attributes:
        raise VerificationError('login shell includes ambiguous base, script or duplicate attributes')
    core = {asset.path: asset for asset in assets if asset.tag}
    found = set()
    for tag, url, attrs in parser.assets:
        if url in core:
            asset = core[url]
            if (url in found or tag != asset.tag or attrs.get('integrity') != asset.sri
                    or attrs.get('crossorigin') != 'anonymous'):
                raise VerificationError(f'incorrect or duplicate login asset reference: {url}')
            # A correct URL and hash aren't enough if the browser won't execute
            # the script or apply the stylesheet. Keep the expected classic
            # script order and unconditional styles on the production shell.
            if tag == 'script' and ((attrs.get('type') or '').lower() not in ('', 'text/javascript', 'application/javascript')
                                    or any(x in attrs for x in ('async', 'defer', 'nomodule'))):
                raise VerificationError(f'core script is not a classic synchronous script: {url}')
            if tag == 'link' and ((attrs.get('rel') or '').lower() != 'stylesheet' or 'disabled' in attrs
                                  or (attrs.get('media') or '').lower() not in ('', 'all')):
                raise VerificationError(f'core stylesheet is not always applied: {url}')
            found.add(url)
        elif url and re.fullmatch(r'/static/[A-Za-z0-9_./-]+', url) and '..' not in url.split('/') and not url.startswith(PREFIX):
            continue
        elif tag == 'link' and url and url.startswith('https://fonts.googleapis.com/css2?'):
            continue
        else:
            raise VerificationError('login shell references an unexpected script or stylesheet')
    if found != set(core):
        raise VerificationError('login shell does not reference every expected core asset')


def verify_release(request, assets):
    verify_shell(request(LOGIN), assets)
    verified = []
    for asset in assets:
        response = request(asset.path)
        if response.status != 200 or media_type(response) not in asset.media_types:
            raise VerificationError(f'wrong HTTP status or media type: {asset.path} (HTTP {response.status}, {media_type(response) or "invalid type"})')
        if response.body != asset.data:
            raise VerificationError(f'served bytes differ from checked commit: {asset.path}')
        verified.append({'path': asset.path, 'bytes': len(asset.data),
                         'sha256': hashlib.sha256(asset.data).hexdigest(), 'media_type': media_type(response)})
    return {'login': 'HTTP 200, expected first-party URLs, SRI and CSP', 'assets': verified}


def verify_candidate_assets(client, root):
    """Verify the same response contract inside a network-disabled image.

    The image-admission step verifies these files against the reviewed commit
    before running this probe. Use only the synthetic Flask client, never the
    public HTTPS fetcher or a production session.
    """
    assets = expected_assets(lambda name: (root / name).read_bytes())

    def request(path):
        if not request_path_ok(path):
            raise VerificationError('unexpected candidate request path')
        response = client.get(path, base_url='https://localhost',
                              headers={'Accept-Encoding': 'identity'}, follow_redirects=False)
        try:
            headers = {}
            for name, value in response.headers.to_wsgi_list():
                name = name.lower()
                headers[name] = ', '.join(filter(None, (headers.get(name), value)))
            data = response.get_data()
            if len(data) > MAX_BODY or headers.get('content-encoding', 'identity').lower() != 'identity':
                raise VerificationError('unexpected candidate response size or encoding')
            return Response(response.status_code, headers, data)
        finally:
            response.close()

    return verify_release(request, assets)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--commit', required=True, help='full reviewed commit SHA')
    args = parser.parse_args()
    try:
        assets = expected_assets(lambda name: committed_bytes(args.repo, args.commit, name))
        result = verify_release(fetch, assets)
    except VerificationError as exc:
        parser.exit(1, f'Asset verification failed: {exc}\n')
    result['commit'] = args.commit
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
